#!/usr/bin/env bash
# Assemble the notices shipped alongside the separate GPL video executables.
set -euo pipefail
cd "$(dirname "$0")"
WORK="${WORK:-$PWD/work}"
cat <<'NOTICE'
FFmpeg and FFprobe 8.1.4-mediatovideo.2 for Linux x86_64
========================================================

The application launches FFmpeg and FFprobe as separate programs. The paid
application terms do not restrict the rights granted for these programs or
their third-party components. This build uses the unmodified FFmpeg 8.1.4
release, includes x264 and is distributed under the GNU General Public License
version 2 or later. These tools come without warranty.

The matching source code, dependency sources, Ubuntu packaging patches and
offline build instructions are supplied with this release in the file
Mediatovideo-FFmpeg-8.1.4-linux-x64-source.tar.gz. Extract it and follow
README.md. The build script accepts replacement libraries in a local build
directory without requiring system-wide installation. The dependency notices
below are copied from the exact development packages used to build the tools.

FFmpeg project  https://ffmpeg.org/
FFmpeg sources  https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz
Ubuntu sources  https://archive.ubuntu.com/ubuntu/pool/
NOTICE
for licence in "$WORK/src/ffmpeg-8.1.4/COPYING.GPLv2" \
               "$WORK/src/ffmpeg-8.1.4/COPYING.LGPLv2.1" \
               /usr/share/common-licenses/LGPL-2 /usr/share/common-licenses/GPL-1; do
    printf '\n--- %s ---\n' "${licence##*/}"
    cat "$licence"
done
for package in libx264-dev libmp3lame-dev libvpx-dev libopus-dev libvorbis-dev libogg-dev zlib1g-dev; do
    printf '\n--- %s ---\n' "$package"
    cat "$WORK/deps/usr/share/doc/$package/copyright"
done
