#!/bin/bash
# Build the macOS client package.
#
# Runs on an Apple-silicon Mac with the Xcode command line tools, an Apple
# Developer account for the signed path, and a Python 3.12+ to run the payload
# builder; the bundled interpreter's own pip installs the one dependency. It
# does not run on Linux: `pkgbuild`, `codesign` and `notarytool` are the
# platform's.
#
# The artifact is `Neuman-<version>.pkg`: a signed app bundle in /Applications,
# two LaunchAgents, and CLI shims in /usr/local/bin. The Python runtime is
# bundled (D75); nothing on the customer's Mac is installed or fetched at run
# time.
#
# Environment:
#   NEUMAN_BUILD_PYTHON       a 3.12+ interpreter for the builder (default: python3)
#   NEUMAN_PIP_PYTHON         the interpreter whose pip installs the client dependencies
#                             (default: the bundled 3.12, so wheels match it)
#   NEUMAN_MACOS_PYTHON_ARCHIVE  a pre-downloaded runtime archive
#   CODESIGN_ID               "Developer ID Application: ..."
#   INSTALLER_ID              "Developer ID Installer: ..."
#   NOTARY_PROFILE            a `notarytool` keychain profile
#   NEUMAN_MACOS_SKIP_PKG=1   stop after the app bundle (for a quick local test)
#   WORK, OUT                 build directory and output directory

set -euo pipefail

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
# shellcheck source=python-runtime.env
. "$HERE/python-runtime.env"
# shellcheck source=sparkle.env
. "$HERE/sparkle.env"

VERSION=$(awk -F'"' '/^version = / { print $2; exit }' "$ROOT/neuman-client/pyproject.toml")
# The two values that turn the updater on. A build without them is a build
# with no Sparkle framework and no update agent (D141).
SU_FEED_URL=${SU_FEED_URL:-$NEUMAN_SPARKLE_FEED_URL}
SU_PUBLIC_ED_KEY=${SU_PUBLIC_ED_KEY:-$NEUMAN_SPARKLE_PUBLIC_KEY}
[ -n "$VERSION" ] || { echo "build.sh: cannot read the version from pyproject.toml" >&2; exit 2; }

WORK=${WORK:-$(mktemp -d "${TMPDIR:-/tmp}/neuman-pkg.XXXXXX")}
# `$TMPDIR` is under `/var`, which is a symlink to `/private/var` on macOS.
# Resolve the work and output directories once so every path the payload
# builder and pkgbuild see is spelled the same way.
mkdir -p "$WORK"
WORK=$(CDPATH= cd -- "$WORK" && pwd -P)
OUT=${OUT:-$HERE}
mkdir -p "$OUT"
OUT=$(CDPATH= cd -- "$OUT" && pwd -P)
STAGE="$WORK/pkgroot"
APP="$STAGE/Applications/Neuman.app"
RES="$APP/Contents/Resources"

die() {
    echo "build.sh: $*" >&2
    exit 2
}

# macOS has no `timeout(1)`. A signing tool waiting on a SecurityAgent prompt
# has to be killed rather than allowed to occupy the job for hours; this is the
# shape CI needs and a shell function keeps it portable to the runner's bash.
run_with_timeout() {
    local seconds=$1
    shift
    "$@" &
    local pid=$!
    (
        sleep "$seconds"
        echo "build.sh: $1 did not finish in ${seconds}s; killing it" >&2
        kill -TERM "$pid" 2>/dev/null
        sleep 5
        kill -KILL "$pid" 2>/dev/null
    ) &
    local watchdog=$!
    local status=0
    wait "$pid" || status=$?
    kill "$watchdog" 2>/dev/null || true
    wait "$watchdog" 2>/dev/null || true
    return "$status"
}

[ "$(uname -s)" = "Darwin" ] || die "this builds a .pkg; run it on macOS"
[ "$(uname -m)" = "arm64" ] || die "the macOS client is Apple silicon only (D75)"
os_major=$(sw_vers -productVersion | cut -d. -f1)
[ "$os_major" -ge 14 ] || die "macOS 14 or later is required (this is $(sw_vers -productVersion))"
xcode-select -p >/dev/null 2>&1 || die "install the Xcode command line tools: xcode-select --install"
command -v pkgbuild >/dev/null || die "pkgbuild is missing; install the command line tools"
command -v productbuild >/dev/null || die "productbuild is missing; install the command line tools"
command -v curl >/dev/null || die "curl is missing"
command -v shasum >/dev/null || die "shasum is missing"
command -v git >/dev/null || die "git is missing; install the command line tools"
command -v file >/dev/null || die "file is missing"

