# Mediatovideo Converter tracker

## Done

- Camera folder scanning, grouping, MKV and MP4 output, standalone MKV conversion, progress and cancellation.
- Bundled runtime and video tools on macOS and Windows. Offline recovery for supported standalone bundles.
- Store-managed packaging and distribution metadata.

- Direct file and batch export, resizing, mute, per-source trim and preview.
- Audio extraction, looping animations, still frames and compatible format lists.
- Setup guide, destination checks and responsive help site.

## Store release in progress

- [ ] Inventory runtime dependencies and corresponding notices for the actual Windows, Linux and submitted Mac packages.
- [ ] Verify and wire version-matched runtime notices into each affected release pipeline, build and test 0.5.1, then submit store updates.
- [ ] Verify the public Mac listing and add it to the website when Apple approves the queued 0.5.0 build.

- [ ] Confirm distribution rights and preserve exact corresponding source and notices for the packaged third-party binaries.
- [ ] Verify the Mac App Store sandbox build on macOS with the approved Tk runtime and the app's own provisioning profile.
- [ ] Package, install, scan and exercise the Windows MSIX on a clean Windows system.
- [x] Build and exercise the native Linux archive on its declared x64 baseline.
- [x] Publish the paid Linux build and verify the public page and guest checkout.
- [x] Verify the Australian prices for Apple and Microsoft and the US dollar price on itch.io.
- [x] Submit macOS 0.5.0 build 3 and Windows 0.5.0.0 x64 for store review.
- [x] Confirm public Windows availability and pricing on the Microsoft Store.
- [ ] Confirm public Mac App Store availability after review.
- [ ] Validate storefront-origin installs after approval.
