#!/usr/bin/env bash
# Build the Ubuntu 24.04 server package.
#
# This runs on a maintainer's machine, not on the appliance. It needs network
# access for PyPI, python3 with pip, and nfpm. The result is a .deb whose
# Python dependencies are exactly the versions `constraints.txt` pins — the
# set the Nix tests run against (D107).
#
# The piece to prove on a real Ubuntu 24.04 host is `scripts/postinst` and the
# unit; `install-test.sh` does that on a disposable host, and the release
# workflow runs it before anything is published (D139).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
WORK=${WORK:-$(mktemp -d)}
STAGE=$WORK/stage
WHEELS=$WORK/wheels
OUT=${OUT:-$HERE}
# The artifact directory is the script's to make: a caller that names a fresh
# `OUT` (the release workflow does) should not have to create it, and nfpm
# fails with `Open dist/…: no such file or directory` when it is missing.
mkdir -p "$OUT"

VERSION=$(python3 -c "import tomllib; print(tomllib.load(open('$ROOT/neuman-server/pyproject.toml','rb'))['project']['version'])")

# What this package will do to the database, read from the tree rather than
# passed in, so a release cannot claim a schema it does not carry (D139).
# `manifest.py` already derives both facts for `release.json`; this reuses it
# instead of counting migrations a second way.
SCHEMA=$(python3 -c "import sys; sys.path.insert(0, '$ROOT/deploy/release'); import manifest; print(manifest.schema_version())")
MIN_CLIENT=$(python3 -c "import sys; sys.path.insert(0, '$ROOT/deploy/release'); import manifest; print(manifest.constant('MIN_CLIENT_RELEASE'))")

# Where an installed package updates from, and the public key that signs it.
# A release supplies both; a maintainer's build supplies neither, and then the
# package configures no source at all — the behaviour it had before (D111).
# The key must be a binary keyring: `gpg --dearmor < asc > gpg`.
REPO_URL=${NEUMAN_REPO_URL:-}
REPO_PUBKEY=${NEUMAN_REPO_PUBKEY:-}
REPO_KEY_B64=""
if [ -n "$REPO_PUBKEY" ]; then
    REPO_KEY_B64=$(base64 -w0 < "$REPO_PUBKEY")
fi
# The Python package version and the Debian package version are not the same
# number. A package-only change (a unit, a maintainer script) is a Debian
# revision: `0.2.0+deb1` upgrades the un-revisioned `0.2.0` without changing what
# `/versions` reports. The `+deb` form rather than `0.2.0-1`: nfpm reads a hyphen
# as a prerelease and writes `0.2.0~1`, which sorts *below* the version it is
# meant to replace. The wheels below stay
# pinned to `$VERSION`; only the package and its build id carry the revision.
PACKAGE_VERSION="$VERSION+deb${DEB_REVISION:-1}"

# Fail before the expensive wheel work if a source path the package copies no
# longer exists (for example after moving a tool into an extension, D158).
python3 "$HERE/check-inputs.py" "$ROOT"

# 1. The packages this repository builds, as wheels. `pip wheel` rather than
#    `python -m build`: one tool builds them and installs them below. The
#    contracts wheel is the server's dependency and is not on PyPI, so it
#    travels with it everywhere the server is installed.
python3 -m pip wheel --no-deps --wheel-dir "$WHEELS" \
    "$ROOT/contracts" "$ROOT/neuman-server" "$ROOT/neuman-admin"

# 2. The dependency wheels, for the platform the appliance runs, pinned to the
#    versions the suite was run against. Several manylinux tags because the
#    wheels that carry C or Rust code do not all use the oldest one.
python3 -m pip download --dest "$WHEELS" --only-binary=:all: \
    --platform manylinux2014_x86_64 \
    --platform manylinux_2_17_x86_64 \
    --platform manylinux_2_28_x86_64 \
    --python-version 3.12 --implementation cp --abi cp312 \
    -r "$HERE/constraints.txt"

# 3. Install them into the package's own tree. Ubuntu's interpreter runs them,
#    so nothing here needs the interpreter that built the wheels.
python3 -m pip install --no-index --find-links "$WHEELS" \
    --target "$STAGE/opt/neuman/lib" --no-compile --only-binary=:all: \
    --platform manylinux2014_x86_64 \
    --platform manylinux_2_17_x86_64 \
    --platform manylinux_2_28_x86_64 \
    --python-version 3.12 --implementation cp --abi cp312 \
    -c "$HERE/constraints.txt" \
    "neuman-contracts==$VERSION" "neuman-server==$VERSION" "neuman-admin==$VERSION"

