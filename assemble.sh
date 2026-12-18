#!/bin/bash
# 手工组装 RootHide deb：Theos 只负责编译，这里精确控制 payload 路径。
set -u

ROOT="$(pwd)"
STAGE="$ROOT/final_stage"
DLIB_DIR="$STAGE/Library/MobileSubstrate/DynamicLibraries"
BUNDLE_DIR="$STAGE/Library/PreferenceBundles"
LOADER_DIR="$STAGE/Library/PreferenceLoader/Preferences"

rm -rf "$STAGE"
mkdir -p "$DLIB_DIR" "$BUNDLE_DIR" "$LOADER_DIR" "$STAGE/DEBIAN"

check_arm64e_v2 () {
  local f="$1" label="$2"
  if [[ "$label" == *.dylib ]]; then
    local name="${label%.dylib}.dylib"
    python3 "$ROOT/tools/check_arm64e.py" --dylib --install-name "$name" "$f" || { echo "::error::$label is not modern arm64e ABI v2 with RootHide linkage"; exit 1; }
  else
    python3 "$ROOT/tools/check_arm64e.py" "$f" || { echo "::error::$label is not modern arm64e ABI v2"; exit 1; }
  fi
}

check_arch () {
  local f="$1" label="$2"
  echo "=== $label 架构 ==="
  lipo -info "$f" 2>&1 | while IFS= read -r line; do echo "::notice::[ARCH] $line"; done
  if ! lipo -info "$f" 2>/dev/null | grep -q "arm64e"; then
    echo "::error::$label missing arm64e slice — A14 SpringBoard/设置 不会加载。"
    exit 1
  fi
}

# 1) 两个 tweak
for T in HalFiPadSB HalFiPadUI; do
  DYLIB="$ROOT/.theos/obj/arm64e/$T.dylib"
  if [ ! -f "$DYLIB" ]; then DYLIB="$ROOT/.theos/obj/debug/$T.dylib"; fi
  if [ ! -f "$DYLIB" ]; then echo "::error::missing dylib in .theos/obj/arm64e or .theos/obj/debug: $T.dylib"; exit 1; fi
  check_arch "$DYLIB" "$T.dylib"
  cp "$DYLIB" "$DLIB_DIR/" || exit 1
  cp "$ROOT/$T.plist" "$DLIB_DIR/" || exit 1
done

# 2) 设置面板 bundle
BUNDLE="$ROOT/.theos/obj/arm64e/HalFiPadPrefs.bundle"
if [ ! -d "$BUNDLE" ]; then BUNDLE="$ROOT/.theos/obj/debug/HalFiPadPrefs.bundle"; fi
if [ ! -d "$BUNDLE" ]; then BUNDLE="$ROOT/.theos/obj/HalFiPadPrefs.bundle"; fi
if [ ! -d "$BUNDLE" ]; then echo "::error::missing HalFiPadPrefs.bundle in .theos/obj/arm64e, debug, or root"; exit 1; fi
echo "=== Preference bundle source layout ==="
find "$BUNDLE" -maxdepth 4 -print
EXE="$BUNDLE/HalFiPadPrefs"
if [ ! -f "$EXE" ]; then echo "::error::missing bundle executable: $EXE"; exit 1; fi
check_arch "$EXE" "HalFiPadPrefs.bundle"
check_arm64e_v2 "$EXE" "HalFiPadPrefs.bundle"
cp -R "$BUNDLE" "$BUNDLE_DIR/" || exit 1
# Theos' bundle output on the pinned toolchain contains the executable but omits
# this project's separately kept Resources directory; copy it into the installed bundle.
mkdir -p "$BUNDLE_DIR/HalFiPadPrefs.bundle/Resources"
cp -R "$ROOT/HalFiPadPrefs/Resources/." "$BUNDLE_DIR/HalFiPadPrefs.bundle/Resources/" || exit 1
for resource in Info.plist Root.plist defaults.plist icon@2x.png; do
  cp "$ROOT/HalFiPadPrefs/Resources/$resource" "$BUNDLE_DIR/HalFiPadPrefs.bundle/$resource" || exit 1
done
ln -sfn Resources "$BUNDLE_DIR/HalFiPadPrefs.bundle/Preferences"
# Xcode/Theos may stage the debug-symbol bundle beside the preference executable;
# it is not runtime content and must not be included in the installable payload.
rm -rf "$BUNDLE_DIR/HalFiPadPrefs.bundle/HalFiPadPrefs.dSYM"

# 3) Sign every executable payload. Theos signs tweaks, but bundle.mk may leave
# the preference-bundle executable unsigned; iOS Settings rejects it without a cdhash.
command -v ldid >/dev/null 2>&1 || { echo "::error::ldid is required to ad-hoc sign payloads"; exit 1; }
for SIGNED in "$DLIB_DIR/HalFiPadSB.dylib" "$DLIB_DIR/HalFiPadUI.dylib" "$BUNDLE_DIR/HalFiPadPrefs.bundle/HalFiPadPrefs"; do
  ldid -S "$SIGNED" || { echo "::error::failed to ad-hoc sign $SIGNED"; exit 1; }
done
for T in HalFiPadSB HalFiPadUI; do
  python3 "$ROOT/tools/check_arm64e.py" --dylib --install-name "$T.dylib" "$DLIB_DIR/$T.dylib" || { echo "::error::$T.dylib failed signed RootHide ABI verification"; exit 1; }
done
python3 "$ROOT/tools/check_arm64e.py" "$BUNDLE_DIR/HalFiPadPrefs.bundle/HalFiPadPrefs" || { echo "::error::HalFiPadPrefs failed signed arm64e ABI verification"; exit 1; }

# 4) PreferenceLoader 入口（由 prefs Makefile internal-stage 产出，或直接用源码 entry.plist）
if [ -f "$STAGE/Library/PreferenceLoader/Preferences/HalFiPadPrefs.plist" ]; then
  cp "$STAGE/Library/PreferenceLoader/Preferences/HalFiPadPrefs.plist" "$LOADER_DIR/" || exit 1
elif [ -f "$ROOT/HalFiPadPrefs/entry.plist" ]; then
  cp "$ROOT/HalFiPadPrefs/entry.plist" "$LOADER_DIR/HalFiPadPrefs.plist" || exit 1
else
  echo "::error::missing PreferenceLoader entry"; exit 1
fi

# 5) control
cp "$ROOT/control" "$STAGE/DEBIAN/control" || exit 1
printf '\n' >> "$STAGE/DEBIAN/control"

# 5) 权限
chmod 0755 "$DLIB_DIR/HalFiPadSB.dylib" "$DLIB_DIR/HalFiPadUI.dylib"
chmod 0755 "$BUNDLE_DIR/HalFiPadPrefs.bundle/HalFiPadPrefs"

# 6) 打包：用当前RootHide Theos的dpkg-deb，明确使用root:wheel所有权。
DEB="$ROOT/packages/com.hius.halfipad_3.9.41-roothide2_iphoneos-arm64e.deb"
mkdir -p "$ROOT/packages"
dpkg-deb --root-owner-group -Zxz -z9 -b "$STAGE" "$DEB" || exit 1
[ -s "$DEB" ] || { echo "::error::empty deb"; exit 1; }
# 独立核实最终 payload 位置、包架构、ABI v2与RootHide依赖。
python3 "$ROOT/tools/verify_package.py" "$DEB"
