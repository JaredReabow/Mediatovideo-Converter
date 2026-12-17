"""Sign a Store-managed PyInstaller bundle and make a Mac App Store package."""

import argparse
import hashlib
import json
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path

ENTITLEMENTS = Path(__file__).resolve().parent
MACH_O_MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
    b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",
}


def macos_run(*arguments: str | Path, capture: bool = False) -> bytes:
    """Run an Apple tool using explicit arguments and return captured stdout."""
    completed = subprocess.run(arguments, check=True, capture_output=capture)
    return completed.stdout or b""


def macos_mach_o(path: Path) -> bool:
    """Recognise bundled native code without following framework symlinks."""
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(4) in MACH_O_MAGICS


def macos_sign(path: Path, identity: str, entitlements: Path | None = None) -> None:
    """Sign one code object after its children have been signed."""
    arguments = ["/usr/bin/codesign", "--force", "--timestamp", "--sign", identity]
    if entitlements:
        arguments += ["--entitlements", str(entitlements)]
    macos_run(*arguments, path)


def macos_package(args: argparse.Namespace) -> None:
    """Prepare, verify and package a temporary copy of the supplied app."""
    source = args.app.resolve()
    contents = source / "Contents"
    manifest = json.loads((contents / "Resources/BUILD-MANIFEST.json").read_text())
    if manifest.get("distribution") != "store" or not (contents / "Frameworks/STORE-MANAGED").is_file():
        raise ValueError("Build the source app with scripts/build_app.py --store-managed.")
    profile = plistlib.loads(macos_run(
        "/usr/bin/security", "cms", "-D", "-i", args.profile, capture=True,
    ))
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    bundle_id = info["CFBundleIdentifier"]
    profile_entitlements = profile.get("Entitlements", {})
    application_id = (
        profile_entitlements.get("com.apple.application-identifier")
        or profile_entitlements.get("application-identifier", "")
    )
    team_id, _, profile_bundle_id = application_id.partition(".")
    if not team_id or profile_bundle_id != bundle_id:
        raise ValueError(f"An App Store profile for {bundle_id} is required.")
    if profile.get("ProvisionedDevices") or profile_entitlements.get("get-task-allow"):
        raise ValueError("Use an App Store distribution profile.")
    output = args.output.resolve()
    if output.exists() or output.suffix.lower() != ".pkg":
        raise ValueError("Specify a new .pkg output path.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mediatovideo-store-") as temporary:
        working = Path(temporary)
        bundle = working / source.name
        macos_run("/usr/bin/ditto", "--noqtn", source, bundle)
        contents = bundle / "Contents"
        shutil.copyfile(args.profile, contents / "embedded.provisionprofile")
        shutil.copyfile(args.icon, contents / "Resources/AppIcon.icns")
        info.update(
            CFBundleIconFile="AppIcon.icns",
            CFBundleShortVersionString=manifest["application"]["version"],
            CFBundleVersion=args.build,
            LSApplicationCategoryType="public.app-category.video",
            LSMinimumSystemVersion="13.0",
        )
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))

        entitlements = plistlib.loads((ENTITLEMENTS / "AppStore.entitlements").read_bytes())
        entitlements["com.apple.application-identifier"] = application_id
        entitlements["com.apple.developer.team-identifier"] = team_id
        app_entitlements = working / "AppStore.entitlements"
        app_entitlements.write_bytes(plistlib.dumps(entitlements))
        frameworks = contents / "Frameworks"
        tools = frameworks / "video_tools"
        video_tools = {(tools / name).resolve() for name in ("ffmpeg", "ffprobe")}
        if any(not macos_mach_o(tool) for tool in video_tools):
            raise ValueError("The app must contain native FFmpeg and FFprobe executables.")
        # Signing containers last seals the signatures of their native components.
        for candidate in sorted(frameworks.rglob("*"), key=lambda path: -len(path.parts)):
            if macos_mach_o(candidate):
                inherited = (
                    ENTITLEMENTS / "VideoTool.entitlements" if candidate.resolve() in video_tools else None
                )
                macos_sign(candidate, args.app_identity, inherited)
            elif not candidate.is_symlink() and candidate.is_dir() and candidate.suffix == ".framework":
                macos_sign(candidate, args.app_identity)
        for name in ("ffmpeg", "ffprobe"):
            tool = tools / name
            embedded = plistlib.loads(macos_run(
                "/usr/bin/codesign", "-d", "--xml", "--entitlements", "-", tool, capture=True
            ))
            if embedded != {"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}:
                raise ValueError(f"Unexpected sandbox entitlements on {name}.")
            with tool.open("rb") as stream:
                manifest["hashes"][name] = hashlib.file_digest(stream, "sha256").hexdigest()
        (contents / "Resources/BUILD-MANIFEST.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        # Apple rejects quarantine metadata copied from downloaded inputs.
        attributes = macos_run("/usr/bin/xattr", "-rs", bundle, capture=True)
        if b"com.apple.quarantine" in attributes:
            macos_run("/usr/bin/xattr", "-drs", "com.apple.quarantine", bundle)
        if b"com.apple.quarantine" in macos_run("/usr/bin/xattr", "-rs", bundle, capture=True):
            raise ValueError("Could not clear quarantine metadata from the package staging copy.")
        macos_sign(bundle, args.app_identity, app_entitlements)
        macos_run("/usr/bin/codesign", "--verify", "--strict", "--deep", bundle)
        macos_run("/usr/bin/productbuild", "--component", bundle, "/Applications",
                  "--sign", args.installer_identity, output)
        macos_run("/usr/sbin/pkgutil", "--check-signature", output)


def macos_main() -> None:
    """Parse signing inputs without storing certificates or profile details."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--icon", type=Path, required=True)
    parser.add_argument("--app-identity", required=True)
    parser.add_argument("--installer-identity", required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        macos_package(args)
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Mac App Store package failed: {error}\n")


if __name__ == "__main__":
    macos_main()
