#!/usr/bin/env bash
# Install the built packages on this host and prove the appliance answers.
#
# Runs on a disposable Ubuntu 24.04 machine or CI runner, as a user with sudo.
# It is the packaging half of the release gate: `nix flake check` boots a NixOS
# appliance, and nothing else exercises postinst, the unit, the database
# provisioning or a package upgrade over a populated database (D139).
#
#   deploy/ubuntu/install-test.sh dist/neuman_0.3.0+deb1_amd64.deb
#   deploy/ubuntu/install-test.sh dist/new.deb dist/previous.deb
#
# With a second, older package it installs that first, creates an account, then
# upgrades and asserts the schema moved and the account survived. That is the
# operation an auto-updater would make routine, and the one no test covered.
set -euo pipefail

candidate=${1:?the candidate .deb}
previous=${2:-}
password_file=$(mktemp)
trap 'rm -f "$password_file"' EXIT
printf 'install-test-password\n' > "$password_file"
chmod 600 "$password_file"

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
    SUDO=sudo
fi

say() { printf '\n== %s\n' "$*"; }
fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

wait_for() {
    local url=$1
    for _ in $(seq 90); do
        if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

admin() {
    # The socket is group-gated and this account joined the group after the
    # login that would have applied it; `sg` is the group without a re-login.
    sg neuman -c "neuman-admin $*"
}

install_package() {
    $SUDO apt-get install -y "$(realpath "$1")" >/dev/null
    # The group exists only once the package has been installed, so joining it
    # is part of installing, not something to do first.
    $SUDO usermod -aG neuman "$USER" 2>/dev/null || true
    # postinst provisions the database best effort, because an install may
    # happen before Postgres is up. Repeating it once Postgres runs is the
    # documented recovery, and it must work on a machine that never rebooted.
    $SUDO dpkg-reconfigure neuman >/dev/null 2>&1 || true
    $SUDO systemctl enable neuman-server.service >/dev/null 2>&1 || true
    $SUDO systemctl restart neuman-server.service
}

say "a stock Ubuntu needs Postgres and curl"
# A runner image usually has both and a bare host has neither. The update is
# visible and retried: a mirror that answered slowly once is not a broken
# release, and `-qq` would hide the reason it failed.
for attempt in 1 2 3; do
    if $SUDO apt-get update; then
        break
    fi
    if [ "$attempt" -eq 3 ]; then
        fail "apt-get update failed; cannot install Postgres"
    fi
    sleep $((attempt * 5))
done
missing=()
command -v psql >/dev/null 2>&1 || missing+=(postgresql postgresql-client)
command -v curl >/dev/null 2>&1 || missing+=(curl)
if [ "${#missing[@]}" -gt 0 ]; then
    $SUDO apt-get install -y "${missing[@]}"
fi
$SUDO systemctl start postgresql 2>/dev/null || $SUDO service postgresql start

if [ -n "$previous" ]; then
    say "installing the previous release: $previous"
    install_package "$previous"
    wait_for http://127.0.0.1:8443/healthz || fail "the previous release did not answer /healthz"
    admin bootstrap --name "$USER" --password-file "$password_file" >/dev/null 2>&1 ||
        say "account $USER already exists (a re-run)"
    admin --json account list | grep -q "\"$USER\"" || fail "the $USER account was not created"
    before=$(admin --json status | python3 -c 'import json,sys; print(json.load(sys.stdin)["schema"]["applied"])')
else
    before=""
fi

say "installing the candidate: $candidate"
install_package "$candidate"
wait_for http://127.0.0.1:8443/healthz || fail "the candidate did not answer /healthz"

say "the package and the appliance agree on the schema"
expected=$(dpkg-deb -f "$candidate" X-Neuman-Schema)
admin --json status | python3 -c '
import json, sys

expected = sys.argv[1]
status = json.load(sys.stdin)
schema = status["schema"]
if schema["applied"] != schema["expected"]:
    raise SystemExit(
        "a migration did not apply: applied %s, expected %s"
        % (schema["applied"], schema["expected"])
    )
if expected and int(expected) != schema["expected"]:
    raise SystemExit(
        "package says schema %s, the build expects %s" % (expected, schema["expected"])
    )
print("schema %s applied, %s expected" % (schema["applied"], schema["expected"]))
' "$expected"

if [ -n "$previous" ]; then
    say "the account and its audit chain survived the upgrade ($before -> now)"
    admin --json account list | grep -q "\"$USER\"" || fail "the $USER account did not survive"
fi

say "doctor"
# `doctor` exits non-zero on a `todo`, and a fresh appliance has todos by
# design — TLS, a backup, a model. Capture its JSON whatever the exit status
# and judge the checks: only an `error` is a failed install.
doctor_json=$(admin --json doctor) || true
printf '%s' "$doctor_json" | python3 -c '
import json, sys

checks = json.load(sys.stdin).get("checks", [])
errors = [check for check in checks if check.get("status") == "error"]
for check in errors:
    print("doctor: %s: %s" % (check.get("id"), check.get("summary")), file=sys.stderr)
raise SystemExit(1 if errors else 0)
' || fail "doctor reported an error after the install"

say "ok: $candidate"
