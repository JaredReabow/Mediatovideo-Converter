# Linux x64 paid distribution

`build_linux_package.py` builds the store-managed native Linux bundle through the
shared `scripts/build_app.py` and wraps it in an archive a paying customer can
install without administrator rights.

The helper owns everything in this folder. It does not change the application,
the native build, or the installer for other platforms.

## Paid storefront check

Use itch.io for the first paid checkout. Its official creator documentation
defines a **Paid** project as one where customers pay the minimum price or more
and receive ownership of the product, a unique download key and access to the
uploaded files (https://itch.io/docs/creators/pricing). itch.io handles payment
through PayPal or Stripe and never stores payment details itself. Sellers choose
an open revenue share from 0% to 100%, with 10% as the documented default, and
payment-processor fees are subtracted per transaction
(https://itch.io/docs/creators/payments).

The paid listing path for this archive is:

1. Upload the built `.tar.gz` to the project's Downloads.
2. Set the project pricing to **Paid** and choose the minimum price.
3. Keep the `.sha256` file beside the archive so buyers can verify the download.
4. Publish the project page. Paying buyers receive the download key and the
   archive from the project page.

The archive is the store-managed payload for that checkout. It does not
implement licence keys, accounts or invoicing, because itch.io owns the purchase
and ownership flow.

For compatibility only: Flathub permits apps that require payment under its
monetisation policy, but it needs a human-authored Flatpak manifest, and this
helper does not produce a Flatpak.

## Build requirements

1. Build on Linux x64. PyInstaller cannot cross-build this bundle from macOS or
   Windows, so this helper refuses to run anywhere else.
2. Use the same runtime the application accepts at startup: Python 3.14.8 or
   newer with a working Tk, and PyInstaller 6.22.3
   (`python -m pip install '.[build]'`).
3. Provide a folder containing FFmpeg and FFprobe 8.1.2 or newer, plus the
   provider's licence file. Paid distribution requires the licence file.
4. Build on the oldest Linux distribution you intend to support. The bundled
   interpreter and native libraries inherit that host's glibc baseline.
5. On a headless build host, run the self-test under `xvfb-run`.

## Build the package

```sh
xvfb-run -a python packaging/linux/build_linux_package.py \
  --ffmpeg-bin /opt/ffmpeg/bin \
  --ffmpeg-license /opt/ffmpeg/FFMPEG-LICENSE.txt \
  --project-license LicenseRef-Mediatovideo-Paid \
  --output-dir dist \
  --self-test
```

The helper always passes `--store-managed` to `build_app.py`. The resulting
bundle carries `_internal/STORE-MANAGED`, so the application disables in-app
repair and ignores video tools chosen from the machine. A damaged installation
is fixed by installing a fresh package.

`--check-only` validates the host, the tool folder and the licence, then prints
the exact build command without building.

Outputs:

- `dist/Mediatovideo Converter/` and `dist/Mediatovideo Converter.manifest.json`
  from the native build.
- `dist/Mediatovideo-Converter-<version>-linux-x64.tar.gz` with the installable
  payload.
- `dist/Mediatovideo-Converter-<version>-linux-x64.tar.gz.sha256` for buyer
  download verification.

## Verification performed by the helper

- Refuses non-Linux or non-x64 hosts, a missing tool pair, and a missing FFmpeg
  licence.
- Requires the built bundle executable and the store-managed marker.
- Runs `ldd` on the bundled executable and fails on unresolved libraries.
- With `--self-test`, runs the frozen executable with `PATH` cleared and checks
  the report is frozen, passes, and reports both video tools from inside the
  bundle.

Host-independent checks live in `tests/test_linux_packaging.py` and can run on
any Python 3.14+ machine.

## Payload and installer

The archive expands to one folder:

```
Mediatovideo-Converter-<version>-linux-x64/
  Mediatovideo Converter/          store-managed onedir bundle
  install.sh                       per-user installer
  README.txt                       buyer instructions
  NOTICE.txt                       paid-distribution and FFmpeg notice
  com.jaredreabow.mediatovideo-converter.desktop
  share/applications/              desktop entry copy
  share/icons/hicolor/scalable/apps/  application icon
  share/metainfo/                  AppStream metainfo
```

`./install.sh` installs into `$HOME/.local` by default, writes
`share/mediatovideo-converter`, a `bin/mediatovideo-converter` wrapper, the
desktop entry, icon and metainfo. `--prefix` changes the tree and
`--uninstall` removes it after checking the installer marker. `DESTDIR` stages
a root filesystem for distribution packages. Staged launchers point at the
final prefix. To stage a system tree, use `DESTDIR=/path/to/staging
./install.sh --prefix /usr` with `XDG_DATA_HOME` unset.

The installer prepares the replacement in a temporary directory beside the
existing application. It refuses to overwrite unmarked applications, symbolic
links or changed launcher files. If it reports a conflict, inspect the named
file and move it to a safe location before retrying.

## Licensing and redistribution

- The paid Linux application requires the owner's `LICENSE.txt` and
  `--project-license LicenseRef-Mediatovideo-Paid`. The purchase permits personal
  use and internal business use. It does not permit redistribution of the
  application. Third-party components retain the rights in their own licences.
- For Linux 0.5.0, ship the exact corresponding source kit
  `Mediatovideo-FFmpeg-8.1.4-linux-x64-source.tar.gz` and its SHA-256 file
  alongside the paid application. Keep the generated `FFMPEG-LICENSE.txt`
  inside the installed bundle. The earlier 0.4.3 kit lacks the extra libraries.
- See [the offline FFmpeg build instructions](ffmpeg/README.md). Copy
  `ffmpeg/build.sh`, `ffmpeg/notices.sh`, `ffmpeg/inputs.sha256` and that
  README into the source kit along with the listed inputs. Use its
  `work/prefix/bin` directory and generated notice file for the two FFmpeg
  options above. The new toolchain adds MP3, WebM, Opus, Vorbis, PNG and APNG.
- Only the AppStream metadata in this folder is offered under `CC0-1.0`.
