#!/bin/bash
# Assemble the exact upstream notices into one resource for the app packager.
set -euo pipefail
cd "${1:?usage: notices.sh BUILD_DIRECTORY}/src"
cat <<'NOTICE'
FFmpeg and FFprobe 9.1 for Apple silicon
Copyright (c) 2000-2026 the FFmpeg developers
https://ffmpeg.org/

The application runs FFmpeg and FFprobe as separate programs. This build uses
FFmpeg under the GNU Lesser General Public License version 2.1 or later. It
includes the LAME MP3 encoding library from https://lame.sourceforge.io/,
libvpx from https://www.webmproject.org/, and the Xiph.Org Opus, Vorbis and
Ogg libraries from https://www.xiph.org/. The original release source code
is unmodified. Apple frameworks and zlib are supplied by macOS.

The accompanying ffmpeg-9.1-macos-arm64-source.tar.gz contains the source
archives, checksums and build instructions for rebuilding or modifying
these tools. The following licenses apply to the indicated components.

NOTICE
notice() {
    printf '\n===== %s =====\n\n' "$1"
    cat "$2"
    printf '\n'
}
notice "FFmpeg and FFprobe 9.1" ffmpeg-9.1/COPYING.LGPLv2.1
notice "LAME 4.1" lame-4.1/README
notice "LAME 4.1 license" lame-4.1/COPYING
notice "libvpx 1.17.0" libvpx-1.17.0/LICENSE
notice "libvpx additional patent grant" libvpx-1.17.0/PATENTS
notice "libvpx nalloc" libvpx-1.17.0/third_party/nalloc/LICENSE
notice "Opus 1.6.1" opus-1.6.1/COPYING
notice "Vorbis 1.3.7" libvorbis-1.3.7/COPYING
notice "Ogg 1.3.6" libogg-1.3.6/COPYING
