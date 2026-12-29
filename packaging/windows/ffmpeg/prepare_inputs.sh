#!/bin/bash
# Copy individually pinned originals and link the previous cross toolchain read-only.
source "$(dirname "$0")/common.sh"
PREVIOUS="${MEDIATOVIDEO_PREVIOUS_FFMPEG_RELEASE:?Set the previous release directory}"
EXTRA="${MEDIATOVIDEO_EXTRA_SOURCES:-$SRC}"
[ -d "$PREVIOUS/sources" ] && [ -d "$PREVIOUS/toolchain" ] || fail "Missing previous release."
mkdir -p "$SRC" "$TOOLS"
[ ! "$SRC" -ef "$PREVIOUS/sources" ] && [ ! "$TOOLS" -ef "$PREVIOUS/toolchain" ] ||
  fail "Select a separate output directory."
(cd "$PREVIOUS/toolchain" && shasum -a 256 -c "$HERE/toolchain.sha256")
while read -r digest name; do
  case "$name" in
    lame*|zlib*|libvpx*|opus*) input="$EXTRA/$name" ;;
    *) input="$PREVIOUS/sources/$name" ;;
  esac
  [ -f "$input" ] || fail "Missing $input. See README.md."
  if [ ! "$input" -ef "$SRC/$name" ]; then cp "$input" "$SRC/$name"; fi
done < "$HERE/sources.sha256"
(cd "$SRC" && shasum -a 256 -c "$HERE/sources.sha256")
cp "$HERE/sources.sha256" "$SRC/SHA256SUMS"
for name in "$LLVM" "$NASM"; do
  path="$PREVIOUS/toolchain/$name"
  [ -d "$path" ] || fail "Missing $path"
  if [ ! "$TOOLS/$name" -ef "$path" ]; then
    [ ! -e "$TOOLS/$name" ] && [ ! -L "$TOOLS/$name" ] || fail "Unexpected toolchain at $TOOLS/$name"
    ln -s "$(cd "$path" && pwd)" "$TOOLS/$name"
  fi
done
printf 'Verified sources and toolchain archives for %s\n' "$BUILD"
