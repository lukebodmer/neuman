# macOS client

The native Apple-silicon client (D75): a signed `.pkg` that installs
`Neuman.app`, two LaunchAgents and the `neuman-client`/`neuman-browser` shims.
The server stays Linux; this is the half that runs on the person's Mac.

`build.sh` must run on macOS. Nothing here is built by Nix on the customer's
machine, and nothing on the customer's machine needs Python, Nix or a terminal.

## What it installs

| Path | What |
|---|---|
| `/Applications/Neuman.app` | The signed bundle: a Mach-O launcher, the bundled CPython, the client, the tools, the manifests and the UI |
| `/Library/LaunchAgents/dev.neuman.client.plist` | The executor, as the logged-in user |
| `/Library/LaunchAgents/dev.neuman.client.browser.plist` | The Chrome host `browse` drives |
| `/Library/LaunchAgents/dev.neuman.client.updater.plist` | The daily Sparkle check, and the only thing that runs it |
| `/usr/local/bin/neuman-client`, `neuman-browser` | The CLI, for `doctor` and for a person who wants one |

The state is `~/Library/Application Support/Neuman/client`; the browser profile
is `~/Library/Application Support/Neuman/browser`; logs are
`~/Library/Logs/Neuman`. None of the running client is root.

## Build

Requirements: an Apple-silicon Mac on macOS 14+, the Xcode command line tools,
and a Python 3.12+ to run the builder. The bundled interpreter's own pip
installs the client's dependencies (`websockets` and `cryptography`);
`NEUMAN_PIP_PYTHON` overrides that with another 3.12.

`sparkle.env` pins the Sparkle release the bundle embeds and holds the EdDSA
public key. A build with no public key ships no updater at all:
`SU_PUBLIC_ED_KEY` and `SU_FEED_URL` override the two values, and
`NEUMAN_SPARKLE_ARCHIVE` names an already-downloaded tarball for an offline
build. **The update key** below is the one-time setup.

```bash
# an unsigned app bundle, for a quick local check
NEUMAN_MACOS_SKIP_PKG=1 ./deploy/macos/build.sh

# the package, unsigned
./deploy/macos/build.sh

# the package, signed and notarised
CODESIGN_ID='Developer ID Application: Private AI Solutions (TEAMID)' \
INSTALLER_ID='Developer ID Installer: Private AI Solutions (TEAMID)' \
NOTARY_PROFILE=neuman-notary \
./deploy/macos/build.sh
```

The output is `deploy/macos/Neuman-<version>.pkg` unless `OUT` names another
directory. `WORK` keeps the staging tree for inspection; otherwise it is a
temporary directory.

The bundled interpreter is pinned in `python-runtime.env` (CPython 3.12 from
`python-build-standalone`, Apple silicon, `install_only`) and checked against
its SHA-256 before extraction. Changing that file is a client release: the
interpreter is inside the signed bundle, and its security fixes reach people
only through a new `.pkg`.

## Signing and notarisation

The package has to be signed in two places, and both need a Developer ID from
the Apple Developer Program:

- **Developer ID Application** signs every Mach-O in `Neuman.app` — the
  launcher, `python`, `libpython`, every extension module and dylib — with the
  hardened runtime, a timestamp and `entitlements.plist`. The app bundle itself
  is signed last so its seal covers the payload.
- **Developer ID Installer** signs the `.pkg`.
- **Notarisation** needs a `notarytool` keychain profile:
  `xcrun notarytool store-credentials neuman-notary --apple-id ... --team-id ...
  --password ...`, then `NOTARY_PROFILE=neuman-notary`. The script submits with
  `--wait` and staples the ticket.

`entitlements.plist` carries two exceptions, each with its cost in the file:
unsigned executable memory for CPython's `ctypes`, and `DYLD_*` variables so
the `python` tool can run a project's Nix environment. The second means a
`DYLD_*` variable in the client's own environment reaches the bundled
interpreter; that is the person's own environment, not a boundary the client
enforces.

