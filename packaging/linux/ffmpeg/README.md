# FFmpeg and FFprobe 8.1.4-mediatovideo.2 for Linux x86_64

This source kit rebuilds the two standalone video tools. It contains the
original FFmpeg archive, the Ubuntu library sources and packaging changes, the
matching x86_64 development packages and their licences. The paid application
is separate. Its licence leaves the rights in these components intact.

## Offline build

Use an Ubuntu 24.04 x86_64 build environment with Bash, GNU coreutils,
build-essential, pkg-config, NASM, dpkg, xz-utils, GnuPG and gpgv. Extract
the source archive in a fresh directory whose full path has no spaces. In the
extracted directory, run

```sh
sha256sum -c inputs.sha256
JOBS=3 bash build.sh
bash notices.sh > FFMPEG-LICENSE.txt
cd work/prefix/bin
sha256sum -c ../../SHA256SUMS
./ffmpeg -version
./ffprobe -version
```

The build runs without network access or administrator rights. It checks
the inputs and release signatures, unpacks the development packages under
`work/deps` and links their static libraries into FFmpeg and FFprobe.
The script checks that the system codec libraries are not needed at runtime.
The binaries still depend on Ubuntu's base system libraries. Rebuild in a
fresh directory for different inputs. The build path and compiler can change
the resulting binary hashes.

## Inputs and provenance

The upstream FFmpeg release key is
`FCF9 86EA 15E6 E293 A564 4F10 B432 2F04 D676 58D8`. The release
source is [FFmpeg 8.1.4](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz).
The release is unmodified. The suffix and codec selection are configure
options in `build.sh`.

Ubuntu's Noble and Noble Updates release files, binary indexes and source
indexes accompany the kit. The pinned hashes in `inputs.sha256` correspond
to inputs verified before packaging. Compare the Ubuntu keyring with the
trusted one on your distribution before relying on a downloaded kit.
The release signing key used here is
`F6EC B376 2474 EDA9 D21B 7022 8719 20D1 991B C93C`.

| Library | Ubuntu source version | Function |
| --- | --- | --- |
| x264 | 2:0.164.3108+git31e19f9-1 | H.264 |
| lame | 3.100-6build1 | MP3 |
| libvpx | 1.14.0-1ubuntu2.3 | WebM VP9 |
| opus | 1.4-1build1 | Opus |
| libvorbis | 1.3.7-1build3 | Vorbis |
| libogg | 1.3.5-3build1 | Ogg support |
| zlib | 1:1.3.dfsg-3.1ubuntu2.3 | PNG and APNG |

Each dependency has a source descriptor, upstream source and Debian packaging
archive. To inspect or modify an Ubuntu library, use `dpkg-source -x` on its
`.dsc` file and read the resulting `debian/rules` and `debian/control`.
The earlier x264 kit used short names. Restore the two archive names first
when extracting that source package.

```sh
cp x264.orig.tar.gz x264_0.164.3108+git31e19f9.orig.tar.gz
cp x264.debian.tar.xz x264_0.164.3108+git31e19f9-1.debian.tar.xz
dpkg-source -x x264.dsc
```

To relink after changing a dependency, rebuild its development package in a
separate Ubuntu build environment with its build dependencies installed
(`dpkg-buildpackage -b -uc -us`). Replace the corresponding development
archive in a working copy of this kit, update that file's entry in
`inputs.sha256` with the new SHA-256, and rerun the offline build with a
fresh `WORK` directory. Retain the original manifest for comparison.
