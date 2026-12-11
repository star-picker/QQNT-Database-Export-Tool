# Build and Release

[简体中文](BUILD.md) | **English**

This guide explains how to build ARK-1 from source and how maintainers publish releases.

## Prerequisites

- Python 3.10+
- Dependencies: `pip install -r requirements.txt pyinstaller`
- Windows builds should use Python 3.11 x64 to match official artifacts

## Local Build

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt pyinstaller

pyinstaller --clean --noconfirm build.spec
```

Output: `dist\\ARK-1.exe`

### macOS / Linux

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pyinstaller

pyinstaller --clean --noconfirm build.spec
```

Output: `dist/ARK-1` (for local verification; releases target Windows).

## What build.spec Bundles

- `server.py` entry point
- All pages: `index.html`, `db_editor.html`, `server_info.html`, `vision.html`, `ark-invest.html`, `api_docs.html`
- `connection.js`
- `html_templates/`, `lib/`, `export_config.json`
- Hidden imports: `websockets.legacy.*`, `blackboxprotobuf`

Not bundled: databases, `decrypt.config`, logs, output directories (users provide them).

## GitHub Actions

| Workflow | Trigger | Purpose |
|---|---|---|
| `ci.yml` | push / PR | Multi-version Python compile and smoke tests |
| `release.yml` | `v*` tag or manual | Windows build, artifact upload, GitHub Release |

Release a new version:

```bash
# 1. Update versions and CHANGELOG
#    - pyproject.toml: version
#    - server.py: SERVER_VERSION
# 2. Commit
git add -A
git commit -m "chore(release): prepare v1.1.0"

# 3. Tag and push
git tag -a v1.1.0 -m "v1.1.0"
git push origin main
git push origin v1.1.0
```

The workflow creates a release with `ARK-1-v1.1.0-win64.exe` and a `.sha256` file.

## Checksums

```powershell
Get-FileHash .\ARK-1-v1.1.0-win64.exe -Algorithm SHA256
```

```bash
shasum -a 256 ARK-1-v1.1.0-win64.exe
```

## Troubleshooting

**Pages return 404 after packaging**
Make sure `build.spec` `datas` includes the HTML files and `connection.js`, and that `server.py` resolves resources through `sys._MEIPASS`.

**Windows Defender false positive**
Common with PyInstaller one-file builds. Use one-dir mode, add version info/signing, or publish checksums and build instructions.

**UPX compression fails**
Remove `upx=True` from `build.spec` or install UPX.

**The binary is large**
`lib/` ships ECharts, D3 and Font Awesome; this is expected. Trim unused pages to reduce size.
