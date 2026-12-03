#!/usr/bin/env bash
# A disposable Ubuntu 24.04 VM for the package tests that cannot run on NixOS.
#
# D107 admits the gap this closes: the postinst, the units and the sandbox are
# only exercised by the first clean host that installs the package, and the Nix
# VM tests are NixOS. This is test infrastructure, not shipped behaviour, so it
# has no decision entry; `deploy/README.md` says how to use it.
#
# The image is fetched once, verified against the SHA256SUMS beside it, and then
# kept. The VM's disk is a qcow2 overlay, so `reset` is a delete and `up` is a
# boot. The SSH key is the harness's own, never the user's.
#
# Needs qemu-system-x86_64, qemu-img, cloud-localds (cloud-utils), ssh,
# ssh-keygen, curl and sha256sum, plus /dev/kvm. On NixOS:
#
#   nix shell nixpkgs#qemu nixpkgs#cloud-utils --command deploy/ubuntu/vm.sh up
#
# The cost: one KVM host with ~16 GiB free RAM and ~20 GiB disk, and a ~600 MB
# image download. `NEUMAN_VM_ACCEL=tcg` boots without KVM, but a TCG guest is
# too slow to say anything useful about Postgres or the units.
set -euo pipefail

STATE=${NEUMAN_VM_STATE:-${XDG_CACHE_HOME:-$HOME/.cache}/neuman/ubuntu-vm}
BASE=$STATE/base
IMAGE=$BASE/noble-server-cloudimg-amd64.img
SUMS=$BASE/SHA256SUMS
IMAGE_URL=${NEUMAN_VM_IMAGE_URL:-https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img}
KEY=$STATE/id_ed25519
SEED=$STATE/seed.iso
DISK=$STATE/disk.qcow2
PID=$STATE/qemu.pid
LOG=$STATE/console.log
PORT=${NEUMAN_VM_PORT:-2222}
CPUS=${NEUMAN_VM_CPUS:-8}
MEMORY=${NEUMAN_VM_MEMORY:-16384}
DISK_GB=${NEUMAN_VM_DISK_GB:-20}
SSH_USER=${NEUMAN_VM_USER:-ubuntu}
ACCEL=${NEUMAN_VM_ACCEL:-kvm}

say() { printf 'vm: %s\n' "$*"; }
warn() { printf 'vm: %s\n' "$*" >&2; }
die() {
    printf 'vm: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'USAGE'
Usage: deploy/ubuntu/vm.sh <command>

  up                  fetch the image if needed, boot, wait for SSH
  ssh [command ...]   open a shell, or run one command, in the VM
  push FILE [DEST]    copy a file into the VM (default /tmp/)
  wait                wait for SSH to answer
  status              running or stopped, with the paths and the port
  image               print the cached image and its hash
  log                 print the VM's serial console
  down                power off
  reset               delete the disk and boot a clean VM
  destroy             delete the disk and the cached image

Environment:
  NEUMAN_VM_STATE      state directory (default ~/.cache/neuman/ubuntu-vm)
  NEUMAN_VM_PORT       host SSH port (default 2222)
  NEUMAN_VM_CPUS       vCPUs (default 8)
  NEUMAN_VM_MEMORY     RAM in MiB (default 16384)
  NEUMAN_VM_DISK_GB    disk size in GiB (default 20)
  NEUMAN_VM_ACCEL      kvm (default) or tcg
  NEUMAN_VM_IMAGE_URL  cloud image URL
  NEUMAN_VM_IMAGE_SHA256  expected image hash, when the URL has no SHA256SUMS

The VM is disposable. `reset` is the way back to a clean install, and `down`
keeps the disk so the next `up` continues where it stopped.
USAGE
}

require() {
    local tool
    for tool in "$@"; do
        command -v "$tool" >/dev/null 2>&1 || die \
            "missing $tool; on NixOS: nix shell nixpkgs#qemu nixpkgs#cloud-utils --command $0 up"
    done
}

state_dir() {
    install -d -m 0700 "$STATE"
    install -d -m 0755 "$BASE"
}

ensure_key() {
    state_dir
    if [ ! -f "$KEY" ]; then
        say "generating an ephemeral SSH key at $KEY"
        ssh-keygen -q -t ed25519 -N '' -C neuman-ubuntu-vm -f "$KEY"
    fi
}

