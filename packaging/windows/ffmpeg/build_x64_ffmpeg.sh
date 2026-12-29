#!/bin/bash
# Offline Apple Silicon -> Windows x64 cross-build with the default native codecs.
source "$(dirname "$0")/common.sh"
JOBS="${JOBS:-6}"
case "$JOBS" in [1-6]) ;; *) fail "JOBS must be between 1 and 6" ;; esac
[ -x "$TOOLS/$LLVM/bin/x86_64-w64-mingw32-clang" ] && [ -x "$TOOLS/$NASM/nasm" ] ||
  fail "Missing cross toolchain. See README.md or run prepare_inputs.sh."
command -v pkg-config >/dev/null || fail "pkg-config is required."
(cd "$SRC" && shasum -a 256 -c "$HERE/sources.sha256")
mkdir -p "$WORK" "$OUT"
# Never overlay stale object files or silently consume an earlier dependency.
for dir in "$WORK" "$DEPS" "$PREFIX"; do
  [ ! -d "$dir" ] || [ -z "$(ls -A "$dir")" ] ||
    fail "Use a fresh build directory. Found existing files in $dir."
done
for archive in x264.orig.tar.gz lame_3.100.orig.tar.gz zlib-1.4.tar.gz \
               libvpx-1.17.0.tar.gz opus-1.6.1.tar.gz ffmpeg-8.1.4.tar.xz; do
  tar -xf "$SRC/$archive" -C "$WORK"
done
export PKG_CONFIG_PATH="" PKG_CONFIG_LIBDIR="$DEPS/lib/pkgconfig"
# Do not inherit a caller's make parallelism or native compiler flags.
unset MAKEFLAGS MFLAGS CFLAGS LDFLAGS CPPFLAGS CC CXX
CROSS=x86_64-w64-mingw32-
build_library() (
  cd "$WORK/$1"
  shift
  ./configure --prefix="$DEPS" --enable-static "$@"
  make -j"$JOBS"
  make install
)
build_library x264-0.164.3108+git31e19f9 --host=x86_64-w64-mingw32 \
  --cross-prefix="$CROSS" --enable-pic --disable-cli --extra-cflags="-O2"
build_library lame-3.100 --host=x86_64-w64-mingw32 --disable-shared --disable-decoder --disable-frontend
build_library opus-1.6.1 --host=x86_64-w64-mingw32 --disable-shared --disable-doc --disable-extra-programs
CROSS="$CROSS" build_library libvpx-1.17.0 --target=x86_64-win64-gcc --as=nasm \
  --disable-shared --disable-examples --disable-tools --disable-docs --disable-unit-tests --enable-vp9-highbitdepth
(
  cd "$WORK/zlib-1.4"
  make -j"$JOBS" -f win32/Makefile.gcc PREFIX="$CROSS" libz.a
  cp libz.a "$DEPS/lib/"
  cp zlib.h zconf.h "$DEPS/include/"
)
# Pro-MPEG registers even without its UDP transport. Disable it explicitly.
# Static linking also covers the MinGW threading runtime used by libvpx.
cd "$WORK/ffmpeg-8.1.4"
./configure --prefix="$PREFIX" --cross-prefix="$CROSS" --target-os=mingw32 --arch=x86_64 \
  --pkg-config="$(command -v pkg-config)" --pkg-config-flags=--static \
  --extra-cflags="-I$DEPS/include" --extra-ldflags="-static -L$DEPS/lib" \
  --enable-static --disable-shared --enable-gpl --enable-libx264 --enable-libmp3lame \
  --enable-libvpx --enable-libopus --enable-zlib --disable-network --disable-protocol=prompeg \
  --disable-autodetect --disable-doc --disable-debug --enable-ffmpeg --enable-ffprobe --disable-ffplay
make -j"$JOBS"
make install-progs
"$HERE/verify_build.sh"
