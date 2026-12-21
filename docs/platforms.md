# Platforms

This file states support, not intent. An unsupported host is not a promise with
a date on it; it is a host the code has no backend for.

## Support matrix

| Component | Linux | macOS | Windows |
|---|---|---|---|
| `neuman-server` | Supported (NixOS module; Ubuntu 24.04 `.deb`) | Not supported | Not supported |
| `neuman-admin` | Supported over the local socket | Not applicable (server is Linux) | Not supported |
| `neuman-client` | Supported (Nix/home-manager; Ubuntu 24.04 `.deb`) | Supported: signed `.pkg`, Apple silicon, macOS 14+ | Not supported |
| Neuman appliance image | Supported (NixOS) | Not applicable | Not applicable |

`neuman-server` is deliberately Linux-only. A macOS or Windows host that needs
a server can run the Linux service in a container; the client is the part that
runs on the human's machine.

## Server hosts

### NixOS

The reference install: the flake's module, described in `setup.md`. It owns the
packages, the unit and its sandbox, the directories, the database and the
operator group.

### Ubuntu 24.04

The same server as a `.deb`, installed and updated from the Neuman apt
repository — or, on a machine that cannot reach it, from the download page. The
package carries the same systemd unit as the NixOS module, so the sandbox is not
something the installer chooses, and its Python dependencies are pinned to the
versions the suite runs against (D107).

```bash
# The release package writes this source itself: it carries the URL and the
# public key, and its postinst installs both (D139). The manual step is for a
# build that named no repository, or for setting one up before a package
# exists. When you do it by hand, the fingerprint must match the one the
# release notes publish; a key fetched from the same host as the packages is a
# starting point, not a check.
curl -fsSL https://<host>/neuman/neuman-archive-keyring.asc \
  | sudo gpg --dearmor -o /usr/share/keyrings/neuman-archive-keyring.gpg
sudo install -m 0644 /dev/stdin /etc/apt/sources.list.d/neuman.sources <<'EOF'
Types: deb
URIs: https://<host>/neuman
Suites: stable
Components: main
Signed-By: /usr/share/keyrings/neuman-archive-keyring.gpg
EOF

sudo apt update && sudo apt install neuman
sudo usermod -aG neuman "$USER"     # then log out and back in
neuman-admin bootstrap --name you
```

**Installing from the download page is enough.** A package built with a
repository carries that repository's URL and public key and writes both on
install, so `sudo apt install ./neuman_<version>_amd64.deb` leaves a machine
that updates with `apt` from then on. A build that named no repository writes
neither, and that machine updates by installing the next `.deb` (D139).

`deploy/ubuntu/repo.sh` writes that repository from the built `.debs`. It is
also the rollback archive: every release stays in its pool, so
`apt install neuman=<version> --allow-downgrades` names the way back without a
file to find.

- 24.04 only, for now: the package is built for its Python 3.12 and depends
  on `python3 (<< 3.13)`. 22.04 ships 3.10, and releases since 25.04 ship 3.13
  or newer, whose interpreter cannot load the bundled extension modules — so
  `apt` refuses rather than installing a server that cannot start. Each Ubuntu
  release needs its own build (D109).
- The package creates the `neuman` user and group, the directories and the
  Postgres role and database. If Postgres was not running at install time,
  `sudo dpkg-reconfigure neuman` repeats the provisioning.
- **The Manage Neuman workspace is the client's.** A server with no client
  connected is administered with `neuman-admin` over the socket; the page
  appears when a client connects.
- Deployment settings — bind, port, TLS, the published name, paths — are in
  `/etc/neuman/server.env`, a conffile. `sudo neuman-setup` writes them from
  flags (`--public-name`, `--bind`, `--port`, `--allow`, `--self-signed`), or
  an operator edits the file; the Manage Neuman workspace's **Set this up** card
  generates the command from a form. Accounts, roles, providers, models and the
  prompt are settings of the appliance, made in the Manage Neuman workspace.
