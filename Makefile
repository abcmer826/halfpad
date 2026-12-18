# HalFiPad 3.9.30 feature baseline + latest rootless fixes; RootHide arm64e ABI v2
TARGET := iphone:clang:16.5:16.0
ARCHS = arm64e
THEOS_PACKAGE_SCHEME = roothide
FINALPACKAGE = 1
HalFiPadSB_LIBRARIES = substrate roothide
HalFiPadUI_LIBRARIES = substrate roothide
HalFiPadSB_LDFLAGS += -Wl,-install_name,@loader_path/.jbroot/Library/MobileSubstrate/DynamicLibraries/HalFiPadSB.dylib
HalFiPadUI_LDFLAGS += -Wl,-install_name,@loader_path/.jbroot/Library/MobileSubstrate/DynamicLibraries/HalFiPadUI.dylib

include $(THEOS)/makefiles/common.mk

TWEAK_NAME = HalFiPadSB HalFiPadUI

HalFiPadSB_FILES = TweakSB.xm
HalFiPadSB_CFLAGS = -fobjc-arc -Wno-deprecated-declarations -Wno-unused-variable -Wno-unused-function

HalFiPadUI_FILES = TweakUI.xm
HalFiPadUI_CFLAGS = -fobjc-arc -Wno-deprecated-declarations -Wno-unused-variable -Wno-unused-function
# MobileGestalt 的 MGGetBoolAnswer 通过 %hookf 运行时替换，不需要链接框架
HalFiPadUI_LDFLAGS += -Wl,-undefined,dynamic_lookup

include $(THEOS_MAKE_PATH)/tweak.mk

SUBPROJECTS += HalFiPadPrefs
include $(THEOS_MAKE_PATH)/aggregate.mk
