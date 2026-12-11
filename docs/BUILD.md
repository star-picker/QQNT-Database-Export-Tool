**简体中文** | [English](BUILD.en.md)

# 构建与发布

本文说明如何从源码构建 ARK-1 的可执行文件，以及维护者的发布流程。

## 前置条件

- Python 3.10+
- 依赖：`pip install -r requirements.txt pyinstaller`
- Windows 构建建议使用 Python 3.11 x64（与 Release 产物一致）

## 本地构建

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt pyinstaller

pyinstaller --clean --noconfirm build.spec
```

产物：`dist\\ARK-1.exe`

### macOS / Linux

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pyinstaller

pyinstaller --clean --noconfirm build.spec
```

产物：`dist/ARK-1`（仅用于本地验证；正式发布以 Windows 构建为准）。

## build.spec 说明

`build.spec` 会打包：

- `server.py` 入口
- 全部页面：`index.html`、`db_editor.html`、`server_info.html`、`vision.html`、`ark-invest.html`、`api_docs.html`
- `connection.js` 前端连接配置
- `html_templates/`、`lib/`、`export_config.json`
- 隐藏导入：`websockets.legacy.*`、`blackboxprotobuf`

未打包：数据库、`decrypt.config`、日志、导出目录（由用户自行放置）。

## GitHub Actions

仓库包含两个工作流：

| 工作流 | 触发 | 作用 |
|---|---|---|
| `ci.yml` | push / PR | 多版本 Python 编译与冒烟测试 |
| `release.yml` | 推送 `v*` tag 或手动触发 | Windows 构建、上传产物、创建 GitHub Release |

发布新版本：

```bash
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
```

工作流会自动创建 Release，并附加 `ARK-1-v1.1.0-win64.exe` 与 `.sha256` 文件。

## 校验和

发布时同时提供 SHA-256：

```powershell
Get-FileHash .\ARK-1-v1.1.0-win64.exe -Algorithm SHA256
```

```bash
shasum -a 256 ARK-1-v1.1.0-win64.exe
```

## 常见问题

**打包后页面 404**
确认 `build.spec` 的 `datas` 包含对应 HTML 与 `connection.js`，且 `server.py` 使用 `sys._MEIPASS` 解析资源路径。

**Windows Defender 误报**
PyInstaller 单文件包常见误报。可改用 onedir、添加版本信息/签名，或在 Release 中提供校验和与源码构建说明。

**UPX 压缩失败**
删除 `build.spec` 中的 `upx=True` 或安装 UPX 后重试。

**体积过大**
`lib/` 包含 ECharts、D3、Font Awesome 等前端资源，属于预期体积；可通过裁剪未使用页面降低体积。
