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
| `/usr/local/bin/neuman-client`, `neuman-browser` | The CLI, for `doctor` and for a person who wants one |

The state is `~/Library/Application Support/Neuman/client`; the browser profile
is `~/Library/Application Support/Neuman/browser`; logs are
`~/Library/Logs/Neuman`. None of the running client is root.

## Build

Requirements: an Apple-silicon Mac on macOS 14+, the Xcode command line tools,
and a Python 3.12+ to run the builder. The bundled interpreter's own pip
installs `websockets`; `NEUMAN_PIP_PYTHON` overrides that with another 3.12.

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

## Releasing a new client

The package version is the client's version in `neuman-client/pyproject.toml`;
`build.sh` reads it and writes `Neuman-<version>.pkg`. Bump it for any client
change once a package has been published. If the current version was never
published, rebuilding the same version is fine; never publish two different
packages under one name. The client version does not have to match the server's:
what the two negotiate is `rpc_version`.

1. **Build from the release commit.** The Mac needs the Xcode command line
tools and a Python 3.12+ (the bundled runtime is downloaded and hash-checked by
the script).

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

2. **Verify the exact artifact.** Do this after notarisation and stapling,
because the checksum changes when the ticket is added.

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

3. **Install and exercise it.** Install this file over the previous client and
run the checklist below. For a release that changes first-run behaviour, test
from a clean Mac account or clear `ca.pem` and `session.json` deliberately so
the login card path is actually exercised. Record the final checksum; it is
what support compares with a download.

4. **Publish the tested bytes as a release asset.** The signed package is
larger than a Workers static asset may be (25 MiB per file), so it is not
copied into the site's `public/neuman/`; it is attached to a GitHub release in
`lukebodmer/neuman` and the download page links there (D117).

```bash
VERSION=$(awk -F'"' '/^version = / { print $2; exit }' neuman-client/pyproject.toml)
gh release create "v$VERSION" "deploy/macos/Neuman-$VERSION.pkg" \
  --title "Neuman $VERSION" --notes "macOS client $VERSION"
```

Put the SHA-256 from step 2 in the release notes; it is what a person compares
with the downloaded file. Set `macVersion` in `src/pages/download.astro` to the same version and push the
site repository. Every push to `main` is a deployment; verify the release URL
and the page, then install the downloaded file once:

```bash
curl -sI "https://github.com/lukebodmer/neuman/releases/download/v<version>/Neuman-<version>.pkg"
```

A 200 is the publication check; `pkgutil` and `spctl` on the downloaded file
are the integrity check. If the URL still serves an old response, wait for the
deploy or purge the cache.

5. **Record what changed.** A new failure mode belongs in `docs/gotchas.md`
(N-numbers); a changed design belongs in `docs/decisions.md` (D-numbers). A
routine version bump does not need either, but the release notes and the
site's install steps must not describe a package that is no longer published.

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

Settings › **This Mac** lists those three folders with a **Check again** button
and opens the Full Disk Access pane when one is withheld; `doctor` prints the
same facts. That is a real limit, not a policy refusal: the tool's own error is
the OS's `Permission denied`, and a role that grants `$HOME/Documents` is legal
in Neuman while macOS still refuses it until consent exists (D116). The bundle
carries the purpose strings for those folders and for local network access, so
the first connection to a LAN appliance on macOS 15+ gets a named prompt rather
than a silent refusal.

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

## Updating

There is no auto-update in v1 (D75). Install the new `.pkg` over the old one.
The installer replaces the bundle; a running client compares its build id with
the file inside the bundle and exits `75` at its next idle moment — never
mid-job — and launchd starts the new code (D111). The running process is not
killed by the installer, so a long build survives an upgrade. If the
LaunchAgent plists themselves changed, log out and back in; the plists are
loaded at login.

A client the appliance refuses on version prints both versions and says to
install the new Neuman package; there is no `apt` command to copy on a Mac.

## Test checklist on a clean Mac account

- [ ] Install unsigned or signed; the app opens and the login card answers.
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
