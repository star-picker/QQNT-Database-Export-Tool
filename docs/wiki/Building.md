# 构建与发布 / Building and Releasing

[**中文**](#中文) | [English](#english)

---

## 中文

### 前置条件

- Python 3.10+
- Windows 构建建议 Python 3.11 x64
- 依赖：

    pip install -r requirements.txt pyinstaller

### 本地构建

Windows：

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt pyinstaller

    pyinstaller --clean --noconfirm build.spec

产物：dist\ARK-1.exe

macOS / Linux：

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt pyinstaller

    pyinstaller --clean --noconfirm build.spec

产物：dist/ARK-1（仅用于本地验证；正式发布以 Windows 为准）。

### build.spec 打包内容

- server.py 入口
- 全部页面：index.html、db_editor.html、server_info.html、vision.html、ark-invest.html、api_docs.html
- connection.js
- html_templates/、lib/、export_config.json
- 隐藏导入：websockets.legacy.*、blackboxprotobuf

不打包：数据库、decrypt.config、日志、导出目录；这些由用户自行放置。

### GitHub Actions

| 工作流 | 触发 | 作用 |
|---|---|---|
| ci.yml | push / PR | 多版本 Python 编译与冒烟测试 |
| release.yml | 推送 v* tag 或手动 | Windows 构建、上传产物、创建 Release |

发布新版本：

    # 1. 更新版本号与 CHANGELOG
    #    - pyproject.toml: version
    #    - server.py: SERVER_VERSION
    # 2. 提交
    git add -A
    git commit -m "chore(release): prepare v1.1.0"

    # 3. 打 tag 并推送
    git tag -a v1.1.0 -m "v1.1.0"
    git push origin main
    git push origin v1.1.0

如果 Actions 额度不足，可以先手动构建，再用 gh release create 创建 Release：

    pyinstaller --clean --noconfirm build.spec
    gh release create v1.1.0 --title "v1.1.0" --notes-file RELEASE_NOTES.md
    gh release upload v1.1.0 dist/ARK-1.exe dist/ARK-1.exe.sha256

### 校验和

    Get-FileHash .\ARK-1.exe -Algorithm SHA256

    shasum -a 256 ARK-1

发布时附上 SHA-256，方便用户校验。

### 常见问题

**打包后页面 404**

检查 build.spec 的 datas 是否包含对应页面和 connection.js，并确认 server.py 通过 sys._MEIPASS 解析资源。

**Windows Defender 误报**

PyInstaller 单文件包常见误报。可改用 onedir、添加版本信息/签名，或提供校验和与源码构建说明。

**UPX 压缩失败**

删除 build.spec 中的 upx=True，或安装 UPX 后重试。

**体积过大**

lib/ 包含 ECharts、D3、Font Awesome 等前端资源，属于预期体积；裁剪未使用页面可以减小。

---

## English

### Prerequisites

- Python 3.10+
- Windows builds should use Python 3.11 x64
- Dependencies:

    pip install -r requirements.txt pyinstaller

### Local build

Windows:

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt pyinstaller

    pyinstaller --clean --noconfirm build.spec

Output: dist\ARK-1.exe

macOS / Linux:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt pyinstaller

    pyinstaller --clean --noconfirm build.spec

Output: dist/ARK-1 (local verification only; releases target Windows).

### What build.spec bundles

- server.py entry point
- All pages: index.html, db_editor.html, server_info.html, vision.html, ark-invest.html, api_docs.html
- connection.js
- html_templates/, lib/, export_config.json
- Hidden imports: websockets.legacy.*, blackboxprotobuf

Not bundled: databases, decrypt.config, logs, output directories; users provide them.

### GitHub Actions

| Workflow | Trigger | Purpose |
|---|---|---|
| ci.yml | push / PR | Multi-version Python compile and smoke tests |
| release.yml | v* tag or manual | Windows build, artifact upload, GitHub Release |

Release a new version:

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

If Actions minutes are exhausted, build locally and create the release manually:

    pyinstaller --clean --noconfirm build.spec
    gh release create v1.1.0 --title "v1.1.0" --notes-file RELEASE_NOTES.md
    gh release upload v1.1.0 dist/ARK-1.exe dist/ARK-1.exe.sha256

### Checksums

    Get-FileHash .\ARK-1.exe -Algorithm SHA256

    shasum -a 256 ARK-1

Publish the SHA-256 so users can verify.

### Troubleshooting

**Pages 404 after packaging**

Check that build.spec datas contains the pages and connection.js, and that server.py resolves resources through sys._MEIPASS.

**Windows Defender false positive**

Common with PyInstaller one-file builds. Use one-dir mode, add version info/signing, or publish checksums and source build instructions.

**UPX compression fails**

Remove upx=True from build.spec, or install UPX.

**Large binary**

lib/ ships ECharts, D3 and Font Awesome; this is expected. Trim unused pages to reduce size.