PYTHON=${NEUMAN_BUILD_PYTHON:-$(command -v python3 || true)}
[ -n "$PYTHON" ] || die "no python3; install Python 3.12 or set NEUMAN_BUILD_PYTHON"
"$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' ||
    die "$PYTHON is older than 3.12"

# A reused WORK must not keep a binary or a service script from an older
# layout; the payload builder clears its own generated directories, and these
# two are this script's.
rm -rf "$APP/Contents/MacOS" "$APP/Contents/Resources/services"
mkdir -p "$RES" "$APP/Contents/MacOS" "$STAGE/Library/LaunchAgents" "$STAGE/usr/local/bin"

# -- the bundled interpreter -------------------------------------------------

ARCHIVE=${NEUMAN_MACOS_PYTHON_ARCHIVE:-$WORK/python-runtime.tar.gz}
if [ ! -f "$ARCHIVE" ]; then
    echo "build.sh: fetching $NEUMAN_MACOS_PYTHON_VERSION"
    curl -fL --retry 3 --retry-delay 2 -o "$ARCHIVE" "$NEUMAN_MACOS_PYTHON_URL"
fi
echo "$NEUMAN_MACOS_PYTHON_SHA256  $ARCHIVE" | shasum -a 256 -c - >/dev/null ||
    die "$ARCHIVE does not match the pinned SHA-256 in python-runtime.env"
tar -xzf "$ARCHIVE" -C "$RES"
[ -x "$RES/python/bin/python3" ] || die "the archive did not contain python/bin/python3"

# The bundled interpreter's own pip installs the dependencies, so a wheel
# tagged for a different CPython cannot end up in a 3.12 tree. The archive
# normally ships pip; NEUMAN_PIP_PYTHON is the escape hatch for one that does
# not, and it must be a 3.12 interpreter with pip.
PIP_PYTHON=${NEUMAN_PIP_PYTHON:-$RES/python/bin/python3}
"$PIP_PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' ||
    die "$PIP_PYTHON is not the bundled 3.12; name a 3.12 interpreter with pip"
"$PIP_PYTHON" -m pip --version >/dev/null 2>&1 ||
    die "$PIP_PYTHON has no pip; set NEUMAN_PIP_PYTHON to a 3.12 interpreter that does"

# -- the payload -------------------------------------------------------------

echo "build.sh: building the payload"
"$PYTHON" "$ROOT/neuman-client/packaging/dev_payload.py" \
    --out "$RES" \
    --layout target \
    --python "$RES/python/bin/python3" \
    --pip-python "$PIP_PYTHON" \
    --git "$(command -v git)"

printf 'pkg %s\n' "$VERSION" >"$RES/build-id"

# -- the app bundle ----------------------------------------------------------

echo "build.sh: assembling Neuman.app"
sed -e "s/@VERSION@/$VERSION/g" \
    -e "s|@SU_FEED_URL@|$SU_FEED_URL|g" \
    -e "s|@SU_PUBLIC_ED_KEY@|$SU_PUBLIC_ED_KEY|g" \
    "$HERE/Info.plist.in" >"$APP/Contents/Info.plist"
printf 'APPL????' >"$APP/Contents/PkgInfo"

# The launcher is compiled with an explicit 14.0 deployment target. The build
# host is whatever macOS the runner has (15 at the time of writing); without
# the flag the binary's minimum OS is the host's, and an app whose plist says
# `LSMinimumSystemVersion` 14.0 would be refused by dyld on macOS 14.
xcrun clang -O2 -Wall -Wextra -mmacosx-version-min=14.0 \
    -DNEUMAN_TARGET='"neuman-client"' \
    "$HERE/launcher.c" -o "$APP/Contents/MacOS/Neuman"
xcrun clang -O2 -Wall -Wextra -mmacosx-version-min=14.0 \
    -DNEUMAN_TARGET='"neuman-browser"' \
    "$HERE/launcher.c" -o "$APP/Contents/MacOS/neuman-browser"

# The launchd services are resources, not nested code. A script in
# Contents/MacOS is treated by codesign as a subcomponent of the bundle and
# cannot carry a valid Mach-O signature; the same script under Resources is
# sealed by the app's signature and run by launchd like any other executable.
install -d "$APP/Contents/Resources/services"
install -m 0755 "$HERE/bin/neuman-client-service" \
    "$APP/Contents/Resources/services/neuman-client-service"
install -m 0755 "$HERE/bin/neuman-browser-service" \
    "$APP/Contents/Resources/services/neuman-browser-service"

