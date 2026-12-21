#!/usr/bin/env bash
# Build the Ubuntu 24.04 client package.
#
# Same shape as build.sh: a maintainer's machine, network for PyPI, python3
# with pip, nfpm. The client's only PyPI dependencies are `websockets` and
# `cryptography` (extensions verify signatures locally), and the tools beside
# it are standard library only, so this is the small package — the browser is
# the person's own (D108).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
WORK=${WORK:-$(mktemp -d)}
STAGE=$WORK/stage
WHEELS=$WORK/wheels
OUT=${OUT:-$HERE}
# The artifact directory is the script's to make; see build.sh.
mkdir -p "$OUT"

VERSION=$(python3 -c "import tomllib; print(tomllib.load(open('$ROOT/neuman-client/pyproject.toml','rb'))['project']['version'])")

# Where an installed client updates from, and the public key that signs it. A
# release supplies both; a build with neither configures no source and behaves
# as the package did before (D111). The key must be a binary keyring:
#   gpg --dearmor < archive-keyring.asc > archive-keyring.gpg
REPO_URL=${NEUMAN_REPO_URL:-}
REPO_PUBKEY=${NEUMAN_REPO_PUBKEY:-}
REPO_KEY_B64=""
if [ -n "$REPO_PUBKEY" ]; then
    REPO_KEY_B64=$(base64 -w0 < "$REPO_PUBKEY")
fi

# Fail before the expensive wheel work if a source path the package copies no
# longer exists (for example after moving a tool into an extension, D158).
python3 "$HERE/check-inputs.py" "$ROOT"

# The client and the one dependency, pinned by the same file the server uses.
python3 -m pip wheel --no-deps --wheel-dir "$WHEELS" "$ROOT/neuman-client"
python3 -m pip download --dest "$WHEELS" --only-binary=:all: \
    --platform manylinux2014_x86_64 \
    --platform manylinux_2_17_x86_64 \
    --platform manylinux_2_28_x86_64 \
    --python-version 3.12 --implementation cp --abi cp312 \
    -c "$HERE/constraints.txt" websockets cryptography
python3 -m pip install --no-index --find-links "$WHEELS" \
    --target "$STAGE/opt/neuman-client/lib" --no-compile --only-binary=:all: \
    --platform manylinux2014_x86_64 \
    --platform manylinux_2_17_x86_64 \
    --platform manylinux_2_28_x86_64 \
    --python-version 3.12 --implementation cp --abi cp312 \
    -c "$HERE/constraints.txt" "neuman-client==$VERSION" websockets cryptography
rm -rf "$STAGE/opt/neuman-client/lib/bin"

