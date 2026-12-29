# Offline FFmpeg 9.1 for Apple silicon

These scripts build separate FFmpeg and FFprobe executables for macOS 13.0
and later. They link the codec libraries statically and use macOS for
AudioToolbox, VideoToolbox and zlib. GPL, nonfree components, automatic
library discovery and networking are disabled. The scripts do not sign
the executables or install software globally.

## Rebuild from the corresponding source archive

Extract the archive and run these commands in its top-level directory on
an Apple silicon Mac with the Xcode command line tools and pkg-config.
Choose a fresh local build path without spaces. Each build uses up to
five make jobs. No network access is needed.

```sh
work=$(mktemp -d /private/tmp/ffmpeg-arm64.XXXXXX)
./build.sh "$work"
./verify.sh "$work"
```

The binaries are in `$work/bin`, the combined licenses in `$work/NOTICE.txt`
and the configure and make output in `$work/logs`. Verification requires
access to the macOS VideoToolbox compression service. It checks the Mach-O
architecture, deployment target, linked libraries, license and build flags,
then encodes and decodes generated media through inherited file descriptors.

All six upstream archives are unmodified. The compiler flags for Vorbis
omit an obsolete Darwin linker option. To rebuild with your modifications,
edit an extracted tree in `$work/src` and rerun its make commands from
`build.sh`. After changing a codec library, reinstall it into the private
prefix and relink FFmpeg and FFprobe. Keep modified builds separate from
the original release archive.

## Prepare a release from the repository

Run these commands from the root of a clean project checkout. First put
the six named release archives, the FFmpeg signature and the release key
in `build/mac-tools/sources`. The scripts verify every source archive
against `sources.sha256` before extraction. The extra signature files
permit independent verification of the FFmpeg release with GnuPG.

```sh
packaging/macos/ffmpeg/build.sh build/mac-tools
packaging/macos/ffmpeg/verify.sh build/mac-tools
packaging/macos/ffmpeg/archive.sh build/mac-tools
```

Ship the tools with `NOTICE.txt` and make the corresponding
`ffmpeg-9.1-macos-arm64-source.tar.gz` available with the binary release.
The archive includes the upstream source releases, their original licenses,
the build and verification scripts, notices and the checksum manifest.

## Upstream sources

- [FFmpeg 9.1](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz), [signature](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz.asc) and [release key](https://ffmpeg.org/ffmpeg-devel.asc) saved as `ffmpeg-release-key.asc`. The verified signing fingerprint is `FCF986EA15E6E293A5644F10B4322F04D67658D8`.
- [LAME 4.1](https://downloads.sourceforge.net/project/lame/lame/4.1/lame-4.1.tar.gz)
- [Ogg 1.3.6](https://downloads.xiph.org/releases/ogg/libogg-1.3.6.tar.xz)
- [Vorbis 1.3.7](https://downloads.xiph.org/releases/vorbis/libvorbis-1.3.7.tar.xz)
- [libvpx 1.17.0](https://github.com/webmproject/libvpx/archive/refs/tags/v1.17.0.tar.gz) saved as `libvpx-1.17.0.tar.gz`
- [Opus 1.6.1](https://downloads.xiph.org/releases/opus/opus-1.6.1.tar.gz)

The Ogg and Vorbis pins are from the [Ogg releases](https://github.com/xiph/ogg/releases) and [Vorbis releases](https://github.com/xiph/vorbis/releases).
The remaining codec digests were checked against the stable source entries
for [LAME](https://formulae.brew.sh/api/formula/lame.json),
[libvpx](https://formulae.brew.sh/api/formula/libvpx.json) and
[Opus](https://formulae.brew.sh/api/formula/opus.json) when these releases
were selected. The manifest preserves those digests as new versions appear.
