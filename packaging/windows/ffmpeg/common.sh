# Shared paths for the repository and the extracted source archive.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD="${MEDIATOVIDEO_FFMPEG_BUILD:-$(cd "$HERE/../../.." && pwd)/build/windows-ffmpeg-v2}"
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
case "$BUILD" in
  /|*[[:space:]]*) fail "Use a dedicated build directory without spaces." ;;
  /*) ;;
  *) fail "MEDIATOVIDEO_FFMPEG_BUILD must be an absolute path." ;;
esac
SRC="$BUILD/sources"
TOOLS="$BUILD/toolchain"
WORK="$BUILD/work"
DEPS="$BUILD/deps"
OUT="$BUILD/out"
PREFIX="$OUT/ffmpeg-8.1.4-x64-static"
LLVM=llvm-mingw-20261215-ucrt-macos-universal
NASM=nasm-2.16.03
export PATH="$TOOLS/$LLVM/bin:$TOOLS/$NASM:$PATH"