A build with `CODESIGN_ID` unset is usable for local testing (right-click →
Open, or `sudo installer -pkg ... -target /`) but is not distributable.

## Building and releasing

The package version is the release version in the root `VERSION` file;
`build.sh` reads `neuman-client/pyproject.toml` and writes
`Neuman-<version>.pkg`. The client and the server carry the same version in a
release (D135); what the two negotiate at run time is `rpc_version`, which is a
separate fact.

A release is built by `.github/workflows/release.yml` on a `macos-15`
Apple-silicon runner, which signs and notarises with the Developer ID
certificates and the `notarytool` credentials stored as repository secrets.
**You do not need a Mac to cut a release.** The launcher is compiled with
`-mmacosx-version-min=14.0`, so the package still runs on macOS 14 even though
the build host is 15. `docs/releases/README.md` has the full process and the
secret names; this file covers a local build, which is for testing the package
before it exists.

### A local build (optional)

The Mac needs the Xcode command line tools and a Python 3.12+ (the bundled
runtime is downloaded and hash-checked by the script). A local build on macOS
14 or later produces the same artifact.

```bash
git pull --ff-only
NEUMAN_BUILD_PYTHON=/opt/homebrew/bin/python3.12 \
CODESIGN_ID='Developer ID Application: ...' \
INSTALLER_ID='Developer ID Installer: ...' \
NOTARY_PROFILE=neuman-notary \
./deploy/macos/build.sh
```

`NOTARY_PROFILE` is what makes the script submit with `--wait` and staple the
ticket. Without it the script signs but produces an unnotarised package; that
is a local test build, not a release (D75, N195). `NEUMAN_MACOS_SKIP_PKG=1` is also
only for a local app-bundle check. The `write: Permission denied` lines
`pkgbuild` prints while it copies the read-only Python runtime are expected
noise; the package is still written.

### Verifying an artifact

Do this after notarisation and stapling, because the checksum changes when the
ticket is added.

```bash
pkg=deploy/macos/Neuman-$(awk -F'"' '/^version = / { print $2; exit }' neuman-client/pyproject.toml).pkg
pkgutil --check-signature "$pkg"
spctl -a -vvv -t install "$pkg"
xcrun stapler validate "$pkg"
shasum -a 256 "$pkg"
```

`pkgutil` must say `Notarization: trusted by the Apple notary service` and
`spctl` must say `accepted` with `source=Notarized Developer ID`. If the script
was run without `NOTARY_PROFILE`, notarise it now:

```bash
xcrun notarytool submit "$pkg" --keychain-profile neuman-notary --wait
xcrun stapler staple "$pkg"
xcrun stapler validate "$pkg"
```

Install and exercise it before it is published: a release that changes
first-run behaviour is tested from a clean Mac account, or by clearing `ca.pem`
and `session.json` deliberately so the login card path is actually exercised.
The checklist below is the acceptance test. The signed package is larger than a
Workers static asset may be, so it is attached to the GitHub release and the
download page links there (D117).

### What not to do

Do not run `gh release create` for the `.pkg`. A tag names a release of the
whole product, and the workflow attaches every platform's artifact to that one
draft; a per-platform release is how `v0.1.1` became a macOS client (N208).
The site reads `release.json` rather than a hand-set `macVersion`.

## First run

1. Install the `.pkg`. The `postinstall` starts the two agents for the person at
   the console if they are not already running; otherwise they load at the next
   login.
2. Chrome or Chromium is needed for `browse`, from `/Applications` or
   `~/Applications`. The package does not bundle a browser (D108): owning a
   browser's security updates on the path a model-injected page runs is a worse
   deal than using the person's own. Without one the window falls back to the
   default browser; only `browse` is unavailable.
3. The client serves the login card on `http://127.0.0.1:8642`, and
   `neuman-browser` opens it. The card asks for the appliance address, username
   and password. The address is stored only after a successful login, together
   with the session cookie (D114); nothing needs a terminal. An administrator
   can remove the address field with
   `defaults write dev.neuman.client server https://appliance.example:8443`
   for that user, or through an MDM profile.
