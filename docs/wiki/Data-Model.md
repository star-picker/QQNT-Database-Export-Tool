# 数据模型 / Data Model

[**中文**](#中文) | [English](#english)

---

## 中文

ARK-1 不修改 QQNT 的数据库结构，只按已知字段读取。不同 QQ 版本的 schema 可能略有差异，遇到未知字段时程序会尽量降级。

### 必需数据库

| 文件 | 作用 |
|---|---|
| nt_msg.decrypt.db | 消息主库 |
| profile_info.decrypt.db | 账号、好友、分组 |
| group_info.decrypt.db | 群、成员、公告、精华、通知 |

### nt_msg.decrypt.db

**c2c_msg_table（私聊）**

| 列 | 含义 |
|---|---|
| 40021 | 会话 UID（对方） |
| 40020 | 发送者 UID |
| 40050 | 时间戳 |
| 40800 | 消息内容 protobuf |
| rowid | 行号，用于关联文件/媒体 |

**group_msg_table（群聊）**

| 列 | 含义 |
|---|---|
| 40021 | 群 UID |
| 40030 | 群号（UIN），可能为空 |
| 40020 | 发送者 UID |
| 40050 | 时间戳 |
| 40800 | 消息内容 protobuf |
| 40060 | 群聊退出标志 |

> 已解散的群经常只有 40021，而 40030 为 NULL。v1.1.0 起仍会保留这些群，显示为“群聊(未知群号)”。

### profile_info.decrypt.db

| 表 | 关键列 | 用途 |
|---|---|---|
| category_list_v2 | 1000, 25011 | 本人 UID、好友分组 protobuf |
| buddy_list | 1000, 1002, 25007 | 好友 UID、QQ、分组 |
| profile_info_v6 | 1000, 1002, 20002, 20009 | UID、QQ、昵称、备注 |

### group_info.decrypt.db

| 表 | 关键列 | 用途 |
|---|---|---|
| group_list | 60001, 60007, 60216, 60005, 60006, 60221 | 群号、群名、公告、人数 |
| group_detail_info_ver1 | 60001, 60007 | 群详情/群名兜底 |
| group_member3 | 1000, 1002, 20002, 64003, 64007, 64008, 64010, 64016, 64035, 64023, 60001 | 成员、群名片、等级、头衔 |
| group_essence | 60001, 67501, 67503~67508 | 群精华 |
| group_notify_list | 61001~61011, 61025 | 群通知 |

### 可选数据库

| 文件 | 作用 |
|---|---|
| buddy_msg_fts.decrypt.db | 私聊 FTS5 索引 |
| group_msg_fts.decrypt.db | 群聊 FTS5 索引 |
| emoji.decrypt.db | 表情 |
| collection.decrypt.db | 收藏 / 笔记 / 链接 |
| files_in_chat.decrypt.db | 聊天文件 |
| rich_media.decrypt.db | 已下载富媒体 |

可选库缺失时程序不会报错，只是对应功能不可用。

### 消息内容

40800 是 protobuf，包含消息类型、文本、图片、文件、语音、引用、灰字提示等。程序通过 blackboxprotobuf 解码，并针对常见类型做专门处理：

- 文本：45101
- 消息容器：40800
- 消息类型：45002 / 45003
- 图片宽高：45411 / 45412
- 文件：45402、45410
- 语音转文字：45923
- ARK 卡片：47901
- 回复：47404 / 47413 / 47423

字段编号来自 QQNT 的 protobuf 定义，不同版本可能变化；解码失败时程序会退化为可读文本或 Base64。

### 群 ID 映射

程序启动时从 group_msg_table 读取 DISTINCT(40021, 40030) 建立映射：

- 40021 有值即保留群；
- 40030 为空时，群名显示为“群聊(未知群号)”；
- 同一群同时有 NULL 和有效 40030 时，保留有效值；
- 映射 key 统一转字符串，避免 int/str 不一致导致群名回填失败。

### 注意

- 不要在程序运行时用其他工具写库，容易读到半写入状态。
- 修改 schema 前先备份；不同 QQ 版本字段可能增删。
- 本页只列程序实际使用的字段，不是 QQNT 数据库的完整文档。

---

## English

ARK-1 does not modify QQNT schemas; it reads known fields. Schemas vary between QQ versions, and the program degrades gracefully on unknown fields.

### Required databases

| File | Purpose |
|---|---|
| nt_msg.decrypt.db | Messages |
| profile_info.decrypt.db | Account, friends, groups |
| group_info.decrypt.db | Groups, members, announcements, essences, notifications |

### nt_msg.decrypt.db

**c2c_msg_table (private chat)**

| Column | Meaning |
|---|---|
| 40021 | Peer UID |
| 40020 | Sender UID |
| 40050 | Timestamp |
| 40800 | Message content protobuf |
| rowid | Row id used for file/media linkage |

**group_msg_table (group chat)**

| Column | Meaning |
|---|---|
| 40021 | Group UID |
| 40030 | Group UIN, may be empty |
| 40020 | Sender UID |
| 40050 | Timestamp |
| 40800 | Message content protobuf |
| 40060 | Left-group flag |

> Dissolved groups often have 40021 but a NULL 40030. Since v1.1.0 they are kept and shown as “群聊(未知群号)”.

### profile_info.decrypt.db

| Table | Key columns | Purpose |
|---|---|---|
| category_list_v2 | 1000, 25011 | Own UID, friend group protobuf |
| buddy_list | 1000, 1002, 25007 | Friend UID, QQ, group |
| profile_info_v6 | 1000, 1002, 20002, 20009 | UID, QQ, nickname, remark |

### group_info.decrypt.db

| Table | Key columns | Purpose |
|---|---|---|
| group_list | 60001, 60007, 60216, 60005, 60006, 60221 | UIN, name, announcement, member counts |
| group_detail_info_ver1 | 60001, 60007 | Detail/name fallback |
| group_member3 | 1000, 1002, 20002, 64003, 64007, 64008, 64010, 64016, 64035, 64023, 60001 | Members, cards, level, title |
| group_essence | 60001, 67501, 67503~67508 | Essences |
| group_notify_list | 61001~61011, 61025 | Notifications |

### Optional databases

| File | Purpose |
|---|---|
| buddy_msg_fts.decrypt.db | Private-chat FTS5 index |
| group_msg_fts.decrypt.db | Group-chat FTS5 index |
| emoji.decrypt.db | Emoji |
| collection.decrypt.db | Collections / notes / links |
| files_in_chat.decrypt.db | Chat files |
| rich_media.decrypt.db | Downloaded media |

Missing optional databases are ignored; only the related features are unavailable.

### Message content

40800 is protobuf with message type, text, images, files, voice, replies, grey tips and more. The program decodes it with blackboxprotobuf and handles common types specially:

- Text: 45101
- Container: 40800
- Type: 45002 / 45003
- Image size: 45411 / 45412
- File: 45402, 45410
- Voice-to-text: 45923
- ARK card: 47901
- Reply: 47404 / 47413 / 47423

Field numbers come from QQNT protobuf definitions and may change. On decode failure the program falls back to readable text or Base64.

### Group ID mapping

At startup the program reads DISTINCT(40021, 40030) from group_msg_table:

- keep the group whenever 40021 exists;
- when 40030 is empty, show “群聊(未知群号)”;
- if a group has both NULL and valid 40030 rows, keep the valid one;
- normalize keys to strings to avoid int/str mismatches when filling group names.

### Notes

- Do not write with another tool while the program is running; you may read half-written state.
- Back up before schema changes; columns vary between QQ versions.
- This page lists fields the program actually uses, not the full QQNT schema.
