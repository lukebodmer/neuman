# deploy

Packaging for hosts that do not run NixOS. The reference build is the flake;
these artifacts are the same source, packaged for a distribution, and they
carry the same systemd unit so the sandbox the security model describes is not
optional (D107).

## ubuntu

`ubuntu/build.sh` produces `neuman_<version>_amd64.deb`, the server half of the
appliance for Ubuntu 24.04.

What it needs on the build host — a maintainer's machine, not the appliance:

- network access to PyPI;
- `python3` with `pip`, to build the wheels this repository's packages and to
  install them;
- `nfpm`, to write the deb.

It does not need the target's interpreter: the wheel install uses
`--platform`/`--python-version` and the deb is assembled from files.

`ubuntu/constraints.txt` pins the Python dependencies. It is generated from
the flake's `serverEnv` — the environment the test suite runs against — so the
deb ships the versions that were tested rather than a second resolution that
happens to share a major number. Regenerate it after a nixpkgs bump:

    nix develop -c python3 deploy/ubuntu/constraints.py > deploy/ubuntu/constraints.txt

The deb installs:

| Path | What |
|---|---|
| `/opt/neuman/lib` | the Python packages, including the generated contracts |
| `/usr/bin/neuman-{server,admin,runtime,fetch}` | wrappers that set `PYTHONPATH` and the build id |
| `/usr/bin/neuman-setup` | the root setup command: writes `server.env`, generates a self-signed certificate, opens ufw, restarts (D132) |
| `/usr/share/neuman/registry` | tool manifests and packages (D3) |
| `/usr/lib/systemd/system/neuman-server.service` | the unit, with the module's sandbox |
| `/usr/lib/systemd/system/neuman-fetch.service` | the weights fetcher the administration page's download uses |
| `/usr/lib/systemd/system/neuman-runtime.service` | the local-model host, shipped disabled until `neuman-setup --local-models` chooses an engine |
| `/usr/lib/systemd/system/neuman-gpu-sample.{service,timer}` | the GPU sampler, every 15 seconds and on the runtime's own changes |
| `/usr/lib/neuman/gpu-sample.py` | the sampler script |
| `/usr/lib/tmpfiles.d/neuman.conf` | `/run/neuman`, its GPU directory, and the backup directory |
| `/etc/neuman/server.env` | deployment settings — a conffile |
| `/etc/neuman/runtime.env` | where `NEUMAN_LLAMA_SERVER` is named — a conffile |

`postinst` creates the `neuman` user and group, the directories, and the
Postgres role and database; it enables and starts both the server and the
fetcher, and is idempotent and repeated by `dpkg-reconfigure neuman` when
Postgres was not running at install time.

### The llama packages

`ubuntu/build-llama-deb.sh` produces two optional packages from the pinned
upstream build:

    OUT=dist deploy/ubuntu/build-llama-deb.sh

| Package | Payload | Size |
|---|---|---|
| `neuman-llama-cpu` | the CPU `build/bin` tree | ~24 MB |
| `neuman-llama-cuda12` | the CUDA 12.8 tree, plus `libcudart`/`libcublas`/`libcublasLt` from upstream's `cudart` bundle | ~790 MB |

It does not compile. `ubuntu/llama-pin` names one upstream `b####` build and
the SHA-256 of each tarball; the script verifies every download and repackages
the **whole** tree, because the release build uses `GGML_BACKEND_DL` and
`GGML_CPU_ALL_VARIANTS` and `llama-server` resolves `libggml-*` from its own
directory. The two packages conflict — one host, one runtime, one engine — and
depend on the exact `neuman` package of the same release. Neither edits
`/etc/neuman/runtime.env`, enables a unit or switches a symlink;
`neuman-setup --local-models` chooses the variant and writes its path.

`llama-pin` also records the CUDA architecture promise: Volta is PTX (`70`),
not native SASS; Ampere/Ada/Blackwell-120 have SASS. `build-llama-deb.sh`
checks it with `cuobjdump` when that tool is present. The release runner has no
CUDA toolkit, so the DGX acceptance run is the check that always happens; a
build whose arch list nobody read is a build nobody can support.

The build host needs `curl`, `tar`, `sha256sum` and `nfpm`, and about 2 GB free
for the extracted trees plus the cached tarballs (`NEUMAN_LLAMA_CACHE`, default
`~/.cache/neuman/llama`).