- The weights fetcher is in the package and runs as its own unit
  (`neuman-fetch.service`), because the Manage Neuman workspace downloads model
  files through it. The local-model host (`neuman-runtime.service`) is also in
  the package. From 0.3.0 the engine is a package too:

  ```bash
  sudo neuman-setup --local-models
  ```

  The command reads the NVIDIA device and its compute capability, explains
  which build it is choosing, installs `neuman-llama-cuda12` (CUDA 12.8) or
  `neuman-llama-cpu` from the same apt repository, writes
  `NEUMAN_LLAMA_SERVER` in `/etc/neuman/runtime.env` and enables the unit. It
  is idempotent and `--dry-run` prints the package and path without changing
  anything. **No GPU is a supported answer:** the command installs the CPU
  build, which is slower but needs nothing beyond the package. The two
  packages conflict, because the runtime starts one engine; the variant is a
  reading of the hardware or an explicit `--local-models=cpu`/`=cuda12`, never
  an accident of install order (D137). `neuman-admin doctor` names the installed
  engine, its upstream build and path, and warns when a CUDA engine has no
  sampled GPU or a card below the package's Volta floor; the GPU sampler records
  the driver version and compute capability for that check.
- GPU telemetry is a oneshot sampler on a 15-second timer
  (`neuman-gpu-sample.timer`), so the Manage Neuman workspace shows the cards
  before a model is loaded; the runtime host also runs the sampler when a
  model loads or unloads. A machine with no NVIDIA device skips the service,
  and `smoke.sh` treats that as information rather than a failed install.
- **Fallback: a card the packages do not cover.** The packages promise Volta
  (sm_70) through Blackwell 120, with Volta as PTX rather than native SASS.
  An older or unusual card can still build llama.cpp itself; read the compute
  capability (`nvidia-smi --query-gpu=name,compute_cap --format=csv`) and use
  that number in `CMake`. A V100 is compute 7.0, which CUDA 13 no longer
  targets, so use CUDA 12.9 for it. Install the result where the `neuman` user
  can execute it — `/usr/local/bin`, not a home directory, because the unit has
  `ProtectHome=true`:

  ```bash
  sudo apt install -y build-essential cmake
  git clone https://github.com/ggml-org/llama.cpp
  cmake -B llama.cpp/build -S llama.cpp \
    -DGGML_CUDA=ON -DBUILD_SHARED_LIBS=OFF \
    -DCMAKE_CUDA_ARCHITECTURES=70
  cmake --build llama.cpp/build --config Release -j"$(nproc)"
  sudo install -m 0755 llama.cpp/build/bin/llama-server /usr/local/bin/
  ```

  Then set `NEUMAN_LLAMA_SERVER=/usr/local/bin/llama-server` in
  `/etc/neuman/runtime.env` and enable `neuman-runtime.service`. The same
  build with `-DBUILD_SHARED_LIBS=OFF` keeps the ggml libraries inside the
  binary; CUDA's own libraries remain dynamic and must be on the loader path
  (`/etc/ld.so.conf.d/cuda.conf`, then `ldconfig`).

**Upgrading.** `apt` is the whole mechanism (D111), and the appliance can
tell you what the next release would do before you take it:

```bash
neuman-admin upgrade-check
```

It reads the candidate from apt's own lists and the package's control fields —
the schema it expects and the oldest client it accepts — and says whether the
release migrates the database, which clients would fall below the floor, and
the commands to run. It downloads nothing and touches no network. Exit status 1
means an update is available, so a timer can run it without parsing words
(D139).

Then, on a machine whose package configured the repository:

```bash
neuman-admin backup /var/lib/neuman/backups/pre-<version>-$(date +%F)
sudo apt update && sudo apt install --only-upgrade neuman
```

A package built with no repository configures none, so
`apt install --only-upgrade` has nothing newer to find there. Download the new
file and install it directly:

