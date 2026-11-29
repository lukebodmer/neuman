# macOS client — working plan

**Status:** working plan, not normative. Decisions belong in
`docs/decisions.md`; this file records the execution order and the acceptance
criteria for the macOS client. The client code and the packaging script are in
place; the unchecked boxes are the real-Mac pass and the signing account, which
cannot be done from Linux. Delete it when that pass is done.

## Goal

A signed native macOS client that logs in to a remote Linux Neuman server, runs
a turn end to end, executes the structured tools as the signed-in human, and
drives the user's own Chrome. The first consumer is the business client that
requires macOS.

## Scope

- macOS client, Apple silicon first. Intel only if the packaging cost is
  acceptable.
- Linux server unchanged. The client connects over HTTPS; there is no macOS
  server.
- The server-side package/authority refactor is a separate track; it landed
  first, before the install workflow, so Postgres decides
  and the module carries no configuration.
- Windows is explicitly out of scope.

## Non-goals

- Running `neuman-server` on macOS.
- A Windows client, or a platform abstraction designed around hypothetical
  Windows requirements.
- Auto-update, a menu-bar app, or a Mac App Store build. A signed `.pkg` and a
  LaunchAgent are enough for the first deployment.
- The admin-panel parity work, which can run in parallel and does not block
  the macOS client.

## Decisions to lock before code

- **Packaging:** `Neuman.app` in `/Applications`, with a pinned
  `python-build-standalone` CPython and the client installed into the bundle by
  `pip --target`; not Nix on the customer's Mac. Nix remains the Linux/appliance
  build.
- **State:** `~/Library/Application Support/Neuman/client`.
- **Runtime socket:** `$TMPDIR/neuman-browse.sock`. macOS has no
  `XDG_RUNTIME_DIR`; `$TMPDIR` is per-user and `0700`, and the path stays under
  the `AF_UNIX` length limit.
- **Browser profile:** `~/Library/Application Support/Neuman/browser` for the
  `own` profile; `~/Library/Application Support/Google/Chrome` as the default
  `copy` source.
- **Logs:** `~/Library/Logs/Neuman`.
- **LaunchAgents:** `dev.neuman.client` and `dev.neuman.client.browser` in
  `/Library/LaunchAgents`, loaded per GUI session; `RunAtLoad`, `KeepAlive`
  with `SuccessfulExit=false`, and a wrapper that maps exit 2 to 0 so a Mac
  that has not signed in does not loop. The `postinstall` starts them for the
  console user if they are not running.
- **Chrome:** require Chrome or Chromium in `/Applications` or
  `~/Applications`; do not bundle a browser in the first package.
- **Signing:** Developer ID Application + Developer ID Installer, notarised.
  Confirm the certificates and Apple account before Phase 4.
- **Minimum macOS:** 14 (Sonoma), recorded in `docs/platforms.md`.
- **First run:** the login card asks for the appliance address when the
  installation has none; nothing is stored until the login succeeds (D114).

## Phase 0 — decisions and inventory

- [x] Add `docs/platforms.md`: server Linux-only; client Linux and macOS
  supported; Windows unsupported; platform-specific caveats.
- [x] Record the product-boundary decision and the macOS client decision in
  `docs/decisions.md` (D74, D75).
- [x] Confirm the target Mac: Apple silicon, M4 Air/Pro, macOS 14+.
- [x] No Darwin reference build. The `.pkg` is the artifact; the client's
  tests run under the Mac's own Python, and `neuman-client/default.nix` stays
  Linux-only. `deploy/macos/build.sh` is the one macOS build path.
- [x] Freeze the paths and conventions above; they become the installer's
  contract.

**Acceptance:** the scope, support matrix and paths are written down; no code
has changed.

## Phase 1 — platform seam

Create `neuman_client/platform/` with a small, explicit interface. The Linux
implementation must preserve current behaviour exactly.

- [x] `home_dir()` — replaces `pwd.getpwuid(os.getuid()).pw_dir` in
  `neuman_client/cli.py`.
- [x] `state_dir()` — Linux keeps `~/.local/share/neuman/client`; Darwin uses
  `~/Library/Application Support/Neuman/client`.
- [x] `runtime_dir()` / `browse_socket()` — Linux keeps `XDG_RUNTIME_DIR`;
  Darwin uses `$TMPDIR`.
- [x] `find_chromium()` — Linux keeps `shutil.which`; Darwin checks the app
  bundle paths and falls back to `PATH`.
- [x] `browser_copy_source()` — Linux `~/.config/chromium`; Darwin
  `~/Library/Application Support/Google/Chrome`.
- [x] Keep `NEUMAN_CLIENT_STATE`, `NEUMAN_BROWSE_SOCKET` and
  `NEUMAN_BROWSER_CHROMIUM` as overrides.
- [x] Route `neuman_client/cli.py`, `neuman_client/tools.py` and
  `neuman_client/browser/cli.py` through the seam.