# pip puts console scripts beside the libraries under --target; the package's
# own wrappers in /usr/bin are the entry points, and a second copy of them
# inside the library tree is cruft.
rm -rf "$STAGE/opt/neuman/lib/bin"

# 4. The registry: the core manifests the server gates on, as the flake's
#    neuman-registry package carries them (D3). Core has no toolkits since D158;
#    every toolkit arrives in an extension bundle below.
mkdir -p "$STAGE/usr/share/neuman/registry"
shopt -s nullglob
for manifest in "$ROOT"/tools/*/manifest.toml; do
    name=$(basename "$(dirname "$manifest")")
    install -d "$STAGE/usr/share/neuman/registry/$name"
    install -m 0644 "$manifest" "$STAGE/usr/share/neuman/registry/$name/manifest.toml"
done

# The extensions that ship with the release as installable options (D153,
# D158). They are copied signed, with the programs executable; the administration
# workspace offers them from here and installs a copy into the server's state.
mkdir -p "$STAGE/usr/share/neuman/extensions"
for dir in "$ROOT"/extensions/*/; do
    [ -f "$dir/extension.toml" ] || continue
    name=$(basename "$dir")
    cp -r "$dir" "$STAGE/usr/share/neuman/extensions/$name"
    find "$STAGE/usr/share/neuman/extensions/$name" -type d -name __pycache__ -prune -exec rm -rf {} +
    chmod +x "$STAGE/usr/share/neuman/extensions/$name"/bin/* 2>/dev/null || true
done

# 5. The rest of the tree.
install -d "$STAGE/usr/bin" "$STAGE/usr/lib/systemd/system" "$STAGE/usr/lib/tmpfiles.d"
install -d "$STAGE/usr/share/neuman" "$STAGE/usr/lib/neuman" "$STAGE/etc/neuman" \
    "$STAGE/etc/apt/apt.conf.d"
install -m 0755 "$HERE"/bin/neuman-server "$HERE"/bin/neuman-admin \
    "$HERE"/bin/neuman-runtime "$HERE"/bin/neuman-fetch \
    "$HERE"/bin/neuman-setup "$STAGE/usr/bin/"
install -m 0644 "$HERE/neuman-server.service" "$HERE/neuman-fetch.service" \
    "$HERE/neuman-runtime.service" "$HERE/neuman-gpu-sample.service" \
    "$HERE/neuman-gpu-sample.timer" "$STAGE/usr/lib/systemd/system/"
install -m 0644 "$ROOT/nix/module/gpu-sample.py" "$STAGE/usr/lib/neuman/gpu-sample.py"
# The postinst runs it; a build with no repository writes a script that exits.
sed -e "s|@REPO_URL@|$REPO_URL|g" -e "s|@REPO_KEY_B64@|$REPO_KEY_B64|g" \
    "$HERE/scripts/apt-repo.sh.in" > "$STAGE/usr/lib/neuman/apt-repo.sh"
chmod 0755 "$STAGE/usr/lib/neuman/apt-repo.sh"
install -m 0644 "$HERE/neuman.tmpfiles" "$STAGE/usr/lib/tmpfiles.d/neuman.conf"
install -m 0644 "$HERE/server.env" "$STAGE/etc/neuman/server.env"
install -m 0644 "$HERE/runtime.env" "$STAGE/etc/neuman/runtime.env"
install -m 0644 "$HERE/apt-server.conf" "$STAGE/etc/apt/apt.conf.d/51neuman-server"
printf 'deb %s\n' "$PACKAGE_VERSION" > "$STAGE/usr/share/neuman/build-id"

# 6. Package it.
sed -e "s|@VERSION@|$PACKAGE_VERSION|g" -e "s|@STAGE@|$STAGE|g" -e "s|@HERE@|$HERE|g" \
    -e "s|@SCHEMA@|$SCHEMA|g" -e "s|@MIN_CLIENT@|$MIN_CLIENT|g" \
    -e "s|@REPO_URL@|$REPO_URL|g" \
    "$HERE/nfpm.yaml" > "$WORK/nfpm.yaml"
# An empty control field says nothing and is not worth carrying; a build with no
# repository should look like the package that had no such field at all.
if [ -z "$REPO_URL" ]; then
    sed -i '/X-Neuman-Repository:/d' "$WORK/nfpm.yaml"
fi
nfpm package --config "$WORK/nfpm.yaml" --packager deb \
    --target "$OUT/neuman_${PACKAGE_VERSION}_amd64.deb"
echo "$OUT/neuman_${PACKAGE_VERSION}_amd64.deb"
