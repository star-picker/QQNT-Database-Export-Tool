# ARK-1 Wiki

[**中文**](#中文) | [English](#english)

---

## 中文

ARK-1 是一个读取已解密 QQNT 本地数据库的聊天记录导出、检索与数据管理工具。支持 Windows 可执行文件与源码运行，所有数据都在本机处理。

当前文档对应版本：**v1.1.0**。

### 快速导航

| 页面 | 内容 |
|---|---|
| [安装与升级](Installation) | Windows / 源码运行、数据库准备、解密、升级 |
| [Web 控制台](Web-Console) | 页面说明、预览、导出流程、选项 |
| [命令行](CLI) | 全局参数、列表、导出、FTS、数据库命令 |
| [FTS 全文检索](FTS-Search) | 索引库、Web/CLI 搜索、注入与回退 |
| [HTTP API 与 WebSocket](HTTP-API) | 全部 API 命令、认证、响应格式、WS 协议 |
| [数据模型](Data-Model) | 数据库、表、关键字段、群 ID 映射 |
| [AI Skill 与无头调用](AI-Skill) | 让 AI 通过 skill 只读调用 ARK-1 |
| [数据库编辑器](Database-Editor) | 表浏览、SQL、BLOB 编辑、安全建议 |
| [局域网与远程访问](LAN-Remote) | `--lan`、Token、端口、安全边界 |
| [故障排查](Troubleshooting) | 缺库、群列表为空、FTS、端口、打包 |
| [构建与发布](Building) | PyInstaller、GitHub Actions、Release |
| [FAQ](FAQ) | 常见问题短答 |

### 三分钟开始

1. 准备好三个必需数据库：`nt_msg.decrypt.db`、`profile_info.decrypt.db`、`group_info.decrypt.db`。
2. 从 [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases) 下载 Windows 构建，或按 [安装](Installation) 从源码运行。
3. 把数据库放在程序目录，运行 `python server.py` 或双击 exe。
4. 浏览器打开 `http://localhost:9060`。

### 项目链接

- [README](https://github.com/star-picker/QQNT-Database-Export-Tool/blob/main/README.md)
- [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases)
- [Issues](https://github.com/star-picker/QQNT-Database-Export-Tool/issues)
- [安全策略](https://github.com/star-picker/QQNT-Database-Export-Tool/blob/main/SECURITY.md)

---

## English

ARK-1 reads decrypted QQNT local databases and provides chat export, search and database management. It runs as a Windows executable or from source, and processes everything locally.

Documentation version: **v1.1.0**.

### Navigation

| Page | Contents |
|---|---|
| [Installation](Installation#english) | Windows / source, database preparation, decryption, upgrade |
| [Web Console](Web-Console#english) | Pages, preview, export flow, options |
| [CLI](CLI#english) | Global flags, listing, export, FTS, database commands |
| [FTS Search](FTS-Search#english) | Index databases, web/CLI search, injection and fallback |
| [HTTP API and WebSocket](HTTP-API#english) | All API commands, auth, responses, WS protocol |
| [Data Model](Data-Model#english) | Databases, tables, key fields, group ID mapping |
| [AI Skill and Headless](AI-Skill#english) | Let an AI call ARK-1 read-only via a skill |
| [Database Editor](Database-Editor#english) | Table browsing, SQL, BLOB editing, safety |
| [LAN and Remote](LAN-Remote#english) | `--lan`, tokens, ports, security |
| [Troubleshooting](Troubleshooting#english) | Missing DBs, empty groups, FTS, ports, packaging |
| [Building](Building#english) | PyInstaller, GitHub Actions, releases |
| [FAQ](FAQ#english) | Short answers |

### Quick start

1. Prepare `nt_msg.decrypt.db`, `profile_info.decrypt.db` and `group_info.decrypt.db`.
2. Download a Windows build from [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases), or follow [Installation](Installation#english).
3. Put the databases next to the program and run `python server.py` or the executable.
4. Open `http://localhost:9060`.
