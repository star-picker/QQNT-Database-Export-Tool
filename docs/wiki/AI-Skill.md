# AI Skill 与无头调用 / AI Skill and Headless Usage

[**中文**](#中文) | [English](#english)

---

## 中文

仓库内置一个 agent skill，让 AI 可以把 ARK-1 当作只读的无头工具使用，而不需要打开 Web UI。

### 文件位置

- skills/ark1/SKILL.md：技能说明与安全边界
- skills/ark1/scripts/ark1_headless.py：无头 helper
- skills/ark1/README.md：安装方式

### 安装

把 skills/ark1 复制或软链到 agent 的技能目录，例如：

    mkdir -p ~/.claude/skills
    ln -s "$(pwd)/skills/ark1" ~/.claude/skills/ark1

也可以放到项目内的 .claude/skills/ark1。

### 使用

helper 会自动选择空闲端口、启动本地服务、调用 API、输出 JSON，然后关闭服务：

    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db friends
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 100
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "关键词" --limit 20

参数顺序：全局参数（--workdir / --repo / --log）必须放在子命令之前。

### 只读边界

helper 只封装：

- get_db_status
- list_groups / list_friends
- get_chat_history
- fts_search

不提供写库、SQL 执行、导出删除等能力。需要导出时用 CLI：

    python server.py --workdir /path/to/db --mode individual --groups GROUP_UID --format json --location /tmp/ark1-export

导出全部群前先确认，数据量可能很大。

### 安全建议

- 聊天数据高度敏感，不要上传数据库、导出文件、日志或截图。
- 不要在没有备份的情况下执行 --db-update / execute_sql 写操作。
- 不要在 helper 之外把服务暴露到公网。
- 输出给用户时做脱敏，避免泄露昵称、QQ 号和消息内容。

### 故障排查

- status 显示缺库：检查 --workdir 和 *.decrypt.db 后缀。
- groups 为空：确认 group_info.decrypt.db 已加载。
- search 404：FTS 索引库未加载。
- history 报“无法找到群组ID”：用 groups 返回的 id，不要用群号。
- 启动失败：加 --log /tmp/ark1.log 查看服务端日志。

---

## English

The repository ships an agent skill that lets an AI use ARK-1 as a read-only headless tool without opening the web UI.

### Files

- skills/ark1/SKILL.md: behavior and safety rules
- skills/ark1/scripts/ark1_headless.py: headless helper
- skills/ark1/README.md: installation

### Install

Copy or symlink skills/ark1 into your agent's skill directory:

    mkdir -p ~/.claude/skills
    ln -s "$(pwd)/skills/ark1" ~/.claude/skills/ark1

Or place it under a project-local .claude/skills/ark1.

### Usage

The helper picks free ports, starts the local server, calls the API, prints JSON and stops the server:

    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db friends
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 100
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "keyword" --limit 20

Argument order: global flags (--workdir / --repo / --log) must come before the subcommand.

### Read-only boundary

The helper wraps only:

- get_db_status
- list_groups / list_friends
- get_chat_history
- fts_search

It does not write, run arbitrary SQL or delete exports. For export, use the CLI:

    python server.py --workdir /path/to/db --mode individual --groups GROUP_UID --format json --location /tmp/ark1-export

Ask before exporting all groups; the output can be large.

### Safety

- Chat data is highly sensitive; never upload databases, exports, logs or screenshots.
- Do not run --db-update / execute_sql writes without a backup.
- Do not expose the service to the internet outside the helper.
- Redact names, QQ numbers and message content in summaries.

### Troubleshooting

- status shows missing DBs: check --workdir and the *.decrypt.db suffix.
- groups is empty: confirm group_info.decrypt.db is loaded.
- search returns 404: the FTS index is not loaded.
- history says “无法找到群组ID”: use the id from groups, not the group number.
- Startup fails: add --log /tmp/ark1.log and inspect the server log.
