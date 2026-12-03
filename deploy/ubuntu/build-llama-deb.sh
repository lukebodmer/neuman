#!/usr/bin/env bash
# Build the Ubuntu llama-server packages from the pinned upstream build (D137).
#
# This is a repackage, not a compile. It downloads the tarballs named in
# `llama-pin`, verifies every SHA-256, extracts the whole build tree, adds the
# CUDA runtime libraries beside it, and writes one .deb per variant. No CUDA
# toolkit and no compiler are needed on the build host: the bits the appliance
# runs are the ones upstream's release workflow built, and this script hashed.
#
# The whole tree matters. The upstream build uses GGML_BACKEND_DL and
# GGML_CPU_ALL_VARIANTS, so `llama-server` resolves libggml-* through $ORIGIN;
# a package that installed only the executable would install and then load no
# CUDA backend. The CUDA variant also carries libcudart, libcublas and
# libcublasLt from the `cudart` bundle upstream ships beside the binary.
#
# Run on a maintainer's machine, not the appliance:
#
#   OUT=dist deploy/ubuntu/build-llama-deb.sh
#
# Needs curl, tar, sha256sum and nfpm. `cuobjdump` is optional locally; when it
# is present the CUDA architecture promise in `llama-pin` is checked against the
# packaged libggml-cuda.so. CI and the DGX test are the checks that always run.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)

# The pin is a shell fragment without a .sh suffix; shellcheck needs -x to
# follow it, so the directive and the disable keep the default run quiet.
# shellcheck source=deploy/ubuntu/llama-pin
# shellcheck disable=SC1091
. "$HERE/llama-pin"

VERSION=$(cat "$ROOT/VERSION")
# The server package of the same release. The llama package is pinned to it so
# a runtime and a server from different releases cannot meet (D137).
NEUMAN_VERSION="$VERSION+deb${DEB_REVISION:-1}"
PACKAGE_VERSION="$VERSION+llama.${LLAMA_BUILD}+deb${DEB_REVISION:-1}"
URL_BASE="https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_BUILD"
CACHE=${NEUMAN_LLAMA_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/neuman/llama}
OUT=${OUT:-$HERE}
WORK=$(mktemp -d)

say() { printf 'llama: %s\n' "$*"; }
warn() { printf 'llama: %s\n' "$*" >&2; }
die() {
    printf 'llama: %s\n' "$*" >&2
    exit 1
}

require() {
    local tool
    for tool in "$@"; do
        command -v "$tool" >/dev/null 2>&1 || die "missing $tool"
    done
}

cleanup() {
    if [ "${NEUMAN_KEEP_WORK:-0}" = 1 ]; then
        say "work kept at $WORK"
    else
        rm -rf "$WORK"
    fi
}
trap cleanup EXIT

fetch() {
    local asset=$1 sha=$2 path=$CACHE/$1
    install -d -m 0755 "$CACHE"
    if [ -f "$path" ] && (cd "$CACHE" && printf '%s  %s\n' "$sha" "$asset" \
            | sha256sum -c --status -); then
        say "using cached $asset"
        return
    fi
    say "downloading $asset"
    curl -fL --retry 3 --progress-bar "$URL_BASE/$asset" -o "$path.part"
    local actual
    actual=$(sha256sum "$path.part" | awk '{print $1}')
    if [ "$actual" != "$sha" ]; then
        rm -f "$path.part"
        die "hash mismatch for $asset: expected $sha, got $actual"
    fi
    mv "$path.part" "$path"
}

json_array() {
    local first=1 value
    printf '['
    for value in $1; do
        [ "$first" -eq 1 ] || printf ', '
        printf '"%s"' "$value"
        first=0
    done
    printf ']'
}

