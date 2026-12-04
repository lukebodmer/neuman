# Releases

One version for the whole appliance, one tag, every platform's artifact attached
to one release (D135). `main` is the development line; a release is a tag, and a
tag is not published until a person has installed from its draft.

## What a release contains

| Component | NixOS | Ubuntu 24.04 | macOS |
|---|---|---|---|
| Server | the flake tag | `neuman_<version>+deb<N>_amd64.deb` | — |
| Client | the flake tag | `neuman-client_<version>_amd64.deb` | `Neuman-<version>.pkg`, `Neuman-<version>.zip` |
| Local models | the flake's `llama-cpp` | `neuman-llama-cpu_<version>+llama.<build>+deb<N>_amd64.deb` and `neuman-llama-cuda12_…` | — |

The llama packages carry the pinned upstream build in their version and are
Ubuntu-only; the NixOS module builds `pkgs.llama-cpp` instead. They are
optional artifacts, but they are part of the same release and the same
`release.json`/`SHA256SUMS` (D135, D137).

Plus `SHA256SUMS`, `release.json` and, for the Mac, `appcast.xml` and the
release notes as `Neuman-<version>.md` beside the `.zip`. The NixOS artifact is
the tag itself — no binary is attached, because the flake is the distribution.
`+deb<N>` is a Debian revision for rebuilding the package of one release, not a
product version.

The `.pkg` is the first install and the manual path. The `.zip` is what Sparkle
installs, and `appcast.xml` is what an installed copy reads: `SUFeedURL` points
at `releases/latest/download/appcast.xml`, so an appcast must be attached to
every release or the newest one stops offering updates (D141).

`release.json` is the website's input and the client's answer to "is there a
newer one?" (`neuman-client update`, D140). It lists every asset, including the
llama packages when they ship. It is attached to every release and is also
available at the stable URL
`https://github.com/lukebodmer/neuman/releases/latest/download/release.json`:

```json
{
  "version": "0.3.0",
  "tag": "v0.3.0",
  "generated_at": "2026-12-02T10:00:00+00:00",
  "schema": 7,
  "rpc": 2,
  "min_client": "0.1.1",
  "notes": "https://github.com/lukebodmer/neuman/releases/tag/v0.3.0",
  "assets": [{"name": "neuman_0.3.0+deb1_amd64.deb", "sha256": "…", "size": 7864320}]
}
```

A download page can use `releases/latest/download/<asset>` for the artifacts and
read `release.json` for the version and compatibility line; no API key and no
hand-edited version.

## Cutting a release

1. **Set the version.** Edit `VERSION`, then every value
   `deploy/release/check_version.py` names, and run it:

   ```bash
   python3 deploy/release/check_version.py
   ```

   The check is in `nix flake check` and in CI; a half-finished bump fails the
   release workflow before anything is built.

2. **Write the notes.** `docs/releases/<version>.md` is required: the workflow
   uses it as the release body. It should say what changed, the compatibility
   line (schema, RPC, minimum client), whether the release migrates, and the
   per-platform install commands.

3. **Run the release gate on a machine that can boot the appliance.** CI runs
   contracts, the unit suites, lint and every package build, and installs the
   built `.debs` on a stock Ubuntu 24.04 — including an upgrade from the
   previous release over a database that already holds an account (D139). It
   cannot boot the appliance: hosted runners have no KVM. Before tagging:

   ```bash
   nix flake check            # includes the VM tests; slow, worth it
   ```

4. **Commit and tag.**

   ```bash
   git add -A && git commit -m "Release 0.3.0"
   git tag -a v0.3.0 -m "Neuman 0.3.0"
   git push origin main v0.3.0
   ```

   **The tag is annotated, not signed.** There is no release signing key in
   the project's trust root, and a `-s` tag without one either fails or implies
   a verification nobody performs. The controls that are real are GitHub's tag
   protection for `v*`, the signed apt repository and the Developer ID
   certificate on the macOS package. A signed-tag policy would need a published
   key, a backup, and a verification step in the workflow; it is a decision, not
   a flag on this command.

   The tag starts `release.yml`. It repeats the fast checks as a `gate` job,
   then creates a **draft** release, builds the debs on Linux, and
   builds/signs/notarises the `.pkg` on an Apple-silicon runner. The `install`
   job then installs those debs on a stock 24.04, upgrades from the previous
   published release and runs `doctor`; the macOS job validates the signature,
   notarisation and install of the `.pkg` it just built. A red gate means no
   draft, and a red install means the draft is never complete. Nothing is
   public yet.

   The macOS job runs on `macos-15`; the launcher is compiled with
   `-mmacosx-version-min=14.0`, so the package still supports macOS 14 even
   though the build host is newer (N209). A hosted image is retired on GitHub's
   schedule: when the label goes, change the label, not the product's minimum.

5. **Test from the draft.** The assets are attached to a draft but are not
   visible to anyone else; `gh release download v0.3.0` works with your token.

   ```bash
   gh release download v0.3.0 -R lukebodmer/neuman --dir /tmp/0.3.0
   ```

   Install on the Ubuntu machine, the Mac and a NixOS host (`github:…/v0.3.0`),
   and run `deploy/ubuntu/smoke.sh`, `neuman-client doctor`, and a login. The
   draft is the release candidate; the bytes you test are the bytes published.

