# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Qemu-system-ppc G4 Openbios GUI.
#
# Build with the python.org universal2 framework Python, which has a
# working tkinter on both arches --
#
#   /Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13 \
#       -m PyInstaller --noconfirm Mac99GUI.spec
#
# Put the result ("dist/Qemu-system-ppc G4 Openbios GUI.app" on macOS,
# the single "dist/Qemu-system-ppc G4 Openbios GUI.exe" on Windows) into
# the distribution folder that holds the qemu-system-ppc binary and
# pc-bios/. paths.resolve_install_dir walks up out of the .app to find that
# folder; Machines/ stays beside the application, never inside the
# (read-only) bundle.

import os
import sys

TARGET_ARCH = (os.environ.get('QEMUGUI_TARGET_ARCH') or 'universal2') if sys.platform == 'darwin' else None

a = Analysis(
    ['mac99_gui.py'],
    pathex=[],
    binaries=[],
    datas=[('qemugui/usb_ids.gz', 'qemugui')],
    hiddenimports=['tkinter', 'tkinter.ttk', 'tkinter.filedialog',
                   'tkinter.messagebox', 'tkinter.simpledialog',
                   'pyftpdlib', 'pyftpdlib.authorizers', 'pyftpdlib.handlers',
                   'pyftpdlib.servers'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

if sys.platform == 'win32':
    # One self-contained .exe; it unpacks itself to a temp folder at start.
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name='Qemu-system-ppc G4 Openbios GUI',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='Qemu-system-ppc G4 Openbios GUI',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        target_arch=TARGET_ARCH,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name='Qemu-system-ppc G4 Openbios GUI',
    )
    app = BUNDLE(
        coll,
        name='Qemu-system-ppc G4 Openbios GUI.app',
        icon=None,
        bundle_identifier='org.cat7.qemu-gui-mac99',
        info_plist={
            'CFBundleName': 'Qemu-system-ppc G4 Openbios GUI',
            'CFBundleDisplayName': 'Qemu-system-ppc G4 Openbios GUI',
            'CFBundleShortVersionString': '1.0',
            'CFBundleVersion': '1.0',
            'NSHighResolutionCapable': True,
            'LSMinimumSystemVersion': '10.13',
            'LSApplicationCategoryType': 'public.app-category.utilities',
            'NSMicrophoneUsageDescription': 'The emulated machine uses the microphone as its audio input.',
        },
    )