write_manifest() {
    local file=$1 package=$2 variant=$3 cuda=$4 ptx=$5 sass=$6 path=$7
    {
        printf '{\n'
        printf '  "package": "%s",\n' "$package"
        printf '  "variant": "%s",\n' "$variant"
        printf '  "upstream": "%s",\n' "$LLAMA_BUILD"
        if [ -n "$cuda" ]; then
            printf '  "cuda": "%s",\n' "$cuda"
        else
            printf '  "cuda": null,\n'
        fi
        printf '  "ptx": %s,\n' "$(json_array "$ptx")"
        printf '  "sass": %s,\n' "$(json_array "$sass")"
        printf '  "path": "%s"\n' "$path"
        printf '}\n'
    } >"$file"
}

# The arch promise is checked against the library, not the executable: the
# CUDA code lives in libggml-cuda.so because the build loads backends
# dynamically. `--list-ptx` is where Volta appears (70 is PTX, not a cubin on
# the CUDA 12.8 build); `--list-elf` is where the SASS arches are.
check_arches() {
    local library=$1
    if ! command -v cuobjdump >/dev/null 2>&1; then
        warn "cuobjdump not found; the DGX/CI acceptance run must read the arch list"
        return
    fi
    local ptx sass missing arch
    ptx=$(cuobjdump --list-ptx "$library" \
        | grep -oE '(compute|sm)_[0-9]+[a-z]?' \
        | sed -e 's/^.*_//' | sort -u | tr '\n' ' ')
    sass=$(cuobjdump --list-elf "$library" \
        | grep -oE 'sm_[0-9]+[a-z]?' \
        | sed -e 's/^sm_//' | sort -u | tr '\n' ' ')
    missing=""
    for arch in $LLAMA_CUDA_PTX; do
        case " $ptx " in
            *" $arch "*) ;;
            *) missing="$missing ptx:$arch" ;;
        esac
    done
    for arch in $LLAMA_CUDA_SASS; do
        case " $sass " in
            *" $arch "*) ;;
            *) missing="$missing sass:$arch" ;;
        esac
    done
    if [ -n "$missing" ]; then
        die "the CUDA build is missing promised arches:$missing (PTX: $ptx; SASS: $sass)"
    fi
    say "CUDA arches checked: PTX $ptx; SASS $sass"
}

stage_common() {
    local stage=$1 package=$2 dir=$3
    install -d "$stage/usr/lib/neuman/$dir" \
        "$stage/usr/share/neuman" \
        "$stage/usr/share/doc/$package"
    install -m 0644 "$HERE/llama-copyright" "$stage/usr/share/doc/$package/copyright"
}

build_package() {
    local package=$1 dir=$2 conflict=$3 description=$4 stage=$5
    local config=$WORK/$package.yaml
    sed -e "s|@PACKAGE_VERSION@|$PACKAGE_VERSION|g" \
        -e "s|@PACKAGE@|$package|g" \
        -e "s|@DIR@|$dir|g" \
        -e "s|@NEUMAN_VERSION@|$NEUMAN_VERSION|g" \
        -e "s|@CONFLICT@|$conflict|g" \
        -e "s|@DESCRIPTION@|$description|g" \
        -e "s|@STAGE@|$stage|g" \
        "$HERE/nfpm-llama.yaml.in" >"$config"
    nfpm package --config "$config" --packager deb \
        --target "$OUT/${package}_${PACKAGE_VERSION}_amd64.deb"
}