# The CLI shims. They name the installed app rather than resolving `$0`: a
# symlink would make the launcher compute the wrong Resources path.
cat >"$STAGE/usr/local/bin/neuman-client" <<'EOF'
#!/bin/sh
exec /Applications/Neuman.app/Contents/MacOS/Neuman "$@"
EOF
chmod 0755 "$STAGE/usr/local/bin/neuman-client"
cat >"$STAGE/usr/local/bin/neuman-browser" <<'EOF'
#!/bin/sh
exec /Applications/Neuman.app/Contents/MacOS/neuman-browser "$@"
EOF
chmod 0755 "$STAGE/usr/local/bin/neuman-browser"

install -m 0644 "$HERE/launchd/dev.neuman.client.plist" \
    "$STAGE/Library/LaunchAgents/dev.neuman.client.plist"
install -m 0644 "$HERE/launchd/dev.neuman.client.browser.plist" \
    "$STAGE/Library/LaunchAgents/dev.neuman.client.browser.plist"
chmod 0755 "$HERE/scripts/postinstall"

# -- the update agent (D141) ------------------------------------------------
#
# Sparkle updates an application bundle, and this application is a launcher
# that execs a Python daemon — no run loop to host an updater. So Sparkle
# lives in a small accessory app inside the bundle, told to update its host
# by path. A build with no feed URL or public key ships neither.
SPARKLE_ENABLED=0
if [ -n "$SU_FEED_URL" ] && [ -n "$SU_PUBLIC_ED_KEY" ]; then
    SPARKLE_ENABLED=1
fi

if [ "$SPARKLE_ENABLED" = "1" ]; then
    SPARKLE_ARCHIVE=${NEUMAN_SPARKLE_ARCHIVE:-$WORK/sparkle.tar.xz}
    if [ ! -f "$SPARKLE_ARCHIVE" ]; then
        echo "build.sh: fetching Sparkle $NEUMAN_SPARKLE_VERSION"
        curl -fL --retry 3 --retry-delay 2 -o "$SPARKLE_ARCHIVE" "$NEUMAN_SPARKLE_URL"
    fi
    echo "$NEUMAN_SPARKLE_SHA256  $SPARKLE_ARCHIVE" | shasum -a 256 -c - >/dev/null ||
        die "$SPARKLE_ARCHIVE does not match the pinned SHA-256 in sparkle.env"
    rm -rf "$WORK/sparkle"
    mkdir -p "$WORK/sparkle"
    tar -xf "$SPARKLE_ARCHIVE" -C "$WORK/sparkle" ./Sparkle.framework ||
        die "the Sparkle archive has no Sparkle.framework"

    echo "build.sh: embedding Sparkle"
    install -d "$APP/Contents/Frameworks"
    rm -rf "$APP/Contents/Frameworks/Sparkle.framework"
    cp -R "$WORK/sparkle/Sparkle.framework" "$APP/Contents/Frameworks/"

    echo "build.sh: building the update agent"
    UPDATER="$APP/Contents/Resources/NeumanUpdater.app"
    rm -rf "$UPDATER"
    install -d "$UPDATER/Contents/MacOS"
    sed "s/@VERSION@/$VERSION/g" "$HERE/updater/Info.plist.in" >"$UPDATER/Contents/Info.plist"
    # From the executable inside the nested bundle, four levels up is the
    # host application's Contents, where the framework is.
    xcrun clang -O2 -Wall -Wextra -fobjc-arc -mmacosx-version-min=14.0 \
        -F "$APP/Contents/Frameworks" -framework Cocoa -framework Sparkle \
        -Wl,-rpath,@executable_path/../../../../Frameworks \
        "$HERE/updater/main.m" -o "$UPDATER/Contents/MacOS/NeumanUpdater"
    install -m 0644 "$HERE/launchd/dev.neuman.client.updater.plist" \
        "$STAGE/Library/LaunchAgents/dev.neuman.client.updater.plist"
fi

# -- signing -----------------------------------------------------------------