- [x] Tests for both backends with `sys.platform`/environment patched.

**Acceptance:** the Linux client's tests and behaviour are unchanged; the
Darwin backend is unit-tested; no macOS-only import breaks Linux.

## Phase 2 — macOS runtime

- [x] `neuman-client login --server https://…` stores the session under the
  macOS state directory with `0600` (code in place; the Mac checklist covers
  the real filesystem).
- [x] `neuman-client run` serves the UI on loopback and writes `ui-url`
  (code in place; the Mac checklist covers it).
- [x] `neuman-browser` finds Chrome, starts it with the Neuman profile, and
  bridges CDP over the `$TMPDIR` socket (code in place; the Mac checklist
  covers Chrome's single-instance behaviour).
- [x] `browse` dials `NEUMAN_BROWSE_SOCKET`; no `XDG_RUNTIME_DIR` dependency.
- [x] The structured tools, `git` and `shell` are platform-neutral; the Mac
  checklist is the real-process test.
- [x] The `python` tool falls back to the bundled interpreter and says so;
  venv/uv/conda detection is not built and is documented in `platforms.md`.
- [x] APFS case: the check is conservative (a different case can refuse a
  legal path, never widen one); documented in `platforms.md`.
- [x] The first sign-in accepts the appliance address from the login card
  (`D114`), so a `.pkg` install needs no terminal.
- [x] Add a `neuman-client doctor` that reports OS, state path, socket path,
  Chrome path, server reachability, and macOS TCC/Full Disk Access problems.
- [x] Document TCC: Desktop/Documents/Downloads consent and Full Disk Access
  for the LaunchAgent.

**Acceptance:** a terminal-run client on a Mac completes a full turn, executes
the structured tools, and drives Chrome. No `.pkg` yet.

## Phase 3 — verification checklist

Run this on a clean Mac account before packaging:

- [ ] `neuman-client login` against a remote HTTPS server.
- [ ] `neuman-client run` serves the UI; the browser opens the tokenised URL.
- [ ] Chat sends and receives; a turn completes.
- [ ] `fs_read`/`fs_write`/`fs_list`/`fs_search` on a granted path.
- [ ] `shell` and `git` run as the local user.
- [ ] `python` either resolves the project environment or reports the fallback.
- [ ] `browse` opens Chrome and a page; the CDP bridge survives a browser
  restart.
- [ ] Client restart reconnects and preserves the session.
- [ ] A path under `~/Documents` produces the expected TCC prompt rather than
  a silent permission failure.
- [ ] Killing the LaunchAgent/daemon leaves no orphaned browser or tool
  process.

**Acceptance:** the checklist passes on a real Mac; failures are recorded in
`docs/gotchas.md`.

## Phase 4 — packaging

- [x] Development payload: `neuman-client/packaging/dev_payload.py` builds
  the venv and target layouts, and was exercised on Linux.
- [x] Bundle a relocatable Python runtime and the client's dependencies; the
  runtime is pinned by URL and SHA-256 in `deploy/macos/python-runtime.env`.
- [x] Install `Neuman.app` in `/Applications`, the CLI shims in `/usr/local/bin`
  and the payload inside the bundle.
- [x] Install the LaunchAgents and the UI URL/token layout.
- [x] Build a signed `.pkg`; sign the payload and the installer; notarise and
  staple. The first artifact signed, notarised, stapled, and installed on an
  Apple-silicon Mac.
- [ ] Test logout/login, upgrade over an existing install, and uninstall; the
  first install, first login, `browse` and a local model have been exercised
  (the rest of the checklist in `deploy/macos/README.md`).
- [x] `neuman-client doctor` is in the installed payload and reports TCC.
- [x] No auto-update in v1; the manual upgrade path is documented.

**Acceptance:** a clean Mac with no Python/Nix installed can install the
`.pkg`, log in, complete a turn, and browse.

## Phase 5 — Nix follow-up

Only after the macOS client works:

- [x] No Nix-on-Darwin build: the native `.pkg` is the reference artifact,
  and Nix remains the Linux/appliance build.
- [x] Keep `nix/module/client.nix` for Linux and the Neuman OS image; it is not
  the macOS installer.
- [x] The two build paths share the same client tree; `deploy/macos/README.md`
  and `deploy/README.md` say which build is which.

## Parallel track — server authority and package boundary

Not blocking macOS, but required for the product model agreed separately:

- [x] Remove the Nix policy seed once a setup flow exists (D68).
- [x] Make Postgres the unambiguous runtime policy authority; D68 already says
  this, so fix the module comments and option descriptions that contradict it.
- [x] Baseline export/import: `--json baseline show` and `baseline set` are
  the pair; the obsolete overlay-to-Nix export is gone.
- [x] Add role rename, so the database-authoritative panel can do what the Nix
  key could (UI, CLI, baseline, declared references and grants).
- [x] A first-run setup flow for providers and models: the server ships the
  presets and the panel offers them as tiles, a provider added with its key
  (D76, D77).
- [x] Update `docs/setup.md`, `README.md` and `docs/security-model.md` for the
  server/client product boundary and the platform matrix.

## Risks and open questions

- **Chrome remote debugging with an existing Chrome process.** A separate
  `--user-data-dir` should start an independent instance, but Chrome's
  single-instance behaviour needs a real test on macOS.
- **AF_UNIX path length.** `$TMPDIR` is usually short enough; verify on both
  Intel and Apple silicon.
- **Case-insensitive APFS.** Path reach checks may treat different casings as
  different strings. Decide whether to canonicalise on Darwin and document the
  weaker case.
- **TCC.** A LaunchAgent may inherit different privacy grants from a
  terminal-run process; test both.
- **Python tool semantics.** A bundled interpreter is not a project
  environment. Do not silently pretend it is.
- **Protocol skew.** Independent client installs make a client/server version
  handshake necessary; decide it before the first external install.
- **Signing identity.** Notarisation needs an Apple Developer account and
  network access; start the certificate work before Phase 4.

## Friction log — first real install

The first signed package was installed on an Apple-silicon MacBook Pro against
`nemo.lan`. The client works — `doctor` is clean, `browse` drove Chrome, and a
local model answered — but the path a client user has to walk is not the one
the product promises. In order of how much it costs:

| Step | What the first user had to do | What it should be |
|---|---|---|
| TLS trust | The appliance uses a self-signed certificate. Keychain trust made `curl` and Chrome accept it, but the bundled Python uses OpenSSL and still refused. The fix was `scp` the certificate from the server, `cat /etc/ssl/cert.pem` and the certificate into `ca.pem`, then `launchctl setenv SSL_CERT_FILE …` and restart the agent. | The login card recognises `CERTIFICATE_VERIFY_FAILED`, shows the certificate's subject and SHA-256 fingerprint, and offers **Trust this appliance**. It stores the certificate plus the public roots itself. An administrator can pre-seed the same file. |
| Browser | Chrome was not installed. `open -a Neuman` produced no window: the client agent was up, but the browser agent had nothing to start. Installing Chrome fixed it. | The UI opens in the default browser when no Chromium is present; only `browse` needs Chrome, and the login card says so with a download link. |
| Artifact | The signed `.pkg` was built on the Mac and installed locally. The download page points at `/neuman/Neuman-0.1.1.pkg`, which is not published yet. | A signed, notarised `.pkg` is a release artifact on the download page before a client user is asked to install it. |
| TCC | Not yet exercised with a policy that reads `~/Documents`. `doctor` can report it, but only from Terminal. | The window says when a folder the role grants is withheld by macOS, with a button to the Full Disk Access pane and the interpreter path if TCC named that instead. |
| Address | The user had to type `https://nemo.lan:8443`, a Neuman account and a password. That is correct, but every client user depends on an administrator to say the name. | Keep the card as the fallback; accept an administrator-provided link or MDM value so the address is not retyped. |
| Update | A newer client is a `.pkg` installed by hand. The refusal card says to install one but has no link. | Keep the manual install (D75), but the card names the download page, and the app checks the installed build id at idle. |
| Diagnostics | `doctor` is a terminal command; the window has no equivalent. | A **Connection** panel in Settings that shows the same facts: appliance, session, browser, socket, TCC. |

### What to build, in order

1. [x] **Certificate trust in the login card (P0).** The card shows the
   subject, names, validity and SHA-256 fingerprint, requires **Trust this
   appliance**, re-fetches and compares the fingerprint, then writes `ca.pem`
   and sets `SSL_CERT_FILE` (D115, N194).
2. [ ] **Publish the package (P0).** The signed `.pkg` exists on the build Mac;
   it still has to be copied to `public/neuman/` and the page deployed. This is
   release work, not code.
3. [x] **The no-Chrome path (P1).** The browser agent opens the UI in the
   default browser when Chromium is absent, and `browse` is left out of the
   advertised tools until one is installed.
4. [x] **TCC in the window (P1).** Settings › This Mac draws the same reading
   as `doctor`, names a withheld folder, and opens the Full Disk Access pane
   (D116).
5. [x] **Address and update links (P2).** `defaults write dev.neuman.client
   server …` pre-seeds the address for an MDM or administrator, and a version
   refusal on macOS links to the download page instead of offering a command.
6. [x] **In-window diagnostics (P2).** Settings › This Mac has the `doctor`
   facts, a **Check again** button and the browser/profile/socket detail.

What not to change: do not bundle Chromium (D108), do not trust a certificate
without a person's click, and do not add an auto-updater (D75).

## Definition of done

A business Mac user can install a signed package, log in to the existing Linux
server, run a complete turn, use the structured tools and `browse`, and survive
a client restart — without Python, Nix, or a terminal. The Linux client still
passes its existing tests, and `docs/platforms.md` states exactly what is and is
not supported.
