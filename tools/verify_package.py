#!/usr/bin/env python3
import io
import plistlib
import subprocess
import struct
import sys
import tarfile
from pathlib import PurePosixPath
from check_arm64e import inspect_bytes, require


def verify(package):
    architecture = subprocess.check_output(["dpkg-deb", "-f", package, "Architecture"], text=True).strip()
    require(architecture == "iphoneos-arm64e", "incorrect Debian architecture")
    version = subprocess.check_output(["dpkg-deb", "-f", package, "Version"], text=True).strip()
    require(version == "3.9.41-roothide2", "incorrect package version")
    depends = subprocess.check_output(["dpkg-deb", "-f", package, "Depends"], text=True).strip()
    require("firmware (>= 16.5)" in depends and "firmware (<< 16.7)" in depends,
            "firmware dependency must allow iOS 16.5 and 16.6")
    payload = subprocess.check_output(["dpkg-deb", "--fsys-tarfile", package])
    prefix = "Library/MobileSubstrate/DynamicLibraries/"
    expected = {prefix + "HalFiPadSB.dylib", prefix + "HalFiPadSB.plist",
                prefix + "HalFiPadUI.dylib", prefix + "HalFiPadUI.plist",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/HalFiPadPrefs",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/Resources/Info.plist",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/Resources/Root.plist",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/Preferences",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/Resources/defaults.plist",
                "Library/PreferenceBundles/HalFiPadPrefs.bundle/Resources/icon@2x.png",
                "Library/PreferenceLoader/Preferences/HalFiPadPrefs.plist"}
    found = {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            require(not path.is_absolute() and ".." not in path.parts, "unsafe archive path")
            require(member.uid == 0 and member.gid == 0, "payload must be root-owned")
            require(member.mode & 0o022 == 0, "group/world-writable payload")
            if member.isdir():
                continue
            name = path.as_posix().removeprefix("./")
            if member.issym() or member.islnk():
                require(name == "Library/PreferenceBundles/HalFiPadPrefs.bundle/Preferences",
                        "unexpected payload symlink: " + name)
                require(member.linkname == "Resources" or member.linkname == "./Resources",
                        "unexpected preference bundle symlink target")
                found[name] = True
                continue
            require(member.isfile(), "unexpected special payload")
            if name.endswith(".dylib"):
                dylib_name = path.name
                expected_install_name = "@loader_path/.jbroot/Library/MobileSubstrate/DynamicLibraries/" + dylib_name
                try:
                    result = inspect_bytes(archive.extractfile(member).read(), True, dylib_name)
                except (OSError, ValueError, struct.error) as exc:
                    raise ValueError(f"{name}: {exc}") from exc
                require(result["install_name"] == expected_install_name, "incorrect RootHide install name: " + name)
            elif name.endswith("/HalFiPadPrefs"):
                try:
                    result = inspect_bytes(archive.extractfile(member).read())
                    require(result["code_signature"], f"{name}: missing ad-hoc code signature (LC_CODE_SIGNATURE)")
                except (OSError, ValueError, struct.error) as exc:
                    raise ValueError(f"{name}: {exc}") from exc
            if name.endswith(".plist"):
                plist_data = archive.extractfile(member).read()
                if plist_data.lstrip().startswith(b"<?xml") or plist_data.startswith(b"bplist"):
                    plistlib.loads(plist_data)
                elif name.endswith("HalFiPadSB.plist"):
                    require(b'"com.apple.springboard"' in plist_data, "SpringBoard injection filter is missing")
                elif name.endswith("HalFiPadUI.plist"):
                    require(b'"com.apple.UIKit"' in plist_data, "UIKit injection filter is missing")
            found[name] = True
    missing = expected - set(found)
    require(not missing, "missing payload entries: " + ", ".join(sorted(missing)))
    require(not any(name.startswith("var/jb/") for name in found), "rootless /var/jb payload found in RootHide package")
    print("PASS: iphoneos-arm64e package, all Mach-O arm64e ABI v2, RootHide non-/var/jb payload, ownership, plists, required files")


if __name__ == "__main__":
    try:
        verify(sys.argv[1])
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        raise SystemExit("BLOCKED: " + str(exc))
