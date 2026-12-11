**简体中文** | [English](README.en.md)

# ARK-1

> QQNT 聊天记录导出、检索与数据管理工具

[![Release](https://img.shields.io/github/v/release/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/releases)
[![Last commit](https://img.shields.io/github/last-commit/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/commits/main)
[![License](https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat-square)](#快速开始)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-ark1-d97757?style=flat-square)](skills/ark1/SKILL.md)
[![Stars](https://img.shields.io/github/stars/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/stargazers)
[![Issues](https://img.shields.io/github/issues/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/issues)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-d97757?style=flat-square)](https://www.conventionalcommits.org/)

ARK-1 读取已解密的 QQNT 本地数据库（`nt_msg` / `profile_info` / `group_info`），提供聊天记录预览、多格式导出、全文检索、数据库编辑和局域网访问能力。

项目采用单文件服务端模型：运行 `python server.py` 即可同时启动 Web 控制台、HTTP API 与 WebSocket 服务，无需额外部署。

**标签：** `QQNT` `SQLCipher` `FTS5` `Windows` `CLI` `REST API` `WebSocket` `Agent Skill` `AGPL-3.0`

---

## 目录

- [功能特性](#功能特性)
- [导出格式](#导出格式)
- [FTS 全文检索](#fts-全文检索)
- [数据库编辑器](#数据库编辑器)
- [局域网与远程访问](#局域网与远程访问)
- [快速开始](#快速开始)
  - [方式一：下载可执行文件](#方式一下载可执行文件)
  - [方式二：从源码运行](#方式二从源码运行)
  - [准备数据库](#准备数据库)
- [使用说明](#使用说明)
  - [Web 控制台](#web-控制台)
  - [命令行](#命令行)
  - [HTTP API 与 WebSocket](#http-api-与-websocket)
- [技术栈与架构](#技术栈与架构)
- [配置](#配置)
- [数据与隐私](#数据与隐私)
- [数据来源与兼容性](#数据来源与兼容性)
- [项目结构](#项目结构)
- [从源码构建](#从源码构建)
- [常见问题](#常见问题)
- [版本策略](#版本策略)
- [贡献](#贡献)
- [安全](#安全)
- [致谢与参考](#致谢与参考)
- [版权](#版权)
- [许可证与免责声明](#许可证与免责声明)

---

## 功能特性

| 能力 | 说明 |
|---|---|
| **聊天记录导出** | 单会话、批量勾选、全部好友/群、时间区间；支持 `md` / `txt` / `html` / `json` / `csv`，以及 `json-custom` / `csv-custom` 自定义字段 |
| **消息解码** | 文本、图片、文件、语音、视频、红包、撤回、戳一戳、回复引用、灰字提示、ARK 卡片 |
| **FTS5 全文检索** | 支持 `buddy_msg_fts` / `group_msg_fts`；Web 搜索、CLI 搜索、FTS 注入与缺失回退 |
| **数据库编辑器** | 浏览/编辑表数据、执行 SQL、BLOB 的 Hex / Base64 / Protobuf 解码与写回 |
| **局域网 / 远程访问** | `--lan` / `--remote-access`，Token 认证，`/server-info` 页面展示连接信息 |
| **ARK VISION** | `/vision` 实时查看 API 调用、事件流与连接状态 |
| **群信息整合** | 群成员、群公告、群精华、群通知导出 |
| **可选数据库** | `emoji` / `collection` / `files_in_chat` / `rich_media`，缺失时自动降级 |
| **SQLCipher 解密** | 内置 `--sqlcipher` 流程，调用 `sqlcipher.exe` + `sqlite3.exe` 生成 `*.decrypt.db` |
| **操作审计** | 默认记录远程连接、数据库写入、导出等关键操作；`--no-audit` 可关闭 |


### 导出格式

| 格式 | 扩展名 | 说明 |
|---|---|---|
| Markdown | `.md` | 默认格式，适合阅读与归档 |
| 纯文本 | `.txt` | 最简格式，兼容性最好 |
| HTML | `.html` | 可套用 `html_templates/` 中的模板，保留图片/文件/引用等结构 |
| JSON | `.json` | 结构化数据，适合二次处理 |
| CSV | `.csv` | 表格数据，适合 Excel / pandas |
| JSON 自定义 | `.json` | 通过 `--custom-fields` 选择字段 |
| CSV 自定义 | `.csv` | 通过 `--custom-fields` 选择字段 |

导出模式：

- `individual`：每个会话一个文件，按 `Individual/Friends`、`Individual/Groups` 组织；
- `timeline`：多个会话合并为一条时间线；
- 自定义字段导出放在 `Custom/Friends`、`Custom/Groups`。

默认输出到 `{QQ号}_output/`，可用 `--location` 覆盖。文件名会包含 QQ 号、昵称/备注、时间戳，并对非法字符做替换。

### FTS 全文检索

FTS5 是 v1.1.0 的主要新增能力。它依赖两个可选索引库：

- `buddy_msg_fts.decrypt.db`：私聊索引；
- `group_msg_fts.decrypt.db`：群聊索引。

没有索引库时，搜索会回退到主表扫描，速度较慢但结果不丢。启用方式：

```bash
python server.py --fts-search "关键词" --fts-chat-type group --fts-search-limit 20
python server.py --fts-friend on
python server.py --fts-group on
```

Web 控制台加载索引后会出现搜索入口；FTS 注入与兜底由 `export_config.json` 控制：

```json
{
  "fts_inject_friend": true,
  "fts_inject_group": true
}
```

代码内置默认值是 `false`（需要主动开启），仓库自带的 `export_config.json` 已设为 `true`；升级时以你保留的配置为准。

### 数据库编辑器

`/db-editor` 提供：

- 浏览所有已加载数据库、表和字段；
- 分页查看数据；
- 编辑单元格并写回；
- 执行 SQL；
- BLOB 的 Hex / Base64 / Protobuf 三种视图与写回。

写库是立即生效的，没有撤销。修改 `nt_msg.decrypt.db` 前请先备份；不要在导出任务运行时写库。详细说明见 [Wiki: Database Editor](docs/wiki/Database-Editor.md)。

### 局域网与远程访问

默认只监听 localhost。需要手机/平板访问时：

```bash
python server.py --lan
# 等价于 --host 0.0.0.0 --remote-access
```

- HTTP 端口默认 `9060`，WebSocket 默认 `8765`；
- 远程模式要求 Token，可通过 `--auth-token` 固定，或启动时自动生成；
- `/server-info` 页面会显示带 Token 的访问链接；
- `/vision` 与 `/api/vision/stream` 仅允许本机访问，远程会返回 403；
- 程序不提供 HTTPS，不要直接暴露公网；公网部署请放在 HTTPS 反向代理和额外认证之后。

---

## AI / 无头调用

仓库内置了一个 **Agent Skill**（`skills/ark1/SKILL.md`），让 AI 可以把 ARK-1 当作只读的无头工具使用，而不需要打开 Web UI。

安装到 agent 的技能目录：

```bash
mkdir -p ~/.claude/skills
ln -s "$(pwd)/skills/ark1" ~/.claude/skills/ark1
```

读取能力和示例：

| 能力 | 命令 |
|---|---|
| 数据库状态 | `ark1_headless.py --workdir /path/to/db status` |
| 群 / 好友列表 | `... groups` / `... friends` |
| 聊天记录 | `... history --type group --id GROUP_UID --limit 20` |
| FTS 搜索 | `... search --chat-type group --query "关键词"` |

```bash
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 20
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "关键词"
```

helper 会在临时端口启动本地服务、调用 HTTP API、输出 JSON，然后自动关闭服务；全局参数（`--workdir` / `--repo` / `--log`）要放在子命令之前。它只封装 `get_db_status`、`list_groups`、`list_friends`、`get_chat_history`、`fts_search`，不提供写库能力。

需要导出时仍用 CLI，或让 agent 调用 `--mode individual --groups ... --format json --location /tmp/...`。安全边界和完整说明见 [skills/ark1/SKILL.md](skills/ark1/SKILL.md) 与 [skills/ark1/README.md](skills/ark1/README.md)。

---

## AI / 无头调用

仓库内置了一个 agent skill（`skills/ark1/SKILL.md`），让 AI 可以把 ARK-1 当作只读的无头工具使用：

    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 20
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "关键词"

helper 会在临时端口启动本地服务、调用 HTTP API、输出 JSON，然后自动关闭服务。安装方式和安全边界见 [skills/ark1/README.md](skills/ark1/README.md)。

---

## 快速开始

### 方式一：下载可执行文件

前往 [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases) 下载最新 Windows 构建，解压后与解密好的数据库放在同一目录，双击运行。

启动后浏览器会自动打开 <http://localhost:9060>。

### 方式二：从源码运行

要求 **Python 3.10+**。本项目不通过 PyPI 分发，`pyproject.toml` 仅用于版本、依赖与工具链元数据。

```bash
git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
cd QQNT-Database-Export-Tool

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python server.py
```

常用启动参数：

```bash
python server.py                 # 本地模式，自动打开浏览器
python server.py --lan           # 局域网模式（0.0.0.0 + Token 认证）
python server.py --cli           # 交互式 CLI
python server.py --log           # 调试日志
python server.py --sqlcipher     # 首次启动时解密数据库
```

### 准备数据库

把以下文件放到程序目录（或 `--workdir` 指定的目录）：

| 文件 | 必需 | 用途 |
|---|---|---|
| `nt_msg.decrypt.db` | ✅ | 聊天记录主库 |
| `profile_info.decrypt.db` | ✅ | 账号、好友、分组 |
| `group_info.decrypt.db` | ✅ | 群、群成员、公告、精华、通知 |
| `buddy_msg_fts.decrypt.db` | 可选 | 私聊 FTS5 索引 |
| `group_msg_fts.decrypt.db` | 可选 | 群聊 FTS5 索引 |
| `emoji.decrypt.db` | 可选 | 表情 |
| `collection.decrypt.db` | 可选 | 收藏 / 笔记 / 链接 |
| `files_in_chat.decrypt.db` | 可选 | 聊天文件 |
| `rich_media.decrypt.db` | 可选 | 富媒体 |

如果手上是 `*.clean.db`（未解密），在同目录放入 `sqlcipher.exe`、`sqlite3.exe`、`decrypt.config`，然后执行：

```bash
python server.py --sqlcipher
```

`decrypt.config` 中的 `'user-key'` 需要替换为你自己计算出的数据库密钥。密钥获取方式请参考 [QQBackup/qq-win-db-key](https://github.com/QQBackup/qq-win-db-key) 与 [docs.aaqwq.top](https://docs.aaqwq.top/)。

> **`nt_msg.db` 需要先去掉前 1024 字节**，再交给 SQLCipher 解密；`profile_info` / `group_info` 不需要。仓库中的 `--sqlcipher` 流程会自动识别 `.clean.db`。

---

## 使用说明

### Web 控制台

启动后访问：

| 页面 | 路径 | 说明 |
|---|---|---|
| 控制台 | `/` | 好友/群聊列表、聊天预览、勾选导出、时间范围、导出格式 |
| 数据库编辑器 | `/db-editor` | 表浏览、行编辑、SQL、BLOB 编辑器 |
| API 文档 | `/api-docs` | 内置离线 API 测试器 |
| 服务器信息 | `/server-info` | 连接地址、Token、局域网信息 |
| ARK VISION | `/vision` | 实时事件与 API 监控 |
| 分析台 | `/ark-invest` | 本地统计视图 |

### 命令行

```bash
# 查看数据库状态
python server.py --db-status

# 列出好友 / 群 / 表结构
python server.py --list-friends
python server.py --list-groups
python server.py --list-schema

# 导出单个群（最近时间区间）
python server.py --mode individual --groups 123456789 --format html \
  --start "2026-01-01" --end "2026-02-01"

# 导出全部好友与群
python server.py --mode individual --friends all --groups all --format md

# FTS 搜索
python server.py --fts-search "兰州拉面" --fts-chat-type group --fts-search-limit 20

# 分页预览表数据
python server.py --db-data nt_msg.decrypt.db group_msg_table 1
```

完整的交互式命令可在 `python server.py --cli` 中通过 `help` 查看。

### HTTP API 与 WebSocket

所有 Web 控制台能力都通过统一的 HTTP API 暴露：

```bash
curl "http://localhost:9060/api?command=list_groups"
curl "http://localhost:9060/api?command=get_chat_history&type=group&id=<group_uid>&limit=50"
```

远程访问模式下需要携带 Token：

```bash
curl -H "Authorization: Bearer <token>" "http://<host>:9060/api?command=system_info"
```

WebSocket 默认监听 `8765`，用于聊天预览、导出进度、VISION 事件流。接口清单与参数说明见 `/api-docs`。

---

## 技术栈与架构

- **后端**：Python 3.10+，aiohttp（HTTP）、websockets（WebSocket）、blackboxprotobuf（消息体解码）、sqlite3。
- **前端**：原生 HTML / CSS / JavaScript，无构建步骤；Tailwind、ECharts、D3、Font Awesome 等静态资源放在 `lib/`。
- **运行模型**：单进程 `server.py`，同时提供 Web 控制台、HTTP API、WebSocket、CLI 和导出任务。
- **数据访问**：主流程以只读方式打开数据库；数据库编辑器使用独立可写连接。
- **导出**：统一走 `run_export_logic`，按 `individual` / `timeline` 组织，支持多种格式和字段过滤。
- **检索**：FTS5 索引缺失时回退主表扫描；注入/兜底由配置控制。
- **审计**：主日志、操作审计、远程访问审计三路日志，按大小滚动。
- **隐私**：无遥测、无上传逻辑；所有数据留在本机。

详细架构、API 和数据模型见 [Wiki](docs/wiki/Home.md)。

---

## 配置

| 文件 | 说明 |
|---|---|
| `export_config.json` | 导出格式、字段、FTS 开关、界面语言、文件名风格等默认配置 |
| `decrypt.config` | SQLCipher 解密参数（`PRAGMA key` 等），**不要提交自己的密钥** |
| `--workdir` | 指定数据库与输出目录，默认当前目录 |

程序启动后会生成 `{QQ号}_output/` 导出目录；日志写入程序目录下的 `log/`（`arklog-*` / `arkops-*` / `arkaccess-*`，按 5 MB 滚动）。两者都不应提交到 Git。

---

## 数据来源与兼容性

ARK-1 不修改 QQNT 的数据库结构，只按已知字段读取；不同 QQ 版本的 schema 可能略有差异，程序会尽量降级。

核心表：

| 数据库 | 表 | 用途 |
|---|---|---|
| `nt_msg.decrypt.db` | `c2c_msg_table` / `group_msg_table` | 私聊 / 群聊消息 |
| `profile_info.decrypt.db` | `category_list_v2` / `buddy_list` / `profile_info_v6` | 账号、好友、分组 |
| `group_info.decrypt.db` | `group_list` / `group_detail_info_ver1` / `group_member3` / `group_essence` / `group_notify_list` | 群、成员、公告、精华、通知 |

关键字段：`40021`（会话/群 UID）、`40030`（群号，可能为空）、`40020`（发送者 UID）、`40050`（时间戳）、`40800`（消息 protobuf）。

> 已解散的群经常只有 `40021`，`40030` 为 NULL。v1.1.0 起会保留这些群并显示为 `群聊(未知群号)`，消息仍可预览和导出。

完整字段和表关系见 [Wiki: 数据模型](docs/wiki/Data-Model.md)。

---

## 数据与隐私

- 所有数据都在本机处理，程序不会上传聊天记录。
- 远程访问默认关闭；启用后使用 Token 认证，建议仅在可信局域网内使用。
- 请不要在 Issue 中上传真实数据库、密钥、聊天截图中的个人信息。排查问题请使用脱敏后的最小样本。
- `output/`、`log/`、`*.db`、`decrypt.config` 中的密钥都不应提交到 Git。

---

## 项目结构

```text
.
├── server.py              # HTTP/WS 入口、导出、CLI、数据库逻辑
├── index.html             # Web 控制台
├── db_editor.html         # 数据库编辑器
├── server_info.html       # 连接信息页
├── vision.html            # ARK VISION 面板
├── ark-invest.html        # 分析台
├── api_docs.html          # 离线 API 文档
├── connection.js          # 前端连接配置（HTTP/WS/Token）
├── html_templates/        # HTML 导出模板
├── lib/                   # 前端静态依赖（Tailwind / ECharts / D3 / FontAwesome）
├── build.spec             # PyInstaller 打包配置
├── decrypt.config         # SQLCipher 参数模板
├── export_config.json     # 默认导出配置
├── requirements.txt
├── skills/ark1/          # AI agent skill + headless helper
├── scripts/              # maintainer scripts (wiki sync)
└── docs/
    ├── BUILD.md           # 构建与发布说明
    └── wiki/              # 双语 Wiki 源码（中英对照）
```

---

## 从源码构建

Windows 单文件构建：

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --clean --noconfirm build.spec
# 产物：dist/ARK-1.exe
```

更多说明（图标、体积、GitHub Actions 自动构建）见 [docs/BUILD.md](docs/BUILD.md)。

---

## Wiki

双语文档的源码在 [docs/wiki](docs/wiki/Home.md)，覆盖安装、Web 控制台、CLI、FTS、数据库编辑器、局域网、故障排查、构建、HTTP API、数据模型和 AI skill。

GitHub Wiki 需要先在网页上创建第一页，之后可以运行 `scripts/publish-wiki.sh` 同步：

    ./scripts/publish-wiki.sh

---

## 常见问题

**Q：启动提示缺少数据库？**
确认三个必需库与 `server.py` 在同一目录，或使用 `--workdir` 指定目录。文件名必须是 `*.decrypt.db`。

**Q：群聊列表为空？**
通常是 `group_info.decrypt.db` 未加载，或 `group_msg_table` 中没有可用的群 UID/UIN 映射。先运行 `python server.py --db-status` 检查数据库加载情况。

**Q：FTS 搜索没有结果？**
需要额外的 `buddy_msg_fts.decrypt.db` / `group_msg_fts.decrypt.db`；没有索引库时程序会自动回退到主表扫描。

**Q：局域网设备打不开？**
确认使用 `--lan` 启动、防火墙放行 9060/8765 端口，并从 `/server-info` 复制带 Token 的访问地址。


---

## 版本策略

本项目遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)：

- `MAJOR`：不兼容的配置/接口变更
- `MINOR`：向后兼容的功能新增
- `PATCH`：向后兼容的问题修复

提交信息遵循 [Conventional Commits](https://www.conventionalcommits.org/zh-hans/)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。

---

## 贡献

欢迎提交 Issue 与 Pull Request。请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.zh-CN.md](CODE_OF_CONDUCT.zh-CN.md)。

- Bug 报告请使用 [Bug 模板](.github/ISSUE_TEMPLATE/bug_report.yml)
- 功能建议请使用 [Feature 模板](.github/ISSUE_TEMPLATE/feature_request.yml)
- 安全问题请走 [SECURITY.md](SECURITY.md)，不要公开提交 Issue

---

## 安全

本项目会读取本地聊天数据库，属于敏感工具。请勿在公开渠道泄露数据库、密钥、Token 或包含个人信息的截图。漏洞报告流程见 [SECURITY.md](SECURITY.md)。

---

## 致谢与参考

本项目的早期框架、Protobuf 定义、数据库解密与表结构资料来自以下项目与文档。没有它们就没有现在的 ARK-1，特此保留：

- [Tealina28/QQNT_Export](https://github.com/Tealina28/QQNT_Export) — 早期程序框架与 Protobuf 字段定义
- [QQBackup/qq-win-db-key](https://github.com/QQBackup/qq-win-db-key) — 数据库解密、Protobuf 定义、数据库表结构
- [docs.aaqwq.top](https://docs.aaqwq.top/) — QQNT 数据库解密教程与 `pass key` 计算工具
- [QQDecrypt](https://qqbackup.github.io/QQDecrypt/) — 数据库表结构与字段文档
- [SQLiteStudio](https://sqlitestudio.pl/) / [SQLite](https://www.sqlite.org/) — 手动解密流程与 `sqlite3` 工具
- 前端依赖：Tailwind CSS、Apache ECharts、D3.js、Chart.js、SortableJS、Font Awesome；许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

也感谢 issue #2 的反馈者 [@ProudAurora](https://github.com/ProudAurora)，帮助定位了已解散群聊无法预览的问题。

---

## 版权

Copyright (C) 2025-2026 **star-picker**. All rights reserved.

本项目的著作权归 star-picker 所有。你可以在 [AGPL-3.0](LICENSE) 的条款下自由使用、修改和分发本项目；分发修改后的版本时，必须保留本版权声明并以相同许可证开放源代码。

第三方组件与资源的版权归各自作者所有，详见 [THIRD_PARTY_NOTICES.zh-CN.md](THIRD_PARTY_NOTICES.zh-CN.md)。

---

## 许可证与免责声明

本项目基于 [GNU Affero General Public License v3.0](LICENSE) 发布。

> 本工具仅用于导出**你自己设备上、你有权访问的**聊天记录，用于个人备份与数据迁移。请遵守当地法律法规与腾讯软件许可协议。作者不对因使用本工具造成的任何数据丢失、账号风险或法律问题承担责任。
