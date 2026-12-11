# Web 控制台 / Web Console

[**中文**](#中文) | [English](#english)

---

## 中文

启动程序后访问 http://localhost:9060/。Web 控制台通过 HTTP + WebSocket 与后端通信，所有数据都在本机处理。

### 页面一览

| 页面 | 路径 | 说明 |
|---|---|---|
| 控制台 | / | 好友/群聊列表、聊天预览、勾选导出、时间范围、导出格式 |
| 数据库编辑器 | /db-editor | 表浏览、行编辑、SQL、BLOB 编辑器 |
| API 文档 | /api-docs | 离线 API 测试器与接口说明 |
| 服务器信息 | /server-info | 本机/局域网地址、Token、连接状态 |
| ARK VISION | /vision | 实时 API 调用、事件流、连接状态（仅本机） |
| 分析台 | /ark-invest | 本地统计视图 |

### 导出流程

1. 左侧选择好友、群聊，或勾选多个会话。
2. 选择导出模式：individual（每个会话一个文件）或 timeline（合并为时间线）。
3. 设置时间范围（可留空导出全部）。
4. 选择格式：md / txt / html / json / csv，或 json-custom / csv-custom。
5. 如使用自定义格式，填写字段列表。
6. 点击开始导出；进度和日志显示在右侧面板。

导出文件默认写入 {QQ号}_output/，可在配置中修改。

### 聊天预览

点击左侧会话即可预览最近消息。支持文本、图片、文件、语音、视频、红包、撤回、戳一戳、回复、灰字提示和 ARK 卡片。

如果某个群显示为“群聊(未知群号)”，说明该群在数据库里没有可用的群号（常见于已解散的群），但消息仍可预览和导出。

### 群附加数据

群聊支持额外导出：

- 群成员
- 群公告
- 群精华
- 群通知

这些数据来自 group_info.decrypt.db；缺少该库时相关按钮不可用。

### FTS 搜索

如果加载了 buddy_msg_fts / group_msg_fts，控制台会显示搜索入口。搜索结果可以定位到具体消息，支持按私聊/群聊过滤。

### 配置

右侧面板可以修改：

- 默认导出格式
- 是否导出非好友/临时会话
- 撤回、戳一戳、语音转文字等开关
- 水印
- FTS 注入开关
- 界面语言

保存后会写入 export_config.json。

### 常见提示

- “未找到数据库”：检查文件名是否以 .decrypt.db 结尾，或使用 --workdir。
- “未连接”：确认后端已启动，端口 9060/8765 未被占用。
- 页面空白：先强制刷新（Ctrl+F5），再检查浏览器控制台。

---

## English

Open http://localhost:9060/ after starting the program. The console talks to the backend over HTTP + WebSocket; all data stays local.

### Pages

| Page | Path | Description |
|---|---|---|
| Console | / | Friend/group list, preview, selection, time range, formats |
| Database editor | /db-editor | Table browser, row editor, SQL, BLOB editor |
| API docs | /api-docs | Offline API explorer |
| Server info | /server-info | Local/LAN addresses, token, connection state |
| ARK VISION | /vision | Live API calls, events, connection state (local only) |
| Analytics | /ark-invest | Local statistics view |

### Export flow

1. Select friends, groups, or multiple conversations on the left.
2. Choose individual (one file per conversation) or timeline (merged).
3. Set a time range (leave empty for everything).
4. Choose a format: md / txt / html / json / csv, or json-custom / csv-custom.
5. For custom formats, provide the field list.
6. Start the export; progress and logs appear on the right.

Exports go to {QQ}_output/ by default and can be changed in the config.

### Chat preview

Click a conversation to preview recent messages. Text, images, files, voice, video, red packets, recalls, pokes, replies, grey tips and ARK cards are supported.

A group shown as “群聊(未知群号)” has no usable group number in the database (common for dissolved groups), but its messages can still be previewed and exported.

### Group extras

Group chats support extra exports:

- Members
- Announcements
- Essences
- Notifications

These come from group_info.decrypt.db; without it the buttons are unavailable.

### FTS search

When buddy_msg_fts / group_msg_fts are loaded, the console shows a search entry. Results jump to the matching messages and can be filtered by private/group chat.

### Configuration

The right panel controls:

- Default export format
- Whether to export non-friends/temporary chats
- Recalls, pokes, voice-to-text
- Watermarks
- FTS injection
- UI language

Saving writes export_config.json.

### Common messages

- “Database not found”: check the *.decrypt.db suffix, or pass --workdir.
- “Not connected”: make sure the backend is running and ports 9060/8765 are free.
- Blank page: hard refresh (Ctrl+F5) and check the browser console.