After the install has settled — the GPU timer fires 30 seconds after boot,
then every 15 — run `ubuntu/smoke.sh` as an account in the `neuman` group. It
checks the package version, the enabled and active units, the admin and fetch
sockets, the models directory, the GPU sample, and `neuman-admin status`, and
names each failure rather than leaving it to the first model download.

The Debian version is the release version in the root `VERSION` file plus a
Debian revision: `build.sh` produces `neuman_<version>+deb<revision>_amd64.deb`,
defaulting to revision `1`. A packaging-only change — a unit, a maintainer
script — bumps `DEB_REVISION` rather than the product version, so `0.3.0+deb1`
upgrades an un-revisioned `0.3.0` without changing what `/versions` reports. The
`+deb` form is deliberate: nfpm converts a hyphen to `~`, which sorts below the
version it is meant to replace. The one version across every artifact, and the
draft-then-publish workflow, are D135 and `docs/releases/README.md`.

**Proven on one target, not in CI.** The package has been installed on a DGX
Station V100 running Ubuntu 24.04, including the fetcher, the local-model host
and the GPU sampler. `ubuntu/smoke.sh` is the post-install acceptance check. The
release workflow builds the server, client and llama packages on an
`ubuntu-24.04` runner, but a build is not an install; nothing in `nix flake
check` exercises this path either, because it runs on NixOS. Treat a new Ubuntu
release as unproven until the smoke script has run on the first host that
installs it.

### Testing on a real Ubuntu VM

`ubuntu/vm.sh` boots a disposable Ubuntu 24.04 cloud image under KVM so the
install path can be exercised on its target. It is test infrastructure, not a
shipped part: it fetches the image once, verifies it against the `SHA256SUMS`
beside it, keeps an ephemeral SSH key, and puts the VM's disk on a qcow2 overlay
so `reset` is a delete.

```bash
nix shell nixpkgs#qemu nixpkgs#cloud-utils \
    --command deploy/ubuntu/vm.sh up

deploy/ubuntu/vm.sh status      # running, port, paths
deploy/ubuntu/vm.sh ssh         # a shell as the VM's `ubuntu` user
deploy/ubuntu/vm.sh push dist/neuman_0.3.0+deb1_amd64.deb
deploy/ubuntu/vm.sh down        # keeps the disk
deploy/ubuntu/vm.sh reset       # deletes the disk, boots clean
```

The harness needs `/dev/kvm`, about 16 GiB of free RAM and 20 GiB of disk. On a
host without KVM, `NEUMAN_VM_ACCEL=tcg` boots, but a TCG guest is too slow to
test Postgres and the units meaningfully.

The baseline install, which every later phase has to keep passing:

```bash
OUT=dist-vm deploy/ubuntu/build.sh
OUT=dist-vm deploy/ubuntu/build-client.sh

deploy/ubuntu/vm.sh push dist-vm/neuman_*.deb
deploy/ubuntu/vm.sh push dist-vm/neuman-client_*.deb

deploy/ubuntu/vm.sh ssh
```

Inside the VM:

```bash
sudo apt-get update
sudo apt-get install -y /tmp/neuman_*.deb
sudo apt-get install -y --no-install-recommends /tmp/neuman-client_*.deb
sudo usermod -aG neuman ubuntu
# The group is fixed at login; the next SSH session has it.
exit
```

Back in a new session, create the first administrator and run the checks:

```bash
umask 077
printf 'neuman-vm-password\n' > /tmp/pw
sg neuman -c 'neuman-admin bootstrap --name ubuntu --password-file /tmp/pw'
rm /tmp/pw
sg neuman -c 'neuman-admin status'
sg neuman -c 'neuman-admin doctor'
```

`ubuntu/smoke.sh` is the other half of the acceptance check. On a host with an
NVIDIA device, wait for the GPU timer's first sample (30 seconds after boot,
then every 15) before expecting `/run/neuman/gpu/state.json`. A CPU-only VM has
no `/dev/nvidia0`, so the sampler's unit is skipped by design and the script
prints `info`, not `FAIL`; that is the no-GPU appliance, not a broken install.
Copy it in and run it under the same group:

```bash
deploy/ubuntu/vm.sh push deploy/ubuntu/smoke.sh
deploy/ubuntu/vm.sh ssh 'chmod +x /tmp/smoke.sh && sg neuman -c /tmp/smoke.sh'
```

The client install in the baseline deliberately keeps its `Recommends` out of the
first run: `apt-get install -y --no-install-recommends ./neuman-client_*.deb`
avoids pulling Ubuntu's Chromium snap, whose display and `network-bind` steps a
headless VM cannot exercise. The client process, the login and the server side
of the link can still be tested; `neuman-client doctor` names the browser as the
missing piece. `browse` belongs in a desktop VM or with Xvfb and a real
Chromium, not in this harness.

