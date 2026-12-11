# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller build spec for ARK-1.

Usage:
    pyinstaller --clean --noconfirm build.spec

The resulting executable is dist/ARK-1(.exe).
"""

block_cipher = None

datas = [
    ('index.html', '.'),
    ('ark-invest.html', '.'),
    ('api_docs.html', '.'),
    ('db_editor.html', '.'),
    ('server_info.html', '.'),
    ('vision.html', '.'),
    ('connection.js', '.'),
    ('html_templates', 'html_templates'),
    ('export_config.json', '.'),
    ('lib', 'lib'),
]

a = Analysis(
    ['server.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'websockets.legacy',
        'websockets.legacy.client',
        'websockets.legacy.server',
        'blackboxprotobuf',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'pytest',
        'unittest',
        'matplotlib',
        'numpy',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='ARK-1',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='lib/icon.ico',
)
