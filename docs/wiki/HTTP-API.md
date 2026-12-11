# HTTP API 与 WebSocket / HTTP API and WebSocket

[**中文**](#中文) | [English](#english)

---

## 中文

所有 Web 控制台能力都通过统一的 HTTP API 暴露，WebSocket 负责预览、导出进度和实时事件。

### HTTP API

基础地址：

    http://localhost:9060/api

支持 GET 和 POST。GET 从 query 读取参数；POST 合并 query 与 JSON body，body 优先。

请求示例：

    curl "http://localhost:9060/api?command=ping"
    curl "http://localhost:9060/api?command=list_groups"
    curl "http://localhost:9060/api?command=get_chat_history&type=group&id=GROUP_UID&limit=50"

POST 示例：

    curl -X POST "http://localhost:9060/api" \
      -H "Content-Type: application/json" \
      -d '{"command":"get_table_data","db":"nt_msg.decrypt.db","table":"group_msg_table","page":1}'

### 认证

远程访问模式下，除公开命令外都需要 Token。支持两种传递方式：

    ?token=YOUR_TOKEN
    X-Access-Token: YOUR_TOKEN

公开命令（本地/远程都可访问）：

- server_info
- get_token（仅本机返回 Token）
- ping
- get_state

Token 由 --auth-token 指定，或启动时自动生成；长度 24，URL-safe。

### 响应格式

成功：

    {
      "status": "success",
      "data": ...,
      "command": "list_groups"
    }

失败：

    {
      "status": "error",
      "message": "...",
      "command": "..."
    }

导出类命令可能返回 completed 状态和 log 数组。

### 命令分组

**系统 / 配置**

| command | 说明 |
|---|---|
| server_info | 版本、端口、数据库、Token 状态 |
| get_token | 仅本机返回 Token |
| ping | 健康检查 |
| system_info | 系统与版本信息 |
| get_state | 前端轮询状态 |
| get_config / set_config | 读取/保存 export_config.json |
| list_logs / tail_log | 日志列表与尾部 |
| clear_cache_hint | 清理缓存提示 |

**联系人 / 会话**

| command | 说明 |
|---|---|
| list_friends | 好友列表 |
| list_groups | 群列表 |
| get_chat_history | 聊天记录，参数 type=friend/group、id、limit、before_ts、from_ts |

**导出**

| command | 说明 |
|---|---|
| export | 标准导出，参数 mode、targets、time_range、export_format、custom_fields |
| export_extra | 群成员/公告/精华/通知 |
| export_raw | 原始表数据导出 |

**数据库**

| command | 说明 |
|---|---|
| get_db_status | 数据库加载状态 |
| list_schema | 表结构 |
| list_fields / get_db_fields | 可导出字段 |
| list_tables | 指定库的表 |
| get_table_data | 分页数据 |
| update_cell | 更新单元格 |
| execute_sql | 执行 SQL |
| protobuf_decode / protobuf_encode | Protobuf BLOB 编解码 |

**可选数据**

| command | 说明 |
|---|---|
| get_emoji_list | 表情 |
| get_collections | 收藏 |
| get_chat_files | 聊天文件 |
| get_downloaded_files | 已下载富媒体 |

**FTS**

| command | 说明 |
|---|---|
| fts_status | 索引加载状态 |
| fts_toggle | 开关注入 |
| fts_query / fts_search | 查询 |
| fts_peer_query | 按会话查询 |
| fts_inject | 注入文本 |
| fts_apply_fallback | 应用回退 |
| fts_strip_pinyin | 清理 pinyin_letter 触发器 |

**VISION**

| command | 说明 |
|---|---|
| vision_snapshot | 当前 VISION 快照 |
| /api/vision/stream | SSE 事件流，间隔 2 秒，30 秒心跳 |

### WebSocket

默认地址：

    ws://localhost:8765

消息格式：

    {"command": "get_initial_data"}
    {"command": "get_chat_history", "type": "group", "id": "GROUP_UID", "limit": 50}

支持的命令：

| command | 说明 |
|---|---|
| get_initial_data | 好友、群、配置、workdir |
| get_db_fields | 字段列表 |
| get_db_info | 数据库结构 |
| get_chat_history | 聊天记录 |
| save_config | 保存配置 |
| start_export | 开始导出 |
| export_extra_group_data | 群附加数据 |
| start_raw_export | 原始导出 |
| execute_sql | 执行 SQL |
| get_table_data | 表数据 |
| update_cell | 更新单元格 |
| get_db_status | 数据库状态 |

响应 type 包括 initial_data、chat_history、db_fields、db_info、export_progress、error 等。远程模式需要在首条消息中带 token 字段。

### 注意

- API 主要服务于内置前端，版本间可能调整；集成前先看 /api-docs。
- 远程模式下不要用 GET 传大 BLOB，改用 POST。
- 写库命令（update_cell / execute_sql）会记审计日志。

---

## English

Every console feature is exposed through one HTTP API; WebSocket carries preview, export progress and live events.

### HTTP API

Base URL:

    http://localhost:9060/api

GET and POST are supported. GET reads query parameters; POST merges query and JSON body, with body taking precedence.

Examples:

    curl "http://localhost:9060/api?command=ping"
    curl "http://localhost:9060/api?command=list_groups"
    curl "http://localhost:9060/api?command=get_chat_history&type=group&id=GROUP_UID&limit=50"

POST:

    curl -X POST "http://localhost:9060/api" \
      -H "Content-Type: application/json" \
      -d '{"command":"get_table_data","db":"nt_msg.decrypt.db","table":"group_msg_table","page":1}'

### Authentication

In remote mode, all non-public commands require a token:

    ?token=YOUR_TOKEN
    X-Access-Token: YOUR_TOKEN

Public commands:

- server_info
- get_token (local access only)
- ping
- get_state

The token comes from --auth-token or is generated at startup; it is 24 characters, URL-safe.

### Response shape

Success:

    {
      "status": "success",
      "data": ...,
      "command": "list_groups"
    }

Error:

    {
      "status": "error",
      "message": "...",
      "command": "..."
    }

Export commands may return a completed status and a log array.

### Command groups

**System / config**

| command | Description |
|---|---|
| server_info | Version, ports, databases, token state |
| get_token | Returns the token to local clients only |
| ping | Health check |
| system_info | System and version info |
| get_state | Polled by the frontend |
| get_config / set_config | Read/save export_config.json |
| list_logs / tail_log | Log listing and tail |
| clear_cache_hint | Cache hint cleanup |

**Contacts / chats**

| command | Description |
|---|---|
| list_friends | Friend list |
| list_groups | Group list |
| get_chat_history | type=friend/group, id, limit, before_ts, from_ts |

**Export**

| command | Description |
|---|---|
| export | mode, targets, time_range, export_format, custom_fields |
| export_extra | Members/announcements/essences/notifications |
| export_raw | Raw table export |

**Database**

| command | Description |
|---|---|
| get_db_status | Database load state |
| list_schema | Table schema |
| list_fields / get_db_fields | Exportable fields |
| list_tables | Tables in a database |
| get_table_data | Paginated data |
| update_cell | Update a cell |
| execute_sql | Run SQL |
| protobuf_decode / protobuf_encode | Protobuf BLOB codec |

**Optional data**

| command | Description |
|---|---|
| get_emoji_list | Emoji |
| get_collections | Collections |
| get_chat_files | Chat files |
| get_downloaded_files | Downloaded media |

**FTS**

| command | Description |
|---|---|
| fts_status | Index load state |
| fts_toggle | Toggle injection |
| fts_query / fts_search | Query |
| fts_peer_query | Query by conversation |
| fts_inject | Inject text |
| fts_apply_fallback | Apply fallback |
| fts_strip_pinyin | Strip pinyin_letter triggers |

**VISION**

| command | Description |
|---|---|
| vision_snapshot | Current VISION snapshot |
| /api/vision/stream | SSE stream, 2s interval, 30s heartbeat |

### WebSocket

Default:

    ws://localhost:8765

Message format:

    {"command": "get_initial_data"}
    {"command": "get_chat_history", "type": "group", "id": "GROUP_UID", "limit": 50}

Commands:

| command | Description |
|---|---|
| get_initial_data | Friends, groups, config, workdir |
| get_db_fields | Field list |
| get_db_info | Database schema |
| get_chat_history | Chat history |
| save_config | Save config |
| start_export | Start export |
| export_extra_group_data | Group extras |
| start_raw_export | Raw export |
| execute_sql | Run SQL |
| get_table_data | Table data |
| update_cell | Update a cell |
| get_db_status | Database status |

Response types include initial_data, chat_history, db_fields, db_info, export_progress and error. In remote mode the first message must include a token field.

### Notes

- The API serves the built-in frontend and may change between versions; check /api-docs before integrating.
- In remote mode, use POST for large BLOBs instead of GET.
- Write commands (update_cell / execute_sql) are audited.
