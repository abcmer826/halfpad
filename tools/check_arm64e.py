#!/usr/bin/env python3
"""Check the modern arm64e ABI used by the existing Xcode 16.4 iOS build.

The project's name "ABI v2" means the second-generation (iOS 14+) arm64e ABI.
Its userland Mach-O marker is 0x80000002: versioned, version field zero,
CPU_SUBTYPE_ARM64E=2. It does NOT mean a ptrauth version field of two.
This is a necessary metadata check, not proof of correct compiler codegen.
"""
import argparse
import struct
import sys
from pathlib import Path

CPU_ARM64 = 0x0100000C
MODERN_ARM64E = 0x80000002


def require(condition, message):
    if not condition:
        raise ValueError(message)


def macho_slices(data):
    require(len(data) >= 4, "truncated Mach-O magic")
    formats = {
        b"\xca\xfe\xba\xbe": (">", False),
        b"\xbe\xba\xfe\xca": ("<", False),
        b"\xca\xfe\xba\xbf": (">", True),
        b"\xbf\xba\xfe\xca": ("<", True),
    }
    if data[:4] not in formats:
        return [data]
    endian, wide = formats[data[:4]]
    require(len(data) >= 8, "truncated FAT header")
    count = struct.unpack_from(endian + "I", data, 4)[0]
    record_size = 32 if wide else 20
    require(0 < count <= 32 and 8 + count * record_size <= len(data),
            "invalid FAT architecture table")
    result = []
    occupied = []
    for index in range(count):
        entry = struct.unpack_from(endian + ("IIQQII" if wide else "IIIII"),
                                   data, 8 + index * record_size)
        cpu, subtype, offset, length = entry[:4]
        require(offset >= 8 + count * record_size and length >= 32 and
                offset + length <= len(data), "FAT slice is outside the file")
        require(all(offset + length <= start or offset >= end for start, end in occupied),
                "overlapping FAT slices")
        occupied.append((offset, offset + length))
        blob = data[offset:offset + length]
        require(blob[:4] == b"\xcf\xfa\xed\xfe", "expected little-endian Mach-O 64 slice")
        actual = struct.unpack_from("<II", blob, 4)
        require(actual == (cpu, subtype), "FAT and Mach-O CPU fields disagree")
        result.append(blob)
    return result


def inspect_thin(data, require_dylib=False, install_name_expected="FastLock.dylib"):
    require(len(data) >= 32 and data[:4] == b"\xcf\xfa\xed\xfe",
            "expected little-endian Mach-O 64")
    _, cpu, subtype, kind, commands, command_size, _, _ = struct.unpack_from("<8I", data)
    require(cpu == CPU_ARM64 and subtype == MODERN_ARM64E,
            f"expected modern arm64e 0x80000002, got CPU 0x{cpu:08x}, "
            f"subtype 0x{subtype:08x}; use the Xcode 16.4 compiler, never patch header bytes")
    valid_kind = kind == 6 if require_dylib else kind in (1, 2, 6, 8)
    if not valid_kind:
        expected = "MH_DYLIB (6)" if require_dylib else "MH_OBJECT (1), MH_EXECUTE (2), MH_DYLIB (6), or MH_BUNDLE (8)"
        raise ValueError(f"unexpected Mach-O filetype {kind} (0x{kind:08x}); expected {expected}")
    end = 32 + command_size
    require(end <= len(data) and commands <= command_size // 8,
            "invalid load command region")
    cursor = 32
    install_name = None
    dependencies = []
    platforms = []
    code_signature = False
    for _ in range(commands):
        require(cursor + 8 <= end, "truncated load command")
        command, size = struct.unpack_from("<II", data, cursor)
        require(size >= 8 and size % 8 == 0 and cursor + size <= end,
                "invalid load command size")
        if command in (0xD, 0xC, 0x80000018, 0x8000001F, 0x80000023):
            require(size >= 24, "truncated dylib command")
            string_offset = struct.unpack_from("<I", data, cursor + 8)[0]
            require(24 <= string_offset < size, "invalid dylib name offset")
            raw = data[cursor + string_offset:cursor + size]
            require(b"\0" in raw, "unterminated dylib name")
            name = raw.split(b"\0", 1)[0].decode("utf-8")
            if command == 0xD:
                require(install_name is None, "duplicate LC_ID_DYLIB")
                install_name = name
            else:
                dependencies.append(name)
        elif command == 0x32:  # LC_BUILD_VERSION
            require(size >= 24, "truncated LC_BUILD_VERSION")
            platforms.append(struct.unpack_from("<I", data, cursor + 8)[0])
        elif command == 0x25:  # LC_VERSION_MIN_IPHONEOS
            platforms.append(2)
        elif command == 0x1D:  # LC_CODE_SIGNATURE
            require(size >= 16, "truncated LC_CODE_SIGNATURE")
            data_offset, data_size = struct.unpack_from("<II", data, cursor + 8)
            require(data_size > 0 and data_offset + data_size <= len(data),
                    "invalid LC_CODE_SIGNATURE data range")
            code_signature = True
        cursor += size
    require(cursor == end, "load command count/size mismatch")
    if require_dylib:
        require(code_signature, "missing ad-hoc code signature (LC_CODE_SIGNATURE)")
        require(platforms == [2], "expected a single iOS device build platform")
        require(install_name == f"@loader_path/.jbroot/Library/MobileSubstrate/DynamicLibraries/{install_name_expected}",
                "unexpected RootHide dylib install name")
        for library in ("libsubstrate.dylib", "libroothide.dylib"):
            require("@loader_path/.jbroot/usr/lib/" + library in dependencies,
                    "missing RootHide dependency: " + library)
        require(all(name.startswith(("/usr/lib/", "/System/Library/", "@loader_path/.jbroot/"))
                    for name in dependencies), "unexpected non-system dependency path")
    return {"cpu_subtype": f"0x{subtype:08x}", "install_name": install_name,
            "dependencies": dependencies, "code_signature": code_signature}


def inspect_bytes(data, require_dylib=False, install_name_expected="FastLock.dylib"):
    slices = macho_slices(data)
    # This product deliberately ships arm64e only. Reject accidental arm64 builds.
    require(len(slices) == 1, "expected exactly one arm64e slice")
    return inspect_thin(slices[0], require_dylib, install_name_expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dylib", action="store_true", help="also check RootHide dependencies and iOS platform")
    parser.add_argument("--install-name", help="expected dylib basename for RootHide install-name validation")
    parser.add_argument("files", nargs="+", type=Path)
    arguments = parser.parse_args()
    expected = arguments.install_name or "FastLock.dylib"
    for path in arguments.files:
        try:
            result = inspect_bytes(path.read_bytes(), arguments.dylib, expected)
        except (OSError, ValueError, struct.error) as error:
            print(f"BLOCKED: {path}: {error}", file=sys.stderr)
            return 1
        print(f"PASS: {path}: arm64e ABI v2 (modern userland marker {result['cpu_subtype']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