ensure_image() {
    state_dir
    if [ -f "$IMAGE" ] && [ -f "$IMAGE.sha256" ]; then
        if (cd "$BASE" && printf '%s  %s\n' "$(cat "$IMAGE.sha256")" "$(basename "$IMAGE")" \
                | sha256sum -c --status -); then
            say "using cached $(basename "$IMAGE")"
            return
        fi
        warn "the cached image does not match its recorded hash; fetching it again"
        rm -f "$IMAGE" "$IMAGE.sha256"
    fi

    say "fetching $IMAGE_URL"
    curl -fL --retry 3 --progress-bar "$IMAGE_URL" -o "$IMAGE.part"

    if [ -n "${NEUMAN_VM_IMAGE_SHA256:-}" ]; then
        expected=$NEUMAN_VM_IMAGE_SHA256
    else
        curl -fsSL "${IMAGE_URL%/*}/SHA256SUMS" -o "$SUMS"
        expected=$(awk -v name="$(basename "$IMAGE")" '
            { n = $2; sub(/^\*/, "", n); if (n == name) { print $1; exit } }
        ' "$SUMS")
        [ -n "$expected" ] || die "SHA256SUMS has no entry for $(basename "$IMAGE")"
    fi

    actual=$(sha256sum "$IMAGE.part" | awk '{print $1}')
    if [ "$actual" != "$expected" ]; then
        rm -f "$IMAGE.part"
        die "image hash mismatch: expected $expected, got $actual"
    fi
    mv "$IMAGE.part" "$IMAGE"
    printf '%s\n' "$expected" >"$IMAGE.sha256"
    say "verified $(basename "$IMAGE")"
}

ensure_seed() {
    state_dir
    local pub
    pub=$(cat "$KEY.pub")
    cat >"$STATE/user-data" <<EOF
#cloud-config
users:
  - default
ssh_authorized_keys:
  - $pub
ssh_pwauth: false
disable_root: true
package_update: false
package_upgrade: false
growpart:
  mode: auto
  devices: ['/']
resize_rootfs: true
EOF
    cat >"$STATE/meta-data" <<'EOF'
instance-id: neuman-ubuntu-vm
local-hostname: neuman-vm
EOF
    cloud-localds "$SEED" "$STATE/user-data" "$STATE/meta-data"
}

ensure_disk() {
    state_dir
    [ -f "$DISK" ] && return
    local backing
    backing=$(qemu-img info "$IMAGE" | awk -F': ' '/^file format:/ { print $2; exit }')
    say "creating a ${DISK_GB}G overlay on $backing $(basename "$IMAGE")"
    qemu-img create -q -f qcow2 -F "$backing" -b "$IMAGE" "$DISK" "${DISK_GB}G"
}

check_accel() {
    case "$ACCEL" in
        kvm)
            if [ ! -r /dev/kvm ] || [ ! -w /dev/kvm ]; then
                die "no /dev/kvm for this user; rerun with NEUMAN_VM_ACCEL=tcg (slow) or grant KVM access"
            fi
            CPU=host
            ;;
        tcg)
            warn "running without KVM; this is only useful for checking that the guest boots"
            CPU=max
            ;;
        *) die "NEUMAN_VM_ACCEL must be kvm or tcg, not '$ACCEL'" ;;
    esac
}

ssh_opts() {
    printf '%s\n' \
        -p "$PORT" \
        -i "$KEY" \
        -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null \
        -o LogLevel=ERROR
}

ssh_quiet() {
    # shellcheck disable=SC2046
    ssh $(ssh_opts) -o BatchMode=yes -o ConnectTimeout=2 "$SSH_USER@127.0.0.1" "$@" </dev/null
}

ssh_cmd() {
    # The caller's words are the command to run on the guest, so they are
    # expanded here rather than quoted for a local shell (SC2029).
    # shellcheck disable=SC2046,SC2029
    ssh $(ssh_opts) "$SSH_USER@127.0.0.1" "$@"
}

