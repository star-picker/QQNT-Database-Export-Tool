# 安装与升级 / Installation

[**中文**](#中文) | [English](#english)

---

## 中文

### 系统要求

- **Windows**：Windows 10 / 11 x64，推荐使用 Release 中的单文件 exe。
- **macOS / Linux**：从源码运行，需要 Python 3.10+。
- **磁盘**：程序与前端资源约 20 MB，聊天数据库和导出结果另计。
- **网络**：本地模式不需要联网；远程模式需要局域网互通。

### 方式一：Windows 可执行文件

1. 打开 [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases)，下载最新 Windows 构建。
2. 解压到一个独立目录，例如 D:\ARK-1。
3. 把解密后的数据库放到同一目录（见下文“准备数据库”）。
4. 双击 exe，浏览器会自动打开 http://localhost:9060。

如果 Release 暂时只有源码包，请按 [构建与发布](Building) 在 Windows 上自行打包，或使用方式二从源码运行。

### 方式二：从源码运行

要求 Python 3.10+。

    git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
    cd QQNT-Database-Export-Tool

    python -m venv .venv
    :: Windows
    .venv\Scripts\activate
    :: macOS / Linux
    source .venv/bin/activate

    pip install -r requirements.txt
    python server.py

常用启动方式：

    python server.py                 :: 本地模式，自动打开浏览器
    python server.py --lan           :: 局域网模式，带 Token 认证
    python server.py --cli           :: 交互式命令行
    python server.py --log           :: 调试日志
    python server.py --sqlcipher     :: 首次启动时解密数据库

> Windows 命令行中注释用 REM 或 ::；上面的 :: 仅作说明，实际执行时请删掉注释。

### 准备数据库

把以下文件放到程序目录，或用 --workdir 指定目录：

| 文件 | 必需 | 用途 |
|---|---|---|
| nt_msg.decrypt.db | 是 | 聊天记录主库 |
| profile_info.decrypt.db | 是 | 账号、好友、分组 |
| group_info.decrypt.db | 是 | 群、成员、公告、精华、通知 |
| buddy_msg_fts.decrypt.db | 否 | 私聊 FTS5 索引 |
| group_msg_fts.decrypt.db | 否 | 群聊 FTS5 索引 |
| emoji.decrypt.db | 否 | 表情 |
| collection.decrypt.db | 否 | 收藏 / 笔记 / 链接 |
| files_in_chat.decrypt.db | 否 | 聊天文件 |
| rich_media.decrypt.db | 否 | 富媒体 |

文件名必须是 *.decrypt.db 结尾；缺少可选库时程序会静默跳过。

### 解密数据库

如果手上是 *.clean.db（未解密）：

1. 在程序目录放入 sqlcipher.exe、sqlite3.exe、decrypt.config。
2. 编辑 decrypt.config，把 'user-key' 替换为你自己计算出的数据库密钥。
3. 执行：

    python server.py --sqlcipher

注意：nt_msg.db 需要先去掉前 1024 字节，再交给 SQLCipher；profile_info / group_info 不需要。--sqlcipher 流程会自动识别 *.clean.db。

密钥获取方式请参考：

- https://docs.aaqwq.top/
- https://github.com/QQBackup/qq-win-db-key

### 首次启动

启动后访问：

- 控制台：http://localhost:9060/
- 数据库编辑器：http://localhost:9060/db-editor
- 服务器信息：http://localhost:9060/server-info
- API 文档：http://localhost:9060/api-docs

程序会在工作目录生成 {QQ号}_output/ 导出目录，在程序目录生成 log/ 日志目录。日志文件包括：

- arklog-YYYYMMDD-HHMMSS.log：主日志
- arkops-YYYYMMDD-HHMMSS.log：操作审计
- arkaccess-YYYYMMDD-HHMMSS.log：远程访问审计

每个文件按 5 MB 滚动，保留 10 个备份（access 日志保留 20 个）；启动时会清理超过 2 天的旧日志。以上目录都不应提交到 Git。

### 升级

1. 先备份数据库和 export_config.json。
2. 退出旧程序。
3. 用新版本替换程序文件；数据库、decrypt.config、export_config.json 保留。
4. 启动新版本，确认 --db-status 正常。

### 卸载

直接删除程序目录即可。数据库和导出结果由你自行保管；程序不会写注册表，也不会在系统目录留下运行数据。

---

## English

### Requirements

- **Windows**: Windows 10/11 x64; the single-file executable from Releases is recommended.
- **macOS / Linux**: run from source with Python 3.10+.
- **Disk**: about 20 MB for the program and frontend assets; databases and exports are extra.
- **Network**: local mode needs no internet; remote mode needs LAN connectivity.

### Option 1: Windows executable

1. Open [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases) and download the latest Windows build.
2. Extract it into a dedicated directory, for example D:\ARK-1.
3. Put the decrypted databases in the same directory (see “Prepare the databases”).
4. Run the executable; the browser opens http://localhost:9060.

If the release only ships source archives, build it on Windows as described in [Building](Building#english), or use option 2.

### Option 2: Run from source

Python 3.10+ is required.

    git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
    cd QQNT-Database-Export-Tool

    python -m venv .venv
    :: Windows
    .venv\Scripts\activate
    :: macOS / Linux
    source .venv/bin/activate

    pip install -r requirements.txt
    python server.py

Common flags:

    python server.py                 :: local mode, opens the browser
    python server.py --lan           :: LAN mode with token auth
    python server.py --cli           :: interactive CLI
    python server.py --log           :: debug logging
    python server.py --sqlcipher     :: decrypt databases on first start

> In Windows shells use REM or :: for comments; remove the inline comments when running the commands.

### Prepare the databases

Place these files next to the program, or pass --workdir:

| File | Required | Purpose |
|---|---|---|
| nt_msg.decrypt.db | Yes | Chat messages |
| profile_info.decrypt.db | Yes | Account, friends, groups |
| group_info.decrypt.db | Yes | Groups, members, announcements, essences, notifications |
| buddy_msg_fts.decrypt.db | No | Private-chat FTS5 index |
| group_msg_fts.decrypt.db | No | Group-chat FTS5 index |
| emoji.decrypt.db | No | Emoji |
| collection.decrypt.db | No | Collections / notes / links |
| files_in_chat.decrypt.db | No | Chat files |
| rich_media.decrypt.db | No | Rich media |

File names must end with *.decrypt.db. Missing optional databases are skipped silently.

### Decrypt the databases

If you only have *.clean.db files:

1. Put sqlcipher.exe, sqlite3.exe and decrypt.config next to the program.
2. Edit decrypt.config and replace 'user-key' with your own database key.
3. Run:

    python server.py --sqlcipher

Note: nt_msg.db needs its first 1024 bytes removed before SQLCipher decryption; profile_info / group_info do not. The --sqlcipher flow detects *.clean.db automatically.

Key derivation references:

- https://docs.aaqwq.top/
- https://github.com/QQBackup/qq-win-db-key

### First start

Open:

- Console: http://localhost:9060/
- Database editor: http://localhost:9060/db-editor
- Server info: http://localhost:9060/server-info
- API docs: http://localhost:9060/api-docs

The program creates {QQ}_output/ in the working directory and log/ next to the program. Log files:

- arklog-YYYYMMDD-HHMMSS.log: main log
- arkops-YYYYMMDD-HHMMSS.log: operations audit
- arkaccess-YYYYMMDD-HHMMSS.log: remote access audit

Each rotates at 5 MB with 10 backups (access keeps 20); logs older than 2 days are removed at startup. Neither directory should be committed to Git.

### Upgrade

1. Back up your databases and export_config.json.
2. Stop the old program.
3. Replace the program files; keep databases, decrypt.config and export_config.json.
4. Start the new version and verify with --db-status.

### Uninstall

Delete the program directory. The program does not write to the registry or leave runtime data in system directories.
