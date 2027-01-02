# Windows 0.5.1 QA runtime evidence

**Evidence only. This is not a final notice compilation, a complete component
inventory, or a conclusion that redistribution is permitted.** The observations
below describe the separate QA package identified by SHA-256
`9f05ce68f52a8af62c56b47af0e4a7a21c693b434d9ed68d1ba0bca1d202d4e6`, as
recorded in the QA runtime inventory. They do not establish the contents of a
future production MSIX or the expired 0.5.0 package. A production build must be
inventoried and matched independently.

## Observations and limits

The QA runtime reports Python `3.14.8`, PyInstaller `6.22.3`, OpenSSL
`3.5.9`, Tcl and Tk patch levels `9.0.4`, and Python zlib
`1.3.1.zlib-ng`. Both Tcl/Tk DLLs report the Windows PE file version `9.0.2.4`;
that field must not be substituted for the observed Tcl/Tk patch level. The
separate `zlib1.dll` reports PE file version `1.3.2.0`. Python's zlib-ng and
this separate zlib DLL are distinct attribution subjects; the reported
zlib-compatible version is not an assertion that zlib-ng itself is version
1.3.1.

The QA inventory records the packaged hashes. Independently hashing the listed
CPython dependency bundle binaries produced these matches:

| QA payload | SHA-256 | Pinned upstream binary |
|---|---|---|
| `_internal/tcl90.dll` | `a1fb45f963b05cb083a97df1449c2023b484eb921d40a463da7501b0f60e0f70` | [Tcl binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/bin/tcl90.dll) |
| `_internal/tcl9tk90.dll` | `31f625c52e65d29d126e710ed8bab2ec964cb770e4fc59bc329dfff02cb6ddcf` | [Tk binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/bin/tcl9tk90.dll) |
| `_internal/libtommath.dll` | `2d760fefb452665b6af8c8d9d29f3a8378f10fc0847cdd9938ea0cb5edf1d573` | [Tcl dependency binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/bin/libtommath.dll) |
| `_internal/zlib1.dll` | `f07195206534ebb1fe75093d4ec6c54a7a9227281b0c09d2113465b71da9e900` | [Tcl dependency binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/bin/zlib1.dll) |
| `_internal/libffi-8.dll` | `eff52743773eb550fcc6ce3efc37c85724502233b6b002a35496d828bd7b280a` | [libffi 3.4.4 binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/94cb9a1c7feb608adf2b9f8fe2dbd6925ffbf90d/amd64/libffi-8.dll) |
| `_internal/libcrypto-3.dll` | `75495fe0e079ab00d49be740d3c710a0b94e3f74f9648cb7cc9f768fc7f52319` | [OpenSSL 3.5.9 binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/ddb46a415b4995440723183e644f8d2c346567a2/amd64/libcrypto-3.dll) |
| `_internal/libssl-3.dll` | `8957182a9c385bfd9f3f790921de2ddc614cf91f99edbed4e9e5446a46504e32` | [OpenSSL 3.5.9 binary bundle](https://raw.githubusercontent.com/python/cpython-bin-deps/ddb46a415b4995440723183e644f8d2c346567a2/amd64/libssl-3.dll) |

The pinned Tcl/Tk binary-bundle commit says it imports a Tcl/Tk 9.0.4 build.
Its `libtommath.dll` and `zlib1.dll` also have the same respective Git blob
IDs as the prebuilt binaries in [the Tcl 9.0.4 source dependency](https://github.com/python/cpython-source-deps/tree/53c758cbf2cc178b359abc03fdd912c5e66ed74f).
That tree's `compat/zlib/zlib.h` defines `ZLIB_VERSION` as `1.3.2`. Its
libtommath header identifies `SPDX-License-Identifier: Unlicense`; the exact
libtommath release number has not been established. The source history begins
with a 1.3.0 entry, but that alone does not prove the binary's release version.

CPython's tagged [Windows build properties](https://github.com/python/cpython/blob/v3.14.8/PCbuild/python.props)
select zlib-ng 2.2.4 by default. Together with the QA zlib-ng runtime string,
this supports the pinned source as an attribution candidate, but is not a
byte-for-byte comparison of statically linked zlib-ng code. Record the relevant
build and linkage evidence before presenting the attribution as exhaustive.

## Version-matched notice sources

These are SHA-256 hashes of the exact upstream notice-file bytes, not hashes of
the resulting combined notice document. Tcl/Tk licenses are from the
byte-matched CPython Windows binary bundle; the other source scope is shown.

| Scope | Pinned source | SHA-256 |
|---|---|---|
| Python 3.14.8 | [CPython LICENSE](https://raw.githubusercontent.com/python/cpython/v3.14.8/LICENSE) | `b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231` |
| PyInstaller 6.22.3 and bootloader exception | [PyInstaller COPYING.txt](https://raw.githubusercontent.com/pyinstaller/pyinstaller/v6.22.3/COPYING.txt) | `0598064c7d2718e38d7914a7d08343b2fa008e3bea9ebba2aa7a6ffa5900dd64` |
| Tcl binary bundle | [tcllicense.terms](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/tcllicense.terms) | `41613eabfc08921a7da9c4bfd7f3ce5d5406f55214b253d89f392ed86eebeb8f` |
| Tk binary bundle | [tklicense.terms](https://raw.githubusercontent.com/python/cpython-bin-deps/907f3f4de820cb74fc8fb4431a39beae4c690915/amd64/tklicense.terms) | `0d1e4405f6273f091732764ed89b57066be63ce64869be6c71ea337dc4f2f9b5` |
| OpenSSL 3.5.9 binary bundle | [LICENSE.txt](https://raw.githubusercontent.com/python/cpython-bin-deps/ddb46a415b4995440723183e644f8d2c346567a2/amd64/LICENSE.txt) | `ed72ce2b51ee58f117e5a021e2e04af158857f40269fbc03491f0b2a99dbcc96` |
| libffi 3.4.4 binary bundle | [LICENSE](https://raw.githubusercontent.com/python/cpython-bin-deps/94cb9a1c7feb608adf2b9f8fe2dbd6925ffbf90d/LICENSE) | `2c9c2acb9743e6b007b91350475308aee44691d96aa20eacef8e199988c8c388` |
| libtommath bundled with Tcl source | [LICENSE](https://raw.githubusercontent.com/python/cpython-source-deps/53c758cbf2cc178b359abc03fdd912c5e66ed74f/libtommath/LICENSE) | `2fa64b163659f41965c9815882a8296d3d03ff546b76153e11445f9bdecf955a` |
| zlib bundled with Tcl source | [LICENSE](https://raw.githubusercontent.com/python/cpython-source-deps/53c758cbf2cc178b359abc03fdd912c5e66ed74f/compat/zlib/LICENSE) | `e32ff4e00d9d94930537635291da39e7e612703334bf6fde8c7f1686fe8a45a2` |
| zlib-ng 2.2.4 source input | [LICENSE.md](https://raw.githubusercontent.com/python/cpython-source-deps/a502e047655c31db29601def76ad6539acacf43d/LICENSE.md) | `6c9f0d975b41afaa34d22f55bb8986ce69e5cb7ad327cb2b28820cd425edf5ee` |

The tagged [CPython third-party license compilation](https://raw.githubusercontent.com/python/cpython/v3.14.8/Doc/license.rst)
has SHA-256 `cd6f471c0bfdb099efefc25ddff9b3df8bf62e10428987f1f05e6f2f9e35d563`.
It is a useful additional source for mapping, not proof that all its entries
are packaged or that it covers every packaged dependency.

## Unresolved Microsoft and static-link questions

The QA inventory includes `ucrtbase.dll` file version `10.0.26100.1742` and
43 `api-ms-win-*` DLLs (29 core and 14 CRT) with no matching origin labels.
The later SDK comparison searched x64 UCRT directories labelled
`sdk-ucrt-10-0-26100-0` and `sdk-ucrt-unversioned`; none matched these 44
files by both name and SHA-256.
`VCRUNTIME140.dll` and `VCRUNTIME140_1.dll` report version `14.51.36247.0` and
match the QA Python-installation label; this does not independently establish
the applicable Microsoft redistributable origin or grant. Establish the exact
source and signatures of all these files, the relevant SDK or Visual Studio
product and version, and the applicable license terms and REDIST list for each
file before making a redistribution conclusion.

Microsoft documents [UCRT deployment](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170)
and separately states that [Visual C++ redistribution](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170)
is subject to applicable license terms. The [Visual Studio 2026 distributable-code list](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution)
is product-specific; it does not by itself establish the source or rights for
the QA DLLs.

Finish mapping the actual production payload, Python extensions, statically
linked components, compiler runtimes, and FFmpeg and its own source/license
obligations. Versions in defaults or dependency source trees are not alone
proof of every component compiled into the shipped binaries. Obtain and review
matching notices and obligations, then compare the production inventory with
the QA evidence before any release decision.
