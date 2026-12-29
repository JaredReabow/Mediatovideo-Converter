#!/bin/bash
# Include only the pinned releases and rebuild materials, never local build state.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
work=$(cd "${1:?usage: archive.sh BUILD_DIRECTORY}" && pwd -P)
cd "$work/sources"
shasum -a 256 --check "$here/sources.sha256"
files=()
while read -r hash archive; do
    files+=("sources/$archive")
done < "$here/sources.sha256"
export COPYFILE_DISABLE=1
tar -czf "$work/ffmpeg-9.1-macos-arm64-source.tar.gz" \
    -C "$here" README.md build.sh notices.sh archive.sh verify.sh sources.sha256 \
    -C "$work" NOTICE.txt "${files[@]}" sources/ffmpeg-9.1.tar.xz.asc sources/ffmpeg-release-key.asc