The client is not in this package. The administration page is served by a
client, so until one connects the server is administered with `neuman-admin`
over the socket. The weights fetcher is packaged and enabled. The local-model
host is packaged too:

```bash
sudo neuman-setup --local-models
```

That detects the GPU and installs `neuman-llama-cpu` or `neuman-llama-cuda12`
from the same repository, writes `NEUMAN_LLAMA_SERVER` in
`/etc/neuman/runtime.env` and enables `neuman-runtime.service`. A card the
packages do not cover still has the source-build fallback in
`docs/platforms.md#ubuntu-2404`, with the compute-capability/CUDA-version
warning (a V100 is 7.0 and needs CUDA 12.x, because CUDA 13 dropped it).

The GPU sampler is a oneshot service on a 15-second timer, and the runtime
host also runs it when a model loads or unloads. A machine without NVIDIA
devices skips the service; the timer remains harmless.

**The repository is the update channel** (D111). `ubuntu/repo.sh OUTDIR *.deb`
writes a static apt tree — `pool/`, `Packages`, `Release`, and `InRelease` /
`Release.gpg` when `NEUMAN_REPO_KEY` names a signing key — plus a
`neuman.sources` template. It needs `dpkg-dev` for `dpkg-scanpackages` and
`gpg` to sign, and it writes files only; hosting them is a static host's job.
The `Origin: Neuman` / `Suite: stable` fields are load-bearing: the client
package's `51neuman-client` names `Neuman:stable` so unattended upgrades may
install a client and never a server. Every release stays in the pool, which is
what makes `apt install neuman=<version> --allow-downgrades` a way back.

## ubuntu client

`ubuntu/build-client.sh` produces `neuman-client_<version>_amd64.deb`, the
client half, per user and with no root component (D108). It needs the same
tools as the server's build; its only PyPI dependencies are `websockets` and
`cryptography`, taken from the same `constraints.txt`.

The deb installs the client under `/opt/neuman-client` — a separate tree from
the server's `/opt/neuman`, so one machine can hold both packages — the tools
and their manifests under `/usr/lib/neuman-client` and
`/usr/share/neuman-client`, two **user** units, and a desktop entry. It
depends on `python3 (>= 3.12)` and `git`, and recommends
`chromium | google-chrome-stable` and `rsync`: the browser is the person's, and
only `browse` needs it (D108).

The user's steps after installing:

    neuman-client login --server https://appliance.example:8443 --user you

`login` stores the server in `session.json`, so neither unit needs a per-user
config file, and it enables and starts both user units — postinst is root and
cannot, and the login is the one moment that runs as the person who owns them
(D139). A Nix or macOS install skips that step: home-manager and the macOS
installer own their units. `neuman-client doctor` is the acceptance check.

The package writes `/usr/share/neuman-client/build-id` (`deb <version>`) and the
wrapper exports it as `NEUMAN_CLIENT_BUILD_ID` (D111). The running client
compares the two: when `apt` has replaced the files, it exits `75` at its next
idle moment and the user unit restarts it into the new code. That is the whole
reason no root component is needed for a client update — and why
`/etc/apt/apt.conf.d/51neuman-client` lets unattended upgrades install one while
`51neuman-server` keeps the server out of them.

**Proven on its target as far as a headless host can prove it.** CI installs
this package beside the server on a stock 24.04 (`deploy/ubuntu/install-test.sh`),
which is what proves the two packages coexist and that the postinst is honest.
The window and `browse` still need a display — Xvfb with a real Chromium, or an
Ubuntu desktop VM.

## macOS

`macos/build.sh` produces `Neuman-<version>.pkg`, the native Apple-silicon
client (D75). It runs on the Mac, not here: `pkgbuild`, `codesign` and
`notarytool` are the platform's, and the bundled CPython is a macOS artifact.
The result is a signed `Neuman.app` in `/Applications`, two LaunchAgents and
the `neuman-client`/`neuman-browser` shims; the customer needs no Python, Nix
or terminal. `macos/README.md` has the build, signing, release/publish and
test checklist. The package is a GitHub Release asset, not a Workers static
asset (D117).

The client inside the bundle is the same package the deb carries — the same
tools, manifests, UI and `session.json` format — and the server and contracts
are unchanged. The bundled interpreter is pinned by URL and SHA-256 in
`macos/python-runtime.env`; updating it is a client release.
