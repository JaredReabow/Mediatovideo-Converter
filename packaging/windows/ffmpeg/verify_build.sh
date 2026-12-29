#!/bin/bash
# Capture compiled components, check the actual PE import tables, then seal the pair.
source "$(dirname "$0")/common.sh"
cd "$WORK/ffmpeg-8.1.4"
# FFmpeg 8 splits library flags and per-codec flags across two headers.
awk '/^#define CONFIG_[A-Z0-9_]+ 1$/ {print $2}' config.h config_components.h |
  LC_ALL=C sort -u > "$PREFIX/config-components.txt"
for component in FD_PROTOCOL FILE_PROTOCOL PIPE_PROTOCOL CONCAT_PROTOCOL CONCAT_DEMUXER \
    MOV_DEMUXER MATROSKA_DEMUXER MATROSKA_MUXER MP4_MUXER MOV_MUXER IPOD_MUXER \
    LIBX264_ENCODER AAC_ENCODER LIBMP3LAME_ENCODER MP3_MUXER LIBOPUS_ENCODER \
    LIBVPX_VP9_ENCODER WEBM_MUXER GIF_ENCODER GIF_DECODER GIF_MUXER \
    IMAGE2_MUXER IMAGE2_DEMUXER IMAGE2PIPE_MUXER PPM_ENCODER MJPEG_ENCODER \
    PNG_ENCODER PNG_DECODER APNG_ENCODER APNG_MUXER RAWVIDEO_DECODER \
    DSHOW_INDEV GDIGRAB_INDEV LAVFI_INDEV SCALE_FILTER TRIM_FILTER; do
  grep -qx "CONFIG_$component" "$PREFIX/config-components.txt" || fail "Missing $component"
done
for component in NETWORK HTTP_PROTOCOL HTTPS_PROTOCOL RTSP_DEMUXER TCP_PROTOCOL UDP_PROTOCOL PROMPEG_PROTOCOL; do
  grep -hqx "#define CONFIG_$component 0" config.h config_components.h || fail "$component must be disabled"
done
{
  printf 'Windows x64, UCRT. FFmpeg 8.1.4, x264 0.164.3108+git31e19f9, LAME 3.100, zlib 1.4, libvpx 1.17.0, Opus 1.6.1.\n'
  grep -E '^(FFMPEG_CONFIGURATION|CC_IDENT)=' ffbuild/config.mak
} > "$PREFIX/BUILD-INFO.txt"
cd "$PREFIX"
for exe in bin/ffmpeg.exe bin/ffprobe.exe; do
  file "$exe" | grep -F 'PE32+ executable (console) x86-64' || fail "Wrong PE target for $exe"
  imports=$("$TOOLS/$LLVM/bin/llvm-objdump" -p "$exe" | awk '/DLL Name:/ {print tolower($3)}')
  [ -n "$imports" ] || fail "No import table in $exe"
  printf '%s imports\n%s\n' "$exe" "$imports" >> BUILD-INFO.txt
  for dll in $imports; do
    case "$dll" in
      kernel32.dll|shell32.dll|bcrypt.dll|api-ms-win-crt-*.dll|oleaut32.dll|ole32.dll|shlwapi.dll|user32.dll|gdi32.dll|avicap32.dll) ;;
      *) fail "Unexpected import $dll in $exe" ;;
    esac
  done
done
shasum -a 256 bin/ffmpeg.exe bin/ffprobe.exe BUILD-INFO.txt config-components.txt > SHA256SUMS
cat SHA256SUMS
