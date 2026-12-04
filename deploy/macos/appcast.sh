#!/bin/bash
# Build the Sparkle appcast for one release (D141).
#
#   deploy/macos/appcast.sh OUTDIR Neuman-<version>.zip
#
# Runs on the Mac that holds the signing key. `generate_appcast` reads the
# version, the minimum macOS and the architecture out of the app inside the
# zip, and signs the archive with the EdDSA key: the Keychain by default, or
# `SPARKLE_ED_KEY_FILE` (a file) or `SPARKLE_ED_KEY` (the key itself) in CI.
#
# The enclosure URL is the GitHub release asset, because that is where the zip
# is attached; `SUFeedURL` in the app's Info.plist points at the appcast
# attached to the newest release.
set -euo pipefail

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
# shellcheck source=sparkle.env
. "$HERE/sparkle.env"

OUT=${1:?the directory to write appcast.xml into}
ARCHIVE=${2:?the Neuman-<version>.zip built by build.sh}
VERSION=$(basename "$ARCHIVE" .zip)
VERSION=${VERSION#Neuman-}
[ -n "$VERSION" ] || { echo "appcast.sh: cannot read the version from $ARCHIVE" >&2; exit 2; }

WORK=${WORK:-$(mktemp -d "${TMPDIR:-/tmp}/neuman-appcast.XXXXXX")}
mkdir -p "$WORK/sparkle" "$WORK/feed" "$OUT"

SPARKLE_ARCHIVE=${NEUMAN_SPARKLE_ARCHIVE:-$WORK/sparkle.tar.xz}
if [ ! -f "$SPARKLE_ARCHIVE" ]; then
    echo "appcast.sh: fetching Sparkle $NEUMAN_SPARKLE_VERSION"
    curl -fL --retry 3 --retry-delay 2 -o "$SPARKLE_ARCHIVE" "$NEUMAN_SPARKLE_URL"
fi
echo "$NEUMAN_SPARKLE_SHA256  $SPARKLE_ARCHIVE" | shasum -a 256 -c - >/dev/null ||
    { echo "appcast.sh: $SPARKLE_ARCHIVE does not match sparkle.env" >&2; exit 2; }
tar -xf "$SPARKLE_ARCHIVE" -C "$WORK/sparkle" ./bin/generate_appcast

cp "$ARCHIVE" "$WORK/feed/"
# `generate_appcast` uses a file beside the archive with the same stem for the
# release notes, so the notes the release already requires become the item's.
NOTES="$ROOT/docs/releases/$VERSION.md"
if [ -f "$NOTES" ]; then
    cp "$NOTES" "$WORK/feed/Neuman-$VERSION.md"
fi

BASE="https://github.com/lukebodmer/neuman/releases/download/v$VERSION/"
TAG="https://github.com/lukebodmer/neuman/releases/tag/v$VERSION"

if [ -n "${SPARKLE_ED_KEY_FILE:-}" ]; then
    "$WORK/sparkle/bin/generate_appcast" --ed-key-file "$SPARKLE_ED_KEY_FILE" \
        --download-url-prefix "$BASE" --link "$TAG" "$WORK/feed"
elif [ -n "${SPARKLE_ED_KEY:-}" ]; then
    printf '%s' "$SPARKLE_ED_KEY" | "$WORK/sparkle/bin/generate_appcast" --ed-key-file - \
        --download-url-prefix "$BASE" --link "$TAG" "$WORK/feed"
else
    "$WORK/sparkle/bin/generate_appcast" \
        --download-url-prefix "$BASE" --link "$TAG" "$WORK/feed"
fi

cp "$WORK/feed/appcast.xml" "$OUT/appcast.xml"
echo "appcast: $OUT/appcast.xml"
