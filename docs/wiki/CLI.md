# 命令行 / CLI

[**中文**](#中文) | [English](#english)

---

## 中文

server.py 同时是 Web 服务器和 CLI 入口。所有参数都可以通过 --help 查看：

    python server.py --help

### 运行模式

| 参数 | 说明 |
|---|---|
| 无参数 | 启动 Web UI，自动打开浏览器 |
| --cli | 交互式命令行，不启动 Web UI |
| --no-browser | 启动 Web UI，但不打开浏览器 |
| --log | 输出调试日志 |
| --no-audit | 关闭操作审计日志 |
| --workdir DIR | 指定数据库与输出目录 |
| --sqlcipher | 启动时执行解密流程 |
| --overwrite | 与 --sqlcipher 配合，覆盖已有解密结果 |

### 查询与列表

    python server.py --db-status
    python server.py --list-friends
    python server.py --list-groups
    python server.py --list-schema
    python server.py --list-fields

### 导出

| 参数 | 说明 |
|---|---|
| --mode individual / timeline | 每个会话一个文件，或合并时间线 |
| --friends UID1,UID2 / all | 好友 UID、QQ 号或 all |
| --groups UID1,UID2 / all | 群 UID、群号或 all |
| --format md/txt/html/json/csv | 导出格式；也支持 json-custom / csv-custom |
| --start / --end | 时间范围，YYYY-MM-DD 或完整时间 |
| --custom-fields | json-custom / csv-custom 的字段列表 |
| --group-dirs | 按群目录组织输出 |
| --location | 指定输出目录 |

示例：

    python server.py --mode individual --groups all --format html
    python server.py --mode timeline --friends all --start 2026-01-01 --end 2026-02-01 --format md
    python server.py --mode individual --groups 123456789 --format json --custom-fields 40050,40020,40800

### 群附加数据

    python server.py --export-extra --group 123456789 --type members
    python server.py --export-extra --group 123456789 --type essences
    python server.py --export-extra --group 123456789 --type notifications
    python server.py --export-extra --group 123456789 --type bulletins

### 原始数据导出

    python server.py --export-raw --db nt_msg.decrypt.db --table group_msg_table \
      --columns 40021,40030,40050,40800 --raw-format json --parse-pb

### FTS 检索

    python server.py --fts-search "兰州拉面" --fts-chat-type group --fts-search-limit 20
    python server.py --fts-friend on
    python server.py --fts-group on
    python server.py --fts-strip-on-startup

### 数据库命令

    python server.py --db-status
    python server.py --db-tables nt_msg.decrypt.db
    python server.py --db-query nt_msg.decrypt.db "SELECT COUNT(*) FROM group_msg_table"
    python server.py --db-data nt_msg.decrypt.db group_msg_table 1
    python server.py --db-update nt_msg.decrypt.db group_msg_table 1 40030 10001

写库前请先备份数据库。--db-update 会直接修改数据库；value 传 null 表示写入空值。

注意：--help 的 --format 说明只列了 md/txt/html/json-custom/csv-custom，但实际代码不限制取值，json/csv 也可以直接用。

### 网络

| 参数 | 说明 |
|---|---|
| --host 0.0.0.0 | 监听地址 |
| --lan | 等价于 --host 0.0.0.0 --remote-access |
| --remote-access | 启用 Token 认证的远程访问 |
| --auth-token TOKEN | 指定固定 Token |
| --http_port / --ws_port | 修改 HTTP / WebSocket 端口 |

### 退出码

- 0：命令执行成功
- 1：参数错误、数据库缺失或执行失败

---

## English

server.py is both the web server and the CLI entry point. See all flags with:

    python server.py --help

### Run modes

| Flag | Description |
|---|---|
| no flag | Start the web UI and open the browser |
| --cli | Interactive CLI, no web UI |
| --no-browser | Start the web UI without opening a browser |
| --log | Debug logging |
| --no-audit | Disable the audit log |
| --workdir DIR | Database and output directory |
| --sqlcipher | Run the decryption flow on startup |
| --overwrite | With --sqlcipher, overwrite existing decrypted files |

### Query and listing

    python server.py --db-status
    python server.py --list-friends
    python server.py --list-groups
    python server.py --list-schema
    python server.py --list-fields

### Export

| Flag | Description |
|---|---|
| --mode individual / timeline | One file per conversation, or a merged timeline |
| --friends UID1,UID2 / all | Friend UIDs, QQ numbers, or all |
| --groups UID1,UID2 / all | Group UIDs, group numbers, or all |
| --format md/txt/html/json/csv | Export format; json-custom / csv-custom are also accepted |
| --start / --end | Time range, YYYY-MM-DD or a full timestamp |
| --custom-fields | Field list for json-custom / csv-custom |
| --group-dirs | Organize output by group directory |
| --location | Output directory |

Examples:

    python server.py --mode individual --groups all --format html
    python server.py --mode timeline --friends all --start 2026-01-01 --end 2026-02-01 --format md
    python server.py --mode individual --groups 123456789 --format json --custom-fields 40050,40020,40800

### Group extras

    python server.py --export-extra --group 123456789 --type members
    python server.py --export-extra --group 123456789 --type essences
    python server.py --export-extra --group 123456789 --type notifications
    python server.py --export-extra --group 123456789 --type bulletins

### Raw export

    python server.py --export-raw --db nt_msg.decrypt.db --table group_msg_table \
      --columns 40021,40030,40050,40800 --raw-format json --parse-pb

### FTS search

    python server.py --fts-search "ramen" --fts-chat-type group --fts-search-limit 20
    python server.py --fts-friend on
    python server.py --fts-group on
    python server.py --fts-strip-on-startup

### Database commands

    python server.py --db-status
    python server.py --db-tables nt_msg.decrypt.db
    python server.py --db-query nt_msg.decrypt.db "SELECT COUNT(*) FROM group_msg_table"
    python server.py --db-data nt_msg.decrypt.db group_msg_table 1
    python server.py --db-update nt_msg.decrypt.db group_msg_table 1 40030 10001

Back up your database before writing. --db-update modifies it directly; pass null as value to write an empty value.

Note: the --format help text lists md/txt/html/json-custom/csv-custom, but the code does not restrict the value; json/csv work as well.

### Network

| Flag | Description |
|---|---|
| --host 0.0.0.0 | Listen address |
| --lan | Same as --host 0.0.0.0 --remote-access |
| --remote-access | Enable token-authenticated remote access |
| --auth-token TOKEN | Fixed token |
| --http_port / --ws_port | HTTP / WebSocket ports |

### Exit codes

- 0: success
- 1: invalid arguments, missing database, or failure