```bash
neuman-admin backup /var/lib/neuman/backups/pre-<version>-$(date +%F)
sudo apt install ./neuman_<version>_amd64.deb
neuman-admin status
```

With the repository configured, the same step is `sudo apt update && sudo apt
install --only-upgrade neuman`. **If a `neuman-llama-*` package is installed,
upgrade it in the same step** — `sudo apt install --only-upgrade neuman
neuman-llama-cuda12`, or simply `sudo apt upgrade`. The llama package depends
on the exact server release, so upgrading the server alone leaves that
dependency unsatisfied; the server package's apt blacklist also keeps both out
of unattended-upgrades (D111, D137). The package version is the release version
plus a Debian revision (`0.3.0+deb1`), and that revision moves only when the
package is rebuilt without a source change; `/versions` and the client's floor
compare the release version, which every part of a release shares (D135). A
packaging revision upgrades the un-revisioned package of the same release. The
llama package's version carries the upstream build too
(`0.3.0+llama.b12939+deb1`), so a new pin is a new package even when the
product version has not moved.

**`/etc/neuman/runtime.env` is a conffile.** An upgrade that changes its
comments prompts; keeping the current file (the default) preserves the
`NEUMAN_LLAMA_SERVER` path `neuman-setup` wrote. Accepting the package's new
version resets that path to the commented default, so run
`sudo neuman-setup --local-models` again afterwards. The same is true of
`server.env`: keeping the current file is the safe answer for a configured
appliance.

