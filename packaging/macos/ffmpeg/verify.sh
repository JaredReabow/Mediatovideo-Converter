#!/bin/bash
# Check the actual Mach-O pair and transcode generated media through inherited FDs.
set -euo pipefail
work=$(cd "${1:?usage: verify.sh BUILD_DIRECTORY}" && pwd -P)
tmp=$(mktemp -d "$work/test.XXXXXX")
trap 'rm -f "$tmp"/{input.mp4,test.mp3,test.ogg,test.png,test.webm} ; rmdir "$tmp"' EXIT
cd "$tmp"
ffmpeg=$work/bin/ffmpeg
ffprobe=$work/bin/ffprobe
for tool in "$ffmpeg" "$ffprobe"; do
    [[ $(lipo -archs "$tool") == arm64 ]]
    [[ $(otool -l "$tool" | awk '$1=="minos" {print $2}') == 13.0 ]]
    otool -L "$tool" | awk 'NR>1 && $1 !~ /^\/(usr\/lib|System\/Library)\// {print "Unexpected dependency", $1; exit 1}'
    config=$("$tool" -version)
    [[ $config == *"version 9.1 "* && $config == *--disable-network* && $config == *--disable-autodetect* ]]
    [[ $config != *--enable-gpl* && $config != *--enable-nonfree* ]]
    "$tool" -L 2>&1 | grep 'Lesser General Public' >/dev/null
done

# Ask FFprobe to report stream types from an inherited regular file, then decode.
check_media() {
    codecs=$("$ffprobe" -v error -show_entries stream=codec_name -of csv=p=0 -fd 3 -i fd: 3<"$1")
    [[ "$codecs" == "$2" ]] || { echo "$1 contains unexpected streams: $codecs" >&2; exit 1; }
    "$ffmpeg" -v error -xerror -nostdin -fd 3 -i fd: -f null - 3<"$1"
    printf 'PASS %s %s\n' "$1" "${codecs//$'\n'/+}"
}

# Native VideoToolbox requires access to the macOS compression service.
"$ffmpeg" -nostdin -v error -f lavfi -i testsrc2=size=320x240:duration=1:rate=12 \
    -f lavfi -i sine=duration=1:sample_rate=48000 -c:v h264_videotoolbox \
    -allow_sw 1 -pix_fmt yuv420p -c:a aac input.mp4
check_media input.mp4 $'h264\naac'
convert_input() {
    "$ffmpeg" -nostdin -v error -fd 3 -i fd: "$@" 3<input.mp4
}
convert_input -vn -c:a libmp3lame test.mp3
check_media test.mp3 mp3
convert_input -vn -c:a libvorbis test.ogg
check_media test.ogg vorbis
convert_input -an -frames:v 1 -c:v png -update 1 test.png
check_media test.png png
convert_input -threads 3 -c:v libvpx-vp9 -deadline realtime -cpu-used 5 -c:a libopus test.webm
check_media test.webm $'vp9\nopus'
