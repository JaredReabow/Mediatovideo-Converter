#!/usr/bin/env bash
# Rebuild the offline Linux x86_64 video tools from the matching source kit.
# Do not install or replace libraries in the host operating system.
set -euo pipefail
cd "$(dirname "$0")"
INPUTS=$PWD
WORK="${WORK:-$PWD/work}"
JOBS="${JOBS:-3}"
export SOURCE_DATE_EPOCH=1796060784
case "$WORK" in /*) ;; *) echo "WORK must be an absolute path" >&2; exit 2 ;; esac
[[ "$WORK" != *[[:space:]]* ]] || { echo "Use a build path without spaces" >&2; exit 2; }
sha256sum --check --strict inputs.sha256
gpgv --keyring "$INPUTS/ubuntu-archive-keyring.gpg" noble-InRelease
gpgv --keyring "$INPUTS/ubuntu-archive-keyring.gpg" noble-updates-InRelease
export GNUPGHOME="$WORK/gnupg"
mkdir -p -m 700 "$GNUPGHOME"
gpg --batch --no-autostart --import ffmpeg-devel.asc
gpg --batch --no-autostart --verify ffmpeg-8.1.4.tar.xz.asc ffmpeg-8.1.4.tar.xz

# Isolate the matching headers, pkg-config metadata and static archives.
# Development .so symlinks must never resolve against system libraries.
ROOT="$WORK/deps"
LIB="$ROOT/usr/lib/x86_64-linux-gnu"
mkdir -p "$ROOT" "$WORK/src" "$WORK/lib"
for deb in ./*.deb; do
    dpkg-deb -x "$deb" "$ROOT"
done
cp "$LIB"/*.a "$WORK/lib/"
export PKG_CONFIG_SYSROOT_DIR="$ROOT"
export PKG_CONFIG_LIBDIR="$LIB/pkgconfig"
if [[ ! -f "$WORK/src/ffmpeg-8.1.4/configure" ]]; then
    tar -xJf ffmpeg-8.1.4.tar.xz -C "$WORK/src"
fi
cd "$WORK/src/ffmpeg-8.1.4"
CFLAGS="-O2 -ffile-prefix-map=$PWD=. -fdebug-prefix-map=$PWD=." \
./configure --prefix="$WORK/prefix" --target-os=linux --arch=x86_64 \
    --disable-autodetect --disable-network --disable-debug --disable-doc \
    --disable-ffplay --disable-shared --enable-static --enable-gpl \
    --enable-libx264 --enable-libmp3lame --enable-libvpx --enable-libopus \
    --enable-libvorbis --enable-zlib --pkg-config-flags=--static \
    --extra-cflags="-I$ROOT/usr/include" --extra-ldflags="-L$WORK/lib" \
    --extra-version=-mediatovideo.2
make -j"$JOBS" ffmpeg ffprobe
mkdir -p "$WORK/prefix/bin"
install -m 755 ffmpeg ffprobe "$WORK/prefix/bin"
cd "$WORK/prefix/bin"
for tool in ffmpeg ffprobe; do
    "./$tool" -version
    ldd "./$tool" | tee "$WORK/$tool.ldd"
    if grep -E 'not found|lib(x264|mp3lame|vpx|opus|vorbis|ogg|z)\.' "$WORK/$tool.ldd"; then
        echo "Unexpected library dependency for $tool" >&2
        exit 1
    fi
done
sha256sum ffmpeg ffprobe | tee "$WORK/SHA256SUMS"