if [ -n "${CODESIGN_ID:-}" ]; then
    echo "build.sh: signing"
    signed=0
    while IFS= read -r -d '' file; do
        if file "$file" | grep -q 'Mach-O'; then
            signed=$((signed + 1))
            # The loop is quiet and the bundled Python has many Mach-O files;
            # a timestamped signature per file is the slow part of this step.
            # A line every 25 makes a live log say where it is.
            if [ $((signed % 25)) -eq 0 ]; then
                echo "build.sh: signed $signed Mach-O files"
            fi
            codesign --force --options runtime --timestamp \
                --entitlements "$HERE/entitlements.plist" \
                --sign "$CODESIGN_ID" "$file"
        fi
    # The framework is signed as a bundle below, not file by file: signing a
    # framework's internals then leaving its seal alone is a bundle that will not
    # verify.
    done < <(find "$APP/Contents" -type f -not -path "*/Frameworks/*" -print0)
    echo "build.sh: signed $signed Mach-O files"

    if [ "$SPARKLE_ENABLED" = "1" ]; then
        echo "build.sh: signing Sparkle and the update agent"
        # Re-signed with this identity so the outer bundle's seal covers them.
        # `--preserve-metadata` keeps the entitlements Sparkle's own components
        # ship with: they are the framework's contract with the system.
        for nested in \
            "$APP/Contents/Frameworks/Sparkle.framework/Versions/B/Autoupdate" \
            "$APP/Contents/Frameworks/Sparkle.framework/Versions/B/Updater.app" \
            "$APP/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Downloader.xpc" \
            "$APP/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Installer.xpc"; do
            codesign --force --options runtime --timestamp \
                --preserve-metadata=entitlements,flags --sign "$CODESIGN_ID" "$nested"
        done
        codesign --force --options runtime --timestamp \
            --preserve-metadata=entitlements,flags \
            --sign "$CODESIGN_ID" "$APP/Contents/Frameworks/Sparkle.framework"
        # The updater is signed without the client's entitlements: it does not
        # run Python, and the loop above gave its executable the client's pair
        # before this replaces that signature.
        codesign --force --options runtime --timestamp \
            --sign "$CODESIGN_ID" \
            "$APP/Contents/Resources/NeumanUpdater.app/Contents/MacOS/NeumanUpdater"
        codesign --force --options runtime --timestamp \
            --sign "$CODESIGN_ID" "$APP/Contents/Resources/NeumanUpdater.app"
    fi

    # Only Mach-O files are signed. The shell wrappers under Resources are
    # sealed by the app bundle's signature; signing a script separately makes
    # codesign treat it as nested code it cannot validate.
    codesign --force --options runtime --timestamp \
        --entitlements "$HERE/entitlements.plist" --sign "$CODESIGN_ID" "$APP"
    codesign --verify --deep --strict --verbose=2 "$APP"
else
    echo "build.sh: CODESIGN_ID is unset; the app is unsigned and not distributable" >&2
fi

# Sparkle installs a zip of the app, not the .pkg: a package would run the
# installer again, and the bundle is what Sparkle replaces. It is written before
# the SKIP_PKG return so a local build can exercise the updater too.
ZIP="$OUT/Neuman-$VERSION.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
echo "zip: $ZIP"

if [ "${NEUMAN_MACOS_SKIP_PKG:-0}" = "1" ]; then
    echo "app: $APP"
    exit 0
fi

# -- the package -------------------------------------------------------------

echo "build.sh: building the package"
pkgbuild --root "$STAGE" \
    --identifier dev.neuman.client \
    --version "$VERSION" \
    --install-location / \
    --ownership recommended \
    --scripts "$HERE/scripts" \
    "$WORK/Neuman-component.pkg"

sed "s/@VERSION@/$VERSION/g" "$HERE/Distribution.xml.in" >"$WORK/Distribution.xml"

rm -f "$OUT/Neuman-$VERSION.pkg"
if [ -n "${INSTALLER_ID:-}" ]; then
    echo "build.sh: signing the package (productbuild)"
    # `productbuild --sign` can block on a SecurityAgent prompt when the key's
    # ACL does not include the tool it execs. A hang here should fail in
    # minutes, not occupy the job until its timeout (N211, N212).
    run_with_timeout 600 productbuild --distribution "$WORK/Distribution.xml" \
        --package-path "$WORK" --sign "$INSTALLER_ID" \
        "$OUT/Neuman-$VERSION.pkg"
else
    echo "build.sh: INSTALLER_ID is unset; the .pkg is unsigned" >&2
    run_with_timeout 600 productbuild --distribution "$WORK/Distribution.xml" \
        --package-path "$WORK" "$OUT/Neuman-$VERSION.pkg"
fi

if [ -n "${NOTARY_PROFILE:-}" ]; then
    echo "build.sh: notarising (waits on Apple, 45 minute limit)"
    xcrun notarytool submit "$OUT/Neuman-$VERSION.pkg" \
        --keychain-profile "$NOTARY_PROFILE" --wait --timeout 45m
    xcrun stapler staple "$OUT/Neuman-$VERSION.pkg"
    xcrun stapler validate "$OUT/Neuman-$VERSION.pkg"
fi

echo "pkg: $OUT/Neuman-$VERSION.pkg"
