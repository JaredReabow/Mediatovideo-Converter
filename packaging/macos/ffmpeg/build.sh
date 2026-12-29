#!/bin/bash
# Rebuild both offline command-line tools from the unmodified pinned releases.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
mkdir -p "${1:?usage: build.sh BUILD_DIRECTORY}"
work=$(cd "$1" && pwd -P)
[[ $(uname -ms) == "Darwin arm64" && "$work" != *[[:space:]]* ]] || {
    echo "Run natively on Apple silicon with no spaces in the build path." >&2
    exit 1
}
sources=$work/sources
[[ -d "$here/sources" ]] && sources=$here/sources
mkdir -p "$work"/{bin,logs,src,prefix}
(cd "$sources" && shasum -a 256 --check "$here/sources.sha256")

# Keep pkg-config isolated. No third-party search paths from the build machine.
prefix=$work/prefix
export MACOSX_DEPLOYMENT_TARGET=13.0 CC=clang CXX=clang++ LC_ALL=C
export PKG_CONFIG_LIBDIR=$prefix/lib/pkgconfig PKG_CONFIG_PATH=
unset CPATH LIBRARY_PATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH CPPFLAGS CFLAGS CXXFLAGS LDFLAGS
jobs=5

# A fresh tree is required to avoid mixing generated config with an older SDK.
while read -r hash archive; do
    [[ ! -e "$work/src/${archive%.tar.*}" ]] || {
        echo "Use a clean build directory. A source tree already exists for $archive." >&2
        exit 1
    }
    tar -xf "$sources/$archive" -C "$work/src"
done < "$here/sources.sha256"

# Build only the codec libraries. No external programs or system installs.
build_library() (
    cd "$work/src/$1"
    shift
    ./configure --prefix="$prefix" --disable-shared --enable-static "$@"
    # Vorbis 1.3.7 injects the obsolete Darwin linker flag -force_cpusubtype_ALL.
    # Override its make variable to retain the other flags without patching upstream.
    if [[ $PWD == */libvorbis-* ]]; then
        set -- "CFLAGS=-DDARWIN -fno-common -Wall -O3 -ffast-math -fsigned-char -DUSE_MEMORY_H"
    else
        set --
    fi
    make -j"$jobs" "$@"
    make install "$@"
)

echo "Building LAME, Ogg, Vorbis, libvpx and Opus..."
build_library lame-4.1 --disable-frontend --disable-decoder >"$work/logs/lame.log" 2>&1
build_library libogg-1.3.6 >"$work/logs/ogg.log" 2>&1
build_library libvorbis-1.3.7 --disable-docs --disable-examples --with-ogg="$prefix" >"$work/logs/vorbis.log" 2>&1
# Darwin 22 corresponds to macOS 13. Select explicitly on newer SDK hosts.
build_library libvpx-1.17.0 --target=arm64-darwin22-gcc --enable-pic --enable-vp9-highbitdepth \
    --disable-examples --disable-tools --disable-docs --disable-unit-tests >"$work/logs/vpx.log" 2>&1
build_library opus-1.6.1 --disable-extra-programs --disable-doc >"$work/logs/opus.log" 2>&1

echo "Building FFmpeg and FFprobe..."
(
    cd "$work/src/ffmpeg-9.1"
    ./configure --arch=arm64 --target-os=darwin --cc=clang \
        --disable-autodetect --disable-network --disable-ffplay --disable-doc --disable-debug \
        --disable-gpl --disable-nonfree --disable-version3 --disable-shared --enable-static \
        --enable-videotoolbox --enable-audiotoolbox --enable-zlib \
        --enable-libmp3lame --enable-libopus --enable-libvpx --enable-libvorbis \
        --pkg-config-flags=--static --extra-cflags=-I../../prefix/include --extra-ldflags=-L../../prefix/lib
    make -j"$jobs" ffmpeg ffprobe
    install -m 755 ffmpeg ffprobe "$work/bin/"
) >"$work/logs/ffmpeg.log" 2>&1

"$here/notices.sh" "$work" > "$work/NOTICE.txt"
echo "Tools and notices are ready in $work. Run verify.sh to test conversion."