**From 0.1.0 with conversations or tasks.** `0004_machine_required.sql` stops
the server once and prints the SQL that names the computer for rows written
before machines existed. Run it as the appliance's database user, then start
the server again; [setup.md](setup.md#upgrading) has the statements and why the
migration will not guess. A fresh appliance has no such rows and never sees
this.

`status` prints the build and the schema pair, and `applied == expected` is the
check. `neuman-admin doctor` is the readiness checklist after an install or an
upgrade: the listener and the URL clients should dial, TLS and the certificate's
names, the runtime and weights, the models and grants, the connected clients
and their shapes, and the last backup (D136). The new release applies the
migrations it carries as the server starts —
one transaction each, forward-only (D103) — so a migration that fails leaves the
schema exactly as it was and the previous package starts again with nothing to
restore. A release that *did* migrate is a different case: install the old
package and it refuses to start against a schema it does not know, so the way
back is the backup first and the package second. That refusal is deliberate; it
is the sentence that replaces a silent mismatch.

The server is **not** taken by unattended-upgrades, and the package says so in
`/etc/apt/apt.conf.d/51neuman-server`. The undo for a migration needs a backup, a
backup needs a Neuman administrator account, and root is not one — so an
appliance that migrated at 3am to a release with a bug would need a person,
awake, holding an account. The cost is that Neuman's own fixes arrive when the
operator installs them. The client is the other half of that rule.

## Client hosts

### Linux

- State: `~/.local/share/neuman/client`.
- Browser bridge: `$XDG_RUNTIME_DIR/neuman-browse.sock`, mode `0600` in the
  user's `0700` runtime directory.
- Browser profile: `~/.local/share/neuman/browser`, or
  `~/snap/chromium/common/neuman-browser` when the browser is Ubuntu's snap,
  which reaches only non-hidden paths under `$HOME` (D110); either can be
  overridden with `NEUMAN_BROWSER_PROFILE`. `--profile copy` seeds from the
  user's own profile — `~/.config/chromium`, the Chromium snap's
  `~/snap/chromium/common/chromium`, or `~/.config/google-chrome`, the first
  that exists, or `--copy-source`.
- Service hint: `systemctl --user status neuman-client`.
- Two install paths: the Nix `programs.neuman-client` module, and the Ubuntu
  24.04 `.deb` below.

#### Ubuntu 24.04

The client as a `.deb`, from the same repository as the server (or the download
page, on a machine that cannot reach it). Per user, with no root component and
no bundled browser (D108):

```bash
sudo apt install neuman-client
neuman-client login --server https://appliance.example:8443 --user you
```

`login` stores the session **and starts the two user units**. postinst runs as
root and cannot reach a person's user manager; the login runs as the person who
owns the units, so it is the one moment a package install can finish by itself
(D139). A Nix or macOS install is skipped: home-manager and the macOS installer
own those units.

- `login` stores the server in `session.json`; neither unit needs it, so there
  is no per-user configuration file.
- Built for 24.04's Python 3.12, and depends on `python3 (<< 3.13)` for the
  same reason as the server package (D109).
- The browser is the person's: `chromium`, `chromium-browser`, `google-chrome`
  or `google-chrome-stable` on `PATH`, or `NEUMAN_BROWSER_CHROMIUM`. Only the
  `browse` tool needs it, so it is a `Recommends`. `chromium` on Ubuntu is the
  snap, which reads only non-hidden paths under `$HOME` and opens no DevTools
  port until `network-bind` is connected: Neuman puts that browser's profile
  inside the snap's own directory (D110), and the postinst names
  `sudo snap connect chromium:network-bind` because `browse` cannot work
  without it. Google Chrome's `.deb` needs neither step, and is what the
  documentation suggests where the snap is not already connected.
- The DevTools endpoint is loopback TCP with no authentication. The `0600`
  socket gates the tool, not the machine's other local accounts, so this
  assumes every account on the machine is trusted as the user is.
- `neuman-client doctor` is the readiness checklist: the client process, the
  session (and the account the appliance names), the appliance and the shape it
  speaks, the live link, the UI token bootstrap, the browser and profile for
  `browse`, the socket length, and the install channel. A clean exit is the
  first acceptance check; `--json` is the same checks for a script (D136).
- **The UI is not the browse browser.** The chat window is ordinary loopback
  HTTP and carries a per-install token; `browse` needs Chromium and its own
  profile. If a tab says it is not signed in to the local client, it was opened
  without the token — `neuman-client open` opens the token URL in the default
  browser. Ubuntu's `chromium` is the snap: it needs
  `sudo snap connect chromium:network-bind` before `browse` can reach it, and
  its single-instance profile is why the doctor reports the browser, its
  confinement and the profile together (N184, N213). Google Chrome's `.deb`
  needs neither step, and when both are installed Chrome is preferred: the
  snap is the more fragile `browse` engine, not the default.

#### A machine work happens on, not a place to sit

A client does not have to be beside a person. `programs.neuman-client.headless`
(Nix) or `neuman-client run --no-ui` (the package) runs the executor with no
window, and in the module's case untied from the graphical session, so it keeps
running with nobody logged in at a screen. A lab server, a GPU box and a build
host are then ordinary machines: a session started on the computer their owner
is at may name the box instead, and its tools and working directory are the
box's while the window stays on the owner's computer (D118). Each person's
client on the shared box runs as their own account, so the box's own
permissions stay the boundary (D112).

- **`loginctl enable-linger <user>` is required** on a machine that is meant to
  stay on. Without it the user unit stops at logout and an always-on computer
  becomes one that is only sometimes on — the failure looks like "the DGX is
  offline" at the hour nobody is logged in. The module cannot set it: linger is
  a property of the account, not of the client.
- **A headless machine advertises no `browse`, no Blender and no 3D Slicer.**
  `hello` lists the tools that installation can run, and the core intersects it
  with the grant, so the model is never offered a browser or a windowed
  application on a computer that has none.
- **`--machine <name>`** names the computer on the appliance (`dgx`, `ernest`).
  It defaults to the hostname, is recorded in the state directory and kept, so a
  hostname change is not a new machine. Two computers with one name are one
  machine to Neuman — which is the honest reading of a name and cheaper than a
  second identifier nobody types. A new conversation defaults to the machine its
  window is on; another of the account's machines can be chosen when it starts,
  and the directory chooser then offers that machine's granted folders, not this
  one's (D118).
- **Jobs die with the client.** A restart, a crash or a reboot kills whatever
  the machine was running (D98). Long work on an always-on box belongs to that
  box's scheduler, not to a socket.

**Updating.** The client updates itself, and nobody has to coordinate it
(D111). `apt` installs a new `neuman-client` through unattended upgrades — the
package adds `Neuman:stable` to `Unattended-Upgrade::Allowed-Origins` in
`/etc/apt/apt.conf.d/51neuman-client`, and the server package blacklists itself
in the file beside it. Nothing needs to be run: the files are replaced, the
running client notices its build id changed and exits into the new code at its
next idle moment — never mid-job — and the window reconnects on its own.

To ask whether a newer release exists, `neuman-client update` reads the
published `release.json` and answers in this installation's own terms — the apt
command, "move the flake input", or the download page (D140). It is a request,
not a poll: nothing checks on a timer.

That is true from 0.1.1 onward, when the build-id watcher arrived. A client
older than 0.1.1 has no watcher: installing 0.1.2 over it replaces the files
but leaves the old process serving the new page, which then calls routes the
old process does not have (`/api/local` was the visible one). After that one
upgrade, restart the user units:

```bash
systemctl --user daemon-reload
systemctl --user restart neuman-client.service neuman-browser.service
```

The same restart is the recovery if `doctor` or the window reports the client
process and the installed build id disagree.

When the appliance refuses this client because it speaks a shape the appliance
no longer does, the window says so: the two versions, which one is older, and
`sudo apt update && sudo apt install --only-upgrade neuman-client` with a copy
button. It is the same sentence `doctor` prints.

A package built with a repository writes the source on install, so a client
from the download page updates itself like one from the repository. A build
that named no repository configures none, and that machine updates by
installing the newer file:

```bash
sudo apt install ./neuman-client_<version>_amd64.deb
```

From 0.1.2 onward the running client notices the changed build id and restarts
itself; a client older than 0.1.1 needs the user-unit restart above once.

### macOS

- Apple silicon only. Minimum macOS 14 (Sonoma). Built and signed with
  `deploy/macos/build.sh`; the customer needs no Python, Nix or terminal. The
  release workflow is `docs/releases/README.md`; `deploy/macos/README.md` has
  the local build, signing and clean-Mac checklist, and nothing in
  `nix flake check` substitutes for the latter.
- State: `~/Library/Application Support/Neuman/client`. Logs:
  `~/Library/Logs/Neuman`.
- Browser bridge: `$TMPDIR/neuman-browse.sock`, mode `0600` in the user's
  per-session temporary directory. `doctor` checks the AF_UNIX length at run
  time, because `$TMPDIR` is the install's, not the builder's.
- Browser profile: `~/Library/Application Support/Neuman/browser`;
  `--profile copy` seeds from `~/Library/Application Support/Google/Chrome`
  or `.../Chromium`, whichever exists.
- Chrome or Chromium is needed for `browse`, from `/Applications` or
  `~/Applications`. The package does not bundle a browser (D108). Without one,
  the window opens in the Mac's default browser and `browse` is left out of the
  tool advertisement; installing Chrome makes it available after the client
  next starts.
- Service hints: `launchctl print gui/$UID/dev.neuman.client` and
  `.../dev.neuman.client.browser`.
- The install artifact is a signed and notarised `.pkg`, published as a
  GitHub Release asset because it is larger than a Workers static asset (D117):
  a `Neuman.app` in `/Applications`, two user LaunchAgents in
  `/Library/LaunchAgents` and `neuman-client`/`neuman-browser` shims in
  `/usr/local/bin`. The bundle is the
  TCC identity and the thing a `.pkg` can replace in one step; it is not built
  with Nix on the customer's machine.
- **The first sign-in names the appliance.** The login card shows an address
  field while the installation has none, and stores it only after a successful
  login (D114); `neuman-client login` remains for a scripted install. An
  administrator can supply the address once with
  `defaults write dev.neuman.client server https://appliance.example:8443` (or
  an MDM profile), which removes even that field.
- **TLS trust is the bundled Python's, not the Keychain's.** Adding a
  self-signed appliance certificate to Keychain Access makes `curl` and Chrome
  trust it but not `neuman-client`, whose OpenSSL store is separate (N194).
  When login fails with `CERTIFICATE_VERIFY_FAILED`, the login card shows the
  certificate's subject, names, validity and SHA-256 fingerprint and writes the
  `ca.pem` bundle only after **Trust this appliance** is pressed (D115). An
  administrator can pre-seed `~/Library/Application Support/Neuman/client/ca.pem`
  with the public roots plus the appliance certificate; the app's launcher sets
  `SSL_CERT_FILE` to it. `deploy/macos/README.md` has both paths.
- **Updating is Sparkle; the `.pkg` is the fallback.** A daily
  `dev.neuman.client.updater` agent reads the appcast attached to the newest
  release; the person gets Sparkle's standard alert, and Install replaces the
  app bundle from a signed `.zip`. The running client compares its build id
  with the file in the bundle and exits `75` at its next idle moment, so a long
  job survives the update (D111, D141). The `.pkg` remains for a first install,
  an MDM push or a rollback, and a version refusal links to the download page.
  `neuman-client update` asks whether a newer package exists, when a person
  asks (D140).
- macOS TCC applies: Desktop, Documents and Downloads need the user's consent;
  a LaunchAgent may need Full Disk Access for paths a terminal-run process can
  already reach. The app bundle gives the grant a stable identity, and an MDM
  can push a Privacy Preferences Policy Control profile naming
  `dev.neuman.client`. `doctor` prints the bundled interpreter's path: if macOS
  attributes a prompt to it rather than to the bundle, that file is the one to
  grant. A `$HOME/Documents` grant can be legal in Neuman and still refused by
  macOS until that consent exists: the client reports the OS's `Permission
  denied`, not a policy refusal, and `neuman-client doctor` lists each folder it
  can and cannot read (D116, D121).
  macOS 15 and later may also
  ask for local network access the first time the client reaches a LAN
  appliance; that prompt is the OS's too, and the bundle carries its purpose
  string.
- The LaunchAgent's `PATH` is launchd's, not a Terminal's. The packaged service
  adds `/opt/homebrew/bin` and `/usr/local/bin` so `shell`, `git` and a
  project's own tools see what the person's shell sees; a path outside those is
  the person's own to add, which is the same rule as their shell profile.
- **Blender and 3D Slicer are Linux-only** (D100, D134). The app-bundle lookup
  a macOS Blender or Slicer would need is not implemented, so do not enable
  either package for Mac users.
- A LaunchAgent runs inside a GUI login. A Mac used as an always-on machine with
  nobody logged in needs a LaunchDaemon with `UserName`, which this package
  does not install.

## What differs by platform

The principle that the client runs as the human is the same on both hosts. The
mechanisms underneath it are not:

- POSIX file modes and ACLs differ. Path reach is a string check in the client,
  not a kernel confinement, on both hosts.
- APFS is case-insensitive by default. The reach check resolves symlinks and
  compares strings, so a path spelled in a different case from its grant can be
  refused; it cannot widen one, because `startswith` is case-sensitive. That is
  a conservative refusal, not a weaker boundary.
- `shell` is the host's shell. On Linux it is `sh`; on macOS it is `sh` as well,
  but the installed tools and defaults differ. The capability is the same; the
  commands are not.
- The `python` tool's project-environment discovery is Nix/direnv-based. A
  directory with no such environment falls back to the client's bundled
  interpreter and says so; venv/uv/conda detection is not built, so a project
  that expects its own virtualenv gets the standard library until a flake (or
  an explicit interpreter on `PATH`) gives it one.

## Windows

No client and no server. The client's process supervisor, runtime transport,
shell and path policy would all need a separate design; none of them is
implemented by pretending POSIX semantics exist on Windows.
