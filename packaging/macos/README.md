# Mac App Store package

Use the Mac App Store provisioning profile for
`com.jaredreabow.mediatovideo-converter`, a matching Apple Distribution signing
identity and a Mac installer signing identity. The installer takes the profile
and identities as arguments. Keep signing material outside Git.

Build natively using the app's minimum supported Python and Tk and a
redistributable FFmpeg build with VideoToolbox, AAC and concat. This build uses
VideoToolbox for H.264 on macOS. The packaged FFmpeg pair must not enable GPL or
nonfree components. Preserve the exact corresponding source and build flags.

```sh
python scripts/build_app.py --store-managed \
  --ffmpeg-bin /path/to/ffmpeg/bin \
  --ffmpeg-license /path/to/ffmpeg/COPYING.LGPLv2.1 \
  --output-dir dist/mac-store

python packaging/macos/package.py \
  --app 'dist/mac-store/Mediatovideo Converter.app' \
  --profile /path/to/store.provisionprofile \
  --icon packaging/macos/AppIcon.icns \
  --app-identity 'Apple Distribution: Publisher (TEAMID)' \
  --installer-identity '3rd Party Mac Developer Installer: Publisher (TEAMID)' \
  --build 1 --output dist/mac-store/Mediatovideo-Converter.pkg
```

The sandbox grants read-write access to files and folders selected in the UI.
The video tools inherit the static sandbox, so the app stages media in private
temporary storage before handing it to the tools. A large conversion needs
enough temporary storage for the input clips and generated video. Test both
picker workflows, including an external drive, and confirm that the installed
signed build handles cancellation and output collisions before uploading.

- [Apple sandbox file access](https://developer.apple.com/documentation/security/accessing-files-from-the-macos-app-sandbox)
- [Mac App Store provisioning profile](https://developer.apple.com/help/account/provisioning-profiles/create-an-app-store-provisioning-profile/)