6. **Publish.** Run the **publish** workflow from the Actions tab, or:

   ```bash
   gh release edit v0.3.0 --draft=false
   ```

   The packages in the release were built with `NEUMAN_REPO_URL`, so a machine
   that installs one from the download page configures that source and updates
   from it with `apt` afterwards (D139).

   Then build and publish the apt repository from the same artifacts:

   ```bash
   mkdir -p /tmp/neuman-repo
   deploy/ubuntu/repo.sh /tmp/neuman-repo \
     /tmp/0.3.0/neuman_0.3.0+deb1_amd64.deb \
     /tmp/0.3.0/neuman-client_0.3.0_amd64.deb \
     /tmp/0.3.0/neuman-llama-cpu_0.3.0+llama.b12939+deb1_amd64.deb \
     /tmp/0.3.0/neuman-llama-cuda12_0.3.0+llama.b12939+deb1_amd64.deb
   # with NEUMAN_REPO_KEY set, InRelease and Release.gpg are written; host the
   # tree and keep every older version in pool/ for rollback
   ```

   The CUDA package is ~790 MB, so `pool/` now grows by most of a gigabyte per
   release. Keep the versions an operator may roll back to and prune older ones;
   a rollback is a restore from backup anyway, and the apt pool is not a backup
   (D111, D137).

   The site reads `release.json`; nothing there needs a version typed by hand.

## If a build fails before publication

Delete the draft and the tag, fix, and tag again. Before publication a tag is
still a proposal:

```bash
gh release delete v0.3.0 --yes
git tag -d v0.3.0
git push origin :refs/tags/v0.3.0
```

After publication, never move a tag. A fix is a new patch version.

## GitHub configuration

The macOS job needs these as **environment** secrets and variables on an
environment named `release` (**Settings → Environments → release**):

| Name | Kind | What |
|---|---|---|
| `MACOS_SIGNING_P12` | secret | base64 of a `.p12` holding **Developer ID Application** and **Developer ID Installer** with their private keys |
| `SPARKLE_ED_KEY` | secret | the exported EdDSA private key (`generate_keys -x`), which signs the update archive; `deploy/macos/README.md` has the one-time setup |
| `MACOS_SIGNING_P12_PASSWORD` | secret | the `.p12` export password |
| `APPLE_ID` | secret | the Apple Developer account's email |
| `APPLE_TEAM_ID` | secret | the team identifier |
| `APPLE_APP_PASSWORD` | secret | an app-specific password for `notarytool` |
| `MACOS_CODESIGN_ID` | variable | `Developer ID Application: Name (TEAMID)` |
| `MACOS_INSTALLER_ID` | variable | `Developer ID Installer: Name (TEAMID)` |

Exporting the `.p12`: in Keychain Access, select both Developer ID identities
and their private keys, **Export**, choose `.p12`, set a password, then
`openssl base64 -A -in cert.p12 | pbcopy`. The identities are visible with
`security find-identity -v -p codesigning`.

Environment scope is deliberate: `release.yml`'s macOS job and `verify-signing`
declare `environment: release`, so a workflow on another branch cannot read the
signing keys. `publish.yml` names the same environment, so one configuration
covers signing and publishing. Add yourself as a **required reviewer** on the
environment if you want a pause before the key is used and before publishing;
with none, the jobs run when triggered.

A value saved under **Settings → Secrets and variables → Actions** instead is
repository-level and visible to every workflow. If you keep the signing
material there, remove `environment: release` from the macOS and verify jobs;
the two scopes are not merged. Do not keep a copy in both.

After setting them, run the **verify-signing** workflow from the Actions tab.
It imports the identities, checks both are present, and calls
`xcrun notarytool history`; a green run means the `.p12`, its password and the
app-specific password all work before a tag exists. It builds and signs
nothing.

Tag protection is worth enabling for `v*` so a tag cannot be moved without
noticing. The release workflow does not need a personal token; the repository's
`GITHUB_TOKEN` has `contents: write` for releases.

### The update channel

A released package names the apt repository it updates from (D139). Two things
supply that name:

| Name | Kind | What |
|---|---|---|
| `NEUMAN_REPO_URL` | variable | the repository root, e.g. `https://<host>/neuman` |
| `deploy/ubuntu/neuman-archive-keyring.gpg` | committed file | the repository's **public** key, shipped inside the package |

Generate the key once, keep the private half off CI, and commit only the public
keyring:

```bash
gpg --quick-generate-key "Neuman archive <packages@example>" rsa4096 sign never
gpg --export > deploy/ubuntu/neuman-archive-keyring.gpg
```

`repo.sh` signs the repository with the private key on the machine that
publishes it (`NEUMAN_REPO_KEY`), so publishing stays a deliberate act with the
key in one place. A release built with no `NEUMAN_REPO_URL` configures no
source: the package installs and runs, and updates by installing the next
`.deb`. That is the behaviour before D139, and it is the honest one for a
release whose repository does not exist yet.


## What this deliberately does not do

- **No VM tests in CI.** Hosted runners have no KVM; the appliance tests run on
  the maintainer's machine (`nix flake check`) and must pass before a tag. What
  CI *can* do without KVM it now does: install the packages on the distribution
  they target and upgrade over a populated database. A future self-hosted
  runner takes the VM tests with the same command.
- **No automatic publication.** The signing keys and the apt repository are the
  trust root; a tag starts a build, not a ship. The cost is one manual step per
  release; the benefit is that a compromised token cannot publish an update.
- **No per-platform versions.** The client and server share a wire contract and
  a floor, so they release together. A component that needs an independent line
  is a decision to argue, not a default (D135).