4. `neuman-client doctor` is the acceptance check. A clean exit is the first
   test; it names the interpreter, state, machine, release, session, appliance,
   Chrome, profile, browse socket and the macOS TCC state.

The browser the client opens is a separate Chrome instance with Neuman's own
profile. A page that injects the model acts with none of the person's logins
unless `--profile copy` is chosen, which seeds the profile once from their real
Chrome profile. If no Chrome or Chromium is installed, the browser agent opens
the same login card in the Mac's default browser and `browse` is left out of the
advertised tools; installing Chrome makes it available at the next client start.

## TCC and Full Disk Access

macOS withholds Desktop, Documents and Downloads until the process asking has
the user's consent. A terminal-run client may inherit Terminal's grant; a
LaunchAgent does not. The bundle exists partly so the grant has a stable
identity: an administrator can give `Neuman.app` Full Disk Access, and an MDM
can push a Privacy Preferences Policy Control profile naming
`dev.neuman.client` and its Developer ID.

TCC attributes a child process to the executable it runs, and the client's
worker is the bundled Python inside the app. `doctor` prints that interpreter's
full path on its first line; if macOS attributes a prompt to it rather than to
the bundle, grant that file Full Disk Access as well. That is the one part of
this package a real Mac has to settle, and why the checklist below has a
Documents test.

`neuman-client doctor` lists those three folders and says whether each one is
readable. That is a real limit, not a policy refusal: the tool's own error is
the OS's `Permission denied`, and a role that grants `$HOME/Documents` is legal
in Neuman while macOS still refuses it until consent exists (D116, D121). The
bundle carries the purpose strings for those folders and for local network
access, so the first connection to a LAN appliance on macOS 15+ gets a named
prompt rather than a silent refusal.

## A self-signed appliance certificate

The bundled Python speaks TLS through OpenSSL, not the macOS Keychain. Adding
the appliance's certificate in Keychain Access, or with
`security add-trusted-cert`, makes `curl` and Chrome trust it; it does **not**
make `neuman-client` trust it, and the login answers
`CERTIFICATE_VERIFY_FAILED: self-signed certificate` (N194).

The login card handles this: on that failure it shows the certificate's
subject, names, validity and SHA-256 fingerprint and writes the bundle only
after **Trust this appliance** is pressed. The request echoes the fingerprint it
showed and the client fetches once more to compare (D115).

An administrator who wants to pre-seed the trust, especially for an MDM
install, puts a PEM bundle at:

```
~/Library/Application Support/Neuman/client/ca.pem
```

It must contain the public roots as well as the appliance certificate, because
`SSL_CERT_FILE` replaces the default store rather than adding to it:

```bash
mkdir -p "$HOME/Library/Application Support/Neuman/client"
cat /etc/ssl/cert.pem "$HOME/Downloads/nemo.lan.crt" \
  > "$HOME/Library/Application Support/Neuman/client/ca.pem"
```

If `/etc/ssl/cert.pem` is missing, use the roots bundled with the client's pip:

```bash
cat /Applications/Neuman.app/Contents/Resources/python/lib/python3.12/site-packages/pip/_vendor/certifi/cacert.pem \
    "$HOME/Downloads/nemo.lan.crt" \
  > "$HOME/Library/Application Support/Neuman/client/ca.pem"
```

The app's launcher sets `SSL_CERT_FILE` to that path when it exists, so the
daemon, `doctor`, and every tool the client runs use it. An explicit
`SSL_CERT_FILE` in the environment wins. Test the store with the bundled
Python before the client:

```bash
SSL_CERT_FILE="$HOME/Library/Application Support/Neuman/client/ca.pem" \
  /Applications/Neuman.app/Contents/Resources/python/bin/python3 -c \
  'import urllib.request; print(urllib.request.urlopen("https://nemo.lan:8443/healthz").read().decode())'
```

## The update key

The app updates itself through Sparkle (D141), and two keys are involved. They
are not the same key and they do different jobs:

