# Paid distribution for Mediatovideo Converter

Prepare version 0.4.3 as a one-time purchase near AUD 2. Use the exact price
when offered or the closest available Australian tier. Record the actual
Australian checkout price and the storefront's equivalent prices before release.

| Platform | Package | Checkout |
| --- | --- | --- |
| macOS | Sandboxed, signed Mac App Store installer package | Mac App Store |
| Windows x64 | MSIX with the reserved product identity | Microsoft Store |
| Linux x64 | Native tar.gz with user-local installer and checksum | itch.io paid download |

App Store Connect can generate equivalent prices from an Australian base
territory and requires an active Paid Apps Agreement. Partner Center supports a
base tier and market overrides. For Linux, configure a required purchase, choose
AUD if the selected itch.io payment mode offers it, or set the equivalent USD
amount after checking the conversion at launch.

- [Apple app pricing](https://developer.apple.com/help/app-store-connect/manage-app-pricing/set-a-price)
- [Microsoft MSIX pricing](https://learn.microsoft.com/windows/apps/publish/publish-your-app/msix/price-and-availability)
- [itch.io minimum prices](https://itch.io/docs/creators/pricing)
- [itch.io payment modes and currencies](https://itch.io/docs/creators/payments)

## Listing draft

**Mediatovideo Converter**

Combine camera .media clips into MKV or MP4 videos.

Select a camera export folder, scan its clips, and combine them
by date or camera folder. Choose lossless MKV stream copy or H.264/AAC MP4 for
wider playback compatibility. You can also convert individual MKV recordings to
MP4. Conversion runs locally with progress and cancellation.

**Support URL:** https://github.com/JaredReabow/Mediatovideo-Converter/issues/new

**Privacy policy:** https://github.com/JaredReabow/Mediatovideo-Converter/blob/codex/store-distribution/docs/PRIVACY.md

Use screenshots from the final packaged interfaces with synthetic camera clips.
The Store-managed build includes its video tools and leaves installation and
updates to the distribution channel. Review the final package's network,
file-access and diagnostic behaviour before completing the storefront privacy
questionnaires.

## Release qualification

Confirm the paid end-user terms and project redistribution rights before uploading. Keep the exact
corresponding FFmpeg and dependency source, configure flags, build provenance,
licence texts and attribution with the release. A stock FFmpeg tarball link
alone does not account for the provider's patches and linked libraries.

- [FFmpeg licensing checklist](https://ffmpeg.org/legal.html)

Run the project test harness, then exercise the final install on each platform
with bundled tools and synthetic media. On macOS choose input and output
through the picker outside the app container. On Windows verify MSIX install,
launch and Defender status. On Linux exercise desktop launch and both
conversion paths on the stated baseline. Record package hashes and actual
checkout prices.