main() {
    require curl tar sha256sum nfpm
    [ -n "${LLAMA_BUILD:-}" ] || die "llama-pin did not set LLAMA_BUILD"
    mkdir -p "$OUT"

    fetch "$LLAMA_CPU_ASSET" "$LLAMA_CPU_SHA256"
    fetch "$LLAMA_CUDA_ASSET" "$LLAMA_CUDA_SHA256"
    fetch "$LLAMA_CUDART_ASSET" "$LLAMA_CUDART_SHA256"

    # The CPU and CUDA tarballs share the same top-level directory name
    # (`llama-$LLAMA_BUILD`), so extracting them into one tree merges the two
    # builds and gives the CPU package the CUDA binary. They get one directory
    # each.
    install -d "$WORK/cpu" "$WORK/cuda" "$WORK/cudart"
    tar -xzf "$CACHE/$LLAMA_CPU_ASSET" -C "$WORK/cpu"
    tar -xzf "$CACHE/$LLAMA_CUDA_ASSET" -C "$WORK/cuda"
    tar -xzf "$CACHE/$LLAMA_CUDART_ASSET" -C "$WORK/cudart"

    local cpu_dir=$WORK/cpu/llama-$LLAMA_BUILD
    local cuda_extract=$WORK/cuda/llama-$LLAMA_BUILD
    local cudart_dir=$WORK/cudart/cudart-llama-$LLAMA_BUILD-bin-ubuntu-$LLAMA_CUDA_FLAVOUR-x64
    [ -d "$cpu_dir" ] || die "the CPU tarball did not contain llama-$LLAMA_BUILD"
    [ -d "$cuda_extract" ] || die "the CUDA tarball did not contain llama-$LLAMA_BUILD"
    [ -d "$cudart_dir" ] || die "the cudart tarball did not contain $(basename "$cudart_dir")"
    [ -x "$cpu_dir/llama-server" ] || die "the CPU tarball has no executable llama-server"
    [ -x "$cuda_extract/llama-server" ] || die "the CUDA tarball has no executable llama-server"

    # -- CPU --------------------------------------------------------------------
    local cpu_stage=$WORK/stage-cpu
    local cpu_package=neuman-llama-cpu
    stage_common "$cpu_stage" "$cpu_package" llama-cpu
    cp -a "$cpu_dir/." "$cpu_stage/usr/lib/neuman/llama-cpu/"
    write_manifest "$cpu_stage/usr/share/neuman/llama-cpu.json" \
        "$cpu_package" cpu "" "" "" "/usr/lib/neuman/llama-cpu/llama-server"
    build_package "$cpu_package" llama-cpu neuman-llama-cuda12 \
        "CPU build of llama.cpp for Neuman's local models." "$cpu_stage"

    # -- CUDA 12 ----------------------------------------------------------------
    local cuda_stage=$WORK/stage-cuda12
    local cuda_package=neuman-llama-cuda12
    stage_common "$cuda_stage" "$cuda_package" llama-cuda12
    # The extracted build is `$WORK/cuda/llama-$LLAMA_BUILD`; the package tree
    # is `$cuda_stage/usr/lib/neuman/llama-cuda12`.
    local cuda_install=$cuda_stage/usr/lib/neuman/llama-cuda12
    cp -a "$cuda_extract/." "$cuda_install/"
    local library
    library=$(find "$cuda_extract" -maxdepth 1 -name 'libggml-cuda.so*' -print -quit)
    [ -n "$library" ] || die "the CUDA tarball has no libggml-cuda.so"
    check_arches "$(readlink -f "$library")"

    # The globs must be expanded against the cudart directory. A bare
    # `libcudart.so.*` expands against the script's working directory, finds
    # nothing, and leaves the literal string to be copied (which is why the
    # first version of this script packaged no CUDA libraries at all).
    local lib
    for lib in "$cudart_dir"/libcudart.so.* "$cudart_dir"/libcublas.so.* \
        "$cudart_dir"/libcublasLt.so.*; do
        [ -e "$lib" ] || continue
        cp -a "$lib" "$cuda_install/"
    done
    for lib in "$cudart_dir"/libcudart.so.* "$cudart_dir"/libcublas.so.* \
        "$cudart_dir"/libcublasLt.so.*; do
        [ -e "$lib" ] || die "the cudart bundle did not provide $(basename "$lib")"
    done

    write_manifest "$cuda_stage/usr/share/neuman/llama-cuda12.json" \
        "$cuda_package" cuda12 "12.8" "$LLAMA_CUDA_PTX" "$LLAMA_CUDA_SASS" \
        "/usr/lib/neuman/llama-cuda12/llama-server"
    build_package "$cuda_package" llama-cuda12 neuman-llama-cpu \
        "CUDA 12.8 build of llama.cpp for Neuman's local models." "$cuda_stage"

    say "packages:"
    ls -lh "$OUT/${cpu_package}_${PACKAGE_VERSION}_amd64.deb" \
        "$OUT/${cuda_package}_${PACKAGE_VERSION}_amd64.deb"
}

main "$@"
