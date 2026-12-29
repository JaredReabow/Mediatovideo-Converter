# Windows x64 FFmpeg tools for Mediatovideo Converter 0.5.0

The standalone ZIP contains unsigned `bin/ffmpeg.exe` and `bin/ffprobe.exe`,
their hashes, configuration, component inventory and notices. The paired
`windows-x64-ffmpeg-8.1.4-static-corresponding-source.tar.xz` contains the
six unmodified upstream source archives, input checksums, scripts and notices.
Distribute the two together. Neither contains the app or the compiler.

The build keeps FFmpeg's native codecs and filters. It adds H.264 via x264,
MP3 via LAME, VP9 and Opus for WebM, and zlib for PNG and APNG. It also
includes DirectShow, desktop capture, lavfi, PPM preview output, GIF and
seekable standard input via `-protocol_whitelist fd -i fd:`. FFmpeg networking
and the residual Pro-MPEG wrapper are disabled. The tools still support local
files. The calling application selects the input protocol and file handle.

## Rebuild from the corresponding source archive

Use macOS with Xcode command-line tools, Bash, GNU Make, pkg-config and the
utilities tar, zip, unzip and shasum. Extract the source archive into a new
directory without spaces. Run these commands from the extracted root. Place
these two **compiler archives** into `toolchain/` under the indicated names
before running the commands. The build scripts make no downloads.

- [llvm-mingw UCRT 20261215](https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/llvm-mingw-20261215-ucrt-macos-universal.tar.xz) as `llvm-mingw.tar.xz`
- [NASM 2.16.03](https://www.nasm.us/pub/nasm/releasebuilds/2.16.03/macosx/nasm-2.16.03-macosx.zip) as `nasm.zip`

```sh
export MEDIATOVIDEO_FFMPEG_BUILD="$PWD"
(cd toolchain && shasum -a 256 -c ../build/toolchain.sha256 &&
 tar -xf llvm-mingw.tar.xz && unzip -q nasm.zip)
JOBS=6 ./build/build_x64_ffmpeg.sh
./build/package_release.sh
```

Choose one to six jobs. Use a fresh build directory so old objects cannot
enter the release. The compiler embeds build paths and timestamps. File hashes
identify a specific build.

## Prepare from this repository instead

Set `MEDIATOVIDEO_PREVIOUS_FFMPEG_RELEASE` to the previous Windows release
tree containing the FFmpeg and x264 sources, toolchain archives and extracted
compilers. Set `MEDIATOVIDEO_EXTRA_SOURCES` to a directory containing the
remaining sources below. The inputs must match `sources.sha256`.

- [FFmpeg 8.1.4](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz) with the release key and signature.
- x264 0.164.3108+git31e19f9 from the Ubuntu package in `x264-Sources.stanza.txt`.
  The Debian patch set is preserved separately and unused.
- [LAME 3.100](https://deb.debian.org/debian/pool/main/l/lame/lame_3.100.orig.tar.gz)
  and [the Debian checksum record](https://deb.debian.org/debian/pool/main/l/lame/lame_3.100-6.dsc).
- [zlib 1.4](https://zlib.net/zlib-1.4.tar.gz).
- [libvpx 1.17.0](https://github.com/webmproject/libvpx/archive/refs/tags/v1.17.0.tar.gz) saved as `libvpx-1.17.0.tar.gz`.
- [Opus 1.6.1](https://ftp.osuosl.org/pub/xiph/releases/opus/opus-1.6.1.tar.gz).

```sh
./packaging/windows/ffmpeg/prepare_inputs.sh
JOBS=6 ./packaging/windows/ffmpeg/build_x64_ffmpeg.sh
./packaging/windows/ffmpeg/package_release.sh
python3 -m unittest discover -s packaging/windows/tests -p test_ffmpeg_build.py -v
```

The default root is `build/windows-ffmpeg-v2`. The pair is installed under
`out/ffmpeg-8.1.4-x64-static/bin/` and the two archives under `dist/`.
Verification checks both generated configuration headers, the PE architecture,
the DLL imports and archive contents. Run the actual programs on Windows to
verify decoding, encoding and preview behaviour. See NOTICE.txt for licences.

For an isolated Windows smoke test with Python 3.10 or later, run
`python smoke_windows.py path/to/bin` from the script directory. The script
creates synthetic media in a temporary directory and confirms H.264/AAC,
MP3, VP9/Opus, actual seekable stdin probing and PPM/PNG previews. It requires
no camera, network connection or personal media.