wait_for_ssh() {
    for _ in $(seq 1 150); do
        if ssh_quiet true; then
            say "SSH is up on 127.0.0.1:$PORT (user $SSH_USER)"
            # SSH answers before the boot transaction has finished, so a smoke
            # test run immediately after `up` can catch neuman-server still
            # starting. Wait for cloud-init and for systemd to leave
            # `starting`; a degraded unit is the test's business, not a boot
            # that never ends.
            ssh_quiet 'cloud-init status --wait >/dev/null 2>&1 || true; systemctl is-system-running --wait >/dev/null 2>&1 || true'
            return 0
        fi
        if [ -f "$PID" ] && ! kill -0 "$(cat "$PID")" 2>/dev/null; then
            warn "QEMU exited before SSH answered; the console log follows"
            tail -n 40 "$LOG" >&2 || true
            die "the VM did not start"
        fi
        sleep 2
    done
    die "SSH did not answer after 300s; see $LOG"
}

running() {
    [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null
}

cmd_up() {
    require qemu-system-x86_64 qemu-img cloud-localds ssh ssh-keygen curl sha256sum
    check_accel
    ensure_key
    ensure_image
    ensure_seed
    ensure_disk
    state_dir

    if running; then
        die "already running with pid $(cat "$PID"); use '$0 ssh' or '$0 down'"
    fi
    rm -f "$PID" "$LOG"

    say "booting $(basename "$DISK") with $CPUS vCPU and ${MEMORY} MiB"
    qemu-system-x86_64 \
        -name neuman-ubuntu-vm \
        -machine "q35,accel=$ACCEL" \
        -cpu "$CPU" \
        -smp "$CPUS" \
        -m "$MEMORY" \
        -drive "file=$DISK,if=virtio,format=qcow2" \
        -drive "file=$SEED,if=virtio,format=raw,readonly=on" \
        -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$PORT-:22" \
        -device virtio-net-pci,netdev=net0 \
        -display none \
        -serial "file:$LOG" \
        -daemonize \
        -pidfile "$PID"

    wait_for_ssh
}

cmd_down() {
    if running; then
        say "powering off"
        ssh_cmd 'sudo poweroff' >/dev/null 2>&1 || true
        for _ in $(seq 1 60); do
            running || break
            sleep 1
        done
        if running; then
            warn "the guest did not power off; killing pid $(cat "$PID")"
            kill "$(cat "$PID")" 2>/dev/null || true
        fi
    else
        say "not running"
    fi
    rm -f "$PID"
}

cmd_status() {
    if running; then
        say "running, pid $(cat "$PID"), SSH 127.0.0.1:$PORT"
    else
        say "stopped"
    fi
    say "state   $STATE"
    say "image   $IMAGE"
    say "disk    $DISK"
    say "console $LOG"
}

cmd_reset() {
    cmd_down
    say "deleting $DISK"
    rm -f "$DISK" "$PID"
    cmd_up
}

cmd_destroy() {
    cmd_down
    say "deleting $STATE"
    rm -rf "$STATE"
}

cmd_image() {
    [ -f "$IMAGE" ] || die "no cached image; run '$0 up'"
    printf '%s\n' "$IMAGE"
    [ -f "$IMAGE.sha256" ] && printf '%s\n' "$(cat "$IMAGE.sha256")"
}

cmd_push() {
    [ $# -ge 1 ] || die "usage: $0 push FILE [DEST]"
    local file=$1 dest=${2:-/tmp/}
    [ -f "$file" ] || die "no such file: $file"
    running || die "the VM is not running; run '$0 up'"
    # shellcheck disable=SC2046
    scp -P "$PORT" -i "$KEY" \
        -o IdentitiesOnly=yes -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
        "$file" "$SSH_USER@127.0.0.1:$dest"
}

main() {
    [ $# -ge 1 ] || {
        usage
        exit 2
    }
    local command=$1
    shift
    case "$command" in
        up) cmd_up "$@" ;;
        ssh) ssh_cmd "$@" ;;
        push) cmd_push "$@" ;;
        wait) wait_for_ssh ;;
        status) cmd_status ;;
        image) cmd_image ;;
        log)
            [ -f "$LOG" ] || die "no console log yet; run '$0 up'"
            tail -n 200 "$LOG"
            ;;
        down) cmd_down ;;
        reset) cmd_reset ;;
        destroy) cmd_destroy ;;
        -h | --help | help) usage ;;
        *) die "unknown command '$command' (try --help)" ;;
    esac
}

main "$@"