- **Developer ID** signs the `.pkg` and the app. Gatekeeper checks it.
- **EdDSA** (Sparkle's) signs the *update archive*. An installed copy checks it
  before replacing itself, and the public half is compiled into `Info.plist`.

Generate the EdDSA key once, on the Mac that publishes:

```bash
mkdir -p /tmp/sparkle && tar -xf Sparkle-2.10.1.tar.xz -C /tmp/sparkle
/tmp/sparkle/bin/generate_keys            # prints the SUPublicEDKey value
```

Put the printed value in `deploy/macos/sparkle.env` as
`NEUMAN_SPARKLE_PUBLIC_KEY` and commit it — it is public, like the apt
repository's keyring. Export the private half and store it as a secret on the
`release` environment; never commit it:

```bash
/tmp/sparkle/bin/generate_keys -x "$HOME/neuman-sparkle.key"
gh secret set SPARKLE_ED_KEY --env release < "$HOME/neuman-sparkle.key"
rm "$HOME/neuman-sparkle.key"             # after the secret is set and backed up
```

Losing the private key is not recoverable by a new key alone: every installed
copy trusts only the public key in its own bundle, so a replacement key needs a
release people install by hand. Back it up like the apt signing key, and treat
a rotation as a release whose notes say so.

## Updating

A `dev.neuman.client.updater` LaunchAgent runs once a day. Sparkle reads the
appcast attached to the newest published release and, if there is a newer
version, shows its standard alert. Choosing **Install** downloads
`Neuman-<version>.zip`, verifies the EdDSA signature, replaces
`/Applications/Neuman.app` and relaunches it. Nothing is killed mid-job: the
running client compares its build id with the file in the bundle and exits `75`
at its next idle moment, and launchd starts the new code (D111).

The first check asks whether to check automatically. That answer is Sparkle's
to keep, and a person who declines is not checked again — the daily agent runs,
finds nothing to do and exits.

The `.pkg` remains the first-install and manual-upgrade path: an MDM push, a
rollback, or a machine that has never had Neuman. A client the appliance refuses
on version prints both versions and says to install the new Neuman package;
there is no `apt` command to copy on a Mac.

## Test checklist on a clean Mac account

- [ ] Install unsigned or signed; the app opens and the login card answers.
- [ ] `launchctl print gui/$UID/dev.neuman.client.updater` names the agent, and
      one run with no published update logs a check and exits.
- [ ] With a newer release published, the agent offers it; Install replaces the
      bundle, the window reconnects and a job that was running finishes.
- [ ] Sign in with the appliance address, a user and a password; the turn runs.
- [ ] `fs_read`/`fs_write`/`fs_list`/`fs_search` on a granted path.
- [ ] `shell` and `git` run as the local user, with Homebrew's `PATH` visible.
- [ ] `python` reports the bundled interpreter for a directory with no
      environment, and a project's Nix environment when one exists.
- [ ] `browse` opens Chrome, a page loads, and the CDP bridge survives a Chrome
      restart.
- [ ] `~/Documents` prompts on first read, and `doctor` reports a denial if the
      consent is refused.
- [ ] Quit Chrome; the browser agent exits 0 and does not reopen it. Click
      `Neuman.app`; it asks launchd for the browser agent, which opens the UI
      again.
- [ ] Kill `neuman-client`; launchd restarts it. Boot out the agent; no orphaned
      tool process remains.
- [ ] Reboot and log in; both agents start and a turn works without a terminal.
- [ ] Install a newer `.pkg` while a long job runs; the job finishes and the
      client restarts into the new build afterwards.
- [ ] `sudo ./deploy/macos/uninstall.sh` removes the app and agents; `--purge`
      removes state and logs.

## Limits

- Apple silicon and macOS 14+ only (D75).
- Blender is Linux-only for now (D100); do not enable its package on a Mac.
- A LaunchAgent runs inside a GUI login. A Mac used as an always-on machine
  with nobody logged in needs a LaunchDaemon with `UserName`, which is not in
  this package.
- No menu-bar app, no auto-update, no Mac App Store build.
