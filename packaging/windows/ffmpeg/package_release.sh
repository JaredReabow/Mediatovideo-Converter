#!/bin/bash
# Package only verified artifacts and explicitly listed source files.
source "$(dirname "$0")/common.sh"
NAME=windows-x64-ffmpeg-8.1.4-static
ZIP="$NAME.zip"
TAR="$NAME-corresponding-source.tar.xz"
DIST="$BUILD/dist"
(cd "$PREFIX" && shasum -a 256 -c SHA256SUMS)
(cd "$SRC" && shasum -a 256 -c "$HERE/sources.sha256")
# Use fresh temporary archives so zip never retains entries from earlier builds.
STAGE="$(mktemp -d "$BUILD/release.XXXXXXXX")"
trap 'rm -r -- "$STAGE"' EXIT
BIN="$STAGE/tools"
SOURCE="$STAGE/source"
LIC="$SOURCE/licenses"
mkdir -p "$BIN/bin" "$SOURCE/sources" "$SOURCE/build" "$LIC" "$DIST"
export COPYFILE_DISABLE=1
for license in GPLv2 GPLv3 LGPLv2.1 LGPLv3; do
  cp "$WORK/ffmpeg-8.1.4/COPYING.$license" "$LIC/FFMPEG-COPYING.$license"
done
cp "$WORK/ffmpeg-8.1.4/LICENSE.md" "$LIC/FFMPEG-LICENSE.md"
cp "$WORK/x264-0.164.3108+git31e19f9/COPYING" "$LIC/X264-COPYING"
for name in COPYING LICENSE; do cp "$WORK/lame-3.100/$name" "$LIC/LAME-$name"; done
cp "$WORK/zlib-1.4/LICENSE" "$LIC/ZLIB-LICENSE"
for name in LICENSE PATENTS AUTHORS; do cp "$WORK/libvpx-1.17.0/$name" "$LIC/VPX-$name"; done
cp "$WORK/opus-1.6.1/COPYING" "$LIC/OPUS-COPYING"
cp "$TOOLS/$LLVM/LICENSE.TXT" "$LIC/LLVM-LICENSE.txt"
sed '/^#ifndef WIN_PTHREADS_H/,$d' "$TOOLS/$LLVM/x86_64-w64-mingw32/include/pthread.h" > "$LIC/WINPTHREADS-LICENSE.txt"

cp "$PREFIX/bin/ffmpeg.exe" "$PREFIX/bin/ffprobe.exe" "$BIN/bin/"
cp "$PREFIX/"{BUILD-INFO.txt,config-components.txt,SHA256SUMS} "$BIN/"
cp "$LIC/"* "$HERE/NOTICE.txt" "$HERE/README.md" "$BIN/"
(cd "$BIN" && shasum -a 256 -c SHA256SUMS && zip -qXr "$STAGE/$ZIP" .)

while read -r digest name; do cp "$SRC/$name" "$SOURCE/sources/"; done < "$HERE/sources.sha256"
cp "$HERE/sources.sha256" "$SOURCE/sources/SHA256SUMS"
cp "$HERE/"{common.sh,build_x64_ffmpeg.sh,prepare_inputs.sh,verify_build.sh,smoke_windows.py,package_release.sh,sources.sha256,toolchain.sha256,README.md,NOTICE.txt} "$SOURCE/build/"
cp "$PREFIX/"{BUILD-INFO.txt,config-components.txt,SHA256SUMS} "$SOURCE/build/"
cp "$HERE/README.md" "$HERE/NOTICE.txt" "$SOURCE/"
(cd "$SOURCE/sources" && shasum -a 256 -c SHA256SUMS)
(cd "$SOURCE" && tar -cJf "$STAGE/$TAR" .)
(cd "$STAGE" && shasum -a 256 "$ZIP" "$TAR" > SHA256SUMS && mv "$ZIP" "$TAR" SHA256SUMS "$DIST/")
(cd "$DIST" && shasum -a 256 -c SHA256SUMS && cat SHA256SUMS)