# The registry: the client's own copy of the core manifests, which is what keeps
# the server from ever naming a binary or a manifest at dispatch time (D3).
# Core has no toolkits since D158; every toolkit arrives in an extension bundle.
mkdir -p "$STAGE/usr/share/neuman-client/registry"
shopt -s nullglob
for manifest in "$ROOT"/tools/*/manifest.toml; do
    name=$(basename "$(dirname "$manifest")")
    install -d "$STAGE/usr/share/neuman-client/registry/$name"
    install -m 0644 "$manifest" "$STAGE/usr/share/neuman-client/registry/$name/manifest.toml"
done

# The web assets: four files, no build step.
install -d "$STAGE/usr/share/neuman-client/web"
cp -r "$ROOT/neuman-client/web/src/." "$STAGE/usr/share/neuman-client/web/"

# The signed extension bundles that ship with the release (D153, D158): the
# client's Extensions workspace installs its copy from here, so it never asks
# the server for a bundle (D150). Their tools and hosts live in each bundle's bin.
mkdir -p "$STAGE/usr/share/neuman-client/extensions"
for dir in "$ROOT"/extensions/*/; do
    [ -f "$dir/extension.toml" ] || continue
    name=$(basename "$dir")
    cp -r "$dir" "$STAGE/usr/share/neuman-client/extensions/$name"
    find "$STAGE/usr/share/neuman-client/extensions/$name" -type d -name __pycache__ -prune -exec rm -rf {} +
    chmod +x "$STAGE/usr/share/neuman-client/extensions/$name"/bin/* 2>/dev/null || true
done

# The tools. The Nix derivation builds one wrapper per manifest `exec` around a
# bare interpreter; this is the same arrangement with the path the package
# installs to. The Python modules are shared in lib and the wrappers name them
# by file, so a dispatch's `exec` resolves in a directory holding only the
# names manifests declare.
CLIENT_LIB=/usr/lib/neuman-client/lib
stage_lib="$STAGE$CLIENT_LIB"
stage_bin="$STAGE/usr/lib/neuman-client/bin"
install -d "$stage_lib" "$stage_bin"
cp "$ROOT"/tools/lib/*.py "$stage_lib/"

make_tool() {
    script=$1
    name=$2
    cat > "$stage_bin/$name" <<EOF
#!/usr/bin/python3
import runpy, sys
sys.path.insert(0, "$CLIENT_LIB")
runpy.run_path("$CLIENT_LIB/$script", run_name="__main__")
EOF
    chmod 0755 "$stage_bin/$name"
}

# The tool list comes from the manifests, so a tool that moves into an
# extension (D158) cannot leave a stale copy path here. `git` is installed under
# its own name and execs the system git; `python` is named `neuman-python` so it
# cannot shadow the real interpreter on a child's PATH.
tools=$(python3 - "$ROOT" <<'PYMANIFESTS'
import sys
import tomllib
from pathlib import Path

root = Path(sys.argv[1])
for manifest in sorted((root / "tools").glob("*/manifest.toml")):
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    tool = data.get("tool", {})
    if tool.get("kind") == "server-native":
        continue
    exec_name = tool.get("exec")
    if not isinstance(exec_name, str) or not exec_name:
        continue
    name = tool.get("name") or manifest.parent.name
    source = root / "tools" / "bin" / f"{name}.py"
    if not source.is_file():
        raise SystemExit(f"manifest {manifest} names {exec_name!r}, but {source} is missing")
    print(f"{name}\t{exec_name}\t{source}")
PYMANIFESTS
)
while IFS=$'\t' read -r name exec_name source; do
    cp "$source" "$stage_lib/$name.py"
    if [ "$name" = "git" ]; then
        sed -i "s|@git@|/usr/bin/git|" "$stage_lib/$name.py"
    fi
    make_tool "$name.py" "$exec_name"
done <<< "$tools"

# What the running client compares itself against, so an `apt` upgrade is
# noticed and the process restarts into it (D111).
install -d "$STAGE/usr/share/neuman-client"
printf 'deb %s\n' "$VERSION" > "$STAGE/usr/share/neuman-client/build-id"

# The wrappers, the user units and the desktop entry.
install -d "$STAGE/usr/bin" "$STAGE/usr/lib/systemd/user" "$STAGE/usr/share/applications"
install -d "$STAGE/etc/apt/apt.conf.d"
install -d "$STAGE/usr/lib/neuman-client"
# The postinst runs it; a build with no repository writes a script that exits.
sed -e "s|@REPO_URL@|$REPO_URL|g" -e "s|@REPO_KEY_B64@|$REPO_KEY_B64|g" \
    "$HERE/scripts/apt-repo.sh.in" > "$STAGE/usr/lib/neuman-client/apt-repo.sh"
chmod 0755 "$STAGE/usr/lib/neuman-client/apt-repo.sh"
install -m 0755 "$HERE"/bin/neuman-client "$HERE"/bin/neuman-browser "$STAGE/usr/bin/"
install -m 0644 "$HERE/neuman-client.service" "$HERE/neuman-browser.service" \
    "$STAGE/usr/lib/systemd/user/"
install -m 0644 "$HERE/neuman.desktop" "$STAGE/usr/share/applications/"
install -m 0644 "$HERE/apt-client.conf" "$STAGE/etc/apt/apt.conf.d/51neuman-client"

sed -e "s|@VERSION@|$VERSION|g" -e "s|@STAGE@|$STAGE|g" -e "s|@HERE@|$HERE|g" \
    -e "s|@REPO_URL@|$REPO_URL|g" \
    "$HERE/nfpm-client.yaml" > "$WORK/nfpm-client.yaml"
if [ -z "$REPO_URL" ]; then
    sed -i '/X-Neuman-Repository:/d' "$WORK/nfpm-client.yaml"
fi
nfpm package --config "$WORK/nfpm-client.yaml" --packager deb \
    --target "$OUT/neuman-client_${VERSION}_amd64.deb"
echo "$OUT/neuman-client_${VERSION}_amd64.deb"
