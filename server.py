# -*- coding: utf-8 -*-
# ARK-1 — QQNT chat history export tool
# Copyright (C) 2025-2026 star-picker
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
QQ NT 聊天记录导出工具 - WebSocket 服务器版 (CLI功能增强)

将原有的命令行工具改造为WebSocket服务器，以便通过Web界面进行控制。
此版本已整合群聊导出功能，并增加了自定义字段的JSON/CSV导出能力。
最新更新：集成了 group_info.db, 实现群名片精准显示、群成员导出等高级功能。
V6.7 (Compatibility Fix): 修复了因 text_factory 参数在旧版Python中不兼容导致的启动崩溃问题。

============================================================
v13.6 重要更新（2026-07-01）：系统消息修复 + db_schema 重构 + 文件路径富化
============================================================

1. 系统消息解析（_decode_interactive_gray_tip / _decode_honor_gray_tip / _decode_essence_gray_tip）
   - 拍一拍/灰条消息从原样吐 XML 改为：[系统提示] X 捏了捏 Y 的脸
   - 荣誉变更（龙王/勋章）：[系统提示] X 夺走了 Y 的龙王标识
   - 精华消息设置：[系统提示] X 将 Y 的消息设为精华
   - 解析失败兜底：剥 XML 标签后返回纯文本，不再原样吐 XML

2. FTS5 pinyin_letter 修复（_strip_fts5_pinyin_triggers + _safe_update_cell）
   - 同时清理 FTS5 触发器 + FTS5 虚拟表（不再只清理触发器）
   - update_cell 异常时自动重试一次（兜底）

3. 文件路径富化（_enrich_file_paths_from_text + _file_type_label）
   - 识别 ~::NTOSFull::/.../Cache_xxx 裸路径
   - 反查 rich_media.db / files_in_chat.db 拿文件名/大小/类型
   - 输出格式：[Cache_xxx.jpg] [图片] [62.0 KB]

4. db_schema.py 与 QQDecrypt 文档对齐
   - group_info.db 6 张表的字段名全部改用 QQDecrypt 权威编号
   - 旧字段（40002/40003/40004/40005）以 alias_of 形式保留兼容
   - 通过 db_schema.COL.<db>.<table>.<field> 代理引用（自动解析 alias）

参考：https://qqbackup.github.io/QQDecrypt/view/db_file_analysis/
"""

import sqlite3
import os
import base64
from datetime import datetime
import re
import json
import argparse
import warnings
import hashlib
import html
import asyncio
import websockets
import csv
import sys
import webbrowser
import threading
from aiohttp import web
import socket
import textwrap
import shlex
import logging
import logging.handlers
import time
import subprocess

# === v15.0.9: Windows GBK 编码修复 ===
# Windows 默认 stdout/stderr 用 GBK 编码（CP936），遇到 \u2133 等非 GBK 字符会抛
# 'gbk' codec can't encode character '\u2133' in position N: illegal multibyte sequence
# 解决：在导入后立即把 stdout/stderr 切到 UTF-8，所有 print() / logger 输出都不会再失败
# - 在 PowerShell / cmd / 旧版控制台中均生效
# - 旧版 Python 无 reconfigure 方法，try/except 兜底
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except (AttributeError, OSError):
    # Python < 3.7 兜底：设置环境变量 + 用 io.TextIOWrapper 包装
    import io as _io
    if hasattr(sys.stdout, 'buffer'):
        try:
            sys.stdout = _io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace', line_buffering=True)
            sys.stderr = _io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace', line_buffering=True)
        except Exception:
            pass

def safe_print(*args, **kwargs):
    """v15.0.9: 安全 print，UTF-8 编码、异常字符自动替换。
    解决 Windows GBK 控制台/Out-Default 输出 Unicode 时的崩溃问题。
    即使 reconfigure 失败，也保证 print() 不会抛 UnicodeEncodeError 阻断 server。"""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        # 最后兜底：手动安全编码
        try:
            enc = sys.stdout.encoding or 'utf-8'
            safe_args = [str(a).encode(enc, errors='replace').decode(enc, errors='replace') for a in args]
            print(*safe_args, **kwargs)
        except Exception:
            pass  # 完全无法输出就静默（不阻断 server）

# --- 日志记录器设置 ---
logger = logging.getLogger('ARK-1')
# 操作审计 logger（普通模式下也记录关键操作）
ops_logger = logging.getLogger('ARK-1-OPS')
# 远程访问审计 logger（专门记录远程连接/认证/写操作）
access_logger = logging.getLogger('ARK-1-ACCESS')

# --- 路径适配: 检查是否在打包环境中 ---
def get_resource_path(relative_path):
    """ 获取资源的绝对路径, 兼容开发环境和 PyInstaller 打包环境 """
    if getattr(sys, 'frozen', False):
        # 如果是打包后的 exe
        base_path = sys._MEIPASS
    else:
        # 如果是正常的 .py 文件
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)

# --- WebSocket & Server Globals ---
connected_clients = set()
PROFILE_MGR = None
CONFIG_MGR = None
DB_CON, GROUP_INFO_DB_CON, PROFILE_DB_CON = None, None, None
DB_CONNECTIONS = {}
WORK_DIR = "."
LOG_TO_CONSOLE = False # 控制WebSocket日志是否在控制台打印
global_args = None
DB_FIELDS_CACHE = []
GROUP_UID_TO_UIN_MAP = {}
GROUP_UIN_TO_UID_MAP = {}

# === 通用元数据 ===
SERVER_VERSION = "v1.1.0"  # 主版本号（API system_info 返回）
_SERVER_START_TIME = 0.0  # 由 main() 启动时初始化（time.time()）

# --- 跨设备远程访问相关 ---
ACCESS_TOKEN = ""  # 启动时生成的访问令牌
ALLOWED_ORIGINS = []  # 允许的CORS来源列表，为空表示允许所有
REMOTE_ACCESS_ENABLED = False  # 是否启用远程访问模式
LAN_IPS = []  # 本机所有局域网IP地址

# === v15.0: ARK VISION 仪表盘相关 ===
VISION_API_COMMANDS = {"vision_snapshot"}  # 走 handle_api_request 拦截的 vision 命令
# 本机访问白名单（与现有 L3756 is_local_connection 逻辑保持一致）
_VISION_LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")
# SSE 推流相关
_VISION_STREAM_INTERVAL = 2.0  # 推流间隔（秒）
_VISION_STREAM_HEARTBEAT = 30.0  # 保活帧间隔（秒）
_vision_subscribers = set()  # 活跃的 SSE 客户端（StreamResponse 对象）
# === v15.0: 实时事件缓冲 & 访问计数（供 ARK VISION 显示） ===
_vision_event_buffer = []  # 最近事件环形缓冲（最近 60 秒，用于 live_events）
_vision_event_lock = None  # 异步锁（运行时初始化）
_api_call_count_total = 0  # 累计 API 调用次数（启动后）
_api_call_count_window_start = 0.0  # 当前 60s 窗口起点
_api_call_count_window = 0  # 当前 60s 窗口内 API 调用数
_active_http_requests = 0  # 当前正在处理的 HTTP 请求数
_vision_event_categories = {
    'API': 'api_call',
    'AUTH': 'auth',
    'EXPORT': 'export',
    'AUTH_DENY': 'auth_fail',
    'API_DENY': 'auth_fail',
    'API_START': 'export_start',
    'WS_CONNECT': 'ws_connect',
    'WS_CLOSED': 'ws_disconnect',
    'DB_WRITE': 'db_write',
    'CONFIG': 'config',
    'PROTOBUF': 'protobuf',
}

def _is_local_request(remote_addr: str) -> bool:
    """v15.0: 判断请求是否来自本机（127.0.0.1 / ::1 / localhost）。
    用于 vision 仪表盘的硬性本机访问限制。
    """
    if not remote_addr:
        return False
    return remote_addr in _VISION_LOCAL_HOSTS

# --- 字段描述字典（v13.8: per-DB 嵌套字典，避免跨 DB 键冲突）---
# 结构：FIELD_DESCRIPTIONS_BY_DB[db_name][field_id] = 中文描述
# 旧版平铺 dict 会因 Python dict 覆盖特性导致后写覆盖前写（如 40001 在 nt_msg / files_in_chat / rich_media 三处定义）
FIELD_DESCRIPTIONS_BY_DB = {
    "nt_msg.decrypt.db": {
        "40001": "消息ID", "40002": "消息随机值", "40003": "消息序号(Seq)", "40005": "未知标志", "40006": "元素ID?",
        "40010": "聊天类型", "40011": "消息类型", "40012": "子消息类型(PB)", "40013": "发送类型", "40020": "发送者UID",
        "40021": "会话ID(UID)", "40027": "会话UIN", "40030": "QQ号/群号", "40033": "发送者QQ号", "40041": "发送状态",
        "40050": "消息时间戳", "40058": "当日零点时间戳", "40060": "群聊退出标志", "40062": "详细表态(PB)", "40083": "表态总数1",
        "40084": "表态总数2", "40090": "发送者群名片(缓存)", "40093": "发送者昵称(缓存)", "40094": "消息来源", "40095": "发送者备注",
        "40100": "@状态", "40600": "状态标志(PB)", "40800": "核心消息内容(PB)", "40801": "未知(PB)", "40850": "回复消息序号",
        "40900": "扩展消息(PB)", "41103": "置顶时间", "41110": "群头像路径", "41135": "群聊中带的昵称","1005":"已删除好友UID","49740":"删除时间",
        "41145":"群临时会话id","41103":"群临时会话时间","40051":"临时对话内容(PB)","41110":"文件本地存储路径","100210":"本地搜索序列号","100211":"本地搜索内容(PB)",
    },
    "group_info.decrypt.db": {
        # group_member3
        "1000": "成员UID", "1002": "成员QQ号(uin)", "20002": "成员QQ昵称", "64003": "成员群名片", "64007": "入群时间",
        "64008": "最后发言时间", "64009": "禁言解封时间", "64010": "管理员标志", "64016": "是否为群成员", "64023": "自定义头衔",
        "64035": "群成员等级","64029":"群成员私聊备注",
        # group_list / group_detail_info_ver1
        "60001": "群号(uin)", "60007": "群名称", "60216": "最新群公告(纯文本)", "60217": "群描述(PB)", "60026": "群备注",
        "60002": "群主UID", "60004": "建群时间", "60005": "群规模(最大人数)", "60006": "成员总数", "60218": "群标签",
        "60221": "纯数字群号(用于关联)", "60224": "入群问题", "60340": "本人退群标志","60240":"群描述(纯文本)",
        # group_essence
        "67501": "精华消息Seq", "67502": "精华消息Random", "67503": "精华消息发送者UIN", "67504": "精华消息发送者昵称",
        "67505": "精华设置状态", "67506": "操作者UIN", "67507": "操作者昵称", "67508": "操作时间",
        # group_notify_list
        "61001": "通知时间戳(毫秒)", "61002": "通知类型", "61003": "通知验证状态", "61004": "群组信息(PB)", "61005": "被操作者(PB)",
        "61006": "操作者(PB)", "61007": "操作人信息(PB)", "61008": "操作时间戳", "61010": "附加说明", "61011": "系统说明",
        "61025": "成员变动详情(XML)",
    },
    "profile_info.decrypt.db": {
        # profile_info_v6
        "1001":"QID","20009":"备注","20011":"个性签名","20004":"头像链接",
        # profile_info_adelie
        "320001":"QQ智能体名称","320002":"QQ智能体头像链接","320003":"QQ智能体描述","320004":"QQ智能体开始语","320007":"@QQ智能体名称","320061":"QQ智能体类别",
        # buddy_list
        "25007":"好友分组号",
    },
    # === v13.7: 4 个新可选 DB 字段描述 ===
    "emoji.decrypt.db": {
        "81001": "表情包ID", "81002": "表情包名称", "81003": "表情包描述", "81004": "表情包链接", "81005": "表情包缩略图",
        "81006": "表情包大小", "81007": "表情包作者", "81008": "表情包标签", "81009": "表情包下载状态",
        "81010": "收藏表情-表情ID", "81011": "收藏表情-用户UID", "81012": "收藏表情-收藏时间", "81013": "收藏表情-来源会话",
        "81014": "收藏表情-原始发送者", "81015": "收藏表情-类型(原创/系统/收藏)",
        "81218": "系统表情包元数据(PB)", "81220": "表情包分类ID", "81221": "表情包分类名", "81222": "表情包分类图标",
        "82001": "表情市场-包ID", "82002": "表情市场-包名", "82003": "表情市场-价格", "82004": "表情市场-预览图",
        "82005": "表情市场-作者", "82006": "表情市场-简介", "82007": "表情市场-标签", "82008": "表情市场-下载量",
        "82009": "表情市场-评分", "82010": "表情市场-发布时间",
    },
    "collection.decrypt.db": {
        "180001": "收藏记录ID", "180002": "收藏类型(聊天/链接/笔记/文件/语音/视频)", "180003": "收藏内容(PB)",
        "180004": "收藏元信息(PB)", "180005": "收藏时间", "180006": "收藏者UID", "180007": "收藏来源群/好友ID",
        "180008": "收藏摘要(纯文本)", "180009": "收藏原始消息ID", "180010": "收藏来源会话类型",
        "180011": "收藏来源消息时间戳", "180012": "收藏标题", "180013": "收藏原始发送者QQ",
        "180014": "收藏标签(多标签|分隔)", "180015": "收藏详细信息(PB)", "180016": "收藏编辑时间",
        "180017": "收藏是否置顶", "180018": "收藏访问次数",
        "180701": "收藏内容-文本", "180702": "收藏内容-链接URL", "180703": "收藏内容-链接标题",
        "180704": "收藏内容-链接描述", "180705": "收藏内容-链接预览图", "180706": "收藏内容-文件路径",
        "180707": "收藏内容-文件大小", "180708": "收藏内容详情(PB)", "180709": "收藏内容-音视频时长",
        "180710": "收藏内容-图片宽度", "180711": "收藏内容-图片高度",
    },
    "files_in_chat.decrypt.db": {
        "40001": "消息ID(msgid)", "40002": "随机值", "40003": "序号", "40020": "发送者UID",
        "40021": "会话ID(peeruid)", "40030": "群/好友uin", "40050": "消息时间戳",
        "40090": "发送者群名片(缓存)", "40093": "发送者昵称(缓存)",
        "45401": "文件本地路径(绝对)", "45402": "文件名", "45403": "文件存储路径(可能为相对/用于反查)",
        "45404": "文件大小(字节)", "45405": "文件MD5", "45406": "文件下载fileid", "45407": "文件下载spec",
        "45408": "文件下载appid", "45409": "文件类型(扩展名)",
        "45410": "视频时长(ms)", "45411": "图片宽度", "45412": "图片高度", "45413": "视频宽度", "45414": "视频高度",
        "45415": "图片/视频比特率", "45416": "音频时长(ms)", "45417": "音频采样率", "45418": "文件MIME类型",
        "45420": "缩略图路径", "45421": "缩略图大小", "45422": "缩略图宽度", "45423": "缩略图高度",
        "45430": "文件原始URL(完整)", "45431": "文件上传时间", "45432": "文件下载次数", "45433": "文件SHA1",
        "45440": "文件所属消息的chat_type", "45441": "文件所属消息的msg_type",
    },
    "rich_media.decrypt.db": {
        "40001": "下载文件msgid", "40002": "随机值", "40003": "序号", "40020": "发送者UID",
        "40021": "会话ID(peeruid)", "40030": "群/好友uin", "40050": "接收时间", "40800": "文件消息体(PB)",
        "1001": "发送者QID", "1002": "发送者QQ号",
        "45401": "文件本地路径(已下载)", "45402": "文件名", "45403": "文件存储路径(用于反查)",
        "45404": "文件大小(字节)", "45405": "文件MD5", "45406": "下载fileid", "45407": "下载spec",
        "45408": "下载appid", "45410": "多媒体时长(ms)", "45420": "缩略图本地路径",
        "45500": "文件分类(image/video/audio/file)", "45501": "文件业务ID", "45502": "文件业务来源",
        "45503": "下载URL", "45504": "下载状态", "45505": "文件下载时间戳", "45506": "文件到期时间",
    },
}

# 向后兼容：保留旧的平铺视图（合并所有 DB 的描述），但内部实际按 per-DB 子字典存储
# 旧代码用 FIELD_DESCRIPTIONS.get(col, '') 会按"最后写"语义，可能拿到错误 DB 的描述
# v13.8 新代码应使用 _get_field_desc(db_name, col) 或 FIELD_DESCRIPTIONS_BY_DB[db_name].get(col, '')
def _get_field_desc(db_name: str, field_id: str) -> str:
    """按 DB 上下文获取字段描述；找不到时返回空串。"""
    if not db_name or not field_id:
        return ''
    sub = FIELD_DESCRIPTIONS_BY_DB.get(db_name, {})
    return sub.get(field_id, '')

# 保留一个供旧代码使用的全局视图（用于 list_fields 跨 DB 列出，db_name=None 时）
FIELD_DESCRIPTIONS = {}
for _db_dict in FIELD_DESCRIPTIONS_BY_DB.values():
    FIELD_DESCRIPTIONS.update(_db_dict)

# 忽略 google.protobuf 的 pkg_resources DEPRECATED 警告
warnings.filterwarnings("ignore", category=UserWarning, module='google.protobuf')

try:
    import blackboxprotobuf
except ImportError:
    print("错误：缺少 'blackboxprotobuf' 库。")
    print("请使用 'pip install blackboxprotobuf' 命令进行安装。")
    exit(1)

# --- 常量定义 ---
_DB_FILENAME = "nt_msg.decrypt.db"
_PROFILE_DB_FILENAME = "profile_info.decrypt.db"
_GROUP_INFO_DB_FILENAME = "group_info.decrypt.db"
# 可选数据库（缺失则静默跳过，不影响主功能）
# v15.0.7+: 增加 FTS 全文索引 DB（buddy_msg_fts / group_msg_fts），用于补充 nt_msg 主 DB 缺失的聊天记录
_OPTIONAL_DB_FILES = [
    'emoji.decrypt.db',
    'collection.decrypt.db',
    'files_in_chat.decrypt.db',
    'rich_media.decrypt.db',
    'buddy_msg_fts.decrypt.db',   # v15.0.7+: 私聊消息 FTS 全文索引
    'group_msg_fts.decrypt.db',   # v15.0.7+: 群聊消息 FTS 全文索引
]
_OUTPUT_DIR_NAME = "output_chats"
_CONFIG_FILENAME = "export_config.json"
_TEMPLATE_DIR_NAME = "html_templates"
_NON_FRIENDS_CACHE_FILENAME = "non_friends_cache.json"
_TIMELINE_FILENAME_BASE = "chat_logs_timeline"
_LIB_DIR_NAME = "lib"

DB_PATH, PROFILE_DB_PATH, GROUP_INFO_DB_PATH = "", "", ""
OUTPUT_DIR, CONFIG_PATH, TEMPLATE_DIR_PATH, NON_FRIENDS_CACHE_PATH = "", "", "", ""

SALVAGE_CACHE, MESSAGE_CONTENT_CACHE = {}, {}

# --- 数据库表与字段常量 ---
TABLE_NAME_C2C, TABLE_NAME_GROUP = "c2c_msg_table", "group_msg_table"
COL_C2C_PEER_UID, COL_GROUP_ID_UID, COL_GROUP_ID_UIN = "40021", "40021", "40030"
COL_SENDER_UID, COL_TIMESTAMP, COL_MSG_CONTENT = "40020", "40050", "40800"
CATEGORY_LIST_TABLE, BUDDY_LIST_TABLE, PROFILE_INFO_TABLE = "category_list_v2", "buddy_list", "profile_info_v6"
PROF_COL_UID, PROF_COL_QQ, PROF_COL_GROUP_ID = "1000", "1002", "25007"
PROF_COL_GROUP_LIST_PB, PROF_COL_NICKNAME, PROF_COL_REMARK = "25011", "20002", "20009"
GROUP_MEMBER_TABLE, GROUP_DETAIL_TABLE = "group_member3", "group_detail_info_ver1"
GROUP_ESSENCE_TABLE, GROUP_NOTIFY_TABLE = "group_essence", "group_notify_list"
GROUP_LIST_TABLE = "group_list"

# Protobuf and other constants...
PB_GROUP_ID = "25007"; PB_GROUP_NAME = "25008"; PB_MSG_CONTAINER = "40800"; PB_MSG_TYPE = "45002"; PB_MSG_SUBTYPE = "45003"; PB_EMOJI_DESC = "47602"; PB_STICKER_DESC = "45815"; PB_APOLLO_TEXT = "45824"; PB_TEXT_CONTENT = "45101"; PB_ARK_JSON = "47901"; PB_RECALLER_NAME = "47705"; PB_RECALLER_UID = "47703"; PB_RECALL_SUFFIX = "47713"; PB_FILE_NAME = "45402"; PB_IMG_WIDTH = "45411"; PB_IMG_HEIGHT = "45412"; PB_VID_DURATION = "45410"; PB_VID_WIDTH = "45413"; PB_VID_HEIGHT = "45414"; PB_CALL_STATUS = "48153"; PB_CALL_TYPE = "48154"; PB_MARKET_FACE_TEXT = "80900"; PB_IMAGE_IS_FLASH = "45829"; PB_REDPACKET_TYPE = "48412"; PB_REDPACKET_TITLE = "48443"; PB_VOICE_DURATION = "45005"; PB_VOICE_TO_TEXT = "45923"; PB_GIFT_TEXT = "52138"; PB_LOCATION_SHARE_TEXT = "52152"; PB_INTERACTIVE_EMOJI_ID = "47611"; PB_INTERACTIVE_EMOJI_ID_IN_QUOTE = "47601"; PB_REPLY_ORIGIN_SENDER_UID = "40020"; PB_REPLY_ORIGIN_RECEIVER_UID = "40021"; PB_REPLY_ORIGIN_TS = "47404"; PB_REPLY_ORIGIN_SUMMARY_TEXT = "47413"; PB_REPLY_ORIGIN_OBJ = "47423"; PB_GRAYTIP_INTERACTIVE_XML = "48214"
MSG_TYPE_MAP = {1:"文本",2:"图片",3:"文件",4:"语音",5:"视频",6:"QQ表情",7:"引用",8:"灰字提示",9:"红包",10:"卡片",11:"商城表情",14:"Markdown",21:"通话",27:"礼物",28:"位置共享提示"}
INTERACTIVE_EMOJI_MAP = {1:"戳一戳",2:"比心",3:"点赞",4:"心碎",5:"666",6:"放大招"}
NOTIFY_TYPE_MAP = {1:"申请加群",3:"被设为管理员",6:"被移出群聊",11:"被管理员拒绝加入",13:"自主退出群聊",15:"被取消管理员权限"}
NOTIFY_STATUS_MAP = {1:"过滤",0:"正常",2:"同意",3:"拒绝",4:"忽略"}

# --- 核心类与函数 ---

class ConfigManager:
    """负责加载、管理和保存在 `export_config.json` 中的导出配置。"""
    def __init__(self, config_path):
        self.config_path = config_path
        self.default_config = {
            'show_recall': True, 'show_recall_suffix': True, 'show_poke': True,
            'show_voice_to_text': True, 'export_non_friends': True, 'export_format': 'md',
            'html_template': 'default.html', 'show_media_info': False, 'name_style': 'default',
            'name_format': '', 'add_file_header': True, 'parse_protobuf_fields': True,
            'api_export_action': 'save',  # 'save' or 'download'
            # v15.0.8: FTS 全文索引注入开关（默认关闭，需用户主动开启）
            # 开启后：拉取聊天记录/导出时，把对应 FTS DB（buddy_msg_fts/group_msg_fts）中
            # 主 DB 缺失的消息作为补充数据并入，加 [FTS DATA] 标记
            'fts_inject_friend': False,
            'fts_inject_group':  False,
        }
        self.config = self.load_config()

    def load_config(self):
        config_file_path = self.config_path
        if not os.path.exists(config_file_path):
            if getattr(sys, 'frozen', False):
                config_file_path = os.path.join(os.path.dirname(sys.executable), _CONFIG_FILENAME)
        
        if os.path.exists(config_file_path):
            # v15.0.4 修复：用 utf-8-sig 自动剥 BOM
            # 根因：Notepad / PowerShell Set-Content / 部分编辑器会写入 UTF-8 BOM
            #       旧代码用 encoding='utf-8' 不会自动剥 BOM，json.load() 抛 JSONDecodeError
            #       触发 except → 返回 default_config（export_format='md'）→ 用户看到 'md' 而非文件实际值
            for _enc in ('utf-8-sig', 'utf-8'):
                try:
                    with open(config_file_path, 'r', encoding=_enc) as f:
                        loaded_config = json.load(f)
                    config = self.default_config.copy()
                    config.update(loaded_config)
                    return config
                except (json.JSONDecodeError, TypeError):
                    if _enc == 'utf-8-sig':
                        # 再用 utf-8-sig 失败，说明文件确实坏了
                        continue
                    print(f"警告: 配置文件 '{config_file_path}' 格式错误，将使用默认配置。")
                    logger.warning(f"配置文件 '{config_file_path}' 格式错误，将使用默认配置。")
                    break
        else:
             print(f"提示: 未找到配置文件 '{_CONFIG_FILENAME}', 将使用默认配置并尝试在程序目录创建。")
             logger.info(f"未找到配置文件 '{_CONFIG_FILENAME}', 将使用默认配置并尝试在程序目录创建。")
        return self.default_config

    def save_config(self, new_config=None):
        if new_config: self.config.update(new_config)
        save_path = self.config_path
        if getattr(sys, 'frozen', False):
            save_path = os.path.join(os.path.dirname(sys.executable), _CONFIG_FILENAME)
        try:
            # v15.0.4: 显式 encoding='utf-8' + 不写 BOM（避免后续 load_config BOM 问题）
            with open(save_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
            print(f"配置已保存到: {save_path}")
            logger.info(f"配置已保存到: {save_path}")
        except IOError as e:
            print(f"错误: 无法保存配置文件到 '{save_path}'。 {e}")
            logger.error(f"无法保存配置文件到 '{save_path}'。 {e}")

class ProfileManager:
    """
    负责从profile_info.db和group_info.db加载和管理所有用户、好友、群聊和分组信息。
    """
    def __init__(self, profile_db_path, group_info_db_path):
        self.profile_db_path = f"file:{profile_db_path}?mode=ro"
        self.group_info_db_path = f"file:{group_info_db_path}?mode=ro" if group_info_db_path else None
        self.my_uid, self.my_qq = "", ""
        self.all_users, self.friend_uids, self.non_friend_uids = {}, set(), []
        self.friend_groups, self.chat_groups = {}, {}
        self.qq_to_uid_map = {}
        self.uin_to_uid_map = {}

    def load_data(self):
        msg = f"\n正在从 '{os.path.basename(self.profile_db_path.replace('file:', '').split('?')[0])}' 加载用户信息..."
        print(msg); logger.info(msg.strip())
        con = None
        try:
            # V6.7 FIX: Set text_factory after connection for compatibility with older Python versions.
            con = sqlite3.connect(self.profile_db_path, uri=True)
            con.text_factory = lambda b: b.decode('utf-8', 'ignore')
            cur = con.cursor()
            self._load_my_uid(cur)
            self._load_friend_groups(cur)
            self._load_all_profiles(cur)
            self._enrich_friends_info(cur)
            if self.my_uid in self.all_users:
                self.my_qq = self.all_users[self.my_uid].get('qq', 'master')
            print("用户信息加载完毕。"); logger.info("用户信息加载完毕。")
        except sqlite3.Error as e:
            err_msg = f"\n读取身份数据库时发生严重错误: {e}"
            print(err_msg); logger.critical(err_msg.strip())
        finally:
            if con:
                con.close()
        
        self.discover_chat_groups_from_map()
        
        if self.group_info_db_path and GROUP_INFO_DB_CON:
            msg = f"正在从 '{os.path.basename(self.group_info_db_path.replace('file:', '').split('?')[0])}' 加载群组信息..."
            print(msg); logger.info(msg)
            try:
                self._load_group_data(GROUP_INFO_DB_CON.cursor())
                print("群组信息加载完毕。"); logger.info("群组信息加载完毕。")
            except sqlite3.Error as e:
                 err_msg = f"\n读取群组数据库时发生错误: {e}"
                 print(err_msg); logger.error(err_msg.strip())

    def discover_chat_groups_from_map(self):
        for uid, uin in GROUP_UID_TO_UIN_MAP.items():
            # v1.1.1: a missing UIN no longer hides the group (dissolved groups).
            uin_text = str(uin) if uin not in (None, '', 0, '0') else ''
            if uid not in self.chat_groups:
                 self.chat_groups[uid] = {
                     'id': uid, 'uin': uin_text,
                     'name': f"群聊({uin_text})" if uin_text else "群聊(未知群号)",
                     'members': {}, 'essences':[], 'bulletins':[], 'notifications':[]
                }
            if uin_text:
                self.uin_to_uid_map[uin_text] = uid


    def _parse_notify_pb(self, pb_bytes):
        if not pb_bytes: return '未知', '未知'
        try:
            decoded, _ = blackboxprotobuf.decode_message(pb_bytes)
            uid = decoded.get('1', b'').decode('utf-8', 'ignore')
            name = decoded.get('2', b'').decode('utf-8', 'ignore')
            return uid or '未知', name or '未知'
        except Exception: return '解析失败', '解析失败'

    def _load_group_data(self, cur):
        """ V6重构：从 group_info.db 加载所有群聊数据，并遵循优先级原则。"""
        try:
            cur.execute(f'SELECT "60001", "60007" FROM {GROUP_DETAIL_TABLE}')
            for group_uin, name in cur.fetchall():
                group_uid = GROUP_UIN_TO_UID_MAP.get(str(group_uin))
                if group_uid and group_uid in self.chat_groups:
                    self.chat_groups[group_uid].update({'uin': group_uin, 'name': name or f"群聊({group_uin})"})
        except sqlite3.Error as e:
            warn_msg = f"警告：无法从主群信息表 '{GROUP_DETAIL_TABLE}' 加载数据: {e}"
            print(warn_msg); logger.warning(warn_msg)

        try:
            query = f'SELECT "1000", "1002", "20002", "64003", "64007", "64008", "64010", "64016", "64035", "64023", "60001" FROM {GROUP_MEMBER_TABLE}'
            cur.execute(query)
            for uid, uin, nick, card, join, last_speak, is_admin, is_member, level, title, group_uin in cur.fetchall():
                group_uid = GROUP_UIN_TO_UID_MAP.get(str(group_uin))
                if group_uid and group_uid in self.chat_groups:
                    self.chat_groups[group_uid]['members'][uid] = {
                        'uid': uid, 'qq': uin, 'nickname': nick, 'card_name': card, 'join_time': join,
                        'last_speak_time': last_speak, 'is_admin': is_admin == 1,
                        'is_member': is_member == 0, 'level': level, 'title': title
                    }
        except sqlite3.Error as e:
            warn_msg = f"警告：无法加载群成员信息: {e}"
            print(warn_msg); logger.warning(warn_msg)
        
        try:
            cur.execute(f'SELECT "60221", "60216", "60005", "60006" FROM {GROUP_LIST_TABLE}')
            active_uins = set()
            for uin, announcement, max_members, current_members in cur.fetchall():
                active_uins.add(uin)
                group_uid = GROUP_UIN_TO_UID_MAP.get(str(uin))
                if group_uid and group_uid in self.chat_groups:
                    self.chat_groups[group_uid].update({
                        'max_members': max_members,
                        'current_members': current_members,
                        'bulletins': [{'content': announcement}] if announcement else []
                    })
            for group in self.chat_groups.values():
                if group.get('uin') not in active_uins:
                    group['is_left'] = True
        except sqlite3.Error as e:
            warn_msg = f"警告: 无法从 '{GROUP_LIST_TABLE}' 表加载补充群信息: {e}"
            print(warn_msg); logger.warning(warn_msg)

        try:
            cur.execute(f'SELECT "60001", "67501", "67503", "67504", "67505", "67506", "67507", "67508" FROM {GROUP_ESSENCE_TABLE}')
            for group_uin, msg_seq, sender_uin, sender_nick, status, op_uin, op_nick, op_time in cur.fetchall():
                group_uid = GROUP_UIN_TO_UID_MAP.get(str(group_uin))
                if group_uid in self.chat_groups:
                    if 'essences' not in self.chat_groups[group_uid]: self.chat_groups[group_uid]['essences'] = []
                    self.chat_groups[group_uid]['essences'].append({
                        "group_uin": group_uin, "msg_seq": msg_seq, "sender_uin": sender_uin, "sender_nick": sender_nick,
                        "status": "设为精华" if status == 1 else "取消精华", "op_uin": op_uin, "op_nick": op_nick, "op_time": op_time
                    })
        except sqlite3.Error as e:
            warn_msg = f"警告：无法加载精华消息: {e}"
            print(warn_msg); logger.warning(warn_msg)

        try:
            cur.execute(f'SELECT * FROM {GROUP_NOTIFY_TABLE}')
            cols = [description[0] for description in cur.description]
            for row in cur.fetchall():
                row_dict = dict(zip(cols, row))
                group_info_pb = row_dict.get("61004")
                if not group_info_pb: continue
                
                try:
                    decoded, _ = blackboxprotobuf.decode_message(group_info_pb)
                    group_uin = decoded.get('1')
                except Exception: continue

                group_uid = GROUP_UIN_TO_UID_MAP.get(str(group_uin))
                if group_uid in self.chat_groups:
                    op_uid, op_name = self._parse_notify_pb(row_dict.get("61006"))
                    target_uid, target_name = self._parse_notify_pb(row_dict.get("61005"))
                    raw_xml = row_dict.get("61025", b'').decode('utf-8', 'ignore') if isinstance(row_dict.get("61025"), bytes) else row_dict.get("61025")
                    
                    if 'notifications' not in self.chat_groups[group_uid]: self.chat_groups[group_uid]['notifications'] = []
                    
                    self.chat_groups[group_uid]['notifications'].append({
                        "msg_time": int(row_dict.get("61001", 0) / 1000),
                        "state": NOTIFY_TYPE_MAP.get(row_dict.get("61002"), f"未知({row_dict.get('61002')})"),
                        "verify_status": NOTIFY_STATUS_MAP.get(row_dict.get("61003"), f"未知({row_dict.get('61003')})"),
                        "operator_uid": op_uid, "operator_name": op_name,
                        "target_uid": target_uid, "target_name": target_name,
                        "op_time": row_dict.get("61008"),
                        "reason": row_dict.get("61010"),
                        "system_msg": row_dict.get("61011"),
                        "raw_xml_details": raw_xml
                    })
        except sqlite3.Error as e:
            warn_msg = f"警告：无法加载群通知: {e}"
            print(warn_msg); logger.warning(warn_msg)


    def _load_my_uid(self, cur):
        cur.execute(f'SELECT "{PROF_COL_UID}" FROM {CATEGORY_LIST_TABLE} LIMIT 1')
        result = cur.fetchone()
        if not result or not result[0]:
            err_msg = f"错误: 无法在 '{CATEGORY_LIST_TABLE}' 表中找到主人UID。"
            print(err_msg); logger.critical(err_msg)
        self.my_uid = result[0]

    def _load_friend_groups(self, cur):
        cur.execute(f'SELECT "{PROF_COL_GROUP_LIST_PB}" FROM {CATEGORY_LIST_TABLE} LIMIT 1')
        pb_data = cur.fetchone()
        if not pb_data or not pb_data[0]: return
        decoded, _ = blackboxprotobuf.decode_message(pb_data[0])
        group_list_data = decoded.get(PROF_COL_GROUP_LIST_PB)
        if not group_list_data: return
        groups = group_list_data if isinstance(group_list_data, list) else [group_list_data]
        for group in groups:
            group_id = group.get(PB_GROUP_ID)
            group_name = group.get(PB_GROUP_NAME, b'').decode('utf-8', 'ignore')
            if group_id is not None and group_name:
                self.friend_groups[group_id] = group_name

    def _load_all_profiles(self, cur):
        query = f'SELECT "{PROF_COL_UID}", "{PROF_COL_QQ}", "{PROF_COL_NICKNAME}", "{PROF_COL_REMARK}" FROM {PROFILE_INFO_TABLE}'
        cur.execute(query)
        for uid, qq, nickname, remark in cur.fetchall():
            self.all_users[uid] = {
                'uid': uid, 'qq': qq or uid, 'nickname': nickname or '', 'remark': remark or '',
                'is_friend': False, 'group_id': -1
            }
            if qq:
                self.qq_to_uid_map[str(qq)] = uid

    def _enrich_friends_info(self, cur):
        query = f'SELECT "{PROF_COL_UID}", "{PROF_COL_QQ}", "{PROF_COL_GROUP_ID}" FROM {BUDDY_LIST_TABLE}'
        cur.execute(query)
        for friend_uid, friend_qq, friend_group_id in cur.fetchall():
            self.friend_uids.add(friend_uid)
            if friend_uid in self.all_users:
                self.all_users[friend_uid]['is_friend'] = True
                self.all_users[friend_uid]['group_id'] = friend_group_id if friend_group_id is not None else -1
                if friend_qq: self.all_users[friend_uid]['qq'] = friend_qq

    def load_non_friends(self, config_mgr):
        if not config_mgr.config.get('export_non_friends', True):
            self.non_friend_uids = []; return
        msg_db_hash = _calculate_sha256(DB_PATH)
        try:
            if os.path.exists(NON_FRIENDS_CACHE_PATH):
                with open(NON_FRIENDS_CACHE_PATH, 'r', encoding='utf-8') as f:
                    cache_data = json.load(f)
                    if cache_data.get('msg_db_hash') == msg_db_hash:
                        self.non_friend_uids = cache_data.get('uids', [])
                        msg = f"已从缓存加载 {len(self.non_friend_uids)} 个非好友/临时会话用户。"
                        print(msg); logger.info(msg)
                        return
        except (json.JSONDecodeError, IOError) as e:
            warn_msg = f"警告：读取非好友缓存文件失败: {e}"
            print(warn_msg); logger.warning(warn_msg)

        msg = "正在扫描消息数据库以识别非好友/临时会话..."
        print(msg); logger.info(msg)
        if not os.path.exists(DB_PATH):
            err_msg = f"错误: 消息数据库文件 '{DB_PATH}' 不存在。"
            print(err_msg); logger.error(err_msg)
            return
        all_peer_uids = set()
        con = None
        try:
            # V6.7 FIX: Set text_factory after connection for compatibility.
            con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            con.text_factory = lambda b: b.decode('utf-8', 'ignore')
            cur = con.cursor()
            cur.execute(f"SELECT DISTINCT `{COL_C2C_PEER_UID}` FROM {TABLE_NAME_C2C}")
            for row in cur.fetchall():
                if row[0]: all_peer_uids.add(row[0])
        except sqlite3.Error as e:
            err_msg = f"错误: 扫描消息数据库时出错: {e}"
            print(err_msg); logger.error(err_msg)
            return
        finally:
            if con:
                con.close()

        potential_non_friends = all_peer_uids - self.friend_uids - {self.my_uid}
        valid_non_friends = [uid for uid in potential_non_friends if self.all_users.get(uid, {}).get('nickname')]
        self.non_friend_uids = sorted(list(valid_non_friends))
        msg = f"扫描完成，发现 {len(self.non_friend_uids)} 个有效的非好友/临时会话用户。"
        print(msg); logger.info(msg)
        try:
            with open(NON_FRIENDS_CACHE_PATH, 'w', encoding='utf-8') as f:
                json.dump({'msg_db_hash': msg_db_hash, 'uids': self.non_friend_uids}, f, ensure_ascii=False)
        except IOError as e:
            warn_msg = f"警告: 无法写入非好友缓存文件: {e}"
            print(warn_msg); logger.warning(warn_msg)

    def get_display_name(self, uid, style='default', custom_format="", group_uid=None):
        if group_uid and uid:
            group_info = self.chat_groups.get(str(group_uid))
            if group_info:
                member_info = group_info.get('members', {}).get(uid)
                if member_info and member_info.get('card_name'):
                    return member_info['card_name']
        user = self.all_users.get(uid)
        if not user: return uid
        qq, nickname, remark = user.get('qq', uid), user.get('nickname', ''), user.get('remark', '')
        default_name = remark or nickname or str(qq)
        if style == 'default': return default_name
        if style == 'nickname': return nickname or str(qq)
        if style == 'qq': return str(qq)
        if style == 'uid': return uid
        if style == 'custom':
            return custom_format.format(nickname=nickname or "N/A", remark=remark or "N/A", qq=str(qq), uid=uid)
        return default_name

    def get_filename(self, uid, timestamp_str, export_format='md'):
        ext = f".{export_format}"
        user = self.all_users.get(uid)
        if not user: return f"{uid}{timestamp_str}{ext}"
        qq, nickname, remark = str(user.get('qq', uid)), user.get('nickname', ''), user.get('remark', '')
        name_part, remark_part = nickname or qq, f"(备注-{remark})" if remark else ""
        is_non_friend_tag = "_[非好友]" if not user.get('is_friend', False) else ""
        safe_name_part = re.sub(r'[\\/*?:"<>|]', "_", name_part) or qq
        safe_remark_part = re.sub(r'[\\/*?:"<>|]', "_", remark_part)
        return f"{qq}{is_non_friend_tag}_{safe_name_part}{safe_remark_part}{timestamp_str}{ext}"

# --- Utility Functions ---
def _calculate_sha256(filepath):
    sha256_hash = hashlib.sha256()
    try:
        with open(filepath, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()
    except Exception: return "N/A"
def get_placeholder(value, placeholder="N/A"): return value if value and str(value) != "0" else placeholder
def format_timestamp(ts, fmt="%Y-%m-%d %H:%M:%S"):
    try: return datetime.fromtimestamp(ts).strftime(fmt)
    except (TypeError, ValueError): return f"时间戳({ts})"
def _sanitize_newlines(text: str): return str(text).replace("\n", "[%\\n%]")
def is_port_in_use(port: int, host: str = '127.0.0.1') -> bool:
    """检查指定端口是否被占用"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((host, port)) == 0

def _parse_flexible_timestamp(time_str, is_end_time=False):
    """
    解析 'YYYY-MM-DD HH:MM:SS' 或 'YYYY-MM-DD' 格式的时间字符串。
    如果只提供日期，则自动附加一天的开始/结束时间。
    """
    if not time_str:
        return None
    try:
        return datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        try:
            dt_obj = datetime.strptime(time_str, "%Y-%m-%d")
            if is_end_time:
                dt_obj = dt_obj.replace(hour=23, minute=59, second=59)
            return dt_obj.timestamp()
        except ValueError:
            err_msg = f"错误: 无效的日期时间格式 '{time_str}'. 请使用 'YYYY-MM-DD' 或 'YYYY-MM-DD HH:MM:SS'。"
            print(err_msg); logger.error(err_msg)
            return None

def get_db_fields(db_name: str = None):
    """v13.8: 支持按 DB 过滤；当 db_name 为 None 时返回所有列。
    每条结果含 `desc` 字段（来自 per-DB 字典），UI 切换 DB 时会重新调用本函数。
    """
    all_cols = {}
    for db_key, db_con in DB_CONNECTIONS.items():
        if not db_con: continue
        if db_name and db_key != db_name: continue
        try:
            cur = db_con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cur.fetchall()]
            for table in tables:
                cur.execute(f"PRAGMA table_info('{table}')")
                for row in cur.fetchall():
                    col_name = row[1]
                    if col_name not in all_cols:
                        all_cols[col_name] = _get_field_desc(db_key, col_name)
        except sqlite3.Error as e:
            err_msg = f"错误: 扫描数据库字段失败: {e}"
            print(err_msg); logger.error(err_msg)
    sorted_cols = sorted(all_cols.keys(), key=lambda c: (len(c), c))
    return [{"name": col, "desc": all_cols[col]} for col in sorted_cols]

def _scan_db_schema(db_con, db_name: str = None):
    """v13.8: 支持传入 db_name 以使用 per-DB 描述字典。"""
    if not db_con: return []
    try:
        cur = db_con.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = []
        for row in cur.fetchall():
            table_name = row[0]
            cur.execute(f"PRAGMA table_info('{table_name}')")
            columns = [{"name": col[1], "desc": _get_field_desc(db_name, col[1])} for col in cur.fetchall()]
            tables.append({"name": table_name, "columns": columns})
        return tables
    except sqlite3.Error as e:
        err_msg = f"扫描数据库结构时出错: {e}"
        print(err_msg); logger.error(err_msg)
        return []

# --- 消息解析函数 ---
def _extract_readable_text(data: bytes) -> str or None:
    if not data: return None
    try:
        decoded_str = data.decode("utf-8", errors="replace")
        pattern = r"[a-zA-Z0-9\u4e00-\u9fa5\s.,!?;:\'\"()\[\]{}_\-+=*/\\|<>@#$%^&~]+"
        fragments = re.findall(pattern, decoded_str)
        return max(fragments, key=len).strip() if fragments else None
    except Exception: return None

def _safe_decode(value) -> str:
    """v13.9+: 安全地将 protobuf 字段值转换为 str（兼容 bytes/str/dict/其他类型）。

    - bytes/bytearray → utf-8 decode
    - str → 原样
    - dict/list/None → ''
    - 其他 → str(value)
    """
    if isinstance(value, (bytes, bytearray)):
        return value.decode('utf-8', 'ignore')
    if isinstance(value, str):
        return value
    if value is None:
        return ''
    if isinstance(value, (dict, list, tuple, set)):
        return ''
    try:
        return str(value)
    except Exception:
        return ''

def _parse_single_segment(segment: dict, export_config: dict) -> str:
    if not isinstance(segment, dict): return ""
    msg_type = segment.get(PB_MSG_TYPE)
    
    if msg_type == 6:
        is_interactive_from_subtype = (segment.get(PB_MSG_SUBTYPE) == 5)
        action_id = segment.get(PB_INTERACTIVE_EMOJI_ID) or segment.get(PB_INTERACTIVE_EMOJI_ID_IN_QUOTE)
        if is_interactive_from_subtype or (action_id in INTERACTIVE_EMOJI_MAP):
            action_text = INTERACTIVE_EMOJI_MAP.get(action_id, "未知互动")
            return f"[互动表情: {action_text}]"
        else:
            desc = segment.get(PB_EMOJI_DESC, b'').decode('utf-8', 'ignore')
            # v13.5+: 若 desc 缺失但有 emoji_id，输出 [表情: <id>] 让 _enrich_emoji_in_text 用 emoji.db 反查
            if desc:
                return f"[QQ表情: {desc.lstrip('/')}]"
            emoji_id = None
            for k in ('81211', '181011'):
                v = segment.get(k)
                if v is not None:
                    try: emoji_id = int(v)
                    except Exception: emoji_id = str(v)
                    break
            if emoji_id is not None and 'emoji.decrypt.db' in DB_CONNECTIONS:
                return f"[表情: {emoji_id}]"
            return "[QQ表情]"
            
    if msg_type == 2:
        subtype = segment.get(PB_MSG_SUBTYPE)
        if subtype == 7:
            # v13.9-fix: PB_STICKER_DESC 列表元素可能是 int / bytes / str（防御性）
            desc_list = segment.get(PB_STICKER_DESC, [])
            if desc_list:
                first = desc_list[0]
                if isinstance(first, (bytes, bytearray)):
                    return first.decode('utf-8', 'ignore')
                if isinstance(first, str):
                    return first
                return str(first) if first else "[动画表情]"
            return "[动画表情]"
        if subtype in [1, 2]:
            # v13.9-fix: PB_APOLLO_TEXT 字段在某些消息里是 dict（嵌套 message），需要防御性处理
            apollo_raw = segment.get(PB_APOLLO_TEXT, b'')
            if isinstance(apollo_raw, dict):
                # 嵌套 dict 视为空（提取不到文本）
                apollo_text = ''
            elif isinstance(apollo_raw, (bytes, bytearray)):
                apollo_text = apollo_raw.decode('utf-8', 'ignore')
            elif isinstance(apollo_raw, str):
                apollo_text = apollo_raw
            else:
                apollo_text = str(apollo_raw) if apollo_raw else ''
            return f"[超级QQ秀: {apollo_text}]" if apollo_text else "[动画表情]"
        tag = "[闪照" if segment.get(PB_IMAGE_IS_FLASH) == 1 else "[图片"
        if export_config.get('show_media_info'):
            width, height = segment.get(PB_IMG_WIDTH), segment.get(PB_IMG_HEIGHT)
            if width and height: return f"{tag} {width}x{height}]"
        return f"{tag}]"

    if msg_type == 3:
        # v13.9-fix: PB_FILE_NAME 字段可能为 dict（嵌套 message），需防御
        fname_raw = segment.get(PB_FILE_NAME, b'')
        if isinstance(fname_raw, dict):
            filename = ''
        elif isinstance(fname_raw, (bytes, bytearray)):
            filename = fname_raw.decode('utf-8', 'ignore')
        elif isinstance(fname_raw, str):
            filename = fname_raw
        else:
            filename = str(fname_raw) if fname_raw else ''
        return f"[文件: {filename}]" if filename else "[文件]"
        
    if msg_type == 5:
        if export_config.get('show_media_info'):
            width, height, duration_sec = segment.get(PB_VID_WIDTH, 0), segment.get(PB_VID_HEIGHT, 0), segment.get(PB_VID_DURATION, 0)
            parts = [f"{width}x{height}"] if width > 0 and height > 0 else []
            if duration_sec > 0: parts.append(f"{duration_sec // 60:02d}:{duration_sec % 60:02d}")
            if parts: return f"[视频 {' '.join(parts)}]"
        return f"[视频]"

    if msg_type == 4:
        duration = segment.get(PB_VOICE_DURATION)
        return f'[语音] {duration}"' if isinstance(duration, int) and duration > 0 else "[语音]"
        
    if msg_type == 9:
        title = segment.get("48403", {}).get(PB_REDPACKET_TITLE, b"").decode("utf-8", "ignore")
        rp_type = segment.get(PB_REDPACKET_TYPE)
        rp_map = {2: "普通红包", 6: "口令红包", 15: "语音红包"}
        return f"[{rp_map.get(rp_type, '红包')}] {title}"
            
    if msg_type == 11 and PB_MARKET_FACE_TEXT in segment: return _sanitize_newlines(_safe_decode(segment[PB_MARKET_FACE_TEXT]))
    if msg_type == 27:
        return _sanitize_newlines(_safe_decode(segment.get(PB_GIFT_TEXT, b''))) or "[礼物]"
    if msg_type == 28:
        return f"[{_sanitize_newlines(_safe_decode(segment.get(PB_LOCATION_SHARE_TEXT, b'')))}]" or "[位置共享]"
    if PB_TEXT_CONTENT in segment: return _sanitize_newlines(_safe_decode(segment.get(PB_TEXT_CONTENT, b"")))
    return f"[{MSG_TYPE_MAP.get(msg_type, '消息')}]"

# v13.7: 修复 self-closing tag (/>) 残尾问题 + 兼容 <qq uin="X" col="Y" .../> 多属性
# - UID/NOR/URL 正则都匹配整段标签，捕获 value，整体替换为 value
_GTIP_UID_RE = re.compile(r'<qq\s+[^>]*?uin\s*=\s*"\s*`?\s*([^"`\s]+)\s*`?\s*"[^>]*?/?>', re.IGNORECASE)
_GTIP_NOR_RE = re.compile(r'<nor\s+[^>]*?txt\s*=\s*"\s*`?\s*([^"`]*?)\s*`?\s*"[^>]*?/?>', re.IGNORECASE)
_GTIP_URL_RE = re.compile(r'<url\s+[^>]*?txt\s*=\s*"\s*`?\s*([^"`]+?)\s*`?\s*"[^>]*?/?>', re.IGNORECASE)
_GTIP_TAG_STRIP_RE = re.compile(r'<[^>]+>')
# 灰条消息可能含有的特殊 proto 字段（v13.6+ 兼容字段名变体）
PB_GRAYTIP_HONOR_XML = "48205"   # 荣誉变更（龙王/勋章）
PB_GRAYTIP_ESSENCE_XML = "48207" # 精华消息设置


def _strip_gtip_xml(xml: str) -> str:
    """将 <gtip> XML 简化为可读纯文本（兜底方案，避免原样吐 XML）。

    例：`<gtip><qq uin="A"/><nor txt="拍了拍"/><qq uin="B"/><nor txt="的肩"/></gtip>`
        → `A 拍了拍 B 的肩`
    """
    if not xml:
        return ""
    # 1. 把 <qq uin="xxx"/> 替换为昵称占位
    text = _GTIP_UID_RE.sub(lambda m: f"[{m.group(1)}]", xml)
    # 2. 把 <nor txt="xxx"/> 替换为纯文本
    text = _GTIP_NOR_RE.sub(lambda m: m.group(1) or "", text)
    # 3. 把 <url jp="..." txt="xxx"/> 替换为纯文本
    text = _GTIP_URL_RE.sub(lambda m: m.group(1) or "", text)
    # 4. 去掉所有剩余的 XML 标签（<img/> 等）
    text = _GTIP_TAG_STRIP_RE.sub("", text)
    # 5. 合并连续空白
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _decode_interactive_gray_tip(segment: dict, profile_mgr, name_style, name_format) -> dict or None:
    """v13.6: 健壮化解析 <gtip> 拍一拍/互动消息。

    兼容 XML 属性带反引号/多余空格的格式：
        `<gtip><qq uin=" `u_xxx` " col="1"/><img .../><nor txt="捏了捏"/>
              <qq uin=" `u_yyy` " col="1"/><nor txt="的脸"/></gtip>`
    兼容两种根标签：`<gtip>` 和 `<gtip align="center">`
    解析失败时回退到纯文本（剥掉 XML 标签），不再原样吐 XML。
    """
    try:
        xml = segment.get(PB_GRAYTIP_INTERACTIVE_XML, b"")
        if isinstance(xml, bytes):
            xml = xml.decode("utf-8", "ignore")
        elif not isinstance(xml, str):
            return None
        # 兜底剥根标签（兼容 <gtip align="center"> / <gtip>）
        if not xml:
            return None
        uids = _GTIP_UID_RE.findall(xml)
        texts = _GTIP_NOR_RE.findall(xml)
        verb = ""
        suffix = ""
        if len(uids) >= 2 and len(texts) >= 1:
            actor = profile_mgr.get_display_name(uids[0], name_style, name_format)
            target = profile_mgr.get_display_name(uids[1], name_style, name_format)
            verb = _sanitize_newlines(texts[0] or "戳了戳")
            suffix = _sanitize_newlines(texts[1]) if len(texts) > 1 else ""
            return {"type": "interactive_tip", "actor": actor, "target": target, "verb": verb, "suffix": suffix}
        # v13.6 兜底：解析失败时不返回 None，而是返回纯文本结果
        cleaned = _strip_gtip_xml(xml)
        if cleaned:
            return {"type": "interactive_tip_fallback", "actor": "", "target": "", "verb": cleaned, "suffix": ""}
        return None
    except Exception:
        return None


def _decode_honor_gray_tip(segment: dict, profile_mgr, name_style, name_format) -> dict or None:
    """v13.6: 解析荣誉变更消息（龙王/勋章等）。

    典型 XML 形态：
        `<gtip align="center"><qq uin="u_xxx" col="3"/><nor txt="夺走了"/>
         <qq uin="u_yyy" nm="昵称" col="3"/><nor txt="的"/>
         <img src="..."/><url jp="..." col="3" txt="龙王"/><nor txt="标识"/></gtip>`
    """
    try:
        xml = segment.get(PB_GRAYTIP_HONOR_XML, b"")
        if isinstance(xml, bytes):
            xml = xml.decode("utf-8", "ignore")
        elif not isinstance(xml, str):
            return None
        if not xml or "<gtip" not in xml:
            return None
        uids = _GTIP_UID_RE.findall(xml)
        honor_match = _GTIP_URL_RE.findall(xml)
        if len(uids) >= 2 and honor_match:
            actor = profile_mgr.get_display_name(uids[0], name_style, name_format)
            target = profile_mgr.get_display_name(uids[1], name_style, name_format)
            honor = honor_match[0] or "群荣誉"
            return {"type": "honor_tip", "actor": actor, "target": target, "honor": honor}
        # 兜底
        cleaned = _strip_gtip_xml(xml)
        if cleaned:
            return {"type": "interactive_tip_fallback", "actor": "", "target": "", "verb": cleaned, "suffix": ""}
        return None
    except Exception:
        return None


def _decode_essence_gray_tip(segment: dict, profile_mgr, name_style, name_format) -> dict or None:
    """v13.6: 解析精华消息设置提示。

    典型形态：`<gtip><qq uin="operator"/><nor txt="将"/><qq uin="sender"/><nor txt="的消息设为精华"/></gtip>`
    """
    try:
        xml = segment.get(PB_GRAYTIP_ESSENCE_XML, b"")
        if isinstance(xml, bytes):
            xml = xml.decode("utf-8", "ignore")
        elif not isinstance(xml, str):
            return None
        if not xml or "<gtip" not in xml:
            return None
        uids = _GTIP_UID_RE.findall(xml)
        if len(uids) >= 2:
            operator = profile_mgr.get_display_name(uids[0], name_style, name_format)
            sender = profile_mgr.get_display_name(uids[1], name_style, name_format)
            return {"type": "essence_tip", "operator": operator, "sender": sender}
        cleaned = _strip_gtip_xml(xml)
        if cleaned:
            return {"type": "interactive_tip_fallback", "actor": "", "target": "", "verb": cleaned, "suffix": ""}
        return None
    except Exception:
        return None


def decode_gray_tip(segment: dict, profile_mgr, name_style, name_format, export_config) -> str or None:
    # v13.6: 调度顺序 interactive → honor → essence → recall → fallback text strip
    interactive = _decode_interactive_gray_tip(segment, profile_mgr, name_style, name_format)
    if interactive:
        if interactive.get("type") == "interactive_tip":
            # v13.8: 必须返回 str（dict 会导致调用方 " ".join(parts) 抛 TypeError，被 except 吞掉后 fallback 吐原始 XML）
            if not export_config.get('show_poke'):
                return None
            actor = interactive.get("actor", "")
            verb = interactive.get("verb", "戳了戳")
            target = interactive.get("target", "")
            suffix = interactive.get("suffix", "")
            return f"[系统提示] {actor} {verb} {target}{suffix}".strip()
        if interactive.get("type") == "interactive_tip_fallback":
            # 兜底纯文本直接返回
            return f"[系统提示] {interactive.get('verb', '')}"
        return f"[系统提示] {_strip_gtip_xml(json.dumps(interactive, ensure_ascii=False))}"

    honor = _decode_honor_gray_tip(segment, profile_mgr, name_style, name_format)
    if honor:
        if honor.get("type") == "honor_tip":
            return f"[系统提示] {honor.get('actor', '')} 夺走了 {honor.get('target', '')} 的 {honor.get('honor', '群荣誉')}标识"
        return f"[系统提示] {honor.get('verb', '')}"

    essence = _decode_essence_gray_tip(segment, profile_mgr, name_style, name_format)
    if essence:
        if essence.get("type") == "essence_tip":
            return f"[系统提示] {essence.get('operator', '')} 将 {essence.get('sender', '')} 的消息设为精华"
        return f"[系统提示] {essence.get('verb', '')}"

    if PB_RECALLER_UID in segment:
        if not export_config.get('show_recall'): return None
        recaller_uid = (segment.get(PB_RECALLER_UID) or b'').decode('utf-8', 'ignore')
        display_name = profile_mgr.get_display_name(recaller_uid, name_style, name_format)
        if display_name == recaller_uid:
            display_name = (segment.get(PB_RECALLER_NAME) or b'').decode('utf-8', 'ignore') or recaller_uid
        recall_suffix = ""
        if export_config.get('show_recall_suffix'):
            recall_suffix = _sanitize_newlines((segment.get(PB_RECALL_SUFFIX) or b'').decode('utf-8', 'ignore'))
        return f"[{display_name} 撤回了一条消息{f' {recall_suffix}' if recall_suffix else ''}]"

    # v13.6 终极兜底：segment 里有任何 <gtip> XML 字段都尝试剥 XML 后返回
    for gtip_field in (PB_GRAYTIP_INTERACTIVE_XML, PB_GRAYTIP_HONOR_XML, PB_GRAYTIP_ESSENCE_XML):
        raw = segment.get(gtip_field, b"")
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "ignore")
        if isinstance(raw, str) and raw:
            cleaned = _strip_gtip_xml(raw)
            if cleaned:
                return f"[系统提示] {cleaned}"
    return None

def decode_ark_message(segment: dict) -> str or None:
    try:
        json_str = (segment.get(PB_ARK_JSON) or b'').decode("utf-8", "ignore")
        if not json_str: return None
        data = json.loads(json_str)
        app, prompt = data.get("app"), data.get("prompt", "")
        if app == "com.tencent.map" and data.get("view") == "LocationShare":
            loc_data = data.get('meta', {}).get('Location.Search', {})
            return f"[位置: {get_placeholder(loc_data.get('name'), '未知')} | 地址: {get_placeholder(loc_data.get('address'), '无')}]"
        if app == "com.tencent.music.lua" and data.get("view") == "music":
            music_data = data.get('meta', {}).get('music', {})
            return f"[分享] {get_placeholder(music_data.get('title'))} - {get_placeholder(music_data.get('desc'))}"
        if any(k in prompt for k in ["推荐联系人", "QQ小程序", "聊天记录"]): return _sanitize_newlines(prompt)
        return None
    except Exception: return "[卡片-解析失败]"

def decode_message_content(content, timestamp, profile_mgr, name_style, name_format, export_config, is_timeline=False, msgid=None, file_info=None, chat_type=None) -> list or None:
    if not content: return None
    # v15.0.8: FTS 注入的明文消息直接返回（不走 protobuf 解码）
    # FTS DB 的 41701 字段是纯文本，直接用作消息内容
    if _is_fts_plaintext_content(content):
        plaintext = _extract_fts_plaintext(content)
        if plaintext:
            return [f'[FTS DATA] {plaintext}']
        return None
    try:
        decoded, _ = blackboxprotobuf.decode_message(content)
        segments_data = decoded.get(PB_MSG_CONTAINER)
        if segments_data is None: return ["[结构错误: 未找到消息容器]"]
        segments = segments_data if isinstance(segments_data, list) else [segments_data]
        parts = []
        for seg in segments:
            if not isinstance(seg, dict): continue
            msg_type = seg.get(PB_MSG_TYPE)
            part = None
            if msg_type not in MSG_TYPE_MAP: continue

            # v13.6: 优先检查 <gtip> 灰条消息字段，避免 msg_type=1 走 text 分支吐出原始 XML
            has_gtip = any(
                (seg.get(f, b"") if not isinstance(seg.get(f), str) else seg.get(f))
                for f in (PB_GRAYTIP_INTERACTIVE_XML, PB_GRAYTIP_HONOR_XML, PB_GRAYTIP_ESSENCE_XML)
            )
            if has_gtip:
                part = decode_gray_tip(seg, profile_mgr, name_style, name_format, export_config)
                if part: parts.append(str(part)); continue
            if msg_type == 1: part = _sanitize_newlines(seg.get(PB_TEXT_CONTENT, b"").decode("utf-8", "ignore"))
            elif msg_type == 7:
                ts = seg.get(PB_REPLY_ORIGIN_TS)
                origin_content = MESSAGE_CONTENT_CACHE.get(ts) or SALVAGE_CACHE.get(ts)
                if not origin_content:
                    origin_content = _sanitize_newlines(seg.get(PB_REPLY_ORIGIN_SUMMARY_TEXT, b"").decode("utf-8", "ignore"))
                    if not origin_content and seg.get(PB_REPLY_ORIGIN_OBJ):
                        origin_objs = seg.get(PB_REPLY_ORIGIN_OBJ)
                        origin_objs = origin_objs if isinstance(origin_objs, list) else [origin_objs]
                        origin_content = " ".join(filter(None, [_parse_single_segment(o, export_config) for o in origin_objs]))
                s_uid = seg.get(PB_REPLY_ORIGIN_SENDER_UID, b"").decode("utf-8")
                sender = profile_mgr.get_display_name(get_placeholder(s_uid), name_style, name_format)
                if is_timeline:
                    r_uid = seg.get(PB_REPLY_ORIGIN_RECEIVER_UID, b"").decode("utf-8")
                    receiver_user = profile_mgr.all_users.get(r_uid)
                    if receiver_user:
                         receiver = profile_mgr.get_display_name(get_placeholder(r_uid), name_style, name_format)
                    else:
                        receiver_group = profile_mgr.chat_groups.get(r_uid)
                        receiver = receiver_group.get('name', r_uid) if receiver_group else r_uid
                    part = f"[引用→{format_timestamp(ts)} {sender} → {receiver}: {origin_content}]"
                else: part = f"[引用→{format_timestamp(ts)} {sender}: {origin_content}]"
            elif msg_type == 21:
                status = seg.get(PB_CALL_STATUS, b"").decode("utf-8", "ignore")
                call_type = "视频通话" if seg.get(PB_CALL_TYPE) == 2 else "语音通话"
                part = f"[{call_type}] {status}"
            elif msg_type == 4:
                text_raw = seg.get(PB_VOICE_TO_TEXT, b"").decode("utf-8", "ignore")
                part = f"[语音] 转文字：{_sanitize_newlines(text_raw)}" if text_raw and export_config.get('show_voice_to_text') else "[语音]"
            elif msg_type == 8: part = decode_gray_tip(seg, profile_mgr, name_style, name_format, export_config)
            elif msg_type == 10: part = decode_ark_message(seg)
            else: part = _parse_single_segment(seg, export_config)
            if part: parts.append(str(part))  # v13.8: 防御性 str() 包装
        # v15.0.9: 已移除 TEMP-DEBUG v13.9 DMC-SEG/DMC-PARTS/ENRICH-IN 日志（每条消息都打导致日志爆炸 + 拖慢 export）
        if parts:
            joined = " ".join(parts).replace('[%\\n%]', '\n')
            joined = _enrich_text_with_optional_dbs(joined, str(msgid or ''), msgid_str=str(timestamp or ''), file_info=file_info)
            # v15.0.9 重构: FTS 兜底检查移到 caller 端（process_and_write / WebSocket / REST）
            #   原因：DMC 内有多个 return 点（L1090/L1101/L1185/L1200），在 DMC 内做 FTS 检查
            #   会漏掉 L1101 ([结构错误]) 和 L1200 ([解码失败-B64]) 这两个 early return 路径
            # v13.11+: 把 files_in_chat.db 中的文件元数据 inline 到 text 末尾（统一在 DMC 内做，避免 WebSocket/REST/Export 三处重复）
            if file_info and '📎' not in joined:
                inline = ' '.join(_format_attachment_inline(a) for a in file_info if isinstance(a, dict))
                if inline:
                    joined = (joined + ' ' + inline) if joined else inline
            # v13.11+: 兜底 — 对于 [文件: filename] 但 DB 中无 file_info 的消息，从 protobuf 文本中提取文件名
            # 生成 inline 格式 (有 DB 时优先用 size，没有时只显示文件名)
            elif '[文件' in joined and '📎' not in joined:
                inline = _format_file_inline_from_text(joined, file_info)
                if inline:
                    joined = (joined + ' ' + inline) if joined else inline
                # v13.11-fix: 处理 [文件] 空文件名情况（protobuf 缺少 PB_FILE_NAME）
                elif re.search(r'\[文件\]', joined) and not _FILE_TEXT_RE.search(joined):
                    # 没文件名时仍附加一个 generic inline 标识，让用户看到 optional DB 已加载
                    joined = joined + ' 📎 [文件]'
            return [joined]
        return None
    except Exception as e:
        # v13.9-debug: 记录 except 路径调用 + 异常信息
        if 'NTOSFull::' in str(content) or '/storage/emulated/0/' in str(content):
            import traceback
            logger.warning(f'[v13.9-DMC-EXCEPT] msgid={msgid} exc={type(e).__name__}: {e} tb={traceback.format_exc()[-500:]}')
        salvaged = _extract_readable_text(content)
        if salvaged:
            SALVAGE_CACHE[timestamp] = salvaged
            salvaged_text = _sanitize_newlines(salvaged)
            # v13.9-fix: fallback 路径也要走富化（裸 NTOSFull 路径、文件 URL 等）
            if 'NTOSFull::' in salvaged_text or '/storage/emulated/0/' in salvaged_text or '/download?appid=' in salvaged_text or '[表情:' in salvaged_text:
                salvaged_text = _enrich_text_with_optional_dbs(salvaged_text, str(msgid or ''), msgid_str=str(timestamp or ''), file_info=file_info)
            return [salvaged_text]
        return [f"[解码失败-B64] {base64.b64encode(content).decode('ascii')}"]

# --- 文件写入函数 ---
def _generate_text_header(config: dict, rows: list, scope_info: dict) -> str:
    """根据导出配置和范围，动态生成用于TXT/MD的文件头字符串"""
    if not config['export_config'].get('add_file_header', False) or not rows:
        return ""
        
    profile_mgr = config['profile_mgr']
    
    msg_db_hash = _calculate_sha256(DB_PATH)
    profile_db_hash = _calculate_sha256(PROFILE_DB_PATH)
    gen_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    start_time, end_time = format_timestamp(rows[0][0]), format_timestamp(rows[-1][0])
    my_info = profile_mgr.all_users.get(profile_mgr.my_uid, {})
    master_name, master_qq = my_info.get('nickname', '未知'), my_info.get('qq', '未知')
    
    scope_text = "未知范围"
    scope_type = scope_info.get('type')
    if scope_type == 'individual':
        friend_uid = scope_info['friend_uid']
        friend_info = profile_mgr.all_users.get(friend_uid, {})
        friend_nick = friend_info.get('nickname', friend_uid)
        friend_remark = friend_info.get('remark')
        remark_str = f" ({friend_remark})" if friend_remark else ""
        scope_text = f"{master_name} 与 {friend_nick}{remark_str} 的聊天"
    elif scope_type == 'group':
        group_uid = scope_info['group_uid']
        group_info = profile_mgr.chat_groups.get(group_uid, {})
        group_name = group_info.get('name', group_uid)
        group_uin = group_info.get('uin') or '未知群号'
        scope_text = f"群聊 \"{group_name}\" ({group_uin}) 的聊天记录"
    elif scope_type == 'timeline':
        title = scope_info.get('title', '多会话时间线')
        participants_details = "\n"
        if scope_info.get('friend_details'):
            participants_details += "包含的个人:\n"
            for user in scope_info['friend_details']:
                participants_details += f"- {user['name']} ({user['id']})\n"
        if scope_info.get('group_details'):
            participants_details += "包含的群聊:\n"
            for group in scope_info['group_details']:
                participants_details += f"- {group['name']} ({group['id']})\n"
        scope_text = f"{title}{participants_details}"

    style_map = {'default': "昵称/备注", 'nickname': "昵称", 'qq': "QQ号码", 'uid': "UID", 'custom': "组合标识"}
    identifier_style_text = style_map.get(config['name_style'], "未知")

    included_features = []
    cfg = config['export_config']
    if cfg.get('show_recall'): included_features.append("撤回提示")
    if cfg.get('show_poke'): included_features.append("拍一拍/戳一戳")
    if cfg.get('show_voice_to_text'): included_features.append("语音转文字")
    hint_text = "此文件由脚本自动生成。记录包含文本、图片、引用"
    if included_features:
        hint_text += f"、{'、'.join(included_features)}"
    hint_text += "等消息。部分Ark卡片、系统消息和未知类型的消息可能被简化或忽略，旨在尽可能还原原始对话顺序和内容。"

    header = (
        "QQ 聊天记录归档\n\n"
        "数据来源:\n"
        f"- nt_msg.decrypt.db (sha256): {msg_db_hash}\n"
        f"- profile_info.decrypt.db (sha256): {profile_db_hash}\n\n"
        f"文件生成时间: {gen_time}\n"
        f"记录开始时间: {start_time}\n"
        f"记录结束时间: {end_time}\n\n"
        f"主人账号: {master_name} ({master_qq})\n"
        f"聊天范围: {scope_text}\n"
        f"用户标识: {identifier_style_text}\n\n"
        f"提示: {hint_text}\n\n"
        f"{'-'*40}\n\n"
    )
    return header

def _generate_html_header(config: dict, rows: list, scope_info: dict) -> str:
    """根据导出配置和范围，动态生成文件头的HTML字符串"""
    if not config['export_config'].get('add_file_header', False) or not rows:
        return ""
        
    profile_mgr = config['profile_mgr']
    
    def safe_escape(value):
        return html.escape(html.unescape(str(value)))

    msg_db_hash = _calculate_sha256(DB_PATH)
    profile_db_hash = _calculate_sha256(PROFILE_DB_PATH)
    gen_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    start_time = format_timestamp(rows[0][0])
    end_time = format_timestamp(rows[-1][0])

    my_info = profile_mgr.all_users.get(profile_mgr.my_uid, {})
    master_name = my_info.get('nickname', '未知')
    master_qq = my_info.get('qq', '未知')
    
    scope_text = "未知范围"
    scope_type = scope_info.get('type')
    if scope_type == 'individual':
        friend_uid = scope_info['friend_uid']
        friend_info = profile_mgr.all_users.get(friend_uid, {})
        friend_nick = friend_info.get('nickname', friend_uid)
        friend_remark = friend_info.get('remark')
        remark_str = f" ({safe_escape(friend_remark)})" if friend_remark else ""
        scope_text = f"{safe_escape(master_name)} 与 {safe_escape(friend_nick)}{remark_str} 的聊天"
    elif scope_type == 'group':
        group_uid = scope_info['group_uid']
        group_info = profile_mgr.chat_groups.get(group_uid, {})
        group_name = group_info.get('name', group_uid)
        group_uin = group_info.get('uin') or '未知群号'
        scope_text = f"群聊 \"{safe_escape(group_name)}\" ({group_uin}) 的聊天记录"
    elif scope_type == 'timeline':
        title = safe_escape(scope_info.get('title', '多会话时间线'))
        participants_details = "<div>"
        if scope_info.get('friend_details'):
            participants_details += "<strong>包含的个人:</strong><ul>"
            for user in scope_info['friend_details']:
                participants_details += f"<li>{safe_escape(user['name'])} ({safe_escape(user['id'])})</li>"
            participants_details += "</ul>"
        if scope_info.get('group_details'):
            participants_details += "<strong>包含的群聊:</strong><ul>"
            for group in scope_info['group_details']:
                participants_details += f"<li>{safe_escape(group['name'])} ({safe_escape(group['id'])})</li>"
            participants_details += "</ul>"
        participants_details += "</div>"
        scope_text = f"{title}{participants_details}"

    style_map = {'default': "昵称/备注", 'nickname': "昵称", 'qq': "QQ号码", 'uid': "UID", 'custom': "组合标识"}
    identifier_style_text = style_map.get(config['name_style'], "未知")

    included_features = []
    cfg = config['export_config']
    if cfg.get('show_recall'): included_features.append("撤回提示")
    if cfg.get('show_poke'): included_features.append("拍一拍/戳一戳")
    if cfg.get('show_voice_to_text'): included_features.append("语音转文字")
    hint_text = "此文件由脚本自动生成。记录包含文本、图片、引用"
    if included_features:
        hint_text += f"、{'、'.join(included_features)}"
    hint_text += "等消息。部分Ark卡片、系统消息和未知类型的消息可能被简化或忽略，旨在尽可能还原原始对话顺序和内容。"

    header_html = (
        '<div class="header">\n'
        '    <h1>QQ 聊天记录归档</h1>\n'
        '    <div class="header-group data-source">\n'
        '        <p><strong>数据来源:</strong></p>\n'
        f'        <p>- nt_msg.decrypt.db (sha256): code>{msg_db_hash}</code></p>\n'
        f'        <p>- profile_info.decrypt.db (sha256): <code>{profile_db_hash}</code></p>\n'
        '    </div>\n'
        '    <div class="header-group time-info">\n'
        f'        <p><strong>文件生成时间:</strong> {gen_time}</p>\n'
        f'        <p><strong>记录开始时间:</strong> {start_time}</p>\n'
        f'        <p><strong>记录结束时间:</strong> {end_time}</p>\n'
        '    </div>\n'
        '    <div class="header-group scope-info">\n'
        f'        <p><strong>主人账号:</strong> {safe_escape(master_name)} ({safe_escape(master_qq)})</p>\n'
        f'        <p><strong>聊天范围:</strong> {scope_text}</p>\n'
        f'        <p><strong>用户标识:</strong> {identifier_style_text}</p>\n'
        '    </div>\n'
        '    <div class="header-group hint-info">\n'
        f'        <p><strong>提示:</strong> {html.escape(hint_text)}</p>\n'
        '    </div>\n'
        '</div>'
    )
    return header_html

def _write_txt(f, rows, profile_mgr, config):
    """将聊天记录写入纯文本文件"""
    name_style = config.get('name_style', 'default')
    name_format = config.get('name_format', '')
    count = 0
    is_timeline = config['is_timeline']
    is_group = config.get('is_group', False)
    file_map = config.get('file_map') or {}  # v13.11+: 文件元数据富化

    for row in rows:
        ts, s_uid, p_uid, content = row[:4]
        rowid = row[-1] if len(row) >= 5 else None  # v13.11+: rowid 在最后
        chat_type = row[4] if is_timeline else ('group' if is_group else 'c2c')
        group_uid = p_uid if chat_type == 'group' else None
        fi = file_map.get(str(rowid), []) if file_map and rowid is not None else None

        parts = decode_message_content(content, ts, profile_mgr, name_style, name_format, config['export_config'], is_timeline, msgid=str(rowid or ts), file_info=fi)
        if not parts: continue
        # v15.0.9: caller 端 FTS 兜底（覆盖 DMC 所有 return 路径，包括 [解码失败-B64]）
        parts = _apply_fts_fallback_to_parts(parts, str(rowid or ts), chat_type)

        is_reply = isinstance(parts[0], str) and parts[0].startswith('[引用→')
        text = " ".join(str(p) for p in parts if not isinstance(p, dict))

        if not is_reply: MESSAGE_CONTENT_CACHE[ts] = text

        time = format_timestamp(ts)
        first_part = parts[0]

        # v13.9: parts 都是 str（v13.8 修复后 decode_gray_tip 不再返回 dict）
        # 通过 [系统提示] 前缀判断系统消息
        if isinstance(first_part, str) and first_part.startswith('[系统提示]'):
            line = f"[{time}] {first_part}\n"
        else:
            sender = profile_mgr.get_display_name(get_placeholder(s_uid), name_style, name_format, group_uid=group_uid)
            if sender == "N/A": sender = "[系统提示]"

            if is_timeline:
                receiver_name = ""
                if chat_type == 'c2c':
                    receiver_uid = profile_mgr.my_uid if s_uid == p_uid else p_uid
                    receiver_name = profile_mgr.get_display_name(get_placeholder(receiver_uid), name_style, name_format)
                elif chat_type == 'group':
                    group = profile_mgr.chat_groups.get(p_uid)
                    receiver_name = f"群聊({group.get('name', p_uid)})" if group else f"群聊({p_uid})"
                line = f"[{time}] {sender} -> {receiver_name}: {text}\n"
            else:
                line = f"[{time}] {sender}: {text}\n"
        f.write(line)
        count += 1
    return count

def _write_md(f, rows, profile_mgr, config):
    """将聊天记录写入Markdown文件"""
    name_style = config.get('name_style', 'default')
    name_format = config.get('name_format', '')
    count = 0
    last_date = None
    last_sender_key = None
    last_element_was_quote = False
    is_timeline = config['is_timeline']
    is_group = config.get('is_group', False)
    file_map = config.get('file_map') or {}  # v13.11+: 文件元数据富化

    for row in rows:
        ts, s_uid, p_uid, content = row[:4]
        rowid = row[-1] if len(row) >= 5 else None  # v13.11+: rowid 在最后
        chat_type = row[4] if is_timeline else ('group' if is_group else 'c2c')
        group_uid = p_uid if chat_type == 'group' else None
        fi = file_map.get(str(rowid), []) if file_map and rowid is not None else None

        parts = decode_message_content(content, ts, profile_mgr, name_style, name_format, config['export_config'], is_timeline, msgid=str(rowid or ts), file_info=fi)
        if not parts: continue
        # v15.0.9: caller 端 FTS 兜底（覆盖 DMC 所有 return 路径，包括 [解码失败-B64]）
        parts = _apply_fts_fallback_to_parts(parts, str(rowid or ts), chat_type)
        dt_object = datetime.fromtimestamp(ts)
        current_date, current_time = dt_object.strftime("%Y-%m-%d"), dt_object.strftime("%H:%M:%S")

        # v13.9: 通过 [系统提示] 前缀判断系统消息（v13.8 后 decode_gray_tip 返回 str）
        _is_system_tip = len(parts) > 0 and isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        sender_display = profile_mgr.get_display_name(get_placeholder(s_uid), name_style, name_format, group_uid=group_uid)
        if sender_display == "N/A" or _is_system_tip:
            sender_key = "[系统提示]"
        elif is_timeline:
            receiver_name = ""
            if chat_type == 'c2c':
                receiver_uid = profile_mgr.my_uid if s_uid == p_uid else p_uid
                receiver_name = profile_mgr.get_display_name(get_placeholder(receiver_uid), name_style, name_format)
            elif chat_type == 'group':
                group = profile_mgr.chat_groups.get(p_uid)
                receiver_name = f"群聊({group.get('name', p_uid)})" if group else f"群聊({p_uid})"
            sender_key = f"{sender_display} -> {receiver_name}"
        else:
            sender_key = sender_display

        if current_date != last_date:
            if last_date and not last_element_was_quote: f.write("\n")
            f.write(f"# {current_date}\n")
            last_date, last_sender_key, last_element_was_quote = current_date, None, False
        
        if sender_key != last_sender_key:
            if not last_element_was_quote: f.write("\n")
            f.write(f"### {sender_key}\n")
            last_sender_key, last_element_was_quote = sender_key, False

        main_text_parts, quote_content = [], ""
        is_reply = isinstance(parts[0], str) and parts[0].startswith('[引用→')

        # v13.9: parts 都是 str，通过 [系统提示] 前缀判断
        is_system_tip = isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        if not is_reply and is_system_tip:
            # 系统消息：直接使用解码后的文本（已含 [系统提示] 前缀）
            main_text_parts.append(parts[0])
        else:
            for p in parts:
                p_str = str(p)
                match = re.search(r'\[引用→(.*)\]', p_str)
                if match: quote_content = match.group(1)
                else: main_text_parts.append(p_str)
        
        main_text = " ".join(main_text_parts)
        if not is_reply: MESSAGE_CONTENT_CACHE[ts] = main_text
        if sender_key == "[系统提示]" and main_text.startswith('[') and main_text.endswith(']'): main_text = main_text[1:-1]

        f.write(f"* {current_time} {main_text}\n")
        if quote_content:
            f.write(f"  > {quote_content}\n\n")
            last_element_was_quote = True
        else:
            last_element_was_quote = False
        
        count += 1
    return count

def _write_html(f, rows, profile_mgr, config, scope_info):
    """将聊天记录写入HTML文件"""
    template_filename = config['export_config'].get('html_template', 'default.html')
    template_path = os.path.join(TEMPLATE_DIR_PATH, template_filename)

    try:
        with open(template_path, 'r', encoding='utf-8') as tpl_f:
            template_str = tpl_f.read()
    except FileNotFoundError:
        f.write(f"<h1>错误</h1><p>HTML模板文件 '{template_filename}' 未在 '{TEMPLATE_DIR_PATH}' 文件夹中找到。</p>")
        return 0
    except Exception as e:
        f.write(f"<h1>错误</h1><p>读取HTML模板文件时出错: {e}</p>")
        return 0

    name_style, name_format = config.get('name_style', 'default'), config.get('name_format', '')
    def safe_escape(value): return html.escape(html.unescape(str(value)))
    
    header_html = _generate_html_header(config, rows, scope_info)
    content_html_parts, last_date, last_sender_key = [], None, None
    is_timeline = config['is_timeline']
    is_group = config.get('is_group', False)
    file_map = config.get('file_map') or {}  # v13.11+: 文件元数据富化

    def close_open_tags():
        if last_sender_key: content_html_parts.append('</div></div>') 
        if last_date: content_html_parts.append('</div></details>')

    for row in rows:
        ts, s_uid, p_uid, content = row[:4]
        rowid = row[-1] if len(row) >= 5 else None  # v13.11+: rowid 在最后
        chat_type = row[4] if is_timeline else ('group' if is_group else 'c2c')
        group_uid = p_uid if chat_type == 'group' else None
        fi = file_map.get(str(rowid), []) if file_map and rowid is not None else None
        parts = decode_message_content(content, ts, profile_mgr, name_style, name_format, config['export_config'], is_timeline, msgid=str(rowid or ts), file_info=fi)
        if not parts: continue
        # v15.0.9: caller 端 FTS 兜底（覆盖 DMC 所有 return 路径，包括 [解码失败-B64]）
        parts = _apply_fts_fallback_to_parts(parts, str(rowid or ts), chat_type)
        dt_object = datetime.fromtimestamp(ts)
        current_date, current_time = dt_object.strftime("%Y-%m-%d"), dt_object.strftime("%H:%M:%S")

        # v13.9: 通过 [系统提示] 前缀判断系统消息（v13.8 后 decode_gray_tip 返回 str）
        _is_system_tip = len(parts) > 0 and isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        sender_display = profile_mgr.get_display_name(get_placeholder(s_uid), name_style, name_format, group_uid=group_uid)
        if sender_display == "N/A" or _is_system_tip:
            sender_key = "[系统提示]"
        elif is_timeline:
            receiver_name = ""
            if chat_type == 'c2c':
                receiver_uid = profile_mgr.my_uid if s_uid == p_uid else p_uid
                receiver_name = profile_mgr.get_display_name(get_placeholder(receiver_uid), name_style, name_format)
            elif chat_type == 'group':
                group = profile_mgr.chat_groups.get(p_uid)
                receiver_name = f"群聊({group.get('name', p_uid)})" if group else f"群聊({p_uid})"
            sender_key = f"{sender_display} -> {receiver_name}"
        else:
            sender_key = sender_display

        if current_date != last_date:
            close_open_tags()
            content_html_parts.append(f'<details class="date-block" open><summary>{current_date}</summary><div class="chat-day-content">')
            last_date, last_sender_key = current_date, None
        
        if sender_key != last_sender_key:
            if last_sender_key: content_html_parts.append('</div></div>')
            speaker_class = "is-self" if s_uid == profile_mgr.my_uid else "is-other"
            if sender_key == "[系统提示]":
                content_html_parts.append('<div class="system-message-container"><div class="message-block">')
            else:
                content_html_parts.append(f'<div class="sender-message-group {speaker_class}">')
                content_html_parts.append(f'<div class="sender">{safe_escape(sender_key)}</div>')
                content_html_parts.append('<div class="message-block">')
            last_sender_key = sender_key

        main_text_parts, quote_content = [], ""
        is_reply = isinstance(parts[0], str) and parts[0].startswith('[引用→')

        # v13.9: parts 都是 str，通过 [系统提示] 前缀判断
        is_system_tip = isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        if not is_reply and is_system_tip:
            # 系统消息：直接使用解码后的文本
            main_text_parts.append(parts[0])
        else:
            for p in parts:
                p_str = str(p)
                match = re.search(r'\[引用→(.*)\]', p_str)
                if match: quote_content = match.group(1)
                else: main_text_parts.append(p_str)
        
        main_text = " ".join(main_text_parts)
        if not is_reply: MESSAGE_CONTENT_CACHE[ts] = main_text
        escaped_main_text = safe_escape(main_text).replace('[%\\n%]', '<br>')
        
        if sender_key == "[系统提示]":
             if escaped_main_text.startswith('[') and escaped_main_text.endswith(']'): escaped_main_text = escaped_main_text[1:-1]
             content_html_parts.append(f'<div class="sys-message">{escaped_main_text}</div>')
        else:
            content_html_parts.append(f'<div class="message-item"><span class="timestamp">{current_time}</span><span class="message-content">{escaped_main_text}</span></div>')

        if quote_content:
            escaped_quote = safe_escape(quote_content).replace('[%\\n%]', '<br>')
            content_html_parts.append(f'<div class="reply-container"><blockquote>{escaped_quote}</blockquote></div>')

    close_open_tags()
    final_html = template_str.replace('{{file_header}}', header_html).replace('{{chat_content}}', '\n'.join(content_html_parts))
    f.write(final_html)
    return len(rows)

def process_and_write(output_path, rows, profile_mgr, config, scope_info):
    """处理并写入文件，返回 (写入的条目数, 文件路径)"""
    export_format = config.get('export_format', 'md')
    is_timeline = config.get('is_timeline', False)
    is_group = scope_info.get('type') == 'group'

    # v15.0.9 性能优化：批量预取 FTS 兜底 map（避免 N+1 SQL）
    #   - 群聊: 从 group_msg_fts 拉所有可能需要 fallback 的 msgid（即 FTS 全部 msgid）
    #   - 私聊: 从 buddy_msg_fts 拉
    #   - 一次 SQL 查询，替代每条消息 1 次查询
    #   - DMC 内通过 _enrich_text_with_fts_fallback 用 precomputed_fts_map 参数访问
    #   - 只在"可能"有 fallback 触发场景时拉（群/私聊 + FTS DB 已加载）
    _CURRENT_EXPORT_FTS_CACHE.clear()
    if not is_timeline and rows:
        _chat_type_for_fts = 'group' if is_group else 'friend'
        try:
            # 收集所有 rowid 作为 FTS 查询的 msgid
            _all_msgids = [str(r[-1]) for r in rows if len(r) >= 5 and r[-1] is not None]
            if _all_msgids:
                # query_fts_by_msgids 内部已支持批量，1 次 SQL 拉全
                _CURRENT_EXPORT_FTS_CACHE[_chat_type_for_fts] = query_fts_by_msgids(_chat_type_for_fts, _all_msgids)
                logger.info(f'[v15.0.9-FTS-PREFETCH] chat_type={_chat_type_for_fts} msgids={len(_all_msgids)} fts_hits={len(_CURRENT_EXPORT_FTS_CACHE[_chat_type_for_fts])}')
        except Exception as e:
            logger.warning(f'[v15.0.9-FTS-PREFETCH] 失败: {e}')
            _CURRENT_EXPORT_FTS_CACHE.clear()

    # v13.11+: 预取 file_map（按 rowid → [file_info]），供 decode_message_content 走富化
    file_map = {}
    if 'files_in_chat.decrypt.db' in DB_CONNECTIONS and rows:
        # v13.11+: rowid 统一在 row tuple 最后（兼容 timeline 的 6-tuple 和非 timeline 的 5-tuple）
        # v15.0.8: 排除 FTS plaintext 注入行（content 是 marker 包装的纯文本，无对应文件）
        rowids = [r[-1] for r in rows if len(r) >= 5 and r[-1] is not None and not _is_fts_plaintext_content(r[3])]
        if rowids:
            try:
                files_con = DB_CONNECTIONS['files_in_chat.decrypt.db']
                placeholders = ','.join('?' * len(rowids))
                files_cur = files_con.cursor()
                files_cur.execute(
                    f'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                    f'"45402" AS file_name, "45405" AS file_size, "45406" AS file_md5, '
                    f'"40010" AS file_type, "45403" AS file_name_no_ext, "45404" AS file_ext, '
                    f'"40050" AS msg_time '
                    f'FROM files_in_chat_table WHERE "40001" IN ({placeholders})',
                    rowids
                )
                for fr in files_cur.fetchall():
                    fr_d = _row_to_dict(fr, files_cur)
                    mid = str(fr_d.get('msgid') or '')
                    if mid not in file_map:
                        file_map[mid] = []
                    ft = fr_d.get('file_type')
                    file_map[mid].append({
                        'name': fr_d.get('file_name'),
                        'size': fr_d.get('file_size'),
                        'md5': fr_d.get('file_md5'),
                        'file_type': ft,
                        'file_type_label': _file_type_label(ft, fr_d.get('file_name_no_ext'), fr_d.get('file_ext')),
                        'file_name_no_ext': fr_d.get('file_name_no_ext'),
                        'file_ext': fr_d.get('file_ext'),
                        'peer_uid': fr_d.get('peer_uid'),
                        'sender_uid': fr_d.get('sender_uid'),
                        'msg_time': fr_d.get('msg_time'),
                    })
            except sqlite3.Error as e:
                logger.warning(f"导出流程联动 files_in_chat.db 失败: {e}")

    # v13.11+: 把 file_map 放进 config 传给 _write_* 函数
    write_config = {**config, 'is_group': is_group, 'file_map': file_map}

    # 第一次过滤：把 file_info 注入 decode_message_content（注意 valid_rows 用 file_map 的副本）
    valid_rows = []
    for r in rows:
        ts, s_uid, p_uid, content = r[0], r[1], r[2], r[3]
        rowid = r[-1] if len(r) >= 5 else None
        fi = file_map.get(str(rowid), []) if file_map and rowid is not None else None
        if decode_message_content(content, ts, profile_mgr, config['name_style'], config['name_format'], config['export_config'], is_timeline, msgid=str(rowid or ts), file_info=fi):
            valid_rows.append(r)
    if not valid_rows:
        return 0, None

    with open(output_path, "w", encoding="utf-8-sig", newline='') as f:
        if export_format == 'html':
            count = _write_html(f, valid_rows, profile_mgr, write_config, scope_info)
        else:
            f.write(_generate_text_header(write_config, valid_rows, scope_info))
            if export_format == 'md':
                count = _write_md(f, valid_rows, profile_mgr, write_config)
            else:
                count = _write_txt(f, valid_rows, profile_mgr, write_config)

    # v15.0.9: 清理 FTS 批量预取缓存（防止下次 export 误用）
    _CURRENT_EXPORT_FTS_CACHE.clear()

    return count, output_path

def _write_json(f, rows_as_dicts):
    """将字典列表写入JSON文件，并处理bytes类型。"""
    processed_rows = []
    for row in rows_as_dicts:
        processed_row = {}
        for key, value in row.items():
            if isinstance(value, bytes):
                processed_row[key] = base64.b64encode(value).decode('ascii')
            else:
                processed_row[key] = value
        processed_rows.append(processed_row)
    
    json.dump(processed_rows, f, indent=4, ensure_ascii=False)
    return len(processed_rows)

def _write_csv(f, rows_as_dicts, field_names):
    """将字典列表写入CSV文件。"""
    if not rows_as_dicts: return 0
    writer = csv.DictWriter(f, fieldnames=field_names)
    writer.writeheader()
    
    for row in rows_as_dicts:
        processed_row = {}
        for key, value in row.items():
            if isinstance(value, bytes):
                try:
                    processed_row[key] = value.decode('utf-8', 'ignore')
                except:
                    processed_row[key] = base64.b64encode(value).decode('ascii')
            else:
                processed_row[key] = value
        writer.writerow(processed_row)
    return len(rows_as_dicts)

# --- WebSocket Handlers ---
async def send_json(websocket, data):
    # Determine if it's a data-intensive message and prepare log content
    log_data_type = data.get("type")
    data_intensive_types = ["initial_data", "chat_history", "db_fields", "db_info"]
    is_intensive = log_data_type in data_intensive_types

    if is_intensive:
        summary = {k: v for k, v in data.items() if k not in ["history", "friends", "groups", "fields", "data"]}
        summary['...data omitted...'] = True
        log_message = json.dumps(summary, ensure_ascii=False)
        console_log_message = json.dumps(summary, ensure_ascii=False, indent=2)
    else:
        log_message = json.dumps(data, ensure_ascii=False)
        console_log_message = json.dumps(data, ensure_ascii=False, indent=2)

    # Log to file (level is handled by setup_logging)
    logger.debug(f"SEND -> {log_message}")

    # Log to console if --log is enabled
    if LOG_TO_CONSOLE:
        print(f"[LOG] SEND -> {console_log_message}")
    
    # Send the full, original data to the client
    await websocket.send(json.dumps(data, ensure_ascii=False))

async def handle_get_initial_data(websocket):
    if not PROFILE_MGR: await send_json(websocket, {"type": "error", "message": "Profile manager not initialized."}); return
    friend_groups = {gid: {"name": name, "users": []} for gid, name in PROFILE_MGR.friend_groups.items()}
    friend_groups[-1] = {"name": "默认分组", "users": []}
    for uid in PROFILE_MGR.friend_uids:
        user_info = PROFILE_MGR.all_users.get(uid)
        if user_info:
            gid = user_info.get('group_id', -1)
            if gid not in friend_groups: gid = -1
            # 防御性转大整数为字符串（防 JS 精度丢失）—— 与 API 版 get_friends_data_for_api 保持一致
            friend_groups[gid]['users'].append(_row_to_json_safe(user_info))
    if PROFILE_MGR.non_friend_uids:
        friend_groups[-2] = {"name": "[非好友/临时会话]", "users": []}
        for uid in PROFILE_MGR.non_friend_uids:
            if uid in PROFILE_MGR.all_users: friend_groups[-2]['users'].append(_row_to_json_safe(PROFILE_MGR.all_users[uid]))
    for gid in friend_groups: friend_groups[gid]['users'].sort(key=lambda u: u.get('remark') or u.get('nickname') or u.get('qq'))

    groups_for_frontend = []
    for g in PROFILE_MGR.chat_groups.values():
        groups_for_frontend.append(_row_to_json_safe({
            'id': g['id'],
            'uin': g.get('uin') or g['id'],
            'name': g.get('name', f"群聊({g.get('uin', '未知')})"),
            'member_count': g.get('current_members', 'N/A'),
            'max_member_count': g.get('max_members', 'N/A')
        }))

    # v15.0.3 修复：每次都从磁盘重新读取 config，避免使用启动时的缓存
    # 根因：CONFIG_MGR.config 在服务器启动时加载一次后就不再更新
    #       当用户/外部程序修改 export_config.json 后，initial_data 仍返回旧的 config
    #       现象：刷新页面后下拉框先显示"新值"（来自 get_state），然后被 initial_data 的"旧值"覆盖
    try:
        fresh_config = CONFIG_MGR.load_config() if CONFIG_MGR else {}
        # 同步内存缓存（避免后续其他命令再次使用旧值）
        if CONFIG_MGR:
            CONFIG_MGR.config = fresh_config
    except Exception:
        fresh_config = CONFIG_MGR.config if CONFIG_MGR else {}
    await send_json(websocket, {
        "type": "initial_data", "my_uid": PROFILE_MGR.my_uid,
        "friends": dict(sorted(friend_groups.items())),
        "groups": sorted(groups_for_frontend, key=lambda g: g['name']),
        "config": fresh_config, "workdir": os.path.abspath(WORK_DIR),
        "config_mtime": os.path.getmtime(CONFIG_MGR.config_path) if CONFIG_MGR and os.path.exists(CONFIG_MGR.config_path) else 0.0
    })

async def handle_get_db_fields(websocket, data=None):
    """v13.8: 支持按 db 参数过滤，返回 per-DB 列描述。
    data 格式: {"db": "nt_msg.decrypt.db"}（可选，None 时返回所有列）
    """
    db_name = None
    if isinstance(data, dict):
        db_name = data.get('db')
    if db_name:
        fields = get_db_fields(db_name=db_name)
    else:
        fields = DB_FIELDS_CACHE
    await send_json(websocket, {"type": "db_fields", "fields": fields, "db": db_name})

async def handle_get_db_info(websocket):
    """v13.5+: 返回所有数据库的表结构信息，并标记 required/optional
    v13.8: 每个 db 调用 _scan_db_schema 时传入 db_name 以使用 per-DB 描述字典
    """
    db_info_payload = {}
    db_required_payload = {}  # 单独记录每个 db 是否必需
    for name, con in DB_CONNECTIONS.items():
        if con:
            db_info_payload[name] = _scan_db_schema(con, db_name=name)
            db_required_payload[name] = name not in _OPTIONAL_DB_FILES
    await send_json(websocket, {
        "type": "db_info",
        "data": db_info_payload,
        "required": db_required_payload,
    })

async def handle_get_chat_history(websocket, data):
    chat_type, chat_id = data.get("type"), data.get("id")
    before_ts, from_ts = data.get("before_ts"), data.get("from_ts")
    if not all([chat_type, chat_id, DB_CON]): return

    cur, history, params, prepend = DB_CON.cursor(), [], [chat_id], False
    table_name, peer_col, group_uid_for_name = (TABLE_NAME_C2C, COL_C2C_PEER_UID, None) if chat_type == 'friend' else (TABLE_NAME_GROUP, COL_GROUP_ID_UID, chat_id)
    # v13.11+: 加 rowid 方便联动 files_in_chat_table
    query = f"SELECT rowid, `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_MSG_CONTENT}` FROM {table_name} WHERE `{peer_col}` = ?"
    
    order_clause = f"ORDER BY `{COL_TIMESTAMP}` DESC"
    limit_clause = "LIMIT 200"

    if before_ts: 
        query += f" AND `{COL_TIMESTAMP}` < ?"
        params.append(before_ts)
        prepend = True
    elif from_ts:
        end_ts = from_ts + 86400 # 修复：获取一整天的数据
        query += f" AND `{COL_TIMESTAMP}` BETWEEN ? AND ?"
        params.extend([from_ts, end_ts])
        order_clause = f"ORDER BY `{COL_TIMESTAMP}` ASC"
        limit_clause = "LIMIT 2000" # 增加单日消息上限
    
    query += f" {order_clause} {limit_clause}"

    cur.execute(query, params)
    results = cur.fetchall()
    if order_clause.endswith("DESC"): results.reverse()

    # v13.11+: 预取 file_map（按 rowid）
    file_map = {}
    if 'files_in_chat.decrypt.db' in DB_CONNECTIONS and results:
        rowids = [r[0] for r in results if r[0] is not None]
        if rowids:
            try:
                files_con = DB_CONNECTIONS['files_in_chat.decrypt.db']
                placeholders = ','.join('?' * len(rowids))
                files_cur = files_con.cursor()
                files_cur.execute(
                    f'SELECT "40001" AS msgid, "45402" AS file_name, "45405" AS file_size, "45406" AS file_md5, "40010" AS file_type, "45403" AS file_name_no_ext, "45404" AS file_ext FROM files_in_chat_table WHERE "40001" IN ({placeholders})',
                    rowids
                )
                for fr in files_cur.fetchall():
                    fr_d = _row_to_dict(fr, files_cur)
                    mid = str(fr_d.get('msgid') or '')
                    if mid not in file_map:
                        file_map[mid] = []
                    ft = fr_d.get('file_type')
                    file_map[mid].append({
                        'name': fr_d.get('file_name'),
                        'size': fr_d.get('file_size'),
                        'md5': fr_d.get('file_md5'),
                        'file_type': ft,
                        'file_type_label': _file_type_label(ft, fr_d.get('file_name_no_ext'), fr_d.get('file_ext')),
                        'file_name_no_ext': fr_d.get('file_name_no_ext'),
                        'file_ext': fr_d.get('file_ext'),
                    })
            except sqlite3.Error as e:
                logger.warning(f"WebSocket 联动 files_in_chat.db 失败: {e}")

    for rowid, ts, s_uid, content in results:
        # v13.9: 把当前消息的 file_info 传给 decode_message_content（如果上下文有缓存）
        cur_files = file_map.get(str(rowid), []) if file_map else None
        parts = decode_message_content(content, ts, PROFILE_MGR, 'default', '', CONFIG_MGR.config,
                                       msgid=str(rowid or ts), file_info=cur_files)
        if not parts: continue
        # v13.9: parts 现在都是 str（v13.8 修复后 decode_gray_tip 不再返回 dict）
        # 通过 [系统提示] 前缀判断是否系统消息
        is_system_tip = len(parts) > 0 and isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        text_parts = [str(p) for p in parts if not isinstance(p, dict)]
        final_text = " ".join(text_parts).replace('[%\\n%]', '\n')

        msg_obj = {
            "ts": ts, "s_uid": s_uid, "text": html.escape(final_text).replace('[%\\n%]', '<br>'),
            "sender_name": PROFILE_MGR.get_display_name(s_uid, group_uid=group_uid_for_name),
            "is_system_tip": is_system_tip
        }
        # v13.11+: 附加 attachments 字段（inline 文件元数据已由 decode_message_content 内部统一处理）
        if cur_files:
            msg_obj['attachments'] = cur_files
        if group_uid_for_name:
            group_info = PROFILE_MGR.chat_groups.get(group_uid_for_name)
            if group_info and s_uid in group_info['members']:
                member_info = group_info['members'][s_uid]
                msg_obj['level'] = member_info.get('level')
                msg_obj['title'] = member_info.get('title')
        # 防御性转大整数为字符串
        history.append(_row_to_json_safe(msg_obj))
        
    await send_json(websocket, {"type": "chat_history", "history": history, "prepend": prepend, "is_date_jump": bool(from_ts)})

async def handle_save_config(websocket, data):
    new_config = data.get("config")
    client_addr = getattr(websocket, 'remote_address', 'unknown')
    if new_config and CONFIG_MGR:
        CONFIG_MGR.save_config(new_config)
        log_operation('CONFIG', 'SAVE', f'client={client_addr} keys={list(new_config.keys()) if isinstance(new_config, dict) else "?"}')
        await send_json(websocket, {"type": "config_saved"})
        PROFILE_MGR.load_non_friends(CONFIG_MGR)
        await handle_get_initial_data(websocket)

async def handle_start_export(websocket, data):
    params = data.get("params", {})
    client_addr = getattr(websocket, 'remote_address', 'unknown')
    log_operation('EXPORT', 'START', f'client={client_addr} mode={params.get("mode")} format={params.get("format")} friends={params.get("friends", "all")} groups={params.get("groups", "all")}')
    await asyncio.get_running_loop().run_in_executor(None, run_export_task_ws, asyncio.get_running_loop(), websocket, params)
    log_operation('EXPORT', 'FINISH', f'client={client_addr} mode={params.get("mode")}')

async def handle_export_extra_group_data(websocket, data):
    client_addr = getattr(websocket, 'remote_address', 'unknown')
    log_operation('EXPORT', 'EXTRA_START', f'client={client_addr} group={data.get("group")} type={data.get("type")}')
    await asyncio.get_running_loop().run_in_executor(None, run_export_extra_task, asyncio.get_running_loop(), websocket, data)
    log_operation('EXPORT', 'EXTRA_FINISH', f'client={client_addr} group={data.get("group")} type={data.get("type")}')

async def handle_start_raw_export(websocket, data):
    params = data.get("params", {})
    client_addr = getattr(websocket, 'remote_address', 'unknown')
    log_operation('EXPORT', 'RAW_START', f'client={client_addr} db={params.get("db")} table={params.get("table")} format={params.get("format")}')
    await asyncio.get_running_loop().run_in_executor(None, run_raw_export_task, asyncio.get_running_loop(), websocket, params)
    log_operation('EXPORT', 'RAW_FINISH', f'client={client_addr} db={params.get("db")} table={params.get("table")}')

# --- Export Tasks ---
def export_one_on_one(config, friend_uid, scope_info, send_status, out_dir=None):
    """导出一个好友的一对一聊天记录, 返回文件路径或None。"""
    profile_mgr, start_ts, end_ts = config['profile_mgr'], config['start_ts'], config['end_ts']
    friend_display_name = profile_mgr.get_display_name(friend_uid)
    
    send_status(f"正在处理: {friend_display_name}...")
    
    query = f"SELECT `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_C2C_PEER_UID}`, `{COL_MSG_CONTENT}`, rowid FROM {TABLE_NAME_C2C}"
    clauses = [f"`{COL_C2C_PEER_UID}` = ?"]
    params = [friend_uid]

    if start_ts and start_ts > 0:
        clauses.append(f"`{COL_TIMESTAMP}` >= ?")
        params.append(start_ts)
    if end_ts and end_ts > 0:
        clauses.append(f"`{COL_TIMESTAMP}` <= ?")
        params.append(end_ts)
    query += f" WHERE {' AND '.join(clauses)} ORDER BY `{COL_TIMESTAMP}` ASC"
    
    cur = DB_CON.cursor()
    cur.execute(query, params)
    rows = cur.fetchall()

    # v15.0.8: FTS 注入（私聊）— 把 buddy_msg_fts 中主 DB 缺失的消息并入
    if _is_fts_injection_enabled('friend') and rows:
        existing_msgids = {str(r[-1]) for r in rows if len(r) >= 5 and r[-1] is not None}
        fts_rows = inject_fts_messages('friend', friend_uid, existing_msgids,
                                       start_ts=start_ts if start_ts and start_ts > 0 else None,
                                       end_ts=end_ts if end_ts and end_ts > 0 else None,
                                       limit=500)
        if fts_rows:
            rows = list(rows) + fts_rows
            rows.sort(key=lambda r: r[0])  # 按 ts 升序
            send_status(f"  [FTS 注入] buddy_msg_fts 补充 {len(fts_rows)} 条")

    if not rows:
        send_status(f"处理完成: {friend_display_name} -> 指定时间内无聊天记录。")
        return None

    output_dir = out_dir or os.path.join(OUTPUT_DIR, "Individual")
    os.makedirs(output_dir, exist_ok=True)
    filename = profile_mgr.get_filename(friend_uid, config['run_timestamp'], config.get('export_format', 'md'))
    path = os.path.join(output_dir, filename)

    process_config = {**config, 'is_timeline': False}
    count, written_path = process_and_write(path, rows, profile_mgr, process_config, scope_info)
    
    if count > 0:
        send_status(f"处理完成: {friend_display_name} -> 共导出 {count} 条消息到 \"{os.path.abspath(path)}\"")
        return written_path
    else:
        send_status(f"处理完成: {friend_display_name} -> 指定时间内无有效消息可导出。")
        return None

def export_group_chat(config, group_uid, scope_info, send_status, output_dir_base=None):
    """导出一个群聊的聊天记录, 返回文件路径或None。"""
    profile_mgr, start_ts, end_ts = config['profile_mgr'], config['start_ts'], config['end_ts']
    group_info = profile_mgr.chat_groups.get(str(group_uid), {})
    group_name = group_info.get('name', group_uid)
    group_uin = group_info.get('uin') or '未知群号'
    
    send_status(f"正在处理群聊: {group_name} ({group_uin})...")
    
    query = f"SELECT `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_GROUP_ID_UID}`, `{COL_MSG_CONTENT}`, rowid FROM {TABLE_NAME_GROUP}"
    clauses = [f"`{COL_GROUP_ID_UID}` = ?"]
    params = [group_uid]

    if start_ts and start_ts > 0:
        clauses.append(f"`{COL_TIMESTAMP}` >= ?"); params.append(start_ts)
    if end_ts and end_ts > 0:
        clauses.append(f"`{COL_TIMESTAMP}` <= ?"); params.append(end_ts)
    query += f" WHERE {' AND '.join(clauses)} ORDER BY `{COL_TIMESTAMP}` ASC"

    cur = DB_CON.cursor()
    cur.execute(query, params)
    rows = cur.fetchall()

    # v15.0.8: FTS 注入（群聊）— 把 group_msg_fts 中主 DB 缺失的消息并入
    if _is_fts_injection_enabled('group') and rows:
        existing_msgids = {str(r[-1]) for r in rows if len(r) >= 5 and r[-1] is not None}
        fts_rows = inject_fts_messages('group', group_uid, existing_msgids,
                                       start_ts=start_ts if start_ts and start_ts > 0 else None,
                                       end_ts=end_ts if end_ts and end_ts > 0 else None,
                                       limit=500)
        if fts_rows:
            rows = list(rows) + fts_rows
            rows.sort(key=lambda r: r[0])  # 按 ts 升序
            send_status(f"  [FTS 注入] group_msg_fts 补充 {len(fts_rows)} 条")

    if not rows:
        send_status(f"处理完成: {group_name} -> 指定时间内无聊天记录。")
        return None

    base_dir = output_dir_base or OUTPUT_DIR
    output_dir = os.path.join(base_dir, "Individual", "Groups")
    os.makedirs(output_dir, exist_ok=True)

    safe_name = re.sub(r'[\\/*?:"<>|]', '_', str(group_name))
    filename = f"群聊_{safe_name}_{group_uin}{config['run_timestamp']}.{config.get('export_format', 'md')}"
    path = os.path.join(output_dir, filename)

    process_config = {**config, 'is_timeline': False}
    count, written_path = process_and_write(path, rows, profile_mgr, process_config, scope_info)

    if count > 0:
        send_status(f"处理完成: {group_name} -> 共导出 {count} 条消息到 \"{os.path.abspath(path)}\"")
        return written_path
    else:
        send_status(f"处理完成: {group_name} -> 指定时间内无有效消息可导出。")
        return None


def export_timeline(config, friend_uids, group_uids, scope_info, send_status, output_dir_base=None):
    """执行全局时间线导出, 返回文件路径或None。"""
    send_status("正在执行“全局时间线”导出...")
    start_ts, end_ts = config['start_ts'], config['end_ts']

    base_queries = []
    params = []

    time_clauses = []
    time_params = []
    if start_ts and start_ts > 0:
        time_clauses.append(f"`{COL_TIMESTAMP}` >= ?")
        time_params.append(start_ts)
    if end_ts and end_ts > 0:
        time_clauses.append(f"`{COL_TIMESTAMP}` <= ?")
        time_params.append(end_ts)
    time_where_sql = f"AND {' AND '.join(time_clauses)}" if time_clauses else ""

    if friend_uids:
        placeholders = ', '.join('?' for _ in friend_uids)
        # v13.11+: 加 rowid 在最后（用于 files_in_chat_table 关联）
        c2c_query = f"SELECT `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_C2C_PEER_UID}`, `{COL_MSG_CONTENT}`, 'c2c' as chat_type, rowid FROM {TABLE_NAME_C2C} WHERE `{COL_C2C_PEER_UID}` IN ({placeholders}) {time_where_sql}"
        base_queries.append(c2c_query)
        params.extend(friend_uids)
        params.extend(time_params)

    if group_uids:
        placeholders = ', '.join('?' for _ in group_uids)
        # v13.11+: 加 rowid 在最后
        group_query = f"SELECT `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_GROUP_ID_UID}`, `{COL_MSG_CONTENT}`, 'group' as chat_type, rowid FROM {TABLE_NAME_GROUP} WHERE `{COL_GROUP_ID_UID}` IN ({placeholders}) {time_where_sql}"
        base_queries.append(group_query)
        params.extend(group_uids)
        params.extend(time_params)
    
    if not base_queries:
        send_status("未选择任何会话，时间线导出中止。"); return None

    full_query = " UNION ALL ".join(base_queries)
    full_query += f" ORDER BY `{COL_TIMESTAMP}` ASC"
    
    cur = DB_CON.cursor()
    cur.execute(full_query, params)
    rows = cur.fetchall()
    
    if not rows: send_status("查询完成，但在指定范围内未能获取任何记录。"); return None
        
    ext = f".{config.get('export_format', 'md')}"
    base_dir = output_dir_base or OUTPUT_DIR
    timeline_dir = os.path.join(base_dir, "Timeline")
    os.makedirs(timeline_dir, exist_ok=True)
    count_str = f"_{len(friend_uids)}人_{len(group_uids)}群"
    filename = f"{_TIMELINE_FILENAME_BASE}{count_str}{config['run_timestamp']}{ext}"
    path = os.path.join(timeline_dir, filename)
    
    process_config = {**config, 'is_timeline': True}
    count, written_path = process_and_write(path, rows, PROFILE_MGR, process_config, scope_info)
    
    if count > 0:
        send_status(f"处理完成！共导出 {count} 条有效消息到 {os.path.abspath(path)}")
        return written_path
    else:
        send_status("处理完成，但在指定范围内未发现可导出的有效消息。")
        return None


def export_custom_format(config, targets, send_status, output_dir_base=None):
    """执行自定义格式导出, 返回生成的文件路径列表。"""
    profile_mgr = config['profile_mgr']
    start_ts, end_ts = config['start_ts'], config['end_ts']
    custom_fields = config['custom_fields']
    export_format = config['export_format'].replace('-custom', '') # json or csv
    parse_protobuf_fields = config.get('parse_protobuf_fields', False)
    
    if not custom_fields: send_status("错误：未提供自定义导出的字段列表。"); return []

    all_valid_field_names = {f['name'] for f in DB_FIELDS_CACHE}
    msg_db_fields = {f for f in custom_fields if f.startswith('4')}
    group_info_fields = {f for f in custom_fields if not f.startswith('4')}
    
    if not msg_db_fields and not group_info_fields: send_status("错误：提供的所有自定义字段均无效。"); return []

    fields_to_query = {f for f in msg_db_fields if f in all_valid_field_names}
    if parse_protobuf_fields and '40800' in fields_to_query:
        fields_to_query.add('40050'); fields_to_query.add('40020')
    
    written_files = []
    for target in targets:
        is_group, target_id = target['type'] == 'group', target['id']
        base_dir = output_dir_base or OUTPUT_DIR

        if is_group:
            table_name, peer_col = TABLE_NAME_GROUP, COL_GROUP_ID_UID
            group_info = profile_mgr.chat_groups.get(str(target_id), {})
            target_name = group_info.get('name', target_id)
            group_uin = group_info.get('uin') or '未知群号'
            safe_name = re.sub(r'[\\/*?:"<>|]', '_', str(target_name))
            filename = f"群聊_{safe_name}_{group_uin}{config['run_timestamp']}.{export_format}"
            output_dir = os.path.join(base_dir, "Custom", "Groups")
        else: # friend
            if group_info_fields:
                send_status(f"跳过: {profile_mgr.get_display_name(target_id)} -> 自定义导出中包含群聊专属字段，无法用于私聊。")
                continue
            table_name, peer_col = TABLE_NAME_C2C, COL_C2C_PEER_UID
            target_name = profile_mgr.get_display_name(target_id)
            filename = profile_mgr.get_filename(target_id, config['run_timestamp'], export_format)
            output_dir = os.path.join(base_dir, "Custom", "Friends")

        send_status(f"正在处理自定义导出: {target_name}...")
        
        field_str = ", ".join(f"`{f}`" for f in fields_to_query) if fields_to_query else "'placeholder' as placeholder"
        query = f"SELECT {field_str} FROM {table_name}"
        clauses, params = [f"`{peer_col}` = ?"], [target_id]

        if start_ts and start_ts > 0 and '40050' in fields_to_query: clauses.append(f"`{COL_TIMESTAMP}` >= ?"); params.append(start_ts)
        if end_ts and end_ts > 0 and '40050' in fields_to_query: clauses.append(f"`{COL_TIMESTAMP}` <= ?"); params.append(end_ts)
        query += f" WHERE {' AND '.join(clauses)} ORDER BY `{COL_TIMESTAMP}` ASC"
        
        cur = DB_CON.cursor(); cur.execute(query, params); rows = cur.fetchall()

        if not rows: send_status(f"处理完成: {target_name} -> 指定时间内无聊天记录。"); continue
            
        rows_as_dicts = [dict(zip(fields_to_query, row)) for row in rows]
        
        for row_dict in rows_as_dicts:
            if 'placeholder' in row_dict: del row_dict['placeholder']
            sender_uid = row_dict.get('40020')
            if parse_protobuf_fields and '40800' in row_dict and isinstance(row_dict['40800'], bytes):
                content, timestamp = row_dict['40800'], row_dict.get('40050', 0)
                parsed_parts = decode_message_content(content, timestamp, profile_mgr, 'default', '', config['export_config'])
                row_dict['40800'] = " ".join(str(p) for p in parsed_parts).replace('[%\\n%]', '\n') if parsed_parts else "[内容解析失败]"

            if is_group and group_info_fields and sender_uid:
                group_info = profile_mgr.chat_groups.get(str(target_id))
                if group_info and 'members' in group_info:
                    member_info = group_info['members'].get(sender_uid)
                    if member_info:
                        field_map = {
                            '1000': 'uid', '1002': 'qq', '20002': 'nickname',
                            '64003': 'card_name', '64007': 'join_time', '64008': 'last_speak_time',
                            '64010': 'is_admin', '64016': 'is_member', '64035': 'level',
                            '64023': 'title'
                        }
                        for field_code in group_info_fields:
                            if field_code in field_map:
                                row_dict[field_code] = member_info.get(field_map.get(field_code))

        final_rows = [{key: row.get(key) for key in custom_fields} for row in rows_as_dicts]
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, filename)

        try:
            with open(path, "w", encoding="utf-8-sig", newline='') as f:
                count = _write_json(f, final_rows) if export_format == 'json' else _write_csv(f, final_rows, custom_fields)
            send_status(f"处理完成: {target_name} -> 共导出 {count} 条记录到 \"{os.path.abspath(path)}\"")
            written_files.append(path)
        except Exception as e:
            send_status(f"错误: 写入文件 {filename} 时失败: {e}")
            
    return written_files

def run_export_extra_task(loop, websocket, data, output_location=None):
    """Router for exporting extra group data like members, bulletins, etc. Returns file path."""
    is_cli = not loop and not websocket
    def send_status_cli(message): print(message)
    def send_status_ws(message):
        asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": "export_status", "message": message}), loop).result()
    
    send_status = send_status_cli if is_cli else send_status_ws
    
    try:
        group_id, data_type = data.get("group_id"), data.get("data_type")
        group_info = PROFILE_MGR.chat_groups.get(str(group_id))
        if not group_info:
            send_status(f"错误：无法找到群 {group_id} 的信息。"); return None
        
        group_name, uin = group_info.get('name', group_id), group_info.get('uin', group_id)
        safe_name = re.sub(r'[\\/*?:"<>|]', '_', str(group_name))
        
        base_output_dir = output_location or OUTPUT_DIR
        output_dir = os.path.join(base_output_dir, "GroupData")
        os.makedirs(output_dir, exist_ok=True)
        
        export_map = {
            "members": ("成员列表", "members", ['uid', 'qq', 'nickname', 'card_name', 'join_time', 'last_speak_time', 'is_admin', 'is_member', 'level', 'title']),
            "bulletins": ("群公告", "bulletins", ['content']),
            "essences": ("精华消息", "essences", ['op_time', 'status', 'sender_uin', 'sender_nick', 'op_uin', 'op_nick', 'msg_seq']),
            "notifications": ("成员变更", "notifications", ['msg_time', 'state', 'verify_status', 'operator_name', 'target_name', 'reason', 'system_msg', 'raw_xml_details'])
        }
        
        if data_type not in export_map:
            send_status(f"错误：未知的导出数据类型 '{data_type}'。"); return None
            
        title, data_key, headers = export_map[data_type]
        send_status(f"正在导出群 '{group_name}' 的 {title}...")
        
        records = group_info.get(data_key, [])
        if data_type == 'members': records = list(records.values())

        if not records:
            send_status(f"群 '{group_name}' 中没有 {title} 可导出。"); return None

        filename = f"{title}_{safe_name}_{uin}.csv"
        path = os.path.join(output_dir, filename)

        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=headers, extrasaction='ignore')
            writer.writeheader()
            sort_key = headers[0] if headers else ''
            for record in sorted(records, key=lambda r: r.get(sort_key, 0), reverse=True):
                r_copy = record.copy()
                for key, val in r_copy.items():
                    if 'time' in key and isinstance(val, (int, float)) and val > 1000000000:
                        r_copy[key] = format_timestamp(val)
                writer.writerow(r_copy)
        
        send_status(f"成功导出 {len(records)} 条 {title} 到 '{os.path.abspath(path)}'")
        return path

    except Exception as e:
        import traceback
        error_message = f"导出 {data.get('data_type')} 时发生严重错误: {e}\n{traceback.format_exc()}"
        send_status(error_message)
        return None
    finally:
        if not is_cli:
            asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": "export_complete", "message": f"{data.get('data_type')} 导出任务完成！"}), loop).result()

def run_export_logic(params, status_callback, source="Unknown"):
    """
    核心导出逻辑，被Web UI, Web API 和CLI共用。
    返回一个包含所有生成文件路径的列表。
    """
    global OUTPUT_DIR
    output_location = params.get('location')
    if output_location:
        output_dir_base = os.path.abspath(os.path.expanduser(output_location))
    else:
        output_dir_base = OUTPUT_DIR
    
    exported_files = []
    
    # 混合状态更新函数：同时调用原始回调并记录到文件
    def hybrid_status_update(message):
        status_callback(message) # 调用原始回调 (print 或 websocket send)
        logger.info(f"[{source}] {message}")     # 始终记录到文件

    try:
        os.makedirs(output_dir_base, exist_ok=True)
        run_timestamp = f"_{int(datetime.now().timestamp())}"
        mode, targets, time_range, export_format = params.get("mode"), params.get("targets", []), params.get('time_range', {}), params.get('export_format', 'md')

        # v15.0.3 修复：导出前重新读取 config（避免使用启动时的缓存）
        # 根因：CONFIG_MGR.config 启动时加载一次后不更新
        #       当用户在 index.html 修改下拉框后，updateConfig() 通过 WS save_config 写入文件
        #       但如果文件被外部程序修改，缓存不会自动更新
        #       重新读取可确保使用最新的 config（同时同步内存缓存）
        try:
            fresh_export_config = CONFIG_MGR.load_config() if CONFIG_MGR else {}
            if CONFIG_MGR:
                CONFIG_MGR.config = fresh_export_config
            export_config_snapshot = fresh_export_config
        except Exception:
            export_config_snapshot = CONFIG_MGR.config if CONFIG_MGR else {}

        # 优先用本次请求显式传入的 export_format（如用户在 UI 上下拉框选的值）
        # 兜底用 config 中的 export_format（始终使用最新读取的快照，避免缓存问题）
        final_export_format = export_format or export_config_snapshot.get('export_format', 'md')

        config = {
            "start_ts": time_range.get('start'), "end_ts": time_range.get('end'),
            "name_style": export_config_snapshot.get('name_style', 'default'), "name_format": export_config_snapshot.get('name_format', ''),
            "profile_mgr": PROFILE_MGR, "run_timestamp": run_timestamp,
            "export_config": export_config_snapshot,
            "export_format": final_export_format,
            "custom_fields": params.get('custom_fields'),
            "parse_protobuf_fields": params.get('parse_protobuf_fields', True)
        }
        
        if final_export_format in ['json-custom', 'csv-custom']:
             if not config.get('custom_fields'):
                 hybrid_status_update("错误: 使用 json-custom 或 csv-custom 格式时必须提供 --custom-fields 参数。")
                 return []
             hybrid_status_update(f"即将以自定义格式 ({final_export_format}) 导出 {len(targets)} 个会话...")
             paths = export_custom_format(config, targets, hybrid_status_update, output_dir_base=output_dir_base)
             if paths: exported_files.extend(paths)
        elif mode == 'individual':
            friend_uids = [t['id'] for t in targets if t['type'] == 'friend']
            group_uids = [t['id'] for t in targets if t['type'] == 'group']
            hybrid_status_update(f"即将以独立文件模式导出 {len(friend_uids)} 个私聊和 {len(group_uids)} 个群聊...")
            
            if friend_uids:
                base_friend_dir = os.path.join(output_dir_base, "Individual", "Friends")
                for uid in friend_uids:
                    out_dir = base_friend_dir
                    if params.get('create_group_dirs', False):
                        user_info = PROFILE_MGR.all_users.get(uid, {})
                        if not user_info.get('is_friend'): gname = "_非好友_"
                        else: gname = PROFILE_MGR.friend_groups.get(user_info.get('group_id', -1), f"分组_{user_info.get('group_id', -1)}")
                        safe_gname = re.sub(r'[\\/*?:"<>|]', "_", gname)
                        out_dir = os.path.join(base_friend_dir, safe_gname)
                    file_path = export_one_on_one(config, uid, {'type': 'individual', 'friend_uid': uid}, hybrid_status_update, out_dir=out_dir)
                    if file_path: exported_files.append(file_path)

            for uid in group_uids:
                file_path = export_group_chat(config, uid, {'type': 'group', 'group_uid': uid}, hybrid_status_update, output_dir_base=output_dir_base)
                if file_path: exported_files.append(file_path)
        elif mode == 'timeline':
            friend_uids = [t['id'] for t in targets if t['type'] == 'friend']
            group_uids = [t['id'] for t in targets if t['type'] == 'group']
            
            title = f"包含{len(friend_uids)}个私聊和{len(group_uids)}个群聊的合并时间线"
            friend_details = [{'name': PROFILE_MGR.all_users.get(u, {}).get('remark') or PROFILE_MGR.all_users.get(u, {}).get('nickname', u), 'id': PROFILE_MGR.all_users.get(u, {}).get('qq', u)} for u in friend_uids]
            group_details = [{'name': PROFILE_MGR.chat_groups.get(u, {}).get('name', u), 'id': PROFILE_MGR.chat_groups.get(u, {}).get('uin', u)} for u in group_uids]
                
            scope_info = {'type': 'timeline', 'title': title, 'friend_details': friend_details, 'group_details': group_details}
            file_path = export_timeline(config, friend_uids, group_uids, scope_info, hybrid_status_update, output_dir_base=output_dir_base)
            if file_path: exported_files.append(file_path)
        
        hybrid_status_update("所有导出任务已完成！")
    except Exception as e:
        import traceback
        error_message = f"导出过程中发生严重错误: {e}\n{traceback.format_exc()}"
        hybrid_status_update(error_message)
    
    return exported_files


def run_export_task_ws(loop, websocket, params):
    def send_status(message):
        msg_type = "export_error" if "错误" in message else "export_status"
        asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": msg_type, "message": message}), loop).result()
    
    run_export_logic(params, send_status, source="WebSocket")
    asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": "export_complete", "message": "所有导出任务已完成！"}), loop).result()


def run_raw_export_task(loop, websocket, params, is_cli=False, output_location=None, source="Unknown"):
    """执行原始数据导出, 返回文件路径或None。"""
    def send_status_ws(message):
        asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": "export_status", "message": message}), loop).result()

    def hybrid_status_update(message):
        if is_cli:
            print(message)
        else:
            send_status_ws(message)
        logger.info(f"[{source}] {message}")
    
    send_status = hybrid_status_update
    
    try:
        db_name = params['db_name']
        table = params['table_name']
        cols = params['columns']
        fmt = params['format']
        parse_pb = params.get('parse_protobuf', False)

        db_con = DB_CONNECTIONS.get(db_name)
        if not db_con:
            send_status(f"错误: 数据库 '{db_name}' 未连接或名称错误。可用: {list(DB_CONNECTIONS.keys())}"); return None

        send_status(f"正在从 {db_name} 的 {table} 表中导出 {len(cols)} 列...")
        
        safe_cols = [f'"{c}"' for c in cols]
        query = f"SELECT {', '.join(safe_cols)} FROM '{table}'"
        
        cur = db_con.cursor()
        cur.execute(query)
        rows = cur.fetchall()

        if not rows:
            send_status("查询完成，但未找到任何数据。"); return None

        rows_as_dicts = [dict(zip(cols, row)) for row in rows]
        
        if parse_pb:
            send_status("正在解析Protobuf字段...")
            for i, row_dict in enumerate(rows_as_dicts):
                for key, val in row_dict.items():
                    if isinstance(val, bytes):
                        try:
                            decoded, _ = blackboxprotobuf.decode_message(val)
                            row_dict[key] = decoded
                        except Exception:
                            row_dict[key] = f"[PB解码失败] {base64.b64encode(val).decode('ascii')}"
                if (i+1) % 100 == 0: send_status(f"  已解析 {i+1}/{len(rows_as_dicts)} 行...")

        base_output_dir = output_location or OUTPUT_DIR
        output_dir = os.path.join(base_output_dir, "RawData")
        os.makedirs(output_dir, exist_ok=True)
        filename = f"{db_name.replace('.decrypt.db', '')}_{table}_{int(datetime.now().timestamp())}.{fmt}"
        path = os.path.join(output_dir, filename)

        with open(path, "w", encoding="utf-8-sig", newline='') as f:
            if fmt == 'json':
                count = _write_json(f, rows_as_dicts)
            elif fmt == 'csv':
                count = _write_csv(f, rows_as_dicts, cols)
            else: # txt/md
                for row_dict in rows_as_dicts:
                    f.write(str(row_dict) + '\n')
                count = len(rows_as_dicts)
        
        send_status(f"成功导出 {count} 条记录到 '{os.path.abspath(path)}'")
        return path

    except Exception as e:
        import traceback
        error_message = f"高级导出过程中发生严重错误: {e}\n{traceback.format_exc()}"
        send_status(error_message) # Uses the hybrid logger
        return None
    finally:
        if not is_cli:
            asyncio.run_coroutine_threadsafe(send_json(websocket, {"type": "export_complete", "message": "高级数据导出任务完成！"}), loop).result()

# --- 数据库编辑器功能 ---
_EDITOR_DB_CONNECTIONS = {}

def _get_editor_db_connection(db_name):
    """获取编辑器的数据库连接（读写模式），连接到 WORK_DIR 中对应的数据库文件。"""
    if db_name in _EDITOR_DB_CONNECTIONS:
        return _EDITOR_DB_CONNECTIONS[db_name]

    db_path = os.path.join(WORK_DIR, db_name)
    if not os.path.exists(db_path):
        return None

    try:
        con = sqlite3.connect(db_path, check_same_thread=False)
        con.text_factory = lambda b: b.decode('utf-8', 'ignore')
        con.row_factory = sqlite3.Row
        # 清理使用 pinyin_letter tokenize 的 FTS5 触发器（兼容部分数据库带有此 tokenizer）
        # 触发器在 UPDATE 时会调用 FTS5 重新索引，如果 SQLite build 不支持 pinyin_letter 会报错
        _strip_fts5_pinyin_triggers(con, db_name)
        _EDITOR_DB_CONNECTIONS[db_name] = con
        return con
    except sqlite3.Error:
        return None


def _strip_fts5_pinyin_triggers(con, db_name):
    """清理使用 pinyin_letter tokenizer 的 FTS5 触发器 + 虚拟表 + 孤立触发器（v13.6+ 增强）。

    背景：部分第三方解密工具会在 group_info.db 等数据库中创建 FTS5 虚拟表用于
    拼音搜索，但标准 Python SQLite 不包含 pinyin_letter tokenizer。这导致任何
    UPDATE 操作都会触发 FTS5 重新索引失败，错误信息为：
        no such tokenizer: pinyin_letter
    影响：所有 db_editor.html 的"手动编辑单元格"操作都会失败。

    解决（v13.6+ 增强后覆盖三种场景）：
    1. 检测 sqlite_master 中的触发器定义，若使用 tokenize='pinyin_letter'
       则 drop 该触发器（保留 FTS5 表本身，但停止自动更新索引）
    2. 检测 `CREATE VIRTUAL TABLE ... USING fts5(... tokenize='pinyin_letter' ...)`
       这种虚拟表本身（部分工具创建的是 fts_group_member3 整张表），整张表 drop。
       这不会影响数据库的主要功能（聊天记录浏览、查询、导出等），仅牺牲 FTS5 增量索引。
    3. drop FTS5 虚拟表后，还要 drop 引用该虚拟表的触发器
       （因为触发器引用的表已 drop，会导致后续 INSERT/UPDATE 失败）
    4. v13.6+ 终极兜底：drop 引用任何"已知 FTS5 命名约定"（fts_* / *_fts / *_fts5）、
       或引用当前 DB 中**不存在**的表的触发器，避免 UPDATE 时报
       "no such table: fts_xxx"（这种错误同样会让所有编辑失败）。
    """
    try:
        cur = con.cursor()
        # 0) 先枚举 DB 中所有现存表名（用于检测孤立触发器）
        existing_tables = set()
        try:
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            existing_tables = {r[0] for r in cur.fetchall()}
        except sqlite3.Error:
            existing_tables = set()

        # 1) 清理触发器（含 pinyin_letter tokenize）
        try:
            cur.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL")
            triggers = cur.fetchall()
        except sqlite3.Error:
            triggers = []
        dropped_trig = 0
        for row in triggers:
            trig_name = row[0]
            trig_sql = row[1] or ''
            trig_sql_lower = trig_sql.lower()
            if 'tokenize' in trig_sql_lower and 'pinyin' in trig_sql_lower:
                try:
                    cur.execute(f'DROP TRIGGER IF EXISTS "{trig_name}"')
                    dropped_trig += 1
                except sqlite3.Error as e:
                    logger.debug(f"删除 FTS5 触发器 {trig_name} 失败: {e}")
        # 2) v13.6+ 清理 FTS5 虚拟表
        try:
            cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL")
            tables = cur.fetchall()
        except sqlite3.Error:
            tables = []
        fts5_table_names = []
        dropped_tbl = 0
        for row in tables:
            tbl_name = row[0]
            tbl_sql = (row[1] or '').lower()
            if 'virtual' in tbl_sql and 'fts5' in tbl_sql and 'tokenize' in tbl_sql and 'pinyin' in tbl_sql:
                fts5_table_names.append(tbl_name)
                try:
                    cur.execute(f'DROP TABLE IF EXISTS "{tbl_name}"')
                    dropped_tbl += 1
                except sqlite3.Error as e:
                    logger.debug(f"删除 FTS5 虚拟表 {tbl_name} 失败: {e}")
        # 3) v13.6+ 清理引用 FTS5 虚拟表的触发器（即使触发器 SQL 不含 pinyin）
        #    注意：必须重新查询 sqlite_master（前面已 drop 一些对象）
        try:
            cur.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL")
            ref_triggers = cur.fetchall()
        except sqlite3.Error:
            ref_triggers = []
        # 同时也补回 known FTS5 命名约定的"幽灵表名"（如 fts_group_member3，
        # 可能在第三方工具创建时因 pinyin_letter 缺失而建表失败，但触发器已经创建）
        ghost_fts_names = set(fts5_table_names)
        for trig_row in ref_triggers:
            trig_sql = trig_row[1] or ''
            # 启发式：触发器 SQL 中出现的形如 fts_xxx / xxx_fts / xxx_fts5 的标识符
            for m in re.finditer(r'[`"\[\s]?((?:fts|fts5)_[A-Za-z0-9_]+)\b', trig_sql, re.IGNORECASE):
                ghost_fts_names.add(m.group(1))
        for row in ref_triggers:
            trig_name = row[0]
            trig_sql = (row[1] or '')
            if any(f'"{t}"' in trig_sql or f"'{t}'" in trig_sql or t in trig_sql for t in ghost_fts_names):
                try:
                    cur.execute(f'DROP TRIGGER IF EXISTS "{trig_name}"')
                    dropped_trig += 1
                    logger.debug(f"删除引用 FTS5 表 {ghost_fts_names} 的触发器 {trig_name}")
                except sqlite3.Error as e:
                    logger.debug(f"删除引用触发器 {trig_name} 失败: {e}")
        # 4) v13.6+ 终极兜底：drop 引用任何"DB 中不存在的表"的触发器
        #    （如 FTS5 虚拟表创建失败但触发器残留的情况；任何"no such table"都会让编辑失败）
        try:
            cur.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL")
            remaining_triggers = cur.fetchall()
        except sqlite3.Error:
            remaining_triggers = []
        for row in remaining_triggers:
            trig_name = row[0]
            trig_sql = (row[1] or '')
            # 提取触发器 SQL 中所有表名（INSERT INTO <table> / UPDATE <table> / DELETE FROM <table> / REFERENCES <table>）
            referenced = set()
            for m in re.finditer(r'\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|FROM|REFERENCES)\s+[`"\[]?([A-Za-z_][A-Za-z0-9_]*)', trig_sql, re.IGNORECASE):
                referenced.add(m.group(1))
            # 检查引用的表是否都存在
            missing = [t for t in referenced if t and t not in existing_tables]
            if missing:
                try:
                    cur.execute(f'DROP TRIGGER IF EXISTS "{trig_name}"')
                    dropped_trig += 1
                    logger.debug(f"删除孤立触发器 {trig_name}（引用不存在的表 {missing}）")
                except sqlite3.Error as e:
                    logger.debug(f"删除孤立触发器 {trig_name} 失败: {e}")
        if dropped_trig or dropped_tbl:
            try:
                con.commit()
            except sqlite3.Error:
                pass
            logger.info(f"[{db_name}] FTS5 清理: {dropped_trig} 个触发器 + {dropped_tbl} 个虚拟表已删除（避免 pinyin_letter 报错）")
    except sqlite3.Error as e:
        logger.debug(f"扫描 FTS5 失败 ({db_name}): {e}")


def _safe_update_cell(db_con, table_name, rowid, column, new_value):
    """v13.6: 安全的 UPDATE 操作，pinyin_letter 错误时自动重试一次。

    流程：
    1. 第一次尝试 UPDATE
    2. 若失败且错误信息含 'pinyin_letter' → 调用 _strip_fts5_pinyin_triggers 后重试一次
    """
    cur = db_con.cursor()
    sql = f'UPDATE "{table_name}" SET "{column}" = ? WHERE rowid = ?'
    try:
        cur.execute(sql, (new_value, rowid))
        db_con.commit()
        return cur.rowcount, None
    except sqlite3.Error as e:
        err_str = str(e)
        if 'pinyin_letter' in err_str or 'no such tokenizer' in err_str:
            # 自动清理一次再重试
            _strip_fts5_pinyin_triggers(db_con, table_name)
            try:
                cur.execute(sql, (new_value, rowid))
                db_con.commit()
                return cur.rowcount, None
            except sqlite3.Error as e2:
                return 0, str(e2)
        return 0, err_str

def _row_to_dict(row, cursor):
    """将 sqlite3 行安全转换为 dict，兼容 row_factory=sqlite3.Row 与默认 tuple。
    解决：当 conn.row_factory 为 None（默认）时，dict(tuple) 会抛
    "cannot convert dictionary update sequence element #0 to a sequence" 错误。"""
    try:
        # 优先尝试 sqlite3.Row 风格（支持 keys() / __getitem__）
        if hasattr(row, 'keys'):
            return {k: row[k] for k in row.keys()}
    except Exception:
        pass
    # 回退：使用 cursor.description 的列名
    cols = [d[0] for d in (cursor.description or [])]
    if not cols:
        return {}
    return {cols[i]: row[i] for i in range(min(len(cols), len(row)))}


def _row_to_json_safe(row_dict):
    """递归将字典中的 bytes 值转换为 base64 字符串，大整数（绝对值 > 2^53-1）转为字符串。

    用途：保证 JSON 序列化能成功并避免浏览器/前端 JS 接收 19 位大整数（如 QQ NT 表的 INTEGER PRIMARY KEY）
    时精度被截断（如 6993685690149244425 → 6993685690149244000）。"""
    # JS Number 安全整数上限
    _JS_MAX_SAFE_INT = (1 << 53) - 1  # 9007199254740991

    def _convert(obj):
        if isinstance(obj, bytes):
            return base64.b64encode(obj).decode('ascii')
        if isinstance(obj, dict):
            return {k: _convert(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [_convert(x) for x in obj]
        if isinstance(obj, int):
            if obj > _JS_MAX_SAFE_INT or obj < -_JS_MAX_SAFE_INT:
                return str(obj)
        return obj

    return _convert(row_dict)


def _decode_restore_types(value, types):
    """递归按 types 信息还原被 _row_to_json_safe 转换过的字段值。

    用途：protobuf_encode API 入参中的 decoded 是从 protobuf_decode 拿到的（已转 base64/字符串），
    编码前需要按 types 把：
      - type=int 字段的字符串值还原为 int
      - type=bytes 字段的 base64 字符串还原为 bytes
      - type=message 嵌套 message_typedef 递归处理

    入参 types 结构（blackboxprotobuf）示例：
      {"40800": {"type": "message", "message_typedef": {"45001": {"type": "int"}, "45101": {"type": "bytes"}}, ...}}
    """
    if types is None or not isinstance(types, dict):
        return value

    if not isinstance(value, dict):
        return value

    result = {}
    for k, v in value.items():
        t = types.get(k)
        if not isinstance(t, dict):
            result[k] = v
            continue

        field_type = t.get('type')
        if field_type == 'int':
            # 还原字符串为 int
            if isinstance(v, str):
                try:
                    result[k] = int(v)
                except (ValueError, TypeError):
                    result[k] = v  # 用户编辑了非数字，保持原样让 blackboxprotobuf 报错
            else:
                result[k] = v
        elif field_type in ('bytes', 'string'):
            # 还原 base64 字符串为 bytes
            if isinstance(v, str):
                try:
                    if field_type == 'bytes':
                        result[k] = base64.b64decode(v, validate=False)
                    else:
                        # string 直接保留（json 已经是字符串）
                        result[k] = v
                except Exception:
                    result[k] = v
            else:
                result[k] = v
        elif field_type == 'message':
            # 嵌套 message 递归
            inner_types = t.get('message_typedef', {})
            if isinstance(v, dict):
                result[k] = _decode_restore_types(v, inner_types)
            elif isinstance(v, list):
                # repeated message
                result[k] = [_decode_restore_types(item, inner_types) if isinstance(item, dict) else item for item in v]
            else:
                result[k] = v
        elif field_type in ('fixed64', 'sfixed64', 'double', 'float', 'fixed32', 'sfixed32'):
            # 数值类型，但 _row_to_json_safe 不会转换这些（小数/float），保持原样
            result[k] = v
        else:
            # 未知类型保持原样
            result[k] = v

    return result

async def handle_execute_sql(websocket, data):
    """执行 SQL 语句（SELECT 返回结果，其他返回影响行数）"""
    db_name = data.get('db_name')
    sql = data.get('sql', '').strip()
    client_addr = getattr(websocket, 'remote_address', 'unknown')

    if not db_name or not sql:
        await send_json(websocket, {"type": "sql_result", "error": "缺少数据库名或 SQL 语句。"})
        return

    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        await send_json(websocket, {"type": "sql_result", "error": f"无法打开数据库 '{db_name}'，请确认文件存在。"})
        return

    # 审计：记录所有 SQL 执行
    sql_preview = sql[:500]
    sql_kind = 'QUERY' if sql.upper().lstrip().startswith(('SELECT', 'PRAGMA', 'EXPLAIN')) else 'WRITE'
    log_operation(f'DB_{sql_kind}', 'SQL', f'client={client_addr} db={db_name} sql={sql_preview}')

    try:
        cur = db_con.cursor()
        cur.execute(sql)

        sql_upper = sql.upper().strip()
        if sql_upper.startswith('SELECT') or sql_upper.startswith('PRAGMA') or sql_upper.startswith('EXPLAIN'):
            rows = cur.fetchall()
            columns = [desc[0] for desc in cur.description] if cur.description else []
            result_data = [_row_to_json_safe(dict(row)) for row in rows]
            await send_json(websocket, {
                "type": "sql_result",
                "columns": columns,
                "rows": result_data,
                "row_count": len(result_data),
                "is_query": True
            })
        else:
            db_con.commit()
            affected = cur.rowcount if cur.rowcount >= 0 else 0
            await send_json(websocket, {
                "type": "sql_result",
                "affected_rows": affected,
                "is_query": False,
                "message": f"执行成功，影响了 {affected} 行。"
            })
    except sqlite3.Error as e:
        log_operation('DB_WRITE', 'SQL_FAIL', f'client={client_addr} db={db_name} err={e}')
        await send_json(websocket, {"type": "sql_result", "error": str(e)})
    except Exception as e:
        log_operation('DB_WRITE', 'SQL_FAIL', f'client={client_addr} db={db_name} err={e}')
        await send_json(websocket, {"type": "sql_result", "error": f"执行出错: {str(e)}"})

async def handle_get_table_data(websocket, data):
    """获取表的分页数据（默认200行/页）"""
    db_name = data.get('db_name')
    table_name = data.get('table_name')
    page = data.get('page', 1)
    page_size = data.get('page_size', 200)
    
    if not db_name or not table_name:
        await send_json(websocket, {"type": "table_data", "error": "缺少数据库名或表名。"})
        return
    
    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        await send_json(websocket, {"type": "table_data", "error": f"无法打开数据库 '{db_name}'。"})
        return
    
    try:
        offset = (page - 1) * page_size
        cur = db_con.cursor()
        cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        total_count = cur.fetchone()[0]
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        
        cur.execute(f'SELECT rowid AS __ark_rowid__, * FROM "{table_name}" LIMIT {page_size} OFFSET {offset}')
        rows = cur.fetchall()
        columns = [desc[0] for desc in cur.description] if cur.description else []
        result_data = [_row_to_json_safe(dict(row)) for row in rows]
        # 调试日志：打印前3行的 __ark_rowid__ 值
        for i, row in enumerate(result_data[:3]):
            logger.debug(f"get_table_data 行{i}: __ark_rowid__={row.get('__ark_rowid__')} (type={type(row.get('__ark_rowid__')).__name__}), keys={list(row.keys())[:5]}")
        await send_json(websocket, {
            "type": "table_data",
            "table": table_name,
            "columns": columns,
            "rows": result_data,
            "row_count": len(result_data),
            "total_count": total_count,
            "total_pages": total_pages,
            "page": page,
            "page_size": page_size,
            "pk_column": "__ark_rowid__"
        })
    except sqlite3.Error as e:
        await send_json(websocket, {"type": "table_data", "error": str(e)})
    except Exception as e:
        await send_json(websocket, {"type": "table_data", "error": f"预览出错: {str(e)}"})

async def handle_update_cell(websocket, data):
    """更新单个单元格的值（使用 rowid 定位行）"""
    db_name = data.get('db_name')
    table_name = data.get('table_name')
    rowid = data.get('rowid')
    column = data.get('column')
    new_value = data.get('value')
    
    logger.debug(f"update_cell 收到请求: db_name={db_name}, table_name={table_name}, rowid={rowid} (type={type(rowid).__name__}), column={column}, value={repr(new_value)}")
    
    if not all([db_name, table_name, rowid is not None, column]):
        await send_json(websocket, {"type": "cell_update", "error": "缺少必要参数。"})
        return
    
    # rowid 可能以字符串形式传递（避免 JavaScript Number 精度丢失），确保转为 int
    try:
        rowid = int(rowid)
    except (ValueError, TypeError):
        await send_json(websocket, {"type": "cell_update", "error": f"无效的 rowid: {rowid}"})
        return
    
    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        await send_json(websocket, {"type": "cell_update", "error": f"无法打开数据库 '{db_name}'。"})
        return
    
    try:
        cur = db_con.cursor()
        # 先验证 rowid 是否存在
        cur.execute(f'SELECT COUNT(*) FROM "{table_name}" WHERE rowid = ?', (rowid,))
        exists = cur.fetchone()[0]
        logger.debug(f"update_cell rowid={rowid} 在表中存在: {exists > 0}")

        sql = f'UPDATE "{table_name}" SET "{column}" = ? WHERE rowid = ?'
        cur.execute(sql, (new_value, rowid))
        db_con.commit()
        affected = cur.rowcount
        logger.debug(f"update_cell 执行UPDATE: {sql} 参数=({repr(new_value)}, {rowid}), affected={affected}")
        # 审计：记录数据库修改
        client_addr = getattr(websocket, 'remote_address', 'unknown')
        value_preview = repr(new_value)[:200]
        log_operation('DB_WRITE', 'UPDATE_CELL',
            f'client={client_addr} db={db_name} table={table_name} rowid={rowid} column={column} value={value_preview} affected={affected}')
        await send_json(websocket, {
            "type": "cell_update",
            "success": True,
            "affected_rows": affected,
            "message": f"更新成功，影响了 {affected} 行。" if affected > 0 else "未找到匹配的行，未更新任何数据。"
        })
    except sqlite3.Error as e:
        log_operation('DB_WRITE', 'UPDATE_CELL_FAIL', f'client={getattr(websocket, "remote_address", "?")} db={db_name} table={table_name} err={e}')
        await send_json(websocket, {"type": "cell_update", "error": str(e)})
    except Exception as e:
        log_operation('DB_WRITE', 'UPDATE_CELL_FAIL', f'client={getattr(websocket, "remote_address", "?")} db={db_name} table={table_name} err={e}')
        await send_json(websocket, {"type": "cell_update", "error": f"更新出错: {str(e)}"})

async def handle_get_db_status(websocket, data):
    """获取所有数据库的状态信息（v13.5+: 包含 required 字段标记必需/可选）"""
    db_status_list = []
    db_names = list(DB_CONNECTIONS.keys())

    for name in db_names:
        db_con = DB_CONNECTIONS.get(name)
        editor_con = _EDITOR_DB_CONNECTIONS.get(name)
        # v13.5: 标记必需 vs 可选
        required = name not in _OPTIONAL_DB_FILES
        info = {"name": name, "status": "normal", "read_only": False, "tables": 0, "size_bytes": 0, "required": required}
        
        # Check file existence and size
        db_path = os.path.join(WORK_DIR, name)
        if os.path.exists(db_path):
            try:
                info["size_bytes"] = os.path.getsize(db_path)
            except OSError:
                info["size_bytes"] = 0
        else:
            info["status"] = "error"
            info["error_msg"] = "文件不存在"
            db_status_list.append(info)
            continue
        
        # Check read-only connection
        if db_con:
            try:
                cur = db_con.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                info["tables"] = len(cur.fetchall())
            except sqlite3.Error:
                info["status"] = "error"
                info["error_msg"] = "无法读取数据库结构"
        else:
            # Try to open to check
            try:
                test_con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                test_con.close()
                info["status"] = "warning"
                info["error_msg"] = "未建立连接"
            except sqlite3.Error:
                info["status"] = "error"
                info["error_msg"] = "无法打开数据库文件"
        
        # Check if writable
        if editor_con:
            info["read_only"] = False
        else:
            try:
                test_con = sqlite3.connect(db_path)
                test_con.close()
                info["read_only"] = False
            except sqlite3.Error:
                info["read_only"] = True
                if info["status"] == "normal":
                    info["status"] = "warning"
                    info["error_msg"] = "只读模式"
        
        db_status_list.append(info)
    
    normal_count = sum(1 for d in db_status_list if d["status"] == "normal")
    warning_count = sum(1 for d in db_status_list if d["status"] == "warning")
    error_count = sum(1 for d in db_status_list if d["status"] == "error")
    # v13.5+: 统计必需 / 可选 数据库数量
    required_count = sum(1 for d in db_status_list if d.get("required") is True)
    optional_count = sum(1 for d in db_status_list if d.get("required") is False)

    await send_json(websocket, {
        "type": "db_status",
        "databases": db_status_list,
        "total": len(db_status_list),
        "normal": normal_count,
        "warning": warning_count,
        "error": error_count,
        "required_count": required_count,
        "optional_count": optional_count,
    })

# --- Web API Functions ---

def _api_optional_db_not_loaded(request, db_name, command):
    """统一返回 404: 可选 DB 未加载"""
    return log_and_create_api_response(request, {
        'status': 'error',
        'error_code': 'OPTIONAL_DB_NOT_LOADED',
        'message': f'{db_name} 未加载',
        'hint': f'请将 {db_name} 放在工作目录下，程序会在下次启动时自动加载。',
    }, status=404, command=command)


def _api_get_emoji_list(request, params, command):
    """v13.5+: 列出 emoji.db 的收藏表情 / 表情市场 / 原创表情"""
    db_name = 'emoji.decrypt.db'
    db_con = DB_CONNECTIONS.get(db_name)
    if not db_con:
        return _api_optional_db_not_loaded(request, db_name, command)

    emoji_type = params.get('type', 'favorite')  # favorite=系统 | bottom=最近使用 | aigc/market=AIGC
    uin = params.get('uin', '').strip()
    limit = int(params.get('limit', 200))

    try:
        cur = db_con.cursor()
        if emoji_type == 'bottom':
            # 最近使用表情
            cur.execute('SELECT "80830" AS gid, length("81322") AS blob_size FROM bottom_emoji_table LIMIT ?', (limit,))
        elif emoji_type == 'aigc' or emoji_type == 'market':
            # AIGC 表情
            cur.execute('SELECT "48901" AS key, length("48902") AS blob_size FROM aigc_emoji_list_table LIMIT ?', (limit,))
        else:
            # 默认/系统表情 (favorite/original/sys 都映射到 base_sys_emoji_table)
            cur.execute('SELECT "81211" AS emoji_id, "81212" AS desc, "81213" AS num, "81217" AS sort FROM base_sys_emoji_table ORDER BY "81217" LIMIT ?', (limit,))
        rows = [_row_to_json_safe(_row_to_dict(r, cur)) for r in cur.fetchall()]
        return log_and_create_api_response(request, {
            'status': 'success',
            'data': {
                'type': emoji_type,
                'uin': uin,
                'count': len(rows),
                'emojis': rows,
            }
        }, command=command)
    except sqlite3.Error as e:
        return log_and_create_api_response(request, {
            'status': 'error', 'message': f'emoji.db 查询失败: {e}'
        }, status=500, command=command)


def _api_get_collections(request, params, command):
    """v13.5+: 列出 collection.db 的收藏"""
    db_name = 'collection.decrypt.db'
    db_con = DB_CONNECTIONS.get(db_name)
    if not db_con:
        return _api_optional_db_not_loaded(request, db_name, command)

    sender_uin = params.get('sender_uin', '').strip()
    source = params.get('source', '').strip()  # 群号/好友 QQ
    limit = int(params.get('limit', 50))

    try:
        cur = db_con.cursor()
        where_clauses = []
        query_params = []
        if sender_uin:
            where_clauses.append('"40003" = ?')
            query_params.append(sender_uin)
        if source:
            where_clauses.append('"40004" = ?')
            query_params.append(source)
        where_sql = (' WHERE ' + ' AND '.join(where_clauses)) if where_clauses else ''
        query_params.append(limit)
        cur.execute(
            f'SELECT "40002" AS ts, "40003" AS sender_uin, "40004" AS source, "40005" AS msgid, "180004" AS summary_blob '
            f'FROM collection_list_info_table{where_sql} ORDER BY "40002" DESC LIMIT ?',
            query_params
        )
        rows = [_row_to_json_safe(_row_to_dict(r, cur)) for r in cur.fetchall()]
        return log_and_create_api_response(request, {
            'status': 'success',
            'data': {
                'count': len(rows),
                'collections': rows,
            }
        }, command=command)
    except sqlite3.Error as e:
        return log_and_create_api_response(request, {
            'status': 'error', 'message': f'collection.db 查询失败: {e}'
        }, status=500, command=command)


def _api_get_chat_files(request, params, command):
    """v13.5+: 列出 files_in_chat.db 的聊天文件（按 msgid 或 peeruid）"""
    db_name = 'files_in_chat.decrypt.db'
    db_con = DB_CONNECTIONS.get(db_name)
    if not db_con:
        return _api_optional_db_not_loaded(request, db_name, command)

    msgid = params.get('msgid', '').strip()
    peer_uid = params.get('peer_uid', '').strip()
    limit = int(params.get('limit', 200))

    if not msgid and not peer_uid:
        return log_and_create_api_response(request, {
            'status': 'error', 'message': '需要至少一个参数: msgid 或 peer_uid'
        }, status=400, command=command)

    try:
        cur = db_con.cursor()
        if msgid:
            cur.execute(
                'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                '"40027" AS sender_uin, "45402" AS file_name, "45405" AS file_size, '
                '"45406" AS file_md5, "40010" AS file_type, "45403" AS file_name_no_ext, '
                '"45404" AS file_ext, "40050" AS msg_time '
                'FROM files_in_chat_table WHERE "40001" = ? LIMIT ?',
                (msgid, limit)
            )
        else:
            cur.execute(
                'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                '"40027" AS sender_uin, "45402" AS file_name, "45405" AS file_size, '
                '"45406" AS file_md5, "40010" AS file_type, "45403" AS file_name_no_ext, '
                '"45404" AS file_ext, "40050" AS msg_time '
                'FROM files_in_chat_table WHERE "40020" = ? ORDER BY "40050" DESC LIMIT ?',
                (peer_uid, limit)
            )
        rows = [_row_to_json_safe(_row_to_dict(r, cur)) for r in cur.fetchall()]
        return log_and_create_api_response(request, {
            'status': 'success',
            'data': {
                'msgid': msgid,
                'peer_uid': peer_uid,
                'count': len(rows),
                'files': rows,
            }
        }, command=command)
    except sqlite3.Error as e:
        return log_and_create_api_response(request, {
            'status': 'error', 'message': f'files_in_chat.db 查询失败: {e}'
        }, status=500, command=command)


def _api_get_downloaded_files(request, params, command):
    """v13.5+: 列出 rich_media.db 的下载文件"""
    db_name = 'rich_media.decrypt.db'
    db_con = DB_CONNECTIONS.get(db_name)
    if not db_con:
        return _api_optional_db_not_loaded(request, db_name, command)

    peer_uid = params.get('peer_uid', '').strip()
    limit = int(params.get('limit', 200))

    try:
        cur = db_con.cursor()
        if peer_uid:
            cur.execute(
                'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                '"40027" AS sender_uin, "45402" AS md5_str, "45403" AS file_path, '
                '"45405" AS file_size, "40010" AS file_type, "64914" AS download_time '
                'FROM file_table WHERE "40020" = ? ORDER BY "64914" DESC LIMIT ?',
                (peer_uid, limit)
            )
        else:
            cur.execute(
                'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                '"40027" AS sender_uin, "45402" AS md5_str, "45403" AS file_path, '
                '"45405" AS file_size, "40010" AS file_type, "64914" AS download_time '
                'FROM file_table ORDER BY "64914" DESC LIMIT ?',
                (limit,)
            )
        rows = [_row_to_json_safe(_row_to_dict(r, cur)) for r in cur.fetchall()]
        return log_and_create_api_response(request, {
            'status': 'success',
            'data': {
                'peer_uid': peer_uid,
                'count': len(rows),
                'files': rows,
            }
        }, command=command)
    except sqlite3.Error as e:
        return log_and_create_api_response(request, {
            'status': 'error', 'message': f'rich_media.db 查询失败: {e}'
        }, status=500, command=command)


def get_friends_data_for_api():
    """为API准备好友列表数据 (v13.5+: emoji.db / collection.db 联动)"""
    friend_groups = {gid: {"name": name, "users": []} for gid, name in PROFILE_MGR.friend_groups.items()}
    friend_groups[-1] = {"name": "默认分组", "users": []}

    # v13.5+: 联动 emoji.db - 批量预查询每个 uin 的 emoji_count
    emoji_count_map = {}
    if 'emoji.decrypt.db' in DB_CONNECTIONS:
        try:
            cur = DB_CONNECTIONS['emoji.decrypt.db'].cursor()
            cur.execute('SELECT COUNT(*) AS cnt FROM base_sys_emoji_table')
            emoji_count_map = {'sys_emoji_total': r[0] for r in cur.fetchall()}
        except sqlite3.Error as e:
            logger.warning(f"联动 emoji.db 查询失败: {e}")

    # v13.5+: 联动 collection.db - 批量预查询每个 source 的 collection_count
    collection_count_map = {}
    if 'collection.decrypt.db' in DB_CONNECTIONS:
        try:
            cur = DB_CONNECTIONS['collection.decrypt.db'].cursor()
            cur.execute('SELECT "40004" AS source, COUNT(*) AS cnt FROM collection_list_info_table GROUP BY "40004"')
            collection_count_map = {str(r[0]): r[1] for r in cur.fetchall()}
        except sqlite3.Error as e:
            logger.warning(f"联动 collection.db 查询失败: {e}")

    for uid in PROFILE_MGR.friend_uids:
        user_info = PROFILE_MGR.all_users.get(uid)
        if user_info:
            gid = user_info.get('group_id', -1)
            if gid not in friend_groups: gid = -1
            user_info_safe = _row_to_json_safe(user_info)
            # 联动：只在 DB 加载时附加字段（不加载时不附加）
            if emoji_count_map and emoji_count_map.get('sys_emoji_total', 0) > 0:
                user_info_safe['sys_emoji_total'] = emoji_count_map['sys_emoji_total']
            if collection_count_map:
                qq = str(user_info.get('qq') or user_info.get('uin') or '')
                if qq in collection_count_map:
                    user_info_safe['collection_count'] = collection_count_map[qq]
            friend_groups[gid]['users'].append(user_info_safe)
    if PROFILE_MGR.non_friend_uids:
        friend_groups[-2] = {"name": "[非好友/临时会话]", "users": []}
        for uid in PROFILE_MGR.non_friend_uids:
            if uid in PROFILE_MGR.all_users:
                user_info_safe = _row_to_json_safe(PROFILE_MGR.all_users[uid])
                if emoji_count_map and emoji_count_map.get('sys_emoji_total', 0) > 0:
                    user_info_safe['sys_emoji_total'] = emoji_count_map['sys_emoji_total']
                if collection_count_map:
                    qq = str(PROFILE_MGR.all_users[uid].get('qq') or PROFILE_MGR.all_users[uid].get('uin') or '')
                    if qq in collection_count_map:
                        user_info_safe['collection_count'] = collection_count_map[qq]
                friend_groups[-2]['users'].append(user_info_safe)
    for gid in friend_groups: friend_groups[gid]['users'].sort(key=lambda u: u.get('remark') or u.get('nickname') or u.get('qq'))
    return dict(sorted(friend_groups.items()))


def get_groups_data_for_api():
    """为API准备群组列表数据 (v13.5+: emoji/collection/files 联动)"""
    # v13.5+: 批量预查询各可选 DB 的统计
    emoji_count_map = {}      # uin -> emoji count
    collection_count_map = {} # source -> collection count
    file_count_map = {}       # peeruid -> file count

    if 'emoji.decrypt.db' in DB_CONNECTIONS:
        try:
            cur = DB_CONNECTIONS['emoji.decrypt.db'].cursor()
            # 群聊 emoji: 通过 market_emoticon_table 的 uin 关联
            cur.execute('SELECT COUNT(*) AS cnt FROM base_sys_emoji_table')
            emoji_count_map = {'sys_emoji_total': r[0] for r in cur.fetchall()}
        except sqlite3.Error as e:
            logger.warning(f"联动 emoji.db 查询失败: {e}")

    if 'collection.decrypt.db' in DB_CONNECTIONS:
        try:
            cur = DB_CONNECTIONS['collection.decrypt.db'].cursor()
            cur.execute('SELECT "40004" AS source, COUNT(*) AS cnt FROM collection_list_info_table GROUP BY "40004"')
            collection_count_map = {str(r[0]): r[1] for r in cur.fetchall()}
        except sqlite3.Error as e:
            logger.warning(f"联动 collection.db 查询失败: {e}")

    if 'files_in_chat.decrypt.db' in DB_CONNECTIONS:
        try:
            cur = DB_CONNECTIONS['files_in_chat.decrypt.db'].cursor()
            cur.execute('SELECT COUNT(*) AS cnt FROM files_in_chat_table')
            file_count_map = {'_total': cur.fetchall()[0][0]}
        except sqlite3.Error as e:
            logger.warning(f"联动 files_in_chat.db 查询失败: {e}")

    groups_for_api = []
    for g in PROFILE_MGR.chat_groups.values():
        group_info = {
            'id': g['id'],
            'uin': g.get('uin') or g['id'],
            'name': g.get('name', f"群聊({g.get('uin', '未知')})"),
            'member_count': g.get('current_members', 'N/A'),
            'max_member_count': g.get('max_members', 'N/A'),
        }
        g_id_str = str(g.get('uin') or g['id'])
        # v13.5: 联动附加字段
        if emoji_count_map and emoji_count_map.get('sys_emoji_total', 0) > 0:
            group_info['sys_emoji_total'] = emoji_count_map['sys_emoji_total']
        if collection_count_map and g_id_str in collection_count_map:
            group_info['collection_count'] = collection_count_map[g_id_str]
        if file_count_map and file_count_map.get('_total', 0) > 0:
            group_info['file_count_total'] = file_count_map['_total']
        groups_for_api.append(_row_to_json_safe(group_info))
    return sorted(groups_for_api, key=lambda g: g['name'])

def get_chat_history_for_api(params):
    """为API获取聊天记录"""
    chat_type, chat_id_str = params.get("type"), params.get("id")
    limit = int(params.get("limit", 200))
    before_ts_str = params.get("before_ts")
    from_ts_str = params.get("from_ts")

    if not all([chat_type, chat_id_str, DB_CON]):
        raise ValueError("缺少 'type' 或 'id' 参数，或数据库未连接。")

    # --- FIX START: Resolve ID and handle timestamps ---
    chat_id = None
    if chat_type == 'friend':
        # 尝试将ID解析为UID (可能是QQ号或UID)
        chat_id = PROFILE_MGR.qq_to_uid_map.get(chat_id_str) or (chat_id_str if chat_id_str in PROFILE_MGR.all_users else None)
        if not chat_id:
            raise ValueError(f"无法找到好友ID: {chat_id_str}")
        table_name, peer_col, group_uid_for_name = TABLE_NAME_C2C, COL_C2C_PEER_UID, None
    else: # group
        # 尝试将ID解析为UID (可能是群号或UID)
        chat_id = PROFILE_MGR.uin_to_uid_map.get(chat_id_str) or (chat_id_str if chat_id_str in PROFILE_MGR.chat_groups else None)
        if not chat_id:
            raise ValueError(f"无法找到群组ID: {chat_id_str}")
        table_name, peer_col, group_uid_for_name = TABLE_NAME_GROUP, COL_GROUP_ID_UID, chat_id

    cur, history, query_params = DB_CON.cursor(), [], [chat_id]
    # v13.5: 加上 rowid 以便联动 files_in_chat.db
    query = f'SELECT rowid, `{COL_TIMESTAMP}`, `{COL_SENDER_UID}`, `{COL_MSG_CONTENT}` FROM {table_name} WHERE `{peer_col}` = ?'

    order_clause = f"ORDER BY `{COL_TIMESTAMP}` DESC"
    limit_clause = f"LIMIT {limit}"

    if before_ts_str:
        try:
            before_ts = int(before_ts_str)
            query += f" AND `{COL_TIMESTAMP}` < ?"
            query_params.append(before_ts)
        except (ValueError, TypeError):
            raise ValueError("无效的 'before_ts' 时间戳格式，应为数字。")
    elif from_ts_str:
        try:
            from_ts = int(from_ts_str)
            query += f" AND `{COL_TIMESTAMP}` >= ?"
            query_params.append(from_ts)
            order_clause = f"ORDER BY `{COL_TIMESTAMP}` ASC"
        except (ValueError, TypeError):
            raise ValueError("无效的 'from_ts' 时间戳格式，应为数字。")
    # --- FIX END ---

    query += f" {order_clause} {limit_clause}"

    cur.execute(query, query_params)
    results = cur.fetchall()
    if order_clause.endswith("DESC"): results.reverse()

    # v13.5+: 联动 files_in_chat.db - 批量预查询所有 msgid 的文件
    file_map = {}  # msgid -> [file_info]
    if 'files_in_chat.decrypt.db' in DB_CONNECTIONS:
        msgids = [str(r[0]) for r in results if r[0] is not None]
        if msgids:
            try:
                files_con = DB_CONNECTIONS['files_in_chat.decrypt.db']
                placeholders = ','.join('?' * len(msgids))
                files_cur = files_con.cursor()
                files_cur.execute(
                    f'SELECT "40001" AS msgid, "40020" AS peer_uid, "40021" AS sender_uid, '
                    f'"45402" AS file_name, "45405" AS file_size, "45406" AS file_md5, '
                    f'"40010" AS file_type, "45403" AS file_name_no_ext, "45404" AS file_ext, '
                    f'"40050" AS msg_time '
                    f'FROM files_in_chat_table WHERE "40001" IN ({placeholders})',
                    msgids
                )
                for fr in files_cur.fetchall():
                    fr_d = _row_to_dict(fr, files_cur)
                    msgid_key = str(fr_d.get('msgid') or '')
                    if msgid_key not in file_map:
                        file_map[msgid_key] = []
                    ft = fr_d.get('file_type')
                    file_map[msgid_key].append({
                        'name': fr_d.get('file_name'),
                        'size': fr_d.get('file_size'),
                        'md5': fr_d.get('file_md5'),
                        'file_type': ft,
                        'file_type_label': _file_type_label(ft, fr_d.get('file_name_no_ext'), fr_d.get('file_ext')),
                        'file_name_no_ext': fr_d.get('file_name_no_ext'),
                        'file_ext': fr_d.get('file_ext'),
                        'peer_uid': fr_d.get('peer_uid'),
                        'sender_uid': fr_d.get('sender_uid'),
                        'sender_uin': fr_d.get('sender_uin'),
                        'msg_time': fr_d.get('msg_time'),
                    })
            except sqlite3.Error as e:
                logger.warning(f"联动 files_in_chat.db 查询失败: {e}")

    for rowid, ts, s_uid, content in results:
        # v13.9: 把当前消息的 file_info 传给 decode_message_content，用于路径富化
        cur_files = file_map.get(str(rowid), []) if file_map else None
        parts = decode_message_content(content, ts, PROFILE_MGR, 'default', '', CONFIG_MGR.config,
                                       msgid=str(rowid or ts), file_info=cur_files, chat_type=chat_type)
        if not parts: continue
        # v15.0.9: caller 端 FTS 兜底（覆盖 DMC 所有 return 路径，包括 [解码失败-B64]）
        parts = _apply_fts_fallback_to_parts(parts, str(rowid or ts), chat_type)
        # v13.9: parts 现在都是 str（v13.8 修复后 decode_gray_tip 不再返回 dict）
        # 通过 [系统提示] 前缀判断是否系统消息
        is_system_tip = len(parts) > 0 and isinstance(parts[0], str) and parts[0].startswith('[系统提示]')
        text_parts = [str(p) for p in parts if not isinstance(p, dict)]
        final_text = " ".join(text_parts).replace('[%\\n%]', '\n')
        # 注：decode_message_content 已自动 inline 文件元数据（v13.11 统一处理），无需在此重复

        msg = {
            "msgid": str(rowid) if rowid is not None else None,
            "ts": ts, "time": format_timestamp(ts), "s_uid": s_uid, "text": final_text,
            "sender_name": PROFILE_MGR.get_display_name(s_uid, group_uid=group_uid_for_name),
            "is_system_tip": is_system_tip
        }
        # v13.5: 联动 files_in_chat.db
        if 'files_in_chat.decrypt.db' in DB_CONNECTIONS:
            att_list = file_map.get(str(rowid), [])
            msg['attachments'] = att_list
        history.append(msg)

    # v15.0.8: FTS 注入 — 把 FTS DB 中主 DB 缺失的消息补充进来（加 [FTS DATA] 标记）
    if _is_fts_injection_enabled(chat_type):
        existing_msgids = {str(r[0]) for r in results if r[0] is not None}
        # 计算时间范围（与主查询一致）
        fts_from = None
        fts_before = None
        if from_ts_str:
            try: fts_from = int(from_ts_str)
            except (ValueError, TypeError): pass
        if before_ts_str:
            try: fts_before = int(before_ts_str)
            except (ValueError, TypeError): pass
        fts_rows = inject_fts_messages(chat_type, chat_id, existing_msgids,
                                       start_ts=fts_from, end_ts=fts_before, limit=limit)
        if fts_rows:
            logger.info(f'v15.0.8 FTS 注入: chat_type={chat_type} peer={chat_id} injected={len(fts_rows)}')
            for ts, s_uid, p_uid, fts_content, fts_msgid in fts_rows:
                # DMC 会自动识别 FTS plaintext content 并返回 [FTS DATA] text
                parts = decode_message_content(fts_content, ts, PROFILE_MGR, 'default', '', CONFIG_MGR.config,
                                               msgid=str(fts_msgid), chat_type=chat_type)
                if not parts: continue
                text_parts = [str(p) for p in parts if not isinstance(p, dict)]
                final_text = " ".join(text_parts).replace('[%\\n%]', '\n')
                msg = {
                    "msgid": str(fts_msgid),
                    "ts": ts, "time": format_timestamp(ts), "s_uid": s_uid, "text": final_text,
                    "sender_name": PROFILE_MGR.get_display_name(s_uid, group_uid=group_uid_for_name),
                    "is_system_tip": False,
                    "is_fts_data": True,  # v15.0.8: 前端用此字段区分 FTS 注入消息
                }
                history.append(msg)
            # 合并后按 ts 排序（统一升序便于前端展示）
            history.sort(key=lambda m: m.get('ts') or 0)

    # 防御性处理：如果 s_uid/peer_uid 是 19 位大整数，转字符串以保证 JS 不精度丢失
    return [_row_to_json_safe(m) for m in history]


def _format_attachment_inline(att: dict) -> str:
    """v13.11+: 把 files_in_chat_table 的一条记录格式化为可 inline 到 text 的字符串。

    输入 att 形如：{'name': 'xxx.jpg', 'size': 12345, 'md5': '...', 'file_type': 1, 'file_type_label': '图片', ...}
    输出形如：'📎 7BC95EDCFCE71472002B84A8EB68FB64.gif [图片] (7.3KB)'

    v13.11-fix: 重新计算 file_type_label（基于 ext 覆盖错误的 file_type），并回写到 att 防止前后不一致
    """
    if not isinstance(att, dict):
        return ''
    name = att.get('name') or att.get('file_name') or '文件'
    size = att.get('size') or att.get('file_size') or 0
    # v13.11+: 重新计算 file_type_label（基于 file_ext 覆盖错误 file_type）
    ft = att.get('file_type')
    fnnoext = att.get('file_name_no_ext')
    ext = att.get('file_ext') or (name.rsplit('.', 1)[-1] if '.' in name else None)
    lbl = _file_type_label(ft, fnnoext, ext)
    # v13.11-fix: 把重新计算后的 lbl 回写到 att，避免 API 返回 attachments[i].file_type_label 与 inline 文本不一致
    att['file_type_label'] = lbl
    att['file_ext'] = ext
    # human size
    try:
        n = int(size)
    except Exception:
        n = 0
    sz_str = ''
    if n > 0:
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if n < 1024:
                sz_str = f'{n:.1f}{unit}' if unit != 'B' else f'{n}B'
                break
            n /= 1024
        else:
            sz_str = f'{n:.1f}PB'
    parts = [f'📎 {name}']
    if lbl:
        parts.append(f'[{lbl}]')
    if sz_str:
        parts.append(f'({sz_str})')
    return ' '.join(parts)


# v13.11+: 从文本中匹配 [文件: filename] 并生成 inline 格式（兜底用，因为 files_in_chat_table 只覆盖部分文件）
_FILE_TEXT_RE = re.compile(r'\[文件:\s*([^\]]+?)\s*\]')


def _format_file_inline_from_text(text: str, file_info: list = None) -> str:
    """v13.11+: 从 [文件: filename] 文本中提取文件名，生成 inline 元数据。

    用途：files_in_chat_table 中只覆盖部分文件（约 20%），剩余 80% 文件消息只显示 `[文件: filename]`
    而无 size 等元数据。本函数从 protobuf 文本兜底提取文件名生成 inline 格式。

    优先使用 file_info 中匹配的 size（若同时有 DB 数据）。
    """
    if not text:
        return ''
    m = _FILE_TEXT_RE.search(text)
    if not m:
        return ''
    name = m.group(1).strip()
    if not name:
        return ''
    # 尝试从 file_info 找匹配 filename 的 size
    size = 0
    if file_info:
        for a in file_info:
            if isinstance(a, dict) and a.get('name') == name:
                try: size = int(a.get('size') or 0)
                except: size = 0
                break
    # human size
    sz_str = ''
    if size > 0:
        n = size
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if n < 1024:
                sz_str = f'{n:.1f}{unit}' if unit != 'B' else f'{n}B'
                break
            n /= 1024
    parts = [f'📎 {name}', '[文件]']
    if sz_str:
        parts.append(f'({sz_str})')
    return ' '.join(parts)


# 文件分享 URL 匹配（QQ 在群聊/私聊发送文件后会在消息里插入一个分享链接）
# v13.7: 兼容多种前缀 (m/download, /download, }/download 等)
_FILE_URL_RE = re.compile(
    r'(?:https?://[^/\s]*?)?\S{0,3}?/download\?appid=\d+&fileid=([A-Za-z0-9+/=_-]+)(?:&spec=\d+)?',
    re.IGNORECASE
)
# 文件分享 url 还会出现在前缀 /download 中，提取整段（兼容 m/  /  }/ 等前缀）
_FILE_URL_FULL_RE = re.compile(
    r'(?:https?://[^\s]*?)?\S{0,3}?/download\?appid=\d+&fileid=[A-Za-z0-9+/=_-]+(?:&spec=\d+)?',
    re.IGNORECASE
)


# ============================================================
# v15.0.7: FTS 全文索引 DB 联动（buddy_msg_fts / group_msg_fts）
# 用途：补充 nt_msg 主 DB 缺失的聊天记录；当主 DB 中某条消息丢失时，可从对应 FTS DB 找回 41701 纯文本
# ============================================================

_FTS_DB_BY_TYPE = {
    'friend': 'buddy_msg_fts.decrypt.db',  # 私聊 → buddy_msg_fts
    'group':  'group_msg_fts.decrypt.db',  # 群聊 → group_msg_fts
}


def _get_fts_table_for_chat_type(chat_type: str) -> tuple:
    """v15.0.7: 根据 chat_type 返回对应 FTS DB 名称 + 主表名。
    返回 (db_name, table_name) 或 (None, None) 表示无对应 FTS DB。
    """
    db_name = _FTS_DB_BY_TYPE.get(chat_type)
    if not db_name or db_name not in DB_CONNECTIONS:
        return None, None
    table_name = db_name.replace('.decrypt.db', '')  # buddy_msg_fts.decrypt.db -> buddy_msg_fts
    return db_name, table_name


def query_fts_by_msgids(chat_type: str, msgids: list) -> dict:
    """v15.0.7: 按 msgid 列表批量查询 FTS DB，返回 {msgid_str: row_dict} 映射。

    v15.0.9 关键修复：分批查询避免 SQLite MAX_VARIABLE_NUMBER (32766) 限制。
      - 之前: 单次 IN (?,?,...) 19万 msgid → "too many SQL variables" 异常 → cache 为空
      - 现在: 每批 BATCH_SIZE 32000，循环查询后合并结果

    Args:
        chat_type: 'friend' (私聊) 或 'group' (群聊)
        msgids: msgid 列表（可以是 str/int/混合；FTS 40001 是 INTEGER 字段）
    Returns:
        dict: {str(msgid): {'msgid': int, 'ts': int, 'msg_type': int,
                            'sender_uid' or 'sender_uin': str/int,
                            'peer_uid': str, 'text': str}} - 找不到的 msgid 不会出现在结果中
    """
    if not msgids:
        return {}
    db_name, table_name = _get_fts_table_for_chat_type(chat_type)
    if not db_name:
        return {}
    con = DB_CONNECTIONS[db_name]

    # v15.0.9: 统一转 int（避免字符串/整数混查导致 0 行），失败的保留原值
    try:
        params = [int(m) for m in msgids]
    except (ValueError, TypeError):
        params = [m for m in msgids]

    # v15.0.9: 分批查询避免 SQLite MAX_VARIABLE_NUMBER=32766 限制
    #   - 群 531970525 单群就有 19万条，一次 IN 失败导致 cache 为空 → FTS fallback 完全不工作
    #   - 留 766 余量避免边界问题
    BATCH_SIZE = 32000
    result = {}
    try:
        cur = con.cursor()
        for i in range(0, len(params), BATCH_SIZE):
            batch = params[i:i + BATCH_SIZE]
            placeholders = ','.join('?' * len(batch))
            sql = (
                f'SELECT "40001" AS msgid, "40050" AS ts, "40010" AS msg_type, '
                f'"40021" AS sender_id, "40027" AS sender_uin2, "40020" AS peer_uid, '
                f'"41701" AS text '
                f'FROM {table_name} WHERE "40001" IN ({placeholders})'
            )
            cur.execute(sql, batch)
            for r in cur.fetchall():
                d = _row_to_dict(r, cur)
                mid = d.get('msgid')
                if mid is None:
                    continue
                text = d.get('text') or ''
                # v15.0.10: 同时检测完全空和纯空白（之前只检 not text，' ' / '\n' 等 whitespace-only 漏过，
                #   导致 _enrich_text_with_fts_fallback 拼出 "[FTS DATA] " 无内容的标签）
                if not text or not text.strip():
                    # 跳过空/纯空白文本（无意义 FTS 行）
                    continue
                result[str(mid)] = {
                    'msgid': str(mid),
                    'ts': d.get('ts'),
                    'msg_type': d.get('msg_type'),
                    'sender_id': d.get('sender_id'),  # buddy=uid, group=uin
                    'sender_uin2': d.get('sender_uin2'),
                    'peer_uid': d.get('peer_uid'),
                    'text': text,
                }
        return result
    except sqlite3.Error as e:
        logger.warning(f'v15.0.7 FTS 查询失败 (db={db_name}, msgids={len(msgids)}): {e}')
        return {}


def query_fts_by_peer(chat_type: str, peer_uid: str, limit: int = 200) -> list:
    """v15.0.7: 按 peer_uid 查询 FTS DB（用于拉取主 DB 完全没有、但 FTS 中有的消息）。

    Args:
        chat_type: 'friend' 或 'group'
        peer_uid: chat 对象 uid（私聊=好友 uid，群聊=群 uid）
        limit: 最多返回多少条
    Returns:
        list of dict: [{'msgid', 'ts', 'msg_type', 'sender_id', 'peer_uid', 'text'}, ...]
    """
    db_name, table_name = _get_fts_table_for_chat_type(chat_type)
    if not db_name:
        return []
    con = DB_CONNECTIONS[db_name]
    try:
        cur = con.cursor()
        sql = (
            f'SELECT "40001" AS msgid, "40050" AS ts, "40010" AS msg_type, '
            f'"40021" AS sender_id, "40027" AS sender_uin2, "40020" AS peer_uid, '
            f'"41701" AS text '
            f'FROM {table_name} WHERE "40020" = ? ORDER BY "40050" DESC LIMIT ?'
        )
        cur.execute(sql, (peer_uid, int(limit)))
        result = []
        for r in cur.fetchall():
            d = _row_to_dict(r, cur)
            text = d.get('text') or ''
            if not text:
                continue
            result.append({
                'msgid': str(d.get('msgid') or ''),
                'ts': d.get('ts'),
                'msg_type': d.get('msg_type'),
                'sender_id': d.get('sender_id'),
                'sender_uin2': d.get('sender_uin2'),
                'peer_uid': d.get('peer_uid'),
                'text': text,
            })
        return result
    except sqlite3.Error as e:
        logger.warning(f'v15.0.7 FTS peer 查询失败 (db={db_name}, peer={peer_uid}): {e}')
        return []


# v15.0.9 性能优化：导出期间的 FTS 批量预取缓存
#   - key: chat_type ('friend' / 'group')
#   - value: dict {msgid: {text, ts, sender_id, ...}}
#   - 在 process_and_write 开始时一次性预取所有可能需要 fallback 的 msgid，
#     DMC 内通过 _enrich_text_with_fts_fallback 使用，避免每条消息 1 次 SQL（N+1 问题）
_CURRENT_EXPORT_FTS_CACHE = {}  # module-level, single-thread (export is sequential)


def _apply_fts_fallback_to_parts(parts, msgid, chat_type):
    """v15.0.9 重构: 在 caller 端对 DMC 返回的 parts 应用 FTS 兜底。

    为什么移到 caller 端 (从 DMC 内部移除)：
    - DMC 有 4 个 return 点（L1090/L1101/L1185/L1200），在 DMC 内做 FTS 检查会漏掉
      L1101 ([结构错误]) 和 L1200 ([解码失败-B64]) 这两个 early return
    - caller 端只需在 DMC 返回后做一次检查，能覆盖所有 return 路径

    v15.0.11: 受 fts_inject_friend / fts_inject_group 开关控制
    - 开关 OFF → 不做 FTS 兜底，保留原 [解码失败-B64] / [空] / [空消息] 等 failure marker
    - 开关 ON  → 触发 FTS 兜底（与 inject 行为统一，用户只需一个开关）
    - DB 未加载 → 不做兜底（_is_fts_injection_enabled 已检查）

    Args:
        parts: DMC 返回的 list[str] 或 None
        msgid: 消息 msgid (用于 FTS 查询)
        chat_type: 'friend' / 'group' / 'c2c' (c2c 别名 → friend)

    Returns:
        处理后的 parts (list[str])；如果 parts 是 None 或 chat_type 未知则原样返回
    """
    # 兼容性: 'c2c' 是 export 路径的私聊别名, 'friend' 是 WebSocket/REST 路径的
    if chat_type == 'c2c':
        chat_type = 'friend'
    if not parts or chat_type not in ('friend', 'group') or not msgid:
        return parts
    # v15.0.11: 受 fts_inject 开关控制 — 开关 OFF 时不做兜底，保留原 failure marker
    if not _is_fts_injection_enabled(chat_type):
        return parts
    joined = ' '.join(str(p) for p in parts if isinstance(p, str))
    stripped = joined.strip()
    if not stripped:
        is_failure = True
    elif stripped in ('[空]', '[空消息]'):
        is_failure = True
    elif stripped.startswith('[结构错误:'):
        is_failure = True
    elif stripped.startswith('[解码失败-B64]'):
        is_failure = True
    else:
        is_failure = False
    if not is_failure:
        return parts
    # 用 precomputed cache 加速
    fts_map = _CURRENT_EXPORT_FTS_CACHE.get(chat_type) if _CURRENT_EXPORT_FTS_CACHE else None
    new_joined = _enrich_text_with_fts_fallback(joined, str(msgid), chat_type=chat_type, precomputed_fts_map=fts_map)
    if new_joined != joined:
        return [new_joined]
    return parts


def _enrich_text_with_fts_fallback(text: str, msgid: str, chat_type: str = 'group', precomputed_fts_map: dict = None) -> str:
    """v15.0.7+ FTS 兜底：当 nt_msg 主 DB 解码出"故障文本"时，从 FTS DB 取 41701 纯文本替换。

    v15.0.9 关键澄清（用户最终方案）：
    - ✅ 触发 FTS 兜底：text 为空 / `[空]` / `[空消息]`（protobuf 解码失败）
    - ❌ 不触发 FTS 兜底：正常占位符（`[图片 300x300]` / `[文件: xxx]` / `[表情: id]` 等）
       —— 这些是 protobuf 已成功解析的正常消息，FTS 不应覆盖
    - v15.0.8: 加 [FTS DATA] 前缀以便用户区分

    调用方在 server.py:1137-1138 已经做了第一层触发条件过滤（empty/[空]/[空消息]），
    本函数的内部守卫是第二层防御，应对将来其他调用方传入正常占位符时也不误触。
    """
    if not text:
        return text
    stripped = text.strip()
    if not stripped:
        # 空文本 → 走 FTS
        pass
    elif stripped in ('[空]', '[空消息]'):
        # 显式空消息占位 → 走 FTS
        pass
    elif stripped.startswith('[结构错误:') or stripped.startswith('[解码失败-B64]'):
        # v15.0.9: 主 DB protobuf 解析失败标记 → 走 FTS 兜底
        pass
    elif re.match(r'^\s*\[(图片|文件|表情|语音|视频|系统|未知|对方撤回|我撤回).*\]\s*$', stripped):
        # ✅ 正常占位符（protobuf 已成功解析） → 不触发 FTS 兜底
        return text
    else:
        # 真实文本 → 不触发 FTS 兜底
        return text
    if not msgid:
        return text
    # v15.0.9 性能优化：如果调用方已提供预取的 fts_map，直接使用（避免每条消息 1 次 SQL → N+1 问题）
    fts_map = precomputed_fts_map if precomputed_fts_map is not None else query_fts_by_msgids(chat_type, [msgid])
    if msgid in fts_map:
        fallback = fts_map[msgid].get('text', '')
        # v15.0.10: 同时检测完全空和纯空白（之前只检 if fallback:，' ' / '\n' 等 whitespace-only
        #   拼出 "[FTS DATA] " 无内容的标签），输出时也 strip 避免尾随空白
        if fallback and fallback.strip():
            # v15.0.8: 加 [FTS DATA] 标记，让用户知道这条文本是从 FTS 兜底来的
            return f'[FTS DATA] {fallback.strip()}'
    return text


# ============================================================
# v15.0.8: FTS 注入 — 把 FTS DB 中主 DB 缺失的消息作为补充行并入聊天记录
# 设计：
#   1. 用户在 UI 开启 fts_inject_friend / fts_inject_group 开关
#   2. 当主 DB 查询完成后，按 peer_uid 拉取对应 FTS DB 的所有消息
#   3. 排除主 DB 已有的 msgid，剩下的就是"主 DB 缺失"的消息
#   4. 用 FTS plaintext 标记（__ARK_FTS_PLAINTEXT__v1\n...）作为 content 字段
#      让 DMC 直接返回文本，加 [FTS DATA] 前缀
#   5. 按 ts 排序后并入结果
# ============================================================

_FTS_PLAINTEXT_MARKER = '__ARK_FTS_PLAINTEXT__v1\n'  # v15.0.8 DMC 识别 sentinel


def _is_fts_plaintext_content(content) -> bool:
    """v15.0.8: 判断 content 是否为 FTS 明文注入标记"""
    if not content:
        return False
    if isinstance(content, bytes):
        try:
            content = content.decode('utf-8', 'ignore')
        except Exception:
            return False
    return isinstance(content, str) and content.startswith(_FTS_PLAINTEXT_MARKER)


def _make_fts_plaintext_content(text: str) -> str:
    """v15.0.8: 把 FTS 文本包装为 plaintext content（让 DMC 直接返回）"""
    return f'{_FTS_PLAINTEXT_MARKER}{text}'


def _extract_fts_plaintext(content) -> str:
    """v15.0.8: 从 FTS plaintext content 中提取纯文本"""
    if isinstance(content, bytes):
        content = content.decode('utf-8', 'ignore')
    if not isinstance(content, str):
        return ''
    if content.startswith(_FTS_PLAINTEXT_MARKER):
        return content[len(_FTS_PLAINTEXT_MARKER):]
    return content


def inject_fts_messages(chat_type: str, peer_id: str, existing_msgids: set,
                        start_ts: int = None, end_ts: int = None,
                        limit: int = 500) -> list:
    """v15.0.8: 按 (群号/会话ID + 发送人UID + 时间) 精确匹配 FTS DB 找出主 DB 缺失的消息。

    重要发现（v15.0.8 修正）：
    - FTS 表的 40021/40027 才是群号列（如 765199225）
    - 40020 是发送人 UID（如 u_DKQnPT1C3621ixweSZx1Kg），不是 peer_uid
    - 之前错误按 40020 = peer_uid 查，结果查到了"某人在所有群发的消息"
    - 现已修正为按 (群号 + 时间) 精确过滤

    Args:
        chat_type: 'friend' (私聊) 或 'group' (群聊)
        peer_id: 主 API 传过来的 chat 对象 id
            - 群聊：可能是 uin (如 '920872650') 或 nt_uid (如 'u_xxx')，需统一解析为 uin
            - 私聊：可能是 uin (如 '2045') 或 nt_uid (如 'u_-mTHQ8BB5K8NnqTpHu05fQ')
        existing_msgids: 主 DB 已有的 msgid 集合（用来排除 FTS 重复）
        start_ts/end_ts: 时间范围过滤
        limit: 最多返回多少条

    Returns:
        list of (ts, s_uid, p_uid, content, rowid) tuples
        content 是 _FTS_PLAINTEXT_MARKER 包装的纯文本（DMC 会直接返回 [FTS DATA] text）
    """
    db_name, table_name = _get_fts_table_for_chat_type(chat_type)
    if not db_name:
        return []
    con = DB_CONNECTIONS[db_name]

    # v15.0.8 修正：按 (群号/会话ID + 时间) 精确过滤
    where_clauses = []
    params = []

    if chat_type == 'group':
        # 群聊：FTS 40021/40027 = 群号 (uin)
        # peer_id 可能是 uin 或 nt_uid，需要解析为 uin
        group_uins = set()
        if peer_id and not str(peer_id).startswith('u_'):
            # 直接是 uin
            group_uins.add(str(peer_id))
        else:
            # 是 nt_uid (u_xxx) - 反查 uin
            # 1) 从 PROFILE_MGR 反查
            try:
                if hasattr(PROFILE_MGR, 'uid_to_uin_map'):
                    uin = PROFILE_MGR.uid_to_uin_map.get(peer_id)
                    if uin:
                        group_uins.add(str(uin))
            except Exception:
                pass
            # 2) 从主 DB 反查
            try:
                if 'nt_msg.decrypt.db' in DB_CONNECTIONS:
                    cur = DB_CONNECTIONS['nt_msg.decrypt.db'].cursor()
                    cur.execute(
                        f'SELECT DISTINCT "{COL_GROUP_ID_UIN}" FROM {TABLE_NAME_GROUP} '
                        f'WHERE "{COL_GROUP_ID_UID}" = ? LIMIT 5', (peer_id,)
                    )
                    for r in cur.fetchall():
                        if r[0]:
                            group_uins.add(str(r[0]))
            except Exception as e:
                logger.warning(f'v15.0.8 FTS inject: nt_uid→uin 反查失败: {e}')

        if not group_uins:
            return []
        # 40021 OR 40027 = 群号
        placeholders = ','.join('?' * len(group_uins))
        where_clauses.append(f'("40021" IN ({placeholders}) OR "40027" IN ({placeholders}))')
        params.extend(list(group_uins))
        params.extend(list(group_uins))
    else:
        # 私聊：FTS 40020 = 自己 UID, 40021 = 对方 UID, 40027 = 对方 UIN
        # peer_id 可能是 uin 或 nt_uid
        peer_uins = set()
        peer_uids = set()
        if peer_id and not str(peer_id).startswith('u_'):
            peer_uins.add(str(peer_id))
        else:
            peer_uids.add(str(peer_id))
            # 反查 uin
            try:
                if hasattr(PROFILE_MGR, 'uid_to_uin_map'):
                    uin = PROFILE_MGR.uid_to_uin_map.get(peer_id)
                    if uin:
                        peer_uins.add(str(uin))
            except Exception:
                pass

        peer_conds = []
        if peer_uins:
            placeholders = ','.join('?' * len(peer_uins))
            peer_conds.append(f'"40027" IN ({placeholders})')
            params.extend(list(peer_uins))
        if peer_uids:
            placeholders = ','.join('?' * len(peer_uids))
            peer_conds.append(f'"40021" IN ({placeholders})')
            params.extend(list(peer_uids))
        if not peer_conds:
            return []
        where_clauses.append('(' + ' OR '.join(peer_conds) + ')')

    # 时间范围
    if start_ts:
        where_clauses.append('"40050" >= ?')
        params.append(int(start_ts))
    if end_ts:
        where_clauses.append('"40050" <= ?')
        params.append(int(end_ts))

    # 排除主 DB 已有 msgid (FTS 是子集, 但保险起见)
    # 实际上 FTS 100% 是子集, 这个条件可省; 保留作为未来兼容

    where_sql = ' AND '.join(where_clauses) if where_clauses else '1=1'

    try:
        cur = con.cursor()
        # 群聊 FTS: 40020=sender_uid, 40021=group_uin, 40027=group_uin
        # 私聊 FTS: 40020=self_uid, 40021=peer_uid, 40027=peer_uin
        # 发送人字段：群聊用 40020 (sender_uid)，私聊用 40020 (我自己的 uid，主 DB 解码时会跳过)
        sender_col = '"40020"'
        sql = (
            f'SELECT "40001" AS msgid, "40050" AS ts, "40010" AS msg_type, '
            f'{sender_col} AS sender_uid, "40027" AS peer_uin, "40021" AS peer_uid '
            f'FROM {table_name} WHERE {where_sql} '
            f'ORDER BY "40050" ASC LIMIT ?'
        )
        params.append(int(limit * 2))
        cur.execute(sql, params)
        all_injected = []
        seen_global = set(existing_msgids or set())
        for r in cur.fetchall():
            d = _row_to_dict(r, cur)
            mid = str(d.get('msgid') or '')
            if not mid or mid in seen_global:
                continue
            # FTS 41701 文本
            try:
                fts_text_row = con.execute(
                    f'SELECT "41701" FROM {table_name} WHERE "40001" = ?', (int(mid),)
                ).fetchone()
            except Exception:
                fts_text_row = None
            text = (fts_text_row[0] if fts_text_row and fts_text_row[0] else '') or ''
            if not text:
                continue
            seen_global.add(mid)
            ts = d.get('ts') or 0
            # sender: 群聊=40020 (sender_uid), 私聊=40020 (自己 uid, 仅用于时间排序)
            s_uid = d.get('sender_uid') or d.get('peer_uin') or ''
            p_uid = d.get('peer_uid') or peer_id
            all_injected.append((ts, str(s_uid), str(p_uid),
                                 _make_fts_plaintext_content(text), mid))
            if len(all_injected) >= limit:
                break
        return all_injected
    except sqlite3.Error as e:
        logger.warning(f'v15.0.8 FTS 注入失败 (db={db_name}, peer={peer_id}): {e}')
        return []


def _is_fts_injection_enabled(chat_type: str) -> bool:
    """v15.0.8: 检查是否启用了 FTS 注入（开关 + DB 已加载）"""
    try:
        key = 'fts_inject_friend' if chat_type == 'friend' else 'fts_inject_group'
        enabled = bool(CONFIG_MGR.config.get(key, False))
    except Exception:
        return False
    if not enabled:
        return False
    db_name, _ = _get_fts_table_for_chat_type(chat_type)
    return bool(db_name)


# ============================================================
# v15.0.12: FTS 全套 API 支持 - 辅助函数
# 为 Web API / CLI / 命令行参数提供 FTS DB 状态、查询、注入、pinyin 清理等支持
# ============================================================

def _fts_get_table_record_count(db_name, table_name):
    """v15.0.12: 获取 FTS DB 某个表的记录数。失败返回 None。"""
    if db_name not in DB_CONNECTIONS or not DB_CONNECTIONS[db_name]:
        return None
    try:
        cur = DB_CONNECTIONS[db_name].cursor()
        cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        return int(cur.fetchone()[0])
    except sqlite3.Error as e:
        logger.warning(f'[v15.0.12] FTS 记录数查询失败 (db={db_name}, table={table_name}): {e}')
        return None


def _fts_search_text(chat_type: str, query: str, limit: int = 200):
    """v15.0.12: FTS5 MATCH 全文搜索。

    Args:
        chat_type: 'friend' / 'group'
        query: FTS5 搜索表达式（如 'hello' / 'hello*' / 'hello OR world'）
        limit: 最多返回多少条

    Returns:
        list of dict: [{msgid, ts, msg_type, sender_id, peer_uid, text}, ...]
        失败或 DB 未加载时返回 []
    """
    db_name, table_name = _get_fts_table_for_chat_type(chat_type)
    if not db_name or not query:
        return []
    try:
        cur = DB_CONNECTIONS[db_name].cursor()
        sql = (
            f'SELECT "40001" AS msgid, "40050" AS ts, "40010" AS msg_type, '
            f'"40021" AS sender_id, "40027" AS sender_uin2, "40020" AS peer_uid, '
            f'"41701" AS text '
            f'FROM {table_name} WHERE {table_name} MATCH ? '
            f'ORDER BY rank LIMIT ?'
        )
        cur.execute(sql, (query, int(limit)))
        result = []
        for r in cur.fetchall():
            d = _row_to_dict(r, cur)
            text = d.get('text') or ''
            if not text or not text.strip():
                continue
            result.append({
                'msgid': str(d.get('msgid') or ''),
                'ts': d.get('ts'),
                'msg_type': d.get('msg_type'),
                'sender_id': d.get('sender_id'),
                'sender_uin2': d.get('sender_uin2'),
                'peer_uid': d.get('peer_uid'),
                'text': text,
            })
        return result
    except sqlite3.Error as e:
        logger.warning(f'[v15.0.12] FTS MATCH 搜索失败 (db={db_name}, query={query!r}): {e}')
        return []


def _fts_get_status_dict():
    """v15.0.12: 返回 FTS DB 综合状态字典（用于 fts_status API）。

    包含:
    - 各 chat_type 对应 FTS DB 是否加载
    - 各 FTS DB 路径、文件大小、记录数
    - 开关状态 fts_inject_friend / fts_inject_group
    - 是否启用 _is_fts_injection_enabled
    - 当前 export cache 状态（key + size + clear 按钮可用性）
    - FTS5 影子表存在情况
    """
    result = {
        'version': 'v15.0.12',
        'chat_types': {},
        'databases': {},
        'toggles': {},
        'cache': {},
    }
    # 1) 每个 chat_type 对应 FTS DB 状态
    for chat_type, db_name in _FTS_DB_BY_TYPE.items():
        loaded = db_name in DB_CONNECTIONS and DB_CONNECTIONS.get(db_name) is not None
        table_name = db_name.replace('.decrypt.db', '')
        # 记录数
        record_count = None
        # FTS5 影子表存在情况
        shadow_tables = {}
        if loaded:
            try:
                cur = DB_CONNECTIONS[db_name].cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = {r[0] for r in cur.fetchall()}
                for st in (f'{table_name}_fts_config', f'{table_name}_fts_data',
                           f'{table_name}_fts_docsize', f'{table_name}_fts_idx'):
                    shadow_tables[st] = st in tables
                record_count = _fts_get_table_record_count(db_name, table_name)
            except sqlite3.Error as e:
                logger.warning(f'[v15.0.12] FTS schema 扫描失败 ({db_name}): {e}')
        # 文件大小
        file_size = 0
        if db_name in DB_CONNECTIONS:
            db_path = os.path.join(WORK_DIR, db_name)
            if os.path.exists(db_path):
                try:
                    file_size = os.path.getsize(db_path)
                except OSError:
                    pass
        result['chat_types'][chat_type] = {
            'db_name': db_name,
            'table_name': table_name,
            'loaded': loaded,
            'record_count': record_count,
            'shadow_tables': shadow_tables,
            'file_size_bytes': file_size,
        }
        result['databases'][db_name] = {
            'loaded': loaded,
            'record_count': record_count,
            'file_size_bytes': file_size,
        }
    # 2) 开关状态
    try:
        cfg = CONFIG_MGR.load_config() if CONFIG_MGR else {}
    except Exception:
        cfg = {}
    result['toggles'] = {
        'fts_inject_friend': bool(cfg.get('fts_inject_friend', False)),
        'fts_inject_group':  bool(cfg.get('fts_inject_group', False)),
        'injection_enabled_friend': _is_fts_injection_enabled('friend'),
        'injection_enabled_group':  _is_fts_injection_enabled('group'),
    }
    # 3) 当前 export cache
    result['cache'] = {
        'active': bool(_CURRENT_EXPORT_FTS_CACHE),
        'chat_types_cached': list(_CURRENT_EXPORT_FTS_CACHE.keys()),
        'total_records_cached': sum(len(v) for v in _CURRENT_EXPORT_FTS_CACHE.values() if isinstance(v, dict)),
    }
    return result


def _fts_set_toggle(chat_type: str, enabled: bool):
    """v15.0.12: 修改 FTS 注入开关 + 持久化。

    Args:
        chat_type: 'friend' / 'group'
        enabled: True / False

    Returns:
        dict: {key, old_value, new_value}
    """
    if chat_type not in ('friend', 'group'):
        raise ValueError(f"chat_type 必须是 'friend' 或 'group'，收到: {chat_type!r}")
    key = 'fts_inject_friend' if chat_type == 'friend' else 'fts_inject_group'
    if not CONFIG_MGR:
        raise RuntimeError('CONFIG_MGR 未初始化')
    cfg = CONFIG_MGR.load_config()
    old_value = bool(cfg.get(key, False))
    cfg[key] = bool(enabled)
    CONFIG_MGR.save_config(cfg)
    log_operation('CONFIG', 'FTS_TOGGLE', f'key={key} old={old_value} new={enabled}')
    return {'key': key, 'old_value': old_value, 'new_value': bool(enabled)}


def _fts_preview_apply_fallback(text: str, msgid: str, chat_type: str) -> dict:
    """v15.0.12: 模拟 FTS 兜底逻辑（用于 fts_apply_fallback API）。

    Args:
        text: 原始文本（可能是 '[解码失败-B64] xxx' / '[空]' / 正常文本）
        msgid: 消息 msgid（用于查询 FTS DB）
        chat_type: 'friend' / 'group'

    Returns:
        dict: {original, fallback_text, is_replaced, fts_hit, reason}
    """
    if chat_type == 'c2c':
        chat_type = 'friend'
    if chat_type not in ('friend', 'group'):
        return {
            'original': text,
            'fallback_text': text,
            'is_replaced': False,
            'fts_hit': None,
            'reason': f"unsupported chat_type: {chat_type!r}",
        }
    # 1) 查 FTS DB（直接查，不走 precomputed cache）
    fts_hit = None
    try:
        fts_map = query_fts_by_msgids(chat_type, [msgid]) if msgid else {}
        fts_hit = fts_map.get(str(msgid))
    except Exception as e:
        logger.warning(f'[v15.0.12] FTS 预览查询失败: {e}')
        fts_hit = None
    # 2) 模拟 _enrich_text_with_fts_fallback
    new_text = _enrich_text_with_fts_fallback(text, str(msgid), chat_type=chat_type, precomputed_fts_map=None)
    is_replaced = (new_text != text)
    reason = 'not_failure_marker' if not is_replaced else 'fts_replaced'
    return {
        'original': text,
        'fallback_text': new_text,
        'is_replaced': is_replaced,
        'fts_hit': fts_hit,
        'reason': reason,
    }


def _handle_fts_startup_args(args):
    """v15.0.12: 处理命令行 FTS 启动参数。

    触发条件（任一满足即调用）：
    - args.fts_friend = 'on' / 'off' → 修改 fts_inject_friend
    - args.fts_group  = 'on' / 'off' → 修改 fts_inject_group
    - args.fts_strip_on_startup = True → 对所有已加载 FTS DB 跑一次 _strip_fts5_pinyin_triggers
    - args.fts_search = "query"      → 执行一次性 FTS5 全文搜索并打印结果

    注意：此函数仅修改/查询，不启动 Web UI / CLI。设置完开关后会直接 sys.exit(0) (one-shot) 或继续主流程 (toggle/strip)。
    """
    # 1) 修改 FTS 注入开关
    if args.fts_friend is not None or args.fts_group is not None:
        if not CONFIG_MGR:
            print("错误: CONFIG_MGR 未初始化，无法修改 FTS 开关。"); return
        try:
            cfg = CONFIG_MGR.load_config()
        except Exception as e:
            print(f"错误: 读取 config 失败: {e}"); return
        changes = []
        if args.fts_friend is not None:
            old = cfg.get('fts_inject_friend', False)
            new = (args.fts_friend == 'on')
            cfg['fts_inject_friend'] = new
            changes.append(('fts_inject_friend', old, new))
        if args.fts_group is not None:
            old = cfg.get('fts_inject_group', False)
            new = (args.fts_group == 'on')
            cfg['fts_inject_group'] = new
            changes.append(('fts_inject_group', old, new))
        try:
            CONFIG_MGR.save_config(cfg)
            print("✓ FTS 注入开关已更新:")
            for k, old, new in changes:
                print(f"    {k}: {old!r} → {new!r}")
            logger.info(f'[v15.0.12] FTS 启动参数修改开关: {changes}')
        except Exception as e:
            print(f"错误: 保存 config 失败: {e}")

    # 2) 启动时 strip FTS5 pinyin 触发器
    if args.fts_strip_on_startup:
        print("\n[v15.0.12] 启动时清理 FTS5 pinyin 触发器...")
        for db_name in _FTS_DB_BY_TYPE.values():
            con = DB_CONNECTIONS.get(db_name)
            if not con:
                print(f"  ✗ {db_name}: DB 未加载，跳过")
                continue
            try:
                result = _strip_fts5_pinyin_triggers(con, db_name)
                print(f"  ✓ {db_name}: 清理成功")
                if isinstance(result, dict):
                    for k, v in result.items():
                        print(f"      {k}: {v}")
            except Exception as e:
                print(f"  ✗ {db_name}: 清理失败: {e}")

    # 3) 一次性 FTS5 搜索
    if args.fts_search:
        query = args.fts_search
        chat_type = args.fts_chat_type or 'group'
        limit = args.fts_search_limit or 50
        print(f"\n[v15.0.12] FTS5 一次性搜索: chat_type={chat_type}, query={query!r}, limit={limit}")
        db_name, _ = _get_fts_table_for_chat_type(chat_type)
        if not db_name:
            print(f"  错误: FTS DB 未加载 (chat_type={chat_type})")
        else:
            results = _fts_search_text(chat_type, query, limit=limit)
            print(f"  命中: {len(results)} 条")
            for r in results:
                text_preview = r['text'][:80].replace('\n', ' / ')
                print(f"    [{r['ts']}] {r['msgid'][:25]}...: {text_preview}")
            if len(results) > limit:
                print(f"  ... 共 {len(results)} 条，仅显示前 {limit}")
        # one-shot 模式：搜索完直接退出
        print("\n[v15.0.12] 一次性搜索完成，退出程序。")
        sys.exit(0)


def _enrich_text_with_optional_dbs(text: str, msgid: str, msgid_str: str = '', file_info: list = None) -> str:
    """v13.9+: 把消息文本里的"裸"文件分享 URL / NTOSFull 路径 / emoji id 替换为可读信息。

    关键设计（v13.9 从头重做）：
    - 不再尝试从 NTOSFull 路径反查 DB（路径在 DB 中无对应字段）
    - 改用消息的 msgid → files_in_chat_table.40001 → 拿 [filename, type, size]
    - 调用方预取 file_info（list of dict）传入，避免每条消息都查 DB
    - 找不到时使用 [Cache_xxx] [未知类型] 占位

    Args:
        text: 消息文本
        msgid: 消息 rowid（files_in_chat_table.40001 用它反查；调用方实际传入 rowid）
        msgid_str: 消息 timestamp（兼容旧调用；调用方实际传入 timestamp）
        file_info: 预取的 [file dict]，由调用方传入
    """
    if not text:
        return text
    # v13.9-fix: 参数语义修正 — 调用方 msgid 参数实际是 rowid（DB 主键），
    # msgid_str 实际是 timestamp。rowid 优先用于反查，timestamp 兜底。
    real_msgid = msgid or msgid_str
    has_files_db = 'files_in_chat.decrypt.db' in DB_CONNECTIONS or 'rich_media.decrypt.db' in DB_CONNECTIONS
    has_emoji_db = 'emoji.decrypt.db' in DB_CONNECTIONS
    if not has_files_db and not has_emoji_db:
        return text
    # TEMP-DEBUG v13.9: 验证富化是否被调用
    if 'NTOSFull::' in text or '/storage/emulated/0/' in text:
        logger.info(f'[v13.9-ENRICH-IN] msgid={real_msgid} file_info={file_info} text={text[:150]!r}')
    # 文件分享 URL 富化（通过 msgid/fileid 反查）
    if has_files_db and ('/download?appid=' in text):
        text = _enrich_file_urls(text, real_msgid, file_info=file_info)
    # v13.9+: 裸路径（~::NTOSFull::/... 或 }::NTOSFull::/... 或 ::NTOSFull::/... 或 /storage/emulated/0/...）富化
    # 改用 file_info（基于 msgid）而不是路径反查
    if has_files_db and ('NTOSFull::' in text or '/storage/emulated/0/' in text):
        text = _enrich_file_paths_from_text(text, real_msgid, file_info=file_info)
    # 系统表情 ID 富化（将 [表情: 12345] → [表情: 开心]）
    if has_emoji_db and '[表情:' in text:
        text = _enrich_emoji_in_text(text)
    return text


def _enrich_file_urls(text: str, msgid: str, file_info: list = None) -> str:
    """v13.9+: 替换文本中的文件分享 URL (`/download?appid=...&fileid=...&spec=...`) 为可读信息。

    关键设计变更（v13.9 从头重做）：
    - v13.8 失败原因：fileid (base64 MD5) 在 files_in_chat_table.45406 中查不到时无有效兜底
    - 新设计：使用调用方预取的 file_info（基于 msgid 查到）来替换
      - 如果有 file_info，直接格式化
      - 否则回退到 v13.8 的 fileid 8 字符占位

    Args:
        text: 消息文本
        msgid: 消息 rowid
        file_info: 预取的 [file dict]（v13.9 推荐用法）
    """

    files_con = DB_CONNECTIONS.get('files_in_chat.decrypt.db')
    rich_con = DB_CONNECTIONS.get('rich_media.decrypt.db')

    def _human_size(n):
        try:
            n = int(n)
        except Exception:
            return ''
        if n <= 0: return ''
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if n < 1024: return f'{n:.1f}{unit}' if unit != 'B' else f'{n}B'
            n /= 1024
        return f'{n:.1f}PB'

    def _file_label(info):
        name = info.get('file_name') or info.get('file_path') or info.get('md5_str') or info.get('name') or '文件'
        size = _human_size(info.get('file_size') or info.get('size') or 0)
        ext = info.get('file_ext') or (name.rsplit('.', 1)[-1] if '.' in name else None)
        lbl = info.get('file_type_label') or _file_type_label(info.get('file_type'), info.get('file_name_no_ext'), ext)
        if size:
            return f'[{name}] [{lbl}] [{size}]'
        return f'[{name}] [{lbl}]'

    # 找到所有 fileid
    fileids = _FILE_URL_RE.findall(text)
    url_to_info = {}

    # 优先级 1: 用 file_info 预取数据
    if file_info:
        for fid in fileids:
            for f in file_info:
                # file_info 来自 files_in_chat_table，含 md5
                f_md5 = f.get('md5') or f.get('file_md5') or ''
                if f_md5 and f_md5 == fid:
                    url_to_info[fid] = f
                    break
            if fid not in url_to_info and len(file_info) == 1:
                # 只有一个文件时直接使用
                url_to_info[fid] = file_info[0]

    # 优先级 2: 通过 msgid 查
    if msgid and not url_to_info and files_con:
        try:
            cur = files_con.cursor()
            cur.execute(
                'SELECT "45402" AS file_name, "45405" AS file_size, "45403" AS file_name_no_ext, "45404" AS file_ext, "40010" AS file_type '
                'FROM files_in_chat_table WHERE "40001" = ? LIMIT 1',
                (msgid,)
            )
            r = cur.fetchone()
            if r:
                d = _row_to_dict(r, cur)
                for fid in fileids:
                    url_to_info[fid] = d
        except sqlite3.Error:
            pass

    # 优先级 3: 用 fileid (base64 MD5) 反查
    for fid in fileids:
        if fid in url_to_info or not files_con:
            continue
        try:
            cur = files_con.cursor()
            cur.execute(
                'SELECT "45402" AS file_name, "45405" AS file_size, "45403" AS file_name_no_ext, "45404" AS file_ext, "40010" AS file_type '
                'FROM files_in_chat_table WHERE "45406" = ? LIMIT 1',
                (fid,)
            )
            r = cur.fetchone()
            if r:
                url_to_info[fid] = _row_to_dict(r, cur)
        except sqlite3.Error:
            continue

    # 替换
    def _replace(m):
        full = m.group(0)
        fid_m = _FILE_URL_RE.search(full)
        fid = fid_m.group(1) if fid_m else ''
        info = url_to_info.get(fid)
        if info:
            return _file_label(info)
        # 尝试在 rich_media.db 找
        if rich_con and fid:
            try:
                cur = rich_con.cursor()
                cur.execute(
                    'SELECT "45403" AS file_path, "45405" AS file_size, "45402" AS md5_str, "40010" AS file_type '
                    'FROM file_table WHERE "45402" = ? OR "45403" LIKE ? LIMIT 1',
                    (fid, f'%{fid[:8]}%')
                )
                r = cur.fetchone()
                if r:
                    return _file_label(_row_to_dict(r, cur))
            except sqlite3.Error:
                pass
        # 兜底 - 用 fileid 前 8 字符作为占位符
        if fid:
            short_id = fid[:8] if len(fid) > 8 else fid
            return f'[文件_{short_id}] [文件] [未知大小]'
        return full

    return _FILE_URL_FULL_RE.sub(_replace, text)


# 路径匹配（v13.6+）：识别聊天中的"裸"文件路径
# 形如：~::NTOSFull::/storage/emulated/0/Android/data/com.tencent.mobileqq/.../Cache_xxx
# QQ 在 Android 端会插入本地缓存路径到消息文本，但消息内容未携带 fileid/msgid
# v13.8: 兼容 `}::NTOSFull::` 前缀（部分安卓版本用 `}` 而非 `~`）
# v13.9: 新增兼容裸 `::NTOSFull::`（**无 `~` 或 `}` 前缀**）——用户实际数据全是这种
_NTOS_PATH_RE = re.compile(
    r'(?:[~}]::)?NTOSFull::(/[^\s\'"<>,;]+)',
    re.IGNORECASE
)
# 兜底：识别 /storage/emulated/0/... 路径（无前缀）
_BARE_ANDROID_PATH_RE = re.compile(
    r'(?<![A-Za-z0-9_/])(/storage/emulated/0/[^\s\'"<>,;]+)',
    re.IGNORECASE
)


# v13.6+: 文件类型码 → 中文标签
# 来源：files_in_chat.db.40010 / rich_media.db.40010
#   1=图片 2=视频 3=音频 4=文件 5=合并转发 6=群公告...
_FILE_TYPE_LABELS = {
    1: '图片', 2: '视频', 3: '音频', 4: '文件', 5: '合并转发', 6: '群公告',
}


def _file_type_label(file_type, file_name_no_ext=None, file_ext=None):
    """将 file_type 数字转换为中文标签；未知时尝试按扩展名推测。

    v13.11+ 修复：当扩展名明确是图片（gif/jpg/png 等）但 file_type=2(视频) 时，优先用"图片"。
    原因：files_in_chat_table 中部分 .gif 文件被错误标为 file_type=2，扩展名更准确。
    v13.11+ 进一步修复：当扩展名是压缩包/文档/可执行文件等明确"文件"类型时，优先用"文件"。
    原因：部分 .zip/.pdf/.docx 等被错标为 file_type=2(视频)，扩展名更准确。
    """
    ext = (file_ext or '').lower().lstrip('.')
    # v13.11+: 扩展名是已知图片格式时直接返回"图片"（避免 file_type=2 误判为视频）
    if ext in ('jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'heic', 'tiff', 'svg', 'ico'):
        return '图片'
    # v13.11+: 扩展名是已知文档/压缩包/可执行等"文件"类型时直接返回"文件"
    # 避免 .zip/.pdf/.docx 等被错标为 file_type=2 误判为"视频"
    if ext in ('zip', 'rar', '7z', 'tar', 'gz', 'bz2', 'xz',
               'pdf', 'doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx', 'txt', 'rtf', 'md',
               'apk', 'exe', 'msi', 'dmg', 'iso', 'deb', 'rpm',
               'epub', 'mobi', 'azw', 'azw3'):
        return '文件'
    try:
        if file_type is not None and int(file_type) in _FILE_TYPE_LABELS:
            return _FILE_TYPE_LABELS[int(file_type)]
    except (TypeError, ValueError):
        pass
    # 兜底：按扩展名猜测
    if ext in ('mp4', 'mov', 'avi', 'mkv', 'flv', 'webm', '3gp'):
        return '视频'
    if ext in ('mp3', 'wav', 'aac', 'flac', 'ogg', 'm4a', 'opus'):
        return '音频'
    return '文件'


def _enrich_file_paths_from_text(text: str, msgid: str = None, file_info: list = None) -> str:
    """v13.9+: 替换消息中的裸路径（~::NTOSFull::/... 或 }::NTOSFull::/... 或 ::NTOSFull::/...）为可读的文件信息。

    关键设计变更（v13.9 从头重做）：
    - BUG #1 修复：正则改为 `(?:[~}]::)?NTOSFull::`（前缀可选），兼容裸 `::NTOSFull::`
    - BUG #4 修复：三级兜底 ①file_info 预取 ②path basename → rich_media.45403 LIKE ③路径段类型推断
    - 路径段类型推断：chatpic/chatthumb → 图片、chatvideo → 视频、chataudio/chatvoice → 音频、file_recv/chatfile → 文件
    - 多文件消息：按文件顺序循环使用 file_info
    """
    if not text:
        return text
    has_files_db = 'files_in_chat.decrypt.db' in DB_CONNECTIONS or 'rich_media.decrypt.db' in DB_CONNECTIONS
    if not has_files_db:
        return text

    # 收集所有路径（按出现顺序）
    paths = []
    seen = set()
    for m in _NTOS_PATH_RE.finditer(text):
        full_match = m.group(0)
        # 提取原始前缀（~ 或 } 或空）— v13.9: 兼容裸 `::NTOSFull::` 无前缀
        prefix_match = re.match(r'(?:([~}])::)?NTOSFull::', full_match)
        prefix = prefix_match.group(1) if prefix_match and prefix_match.group(1) else ''
        if full_match not in seen:
            seen.add(full_match)
            paths.append(('ntos', m.group(1), m.start(), m.end(), prefix))
    for m in _BARE_ANDROID_PATH_RE.finditer(text):
        full_match = m.group(0)
        if full_match not in seen:
            seen.add(full_match)
            paths.append(('bare', m.group(1), m.start(), m.end(), ''))
    if not paths:
        logger.info(f'[v13.9-ENRICH-NO-PATHS] text={text[:200]!r}')
        return text

    logger.info(f'[v13.9-ENRICH-FOUND] {len(paths)} paths, file_info={file_info}')

    def _human_size(n):
        try:
            n = int(n)
        except Exception:
            return ''
        if n <= 0:
            return ''
        for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
            if n < 1024:
                return f'{n:.1f}{unit}' if unit != 'B' else f'{n}B'
            n /= 1024
        return f'{n:.1f}PB'

    def _format_from_info(info):
        """从 file_info dict 格式化为 [name] [type] [size]"""
        if not info:
            return None
        name = info.get('name') or info.get('file_name') or ''
        size = _human_size(info.get('size') or info.get('file_size') or 0)
        lbl = info.get('file_type_label') or _file_type_label(
            info.get('file_type'),
            info.get('file_name_no_ext'),
            info.get('file_ext') or (name.rsplit('.', 1)[-1] if '.' in name else None)
        )
        if name and size:
            return f'[{name}] [{lbl}] [{size}]'
        if name:
            return f'[{name}] [{lbl}]'
        return None

    def _format_fallback(path, kind, prefix=''):
        """v13.9+: DB 查不到时的兜底：用路径 basename 模糊查 rich_media，否则路径段类型推断"""
        last = path.rsplit('/', 1)[-1] if '/' in path else path
        ext = last.rsplit('.', 1)[-1] if '.' in last else None
        # 兜底 ②: path basename 在 rich_media.45403 模糊匹配
        rich_con = DB_CONNECTIONS.get('rich_media.decrypt.db')
        if rich_con and last and len(last) >= 4:
            try:
                cur = rich_con.cursor()
                cur.execute(
                    'SELECT "45402" AS file_name, "45405" AS file_size, "45403" AS file_path, "40010" AS file_type '
                    'FROM file_table WHERE "45403" LIKE ? LIMIT 1',
                    (f'%{last}%',)
                )
                r = cur.fetchone()
                if r:
                    d = _row_to_dict(r, cur)
                    f_name = d.get('file_name') or d.get('file_path') or last
                    f_size = _human_size(d.get('file_size') or 0)
                    lbl = _file_type_label(d.get('file_type'), None, ext)
                    if f_size:
                        return f'[{f_name}] [{lbl}] [{f_size}]'
                    return f'[{f_name}] [{lbl}]'
            except sqlite3.Error:
                pass
        # 兜底 ③: 路径段类型推断
        p_lower = path.lower()
        if '/chatpic/chatthumb' in p_lower or '/chatpic/chatraw' in p_lower or 'chatpic' in p_lower:
            lbl = '图片'
        elif '/chatvideo' in p_lower or 'chatvideothumb' in p_lower:
            lbl = '视频'
        elif '/chataudio' in p_lower or '/chatvoice' in p_lower:
            lbl = '音频'
        elif '/file_recv' in p_lower or '/chatfile' in p_lower:
            lbl = '文件'
        else:
            lbl = _file_type_label(None, None, ext)
        return f'[{last}] [{lbl}]'

    # 按位置倒序替换（避免索引偏移）
    paths.sort(key=lambda x: x[2], reverse=True)
    enriched_text = text

    for idx, (kind, p, start, end, prefix) in enumerate(paths):
        # 优先用 file_info（按出现顺序）
        info = None
        if file_info and len(file_info) > 0:
            info = file_info[idx % len(file_info)]
        formatted = _format_from_info(info)
        if not formatted:
            formatted = _format_fallback(p, kind, prefix)
        if kind == 'ntos':
            # 保留原始前缀（~ 或 } 或空）便于用户知道是本地缓存路径
            actual_prefix = f'{prefix}::' if prefix else ''
            replacement = f'{actual_prefix}NTOSFull::{p}\n  → {formatted}'
        else:
            replacement = f'{p}\n  → {formatted}'
        enriched_text = enriched_text[:start] + replacement + enriched_text[end:]
    return enriched_text


# 系统表情 ID 模式（解析后的文本里形如：[表情: 12345]）
_EMOJI_ID_RE = re.compile(r'\[表情:\s*(\d+)\]')


def _enrich_emoji_in_text(text: str) -> str:
    """把文本中的 [表情: <id>] 替换为 emoji.db 中的 desc。"""
    emoji_con = DB_CONNECTIONS.get('emoji.decrypt.db')
    if not emoji_con:
        return text
    # 收集所有 emoji id，批量查询
    ids = set()
    for m in _EMOJI_ID_RE.finditer(text):
        ids.add(m.group(1))
    if not ids:
        return text
    id_to_desc = {}
    try:
        cur = emoji_con.cursor()
        placeholders = ','.join('?' * len(ids))
        cur.execute(
            f'SELECT "81211" AS emoji_id, "81212" AS desc, "81213" AS num '
            f'FROM base_sys_emoji_table WHERE "81211" IN ({placeholders})',
            list(ids)
        )
        for r in cur.fetchall():
            d = _row_to_dict(r, cur)
            id_to_desc[str(d.get('emoji_id') or '')] = d
    except sqlite3.Error as e:
        logger.debug(f"emoji.db 联动查询失败: {e}")
        return text

    def _replace(m):
        eid = m.group(1)
        info = id_to_desc.get(eid)
        if info:
            desc = (info.get('desc') or '').lstrip('/') or f'表情{eid}'
            return f'[表情: {desc}]'
        return m.group(0)
    return _EMOJI_ID_RE.sub(_replace, text)

def log_and_create_api_response(request, data, status=200, command=None):
    """为API响应生成详细日志并返回 web.json_response。"""
    cmd = command or request.query.get('command', 'unknown')
    
    # 创建响应数据的摘要
    summary = "No data"
    if data and 'status' in data:
        if data['status'] == 'success' and 'data' in data:
            response_data = data['data']
            if isinstance(response_data, list):
                summary = f"Sending list with {len(response_data)} items."
            elif isinstance(response_data, dict):
                summary = f"Sending object with {len(response_data)} keys."
            else:
                summary = "Sending single data item."
        elif data['status'] == 'error':
            summary = f"Sending error: {data.get('message', 'N/A')}"
        else: # 涵盖导出任务的 'completed' 状态
            summary = f"Status: {data['status']}. Log contains {len(data.get('log', []))} messages."

    log_message = f"[API] Response for '{cmd}' to {request.remote}. Status: {status}. Details: {summary}"
    logger.info(log_message)
    if LOG_TO_CONSOLE:
        print(f"[LOG] {log_message}")
        
    return web.json_response(data, status=status)

# --- WebSocket & HTTP Server Main Logic ---
async def ws_handler(websocket):
    """WebSocket连接处理器，支持令牌认证

    v15.0.1: 在 connect/disconnect 时调用 log_operation 记录到 vision 事件缓冲
    """
    client_addr = websocket.remote_address
    connected_clients.add(websocket)
    msg = f"客户端已连接: {client_addr}"
    print(msg); logger.info(msg)
    access_logger.info(f"WS_CONNECT from {client_addr}")
    log_operation('WS_CONNECT', 'WS_CONNECT', f'from={client_addr[0] if client_addr else "unknown"}:{client_addr[1] if client_addr else 0}')
    
    # 令牌认证：等待第一条包含token的消息
    # 本地连接（127.0.0.1/localhost）即使启用远程访问也免认证
    is_local_connection = client_addr[0] in ('127.0.0.1', '::1', 'localhost')
    if REMOTE_ACCESS_ENABLED and ACCESS_TOKEN and not is_local_connection:
        authenticated = False
        try:
            # 使用 asyncio.timeout 上下文（避免 wait_for 的 cancel 问题）
            async with asyncio.timeout(10.0):
                first_message = await websocket.recv()
            try:
                auth_data = json.loads(first_message)
            except (json.JSONDecodeError, TypeError):
                auth_data = {}
            auth_token = auth_data.get('token') or auth_data.get('auth_token')
            if auth_token == ACCESS_TOKEN:
                authenticated = True
                logger.info(f"[WebSocket] Authenticated client: {client_addr}")
                log_operation('AUTH', 'WS_ALLOW', f'from={client_addr}')
                try:
                    # 立即发送 auth_success（不加任何延迟/预提示）
                    await websocket.send(json.dumps({"type": "auth_success", "message": "认证成功"}))
                    log_operation('AUTH', 'WS_AUTH_SUCCESS_SENT', f'from={client_addr}')
                except Exception as send_err:
                    log_operation('AUTH', 'WS_AUTH_SEND_FAIL', f'from={client_addr} err={send_err}')
                    connected_clients.discard(websocket)
                    return
            else:
                logger.warning(f"[WebSocket] Unauthorized WS connection from {client_addr}")
                log_operation('AUTH', 'WS_DENY', f'from={client_addr} reason=invalid_token')
                try:
                    await websocket.send(json.dumps({"type": "auth_error", "message": "未授权：请在首条消息中提供正确的 token 字段。"}))
                except Exception:
                    pass
                await websocket.close(code=4001, reason='Unauthorized')
                connected_clients.discard(websocket)
                return
        except (asyncio.TimeoutError, TimeoutError):
            logger.warning(f"[WebSocket] Auth timeout from {client_addr}")
            log_operation('AUTH', 'WS_TIMEOUT', f'from={client_addr}')
            try:
                await websocket.close(code=4001, reason='Auth timeout')
            except Exception:
                pass
            connected_clients.discard(websocket)
            return
        except websockets.exceptions.ConnectionClosed as cc:
            log_operation('AUTH', 'WS_CLOSED_DURING_AUTH', f'from={client_addr} code={cc.code} reason={cc.reason}')
            connected_clients.discard(websocket)
            return
        except Exception as e:
            logger.error(f"[WebSocket] Auth error from {client_addr}: {e}")
            log_operation('AUTH', 'WS_ERROR', f'from={client_addr} err={e}')
            try:
                await websocket.close(code=4001, reason='Auth error')
            except Exception:
                pass
            connected_clients.discard(websocket)
            return
    else:
        # 本地访问模式 或 已通过本地连接免认证
        if is_local_connection and REMOTE_ACCESS_ENABLED:
            log_operation('AUTH', 'WS_LOCAL_BYPASS', f'from={client_addr} reason=local_ip')
        else:
            log_operation('AUTH', 'WS_LOCAL_CONNECT', f'from={client_addr}')

    try:
        async for message in websocket:
            log_message_for_file = message
            log_message_for_console = message
            
            try:
                # 尝试解析以检查如配置等大数据包
                data = json.loads(message)
                if data.get("command") == "save_config":
                    summary = {k:v for k,v in data.items() if k != 'config'}
                    summary['...config data omitted...'] = True
                    log_message_for_file = json.dumps(summary)
                    log_message_for_console = json.dumps(summary, indent=2)
            except (json.JSONDecodeError, TypeError):
                # 不是json或不是dict，按原样记录
                pass

            logger.debug(f"[WebSocket] RECV <- {log_message_for_file}")
            if LOG_TO_CONSOLE:
                print(f"[LOG] RECV <- {log_message_for_console}")

            try:
                data = json.loads(message)
                command = data.get("command")
                if command == "get_initial_data": await handle_get_initial_data(websocket)
                elif command == "get_db_fields": await handle_get_db_fields(websocket, data)
                elif command == "get_db_info": await handle_get_db_info(websocket)
                elif command == "get_chat_history": await handle_get_chat_history(websocket, data)
                elif command == "save_config": await handle_save_config(websocket, data)
                elif command == "start_export": await handle_start_export(websocket, data)
                elif command == "export_extra_group_data": await handle_export_extra_group_data(websocket, data)
                elif command == "start_raw_export": await handle_start_raw_export(websocket, data)
                elif command == "execute_sql": await handle_execute_sql(websocket, data)
                elif command == "get_table_data": await handle_get_table_data(websocket, data)
                elif command == "update_cell": await handle_update_cell(websocket, data)
                elif command == "get_db_status": await handle_get_db_status(websocket, data)
            except Exception as e:
                import traceback
                error_msg = f"处理命令 '{data.get('command')}' 时出错: {e}\n{traceback.format_exc()}"
                print(error_msg); logger.error(error_msg)
                await send_json(websocket, {"type": "error", "message": error_msg})
    except websockets.exceptions.ConnectionClosed:
        msg = f"客户端断开连接: {websocket.remote_address}"
        print(msg); logger.info(msg)
        access_logger.info(f"WS_DISCONNECT from {websocket.remote_address}")
        log_operation('WS_CLOSED', 'WS_CLOSED', f'from={websocket.remote_address[0] if websocket.remote_address else "unknown"}')
    finally:
        connected_clients.remove(websocket)

async def handle_api_request(request):
    """处理所有 /api 请求（v13.10+ 支持 GET + POST）

    GET:  参数从 URL query 读取（兼容旧调用）
    POST: 合并 URL query + JSON body（{command, ...params}）
           body 中的字段优先级高于 URL query（避免大 BLOB 需要 URL 编码）

    v15.0.1: 增加 _active_http_requests 计数 + _api_call_count_* 60s 窗口（用于 ARK VISION）
    """
    global _active_http_requests, _api_call_count_total, _api_call_count_window, _api_call_count_window_start
    import time
    _active_http_requests += 1
    try:
        return await _handle_api_request_impl(request)
    finally:
        # 累计计数 +1
        _api_call_count_total += 1
        # 60s 滑动窗口
        _now_t = time.time()
        if _api_call_count_window_start == 0.0:
            _api_call_count_window_start = _now_t
        if _now_t - _api_call_count_window_start > 60.0:
            _api_call_count_window_start = _now_t
            _api_call_count_window = 0
        _api_call_count_window += 1
        _active_http_requests -= 1


async def _handle_api_request_impl(request):
    # 1) 收集参数：先从 URL query（GET 和 POST 都可能有 command/token）
    params = dict(request.query) if request.query else {}

    # 2) 如果是 POST，尝试从 JSON body 合并（body 中字段覆盖 query）
    if request.method == 'POST':
        try:
            body = await request.json()
        except Exception:
            body = None
        if isinstance(body, dict):
            params.update(body)
        else:
            # fallback: form data
            try:
                post = await request.post()
                if post:
                    params.update(dict(post))
            except Exception:
                pass

    command = params.get('command')

    # v15.0: VISION 仪表盘命令本地访问硬性限制（必须在 auth 检查之前）
    if command in VISION_API_COMMANDS:
        if not _is_local_request(request.remote):
            logger.warning(f"[API] Vision API denied for remote: {request.remote}, command={command}")
            return web.json_response({
                'status': 'error',
                'error_code': 'LOCAL_ONLY',
                'message': '本接口仅允许本机访问（127.0.0.1 / ::1 / localhost）。',
            }, status=403)

    # 公开端点：无需令牌
    PUBLIC_API_COMMANDS = {'server_info', 'get_token', 'ping', 'get_state'}  # v15.0.2: get_state 用于前端实时轮询
    
    # 令牌验证
    # 本地连接（127.0.0.1/localhost）即使启用远程访问也免认证
    is_local_api = request.remote in ('127.0.0.1', '::1', 'localhost') if request.remote else False
    if REMOTE_ACCESS_ENABLED and command not in PUBLIC_API_COMMANDS and not is_local_api:
        client_token = params.get('token', '')
        if not client_token:
            client_token = request.headers.get('X-Access-Token', '')
        if not client_token or client_token != ACCESS_TOKEN:
            logger.warning(f"[API] Unauthorized access from {request.remote}, command: {command}")
            log_operation('AUTH', 'API_DENY', f'from={request.remote} command={command}')
            return web.json_response({
                'status': 'error',
                'message': '未授权：请在请求中提供有效的 token (通过 ?token=xxx 或 X-Access-Token Header)。',
                'hint': '访问 /api?command=server_info 获取连接信息。在 db-editor 远程模式下，protobuf_decode/protobuf_encode 等新 API 需要带 token（前端已自动注入）。',
                'error_code': 'UNAUTHORIZED',
            }, status=401)
        logger.debug(f"[API] Auth passed: {request.remote}, command: {command}")
    # 审计：所有非公开 API 调用都记录到操作日志
    if command not in PUBLIC_API_COMMANDS:
        auth_status = "local_bypass" if (REMOTE_ACCESS_ENABLED and is_local_api) else ("yes" if REMOTE_ACCESS_ENABLED else "local")
        log_operation('API', f'{command}', f'from={request.remote} auth={auth_status}')
    else:
        log_operation('API', f'{command}', f'from={request.remote} auth=public')
    
    # 首先记录接收到的请求
    logger.info(f"[API] Received command: '{command}' from {request.remote}. Params: {dict(params)}")
    if LOG_TO_CONSOLE:
        print(f"[LOG] [API] Received command: '{command}' from {request.remote}. Params: {dict(params)}")

    try:
        if not command:
            return log_and_create_api_response(request, 
                {'status': 'error', 'message': 'Missing "command" parameter.'}, 
                status=400, command='invalid_request')

        # 分发命令
        if command == 'server_info':
            # 公开端点：返回服务器连接信息
            # v13.5: 附带可选数据库加载状态
            optional_db_status = {}
            for opt_db in _OPTIONAL_DB_FILES:
                optional_db_status[opt_db] = 'loaded' if opt_db in DB_CONNECTIONS else 'missing'
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'remote_access_enabled': REMOTE_ACCESS_ENABLED,
                    'http_port': global_args.http_port if global_args else 9060,
                    'ws_port': global_args.ws_port if global_args else 8765,
                    'lan_ips': LAN_IPS,
                    'token_required': REMOTE_ACCESS_ENABLED and bool(ACCESS_TOKEN),
                    'optional_databases': optional_db_status,
                    'required_databases': [n for n in DB_CONNECTIONS.keys() if n not in _OPTIONAL_DB_FILES],
                }
            }, command=command)
        
        elif command == 'get_token':
            # 公开端点：仅在本地访问时返回token（不暴露给远程）
            remote_addr = request.remote or ''
            is_local = (not REMOTE_ACCESS_ENABLED) or remote_addr.startswith('127.') or remote_addr.startswith('::1') or remote_addr.startswith('localhost')
            if not REMOTE_ACCESS_ENABLED or is_local:
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {'token': ACCESS_TOKEN, 'note': '请妥善保管此token。'}
                }, command=command)
            else:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': '请在运行ARK-1的本机获取token。'
                }, status=403, command=command)

        elif command == 'protobuf_decode':
            # BLOB → Protobuf 人类可读 JSON
            # 注意：asyncio 已在模块顶部 import（line 21），无需重复 import，否则会让整个函数把 asyncio 当作局部变量，
            # 导致后续 export 块中 `loop = asyncio.get_running_loop()` 报 "cannot access local variable 'asyncio'" 错误
            data_b64 = params.get('data', '')
            if not data_b64:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 data 参数（base64 字符串）'
                }, status=400, command=command)
            try:
                # validate=True 严格校验；非法字符立即报错
                blob = base64.b64decode(data_b64, validate=True)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': f'data 不是有效的 base64: {e}'
                }, status=400, command=command)
            if not blob:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': 'data 是空 base64（解码后 0 字节），无法解析 Protobuf'
                }, status=400, command=command)
            try:
                # blackboxprotobuf 是同步阻塞调用，放到线程池避免阻塞 event loop
                decoded, types = await asyncio.to_thread(blackboxprotobuf.decode_message, blob)
            except Exception as e:
                # v13.5: 结构化错误响应 + 友好 hint
                err_str = str(e)
                # 分类诊断
                if 'START_GROUP' in err_str or 'END_GROUP' in err_str:
                    hint = '此 BLOB 包含 proto2 已废弃的 GROUP 嵌套类型或非标准 wire format。请改用 Hex 或 Base64 模式直接编辑字节。'
                elif 'wire type' in err_str or 'tag' in err_str:
                    hint = '此 BLOB 包含未知的 wire type 或字段 tag，可能不是有效的 protobuf。请改用 Hex 或 Base64 模式编辑。'
                elif 'unpack' in err_str or 'missing' in err_str:
                    hint = 'blackboxprotobuf 无法推断此消息的字段类型。请改用 Hex 或 Base64 模式编辑。'
                else:
                    hint = '此 BLOB 不是标准 protobuf 或 blackboxprotobuf 无法处理。请改用 Hex 或 Base64 模式直接编辑字节。'
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'error_code': 'INVALID_PROTOBUF',
                    'message': f'Protobuf 解码失败: {err_str}',
                    'hint': hint,
                    'data': {'raw_size_bytes': len(blob), 'raw_base64': data_b64}
                }, status=400, command=command)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'decoded': _row_to_json_safe(decoded),
                    'types': _row_to_json_safe(types) if isinstance(types, dict) else types,
                    'raw_size_bytes': len(blob),
                }
            }, command=command)

        elif command == 'protobuf_encode':
            # JSON (decoded) → Protobuf 二进制 (base64)
            # 输入的 decoded 中可能包含：
            #   - type=int 字段的值是字符串（_row_to_json_safe 保护 19 位大整数精度）
            #   - type=bytes 字段的值是 base64 字符串（_row_to_json_safe 转换）
            # 编码前需要按 types 把它们还原回 int / bytes
            # 注意：asyncio 已在模块顶部 import（line 21），无需重复 import
            decoded_str = params.get('decoded', '')
            types_str = params.get('types', '')
            if not decoded_str:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 decoded 参数（protobuf 解码后的 JSON 字符串）'
                }, status=400, command=command)
            try:
                decoded = json.loads(decoded_str)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': f'decoded 参数不是有效的 JSON: {e}'
                }, status=400, command=command)
            types = None
            if types_str:
                try:
                    types = json.loads(types_str)
                except Exception as e:
                    return log_and_create_api_response(request, {
                        'status': 'error', 'message': f'types 参数不是有效的 JSON: {e}'
                    }, status=400, command=command)

            # 按 types 递归还原 stringified int/bytes
            try:
                decoded = _decode_restore_types(decoded, types)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'按 types 还原 decoded 失败: {e}'
                }, status=400, command=command)

            try:
                if types is not None:
                    blob = await asyncio.to_thread(blackboxprotobuf.encode_message, decoded, types)
                else:
                    blob = await asyncio.to_thread(blackboxprotobuf.encode_message, decoded)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'Protobuf 编码失败（字段类型不匹配或缺失 types）: {e}'
                }, status=400, command=command)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'raw_base64': base64.b64encode(blob).decode('ascii'),
                    'raw_size_bytes': len(blob),
                }
            }, command=command)
        
        elif command == 'list_friends':
            data = get_friends_data_for_api()
            return log_and_create_api_response(request, {'status': 'success', 'data': data}, command=command)

        elif command == 'list_groups':
            data = get_groups_data_for_api()
            return log_and_create_api_response(request, {'status': 'success', 'data': data}, command=command)

        # === v13.5+: 可选数据库联动 API ===
        elif command == 'get_emoji_list':
            return _api_get_emoji_list(request, params, command=command)

        elif command == 'get_collections':
            return _api_get_collections(request, params, command=command)

        elif command == 'get_chat_files':
            return _api_get_chat_files(request, params, command=command)

        elif command == 'get_downloaded_files':
            return _api_get_downloaded_files(request, params, command=command)

        elif command == 'list_schema':
            db_filter = params.get('db')
            if db_filter:
                con = DB_CONNECTIONS.get(db_filter)
                if not con:
                    return log_and_create_api_response(request, {'status': 'error', 'message': f'数据库 {db_filter} 未加载'}, command=command, status_code=404)
                schema_data = {db_filter: _scan_db_schema(con, db_name=db_filter)}
            else:
                schema_data = {name: _scan_db_schema(con, db_name=name) for name, con in DB_CONNECTIONS.items() if con}
            return log_and_create_api_response(request, {'status': 'success', 'data': schema_data}, command=command)

        elif command == 'list_fields':
            db_filter = params.get('db')
            if db_filter:
                fields = get_db_fields(db_name=db_filter)
            else:
                fields = DB_FIELDS_CACHE
            return log_and_create_api_response(request, {'status': 'success', 'data': fields}, command=command)

        elif command == 'get_db_fields':
            # v13.8: 前端高级数据导出 DB 切换时调用此 API 获取按 DB 过滤的列描述
            db_filter = params.get('db')
            fields = get_db_fields(db_name=db_filter)
            return log_and_create_api_response(request, {'status': 'success', 'data': fields}, command=command)

        elif command == 'get_chat_history':
            history = get_chat_history_for_api(params)
            return log_and_create_api_response(request, {'status': 'success', 'data': history}, command=command)
        
        elif command in ['export', 'export_extra', 'export_raw']:
            log_messages = []
            status_callback = lambda msg: log_messages.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
            loop = asyncio.get_running_loop()
            
            exported_files = []
            if command == 'export':
                log_operation('EXPORT', 'API_START', f'client={request.remote} mode={params.get("mode")} format={params.get("format")} friends={params.get("friends", "all")} groups={params.get("groups", "all")}')
                friend_uids = _resolve_target_ids(params.get('friends'), 'friend') if params.get('friends') else []
                group_uids = _resolve_target_ids(params.get('groups'), 'group') if params.get('groups') else []
                targets = [{'type': 'friend', 'id': uid} for uid in friend_uids] + \
                          [{'type': 'group', 'id': uid} for uid in group_uids]
                start_ts = _parse_flexible_timestamp(params.get('start'), is_end_time=False)
                end_ts = _parse_flexible_timestamp(params.get('end'), is_end_time=True)
                export_params = {
                    'mode': params.get('mode', 'individual'), 'targets': targets,
                    'time_range': {'start': start_ts, 'end': end_ts},
                    'export_format': params.get('format', 'md'),
                    'custom_fields': params.get('custom_fields', '').split(',') if params.get('custom_fields') else None,
                    'create_group_dirs': params.get('group_dirs', 'false').lower() == 'true',
                    'location': params.get('location')
                }
                exported_files = await loop.run_in_executor(None, run_export_logic, export_params, status_callback, "API")
            
            elif command == 'export_extra':
                group_uid = _resolve_target_ids(params.get('group'), 'group')
                if not group_uid: raise ValueError(f"无法找到群 '{params.get('group')}'")
                extra_params = {"group_id": group_uid[0], "data_type": params.get('type')}
                file_path = await loop.run_in_executor(None, run_export_extra_task, None, None, extra_params, params.get('location'))
                if file_path: exported_files.append(file_path)

            elif command == 'export_raw':
                raw_params = {
                    'db_name': params.get('db'), 'table_name': params.get('table'),
                    'columns': params.get('columns', '').split(','),
                    'format': params.get('format', 'json'),
                    'parse_protobuf': params.get('parse_pb', 'false').lower() == 'true'
                }
                file_path = await loop.run_in_executor(None, run_raw_export_task, None, None, raw_params, True, params.get('location'), "API")
                if file_path: exported_files.append(file_path)

            # 每次导出请求都重新读取配置；允许 URL 参数 ?action= 覆盖
            # action 合法值: 'save' (默认，保存到文件) | 'download' (直接下载) | 'json' (强制返回 JSON 元信息)
            api_action = CONFIG_MGR.load_config().get('api_export_action', 'save')
            override_action = params.get('action', '').strip().lower()
            if override_action in ('save', 'download', 'json'):
                api_action = override_action
            logger.info(f"[API] Export action determined as: '{api_action}' (override={override_action!r})")

            if api_action == 'download':
                if not exported_files:
                    return log_and_create_api_response(request, 
                        {'status': 'completed', 'message': 'No files were generated for download.', 'log': log_messages}, 
                        command=command)
                if len(exported_files) > 1:
                    return log_and_create_api_response(request, 
                        {'status': 'error', 'message': 'API download mode only supports exporting a single file at a time. Multiple files were generated.', 'log': log_messages}, 
                        status=400, command=command)
                
                file_path = exported_files[0]
                if not os.path.exists(file_path):
                     return log_and_create_api_response(request, 
                         {'status': 'error', 'message': f'Generated file not found at path: {file_path}', 'log': log_messages}, 
                         status=500, command=command)
                
                try:
                    with open(file_path, 'rb') as f: content = f.read()
                    os.remove(file_path)
                    
                    log_message = f"[API] Response for '{command}' to {request.remote}. Status: 200. Details: Sending 1 file ('{os.path.basename(file_path)}') for download."
                    logger.info(log_message)
                    if LOG_TO_CONSOLE:
                        print(f"[LOG] {log_message}")

                    logger.info(f"[API] Download mode: Temporary export file {file_path} has been deleted.")

                    # 根据文件后缀推断 Content-Type，避免客户端按 JSON 解析失败
                    import mimetypes
                    mime_type, _ = mimetypes.guess_type(file_path)
                    if not mime_type:
                        # 二进制/无法识别的格式：application/octet-stream
                        mime_type = 'application/octet-stream'
                    headers = {
                        'Content-Type': mime_type,
                        'Content-Disposition': f'attachment; filename="{os.path.basename(file_path)}"'
                    }
                    return web.Response(body=content, headers=headers)
                except Exception as e:
                    logger.error(f"[API] Error processing file for download: {e}")
                    return log_and_create_api_response(request,
                        {'status': 'error', 'message': f'Error processing file for download: {e}', 'log': log_messages},
                        status=500, command=command)
            elif api_action == 'json':
                # 强制 JSON 输出：把生成的元信息作为 JSON 返回，文件保存到磁盘
                file_list = []
                for fp in exported_files:
                    if os.path.exists(fp):
                        fsize = os.path.getsize(fp)
                        file_list.append({
                            'filename': os.path.basename(fp),
                            'path': fp,
                            'size_bytes': fsize,
                            'size_kb': round(fsize / 1024, 2),
                        })
                    else:
                        file_list.append({'filename': os.path.basename(fp), 'path': fp, 'missing': True})
                return log_and_create_api_response(request,
                    {'status': 'completed', 'action': 'json', 'file_count': len(file_list), 'files': file_list, 'log': log_messages},
                    command=command)
            else: # 'save' action
                # 默认 save 模式：返回 JSON 包含 log，文件保存到磁盘
                file_list = []
                for fp in exported_files:
                    if os.path.exists(fp):
                        fsize = os.path.getsize(fp)
                        file_list.append({
                            'filename': os.path.basename(fp),
                            'path': fp,
                            'size_bytes': fsize,
                            'size_kb': round(fsize / 1024, 2),
                        })
                    else:
                        file_list.append({'filename': os.path.basename(fp), 'path': fp, 'missing': True})
                # v15.0.1: 导出完成（save 模式）记录到 vision
                try:
                    log_operation('EXPORT', 'API_FINISH', f'client={request.remote} action=save files={len(file_list)}')
                except Exception:
                    pass
                return log_and_create_api_response(request,
                    {'status': 'completed', 'action': 'save', 'file_count': len(file_list), 'files': file_list, 'log': log_messages},
                    command=command)
            # v15.0.1: 其它 action 路径导出完成记录
            try:
                log_operation('EXPORT', 'API_FINISH', f'client={request.remote} action={api_action} files={len(exported_files)}')
            except Exception:
                pass
        
        # === 数据库管理命令 ===
        elif command == 'get_db_status':
            db_status_list = []
            for name in DB_CONNECTIONS.keys():
                db_con = DB_CONNECTIONS.get(name)
                editor_con = _EDITOR_DB_CONNECTIONS.get(name)
                # v13.5: 标记必需 vs 可选
                required = name not in _OPTIONAL_DB_FILES
                info = {"name": name, "status": "normal", "read_only": False, "tables": 0, "size_bytes": 0, "required": required}
                db_path = os.path.join(WORK_DIR, name)
                if os.path.exists(db_path):
                    try:
                        info["size_bytes"] = os.path.getsize(db_path)
                    except OSError:
                        info["size_bytes"] = 0
                else:
                    info["status"] = "error"
                    info["error_msg"] = "文件不存在"
                    db_status_list.append(info)
                    continue
                if db_con:
                    try:
                        cur = db_con.cursor()
                        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                        info["tables"] = len(cur.fetchall())
                    except sqlite3.Error:
                        info["status"] = "error"
                        info["error_msg"] = "无法读取数据库结构"
                else:
                    try:
                        test_con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                        test_con.close()
                        info["status"] = "warning"
                        info["error_msg"] = "未建立连接"
                    except sqlite3.Error:
                        info["status"] = "error"
                        info["error_msg"] = "无法打开数据库文件"
                if editor_con:
                    info["read_only"] = False
                else:
                    try:
                        test_con = sqlite3.connect(db_path)
                        test_con.close()
                        info["read_only"] = False
                    except sqlite3.Error:
                        info["read_only"] = True
                        if info["status"] == "normal":
                            info["status"] = "warning"
                            info["error_msg"] = "只读模式"
                db_status_list.append(info)
            normal = sum(1 for d in db_status_list if d['status'] == 'normal')
            warning = sum(1 for d in db_status_list if d['status'] == 'warning')
            error = sum(1 for d in db_status_list if d['status'] == 'error')
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'total': len(db_status_list),
                    'normal': normal, 'warning': warning, 'error': error,
                    'databases': db_status_list,
                    'required_count': sum(1 for d in db_status_list if d.get('required')),
                    'optional_count': sum(1 for d in db_status_list if not d.get('required')),
                }
            }, command=command)
        
        elif command == 'list_tables':
            db_name = params.get('db')
            if not db_name:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少 db 参数。'}, status=400, command=command)
            db_con = DB_CONNECTIONS.get(db_name)
            if not db_con:
                db_con = _get_editor_db_connection(db_name)
            if not db_con:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f"无法打开数据库 '{db_name}'。"}, status=404, command=command)
            try:
                cur = db_con.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
                tables = [row[0] for row in cur.fetchall()]
                return log_and_create_api_response(request,
                    {'status': 'success', 'data': {'db': db_name, 'tables': tables, 'count': len(tables)}}, command=command)
            except sqlite3.Error as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)
        
        elif command == 'get_table_data':
            db_name = params.get('db')
            table_name = params.get('table')
            page = int(params.get('page', 1))
            page_size = min(int(params.get('page_size', 200)), 1000)
            if not db_name or not table_name:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少 db 或 table 参数。'}, status=400, command=command)
            db_con = _get_editor_db_connection(db_name)
            if not db_con:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f"无法打开数据库 '{db_name}'。"}, status=404, command=command)
            try:
                offset = (page - 1) * page_size
                cur = db_con.cursor()
                cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
                total_count = cur.fetchone()[0]
                total_pages = max(1, (total_count + page_size - 1) // page_size)
                cur.execute(f'SELECT rowid AS __ark_rowid__, * FROM "{table_name}" LIMIT {page_size} OFFSET {offset}')
                rows = cur.fetchall()
                columns = [desc[0] for desc in cur.description] if cur.description else []
                result_data = [_row_to_json_safe(dict(row)) for row in rows]
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'db': db_name, 'table': table_name,
                        'columns': columns, 'rows': result_data,
                        'row_count': len(result_data), 'total_count': total_count,
                        'total_pages': total_pages, 'page': page, 'page_size': page_size
                    }
                }, command=command)
            except sqlite3.Error as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)
        
        elif command == 'update_cell':
            db_name = params.get('db')
            table_name = params.get('table')
            rowid = params.get('rowid')
            column = params.get('column')
            new_value = params.get('value')
            if not all([db_name, table_name, rowid is not None, column]):
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少必要参数: db, table, rowid, column。'}, status=400, command=command)
            try:
                rowid = int(rowid)
            except (ValueError, TypeError):
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f'无效的 rowid: {rowid}'}, status=400, command=command)
            db_con = _get_editor_db_connection(db_name)
            if not db_con:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f"无法打开数据库 '{db_name}'。"}, status=404, command=command)
            # 处理空值
            if new_value is None or new_value.lower() == 'null':
                new_value = None
            try:
                cur = db_con.cursor()
                cur.execute(f'SELECT COUNT(*) FROM "{table_name}" WHERE rowid = ?', (rowid,))
                exists = cur.fetchone()[0]
                if not exists:
                    return log_and_create_api_response(request,
                        {'status': 'error', 'message': f'rowid={rowid} 在表中不存在。'}, status=404, command=command)
                sql = f'UPDATE "{table_name}" SET "{column}" = ? WHERE rowid = ?'
                # v13.6+: 改用 _safe_update_cell 自动重试（兜底 pinyin_letter）
                affected, err = _safe_update_cell(db_con, table_name, rowid, column, new_value)
                if err:
                    log_operation('DB_WRITE', 'API_UPDATE_CELL_FAIL', f'client={request.remote} db={db_name} err={err}')
                    return log_and_create_api_response(request,
                        {'status': 'error', 'message': err}, status=500, command=command)
                # 审计
                log_operation('DB_WRITE', 'API_UPDATE_CELL',
                    f'client={request.remote} db={db_name} table={table_name} rowid={rowid} column={column} value={repr(new_value)[:200]} affected={affected}')
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'db': db_name, 'table': table_name,
                        'rowid': rowid, 'column': column,
                        'affected_rows': affected,
                        'message': f"更新成功，影响了 {affected} 行。"
                    }
                }, command=command)
            except sqlite3.Error as e:
                log_operation('DB_WRITE', 'API_UPDATE_CELL_FAIL', f'client={request.remote} db={db_name} err={e}')
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)
        
        elif command == 'execute_sql':
            db_name = params.get('db')
            sql = params.get('sql', '').strip()
            if not db_name or not sql:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少 db 或 sql 参数。'}, status=400, command=command)
            db_con = _get_editor_db_connection(db_name)
            if not db_con:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f"无法打开数据库 '{db_name}'。"}, status=404, command=command)
            # 审计
            sql_kind = 'QUERY' if sql.upper().lstrip().startswith(('SELECT', 'PRAGMA', 'EXPLAIN')) else 'WRITE'
            log_operation(f'DB_{sql_kind}', 'API_SQL', f'client={request.remote} db={db_name} sql={sql[:500]}')
            try:
                cur = db_con.cursor()
                cur.execute(sql)
                sql_upper = sql.upper().strip()
                if sql_upper.startswith('SELECT') or sql_upper.startswith('PRAGMA') or sql_upper.startswith('EXPLAIN'):
                    rows = cur.fetchall()
                    columns = [desc[0] for desc in cur.description] if cur.description else []
                    result_data = [_row_to_json_safe(dict(row)) for row in rows]
                    return log_and_create_api_response(request, {
                        'status': 'success',
                        'data': {
                            'db': db_name, 'is_query': True,
                            'columns': columns, 'rows': result_data,
                            'row_count': len(result_data)
                        }
                    }, command=command)
                else:
                    db_con.commit()
                    affected = cur.rowcount if cur.rowcount >= 0 else 0
                    return log_and_create_api_response(request, {
                        'status': 'success',
                        'data': {
                            'db': db_name, 'is_query': False,
                            'affected_rows': affected,
                            'message': f"执行成功，影响了 {affected} 行。"
                        }
                    }, command=command)
            except sqlite3.Error as e:
                log_operation('DB_WRITE', 'API_SQL_FAIL', f'client={request.remote} db={db_name} err={e}')
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)

        # === 系统/管理类命令（v13.4+ 新增） ===
        elif command == 'ping':
            # 公开端点：心跳检测，用于前端检测服务器是否在线
            # (time 已在模块顶部导入，这里不再 import 以免让 time 成为函数局部变量)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'pong': True,
                    'server_time': int(time.time()),
                    'server_time_iso': datetime.now().isoformat(),
                    'uptime_seconds': round(time.time() - _SERVER_START_TIME, 1),
                }
            }, command=command)

        elif command == 'system_info':
            # 系统信息（版本、Python、平台、运行目录）
            import platform, sys as _sys
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'version': SERVER_VERSION,
                    'python': _sys.version.split()[0],
                    'platform': platform.platform(),
                    'workdir': WORK_DIR,
                    'outputdir': OUTPUT_DIR,
                    'remote_access': REMOTE_ACCESS_ENABLED,
                    'http_port': global_args.http_port if global_args else 9060,
                    'ws_port': global_args.ws_port if global_args else 8765,
                    'log_to_console': LOG_TO_CONSOLE,
                    'audit_enabled': not global_args.no_audit if global_args else True,
                }
            }, command=command)

        elif command == 'vision_snapshot':
            # v15.0: ARK VISION 仪表盘一次性聚合 snapshot
            # 已在函数顶部完成本地访问拦截（403 if 远程），此处直接构造数据
            snapshot = _build_vision_snapshot()
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': snapshot,
            }, command=command)

        elif command == 'get_config':
            # 读取 export_config.json 中的配置项
            key = params.get('key', '').strip()
            try:
                cfg = CONFIG_MGR.load_config()
                if key:
                    # 校验 key 存在，避免泄露
                    if key not in cfg:
                        return log_and_create_api_response(request,
                            {'status': 'error', 'message': f"配置项 '{key}' 不存在。可用项: {sorted(cfg.keys())}"},
                            status=404, command=command)
                    return log_and_create_api_response(request, {
                        'status': 'success', 'data': {'key': key, 'value': cfg[key]}
                    }, command=command)
                else:
                    return log_and_create_api_response(request, {
                        'status': 'success', 'data': {'all': cfg, 'available_keys': sorted(cfg.keys())}
                    }, command=command)
            except Exception as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f'读取配置失败: {e}'}, status=500, command=command)

        elif command == 'get_state':
            # v15.0.2: 一次性返回"完整状态"（配置 + DB + 服务器 + workdir）
            # v15.0.5: 修复 DB 分类（扫描 WORK_DIR + 合并 _OPTIONAL_DB_FILES，标记 required/optional）
            #          修复 workdir 路径（返回绝对路径）
            #  - 前端可单次轮询此端点，3-5 秒一次，避免重复调用 server_info / get_config / get_db_status
            #  - 包含 config_mtime，前端用其检测配置文件是否被外部修改
            try:
                cfg = CONFIG_MGR.load_config() if CONFIG_MGR else {}
                # 配置 mtime + size（供前端变更检测）
                config_mtime = 0.0
                config_size = 0
                try:
                    _cfg_path = os.path.join(WORK_DIR, 'export_config.json')
                    if os.path.exists(_cfg_path):
                        config_mtime = os.path.getmtime(_cfg_path)
                        config_size = os.path.getsize(_cfg_path)
                except OSError:
                    pass
                # v15.0.5 修复：DB 状态扫描（仿照 _build_vision_databases 逻辑）
                # 1) 收集"应有"DB 列表（必需 + 可选），防止可选 DB 未配置时漏显示
                expected_dbs = set()
                try:
                    for fn in os.listdir(WORK_DIR):
                        if fn.endswith('.db') and os.path.isfile(os.path.join(WORK_DIR, fn)):
                            expected_dbs.add(fn)
                except OSError:
                    pass
                for name in _OPTIONAL_DB_FILES:
                    expected_dbs.add(name)
                for name in DB_CONNECTIONS.keys():
                    expected_dbs.add(name)
                # 2) 分类 + 状态判定
                db_status = {}
                required_names = []
                optional_names = []
                for name in sorted(expected_dbs):
                    is_required = name not in _OPTIONAL_DB_FILES
                    con = DB_CONNECTIONS.get(name)
                    db_path = os.path.join(WORK_DIR, name)
                    file_exists = os.path.exists(db_path)
                    if con is not None:
                        db_status[name] = 'loaded'
                    elif file_exists:
                        db_status[name] = 'corrupted'
                    else:
                        db_status[name] = 'missing'
                    if is_required:
                        required_names.append(name)
                    else:
                        optional_names.append(name)
                required_total = len(required_names)
                required_loaded = sum(1 for n in required_names if db_status.get(n) == 'loaded')
                optional_total = len(optional_names)
                optional_loaded = sum(1 for n in optional_names if db_status.get(n) == 'loaded')
                db_summary = {
                    'required_total': required_total,
                    'required_loaded': required_loaded,
                    'optional_total': optional_total,
                    'optional_loaded': optional_loaded,
                    'required_names': required_names,
                    'optional_names': optional_names,
                }
                # 服务器基本信息
                try:
                    _uptime = int(time.time() - _SERVER_START_TIME) if _SERVER_START_TIME else 0
                except Exception:
                    _uptime = 0
                _ver = str(SERVER_VERSION or '0.0.0')
                if _ver.lower().startswith('v'):
                    _ver = _ver[1:]
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'config': cfg,
                        'config_mtime': config_mtime,
                        'config_size': config_size,
                        'db_status': db_status,
                        'db_summary': db_summary,  # v15.0.5: 前端用此字段直接渲染计数
                        'server': {
                            'version': _ver,
                            'uptime_seconds': _uptime,
                            'remote_access_enabled': REMOTE_ACCESS_ENABLED,
                            'auth_token_configured': bool(ACCESS_TOKEN),
                        },
                        'workdir': os.path.abspath(WORK_DIR),  # v15.0.5: 返回绝对路径
                        'ts': time.time(),
                    }
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f'get_state 失败: {e}'}, status=500, command=command)

        elif command == 'set_config':
            # 修改 export_config.json 的某个 key
            key = params.get('key', '').strip()
            value_str = params.get('value', '')
            if not key:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少 key 参数。'}, status=400, command=command)
            # 安全白名单：只允许修改白名单内的配置项（防止远程修改关键参数）
            CONFIG_WRITE_WHITELIST = {
                'api_export_action', 'export_format', 'show_recall', 'show_recall_suffix',
                'show_poke', 'show_voice_to_text', 'export_non_friends', 'show_media_info',
                'name_style', 'name_format', 'add_file_header', 'parse_protobuf_fields',
                'html_template',
                # v15.0.8: FTS 注入开关
                'fts_inject_friend', 'fts_inject_group',
            }
            if key not in CONFIG_WRITE_WHITELIST:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f"配置项 '{key}' 不在白名单中，不允许通过 API 修改。可修改项: {sorted(CONFIG_WRITE_WHITELIST)}"},
                    status=403, command=command)
            try:
                cfg = CONFIG_MGR.load_config()
                # 智能类型转换
                if value_str.lower() in ('true', 'false'):
                    value = value_str.lower() == 'true'
                else:
                    try:
                        value = int(value_str)
                    except ValueError:
                        try:
                            value = float(value_str)
                        except ValueError:
                            value = value_str
                old_value = cfg.get(key)
                cfg[key] = value
                CONFIG_MGR.save_config(cfg)
                log_operation('CONFIG', 'API_SET_CONFIG', f'client={request.remote} key={key} old={old_value!r} new={value!r}')
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {'key': key, 'old_value': old_value, 'new_value': value, 'message': f'已修改 {key}: {old_value!r} → {value!r}'}
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f'保存配置失败: {e}'}, status=500, command=command)

        elif command == 'list_logs':
            # 列出日志文件（v13.8: 修正 log_dir 路径解析）
            if getattr(sys, 'frozen', False):
                _script_dir = os.path.dirname(sys.executable)
            else:
                _script_dir = os.path.dirname(os.path.abspath(__file__))
            log_dir = os.path.join(_script_dir, 'log')
            if not os.path.exists(log_dir):
                return log_and_create_api_response(request, {
                    'status': 'success', 'data': {'logs': [], 'log_dir': log_dir, 'message': '日志目录不存在（可能未启用 --log 或未启动过）'}
                }, command=command)
            try:
                files = []
                for fn in sorted(os.listdir(log_dir), key=lambda f: os.path.getmtime(os.path.join(log_dir, f)) if os.path.isfile(os.path.join(log_dir, f)) else 0, reverse=True):
                    fpath = os.path.join(log_dir, fn)
                    if os.path.isfile(fpath):
                        files.append({
                            'filename': fn,
                            'size_bytes': os.path.getsize(fpath),
                            'size_kb': round(os.path.getsize(fpath) / 1024, 2),
                            'mtime': datetime.fromtimestamp(os.path.getmtime(fpath)).isoformat(),
                        })
                return log_and_create_api_response(request, {
                    'status': 'success', 'data': {'log_dir': log_dir, 'count': len(files), 'files': files[:30]}
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)

        elif command == 'tail_log':
            # 读取指定日志文件最后 N 行（默认 50）
            import collections
            filename = params.get('file', '').strip()
            tail_n = int(params.get('lines', '50'))
            tail_n = max(1, min(tail_n, 1000))  # 限 1-1000
            if not filename:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '缺少 file 参数。使用 list_logs 获取可用文件。'}, status=400, command=command)
            # 防止路径遍历
            if '/' in filename or '\\' in filename or '..' in filename:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': 'file 参数包含非法字符。'}, status=400, command=command)
            if getattr(sys, 'frozen', False):
                _script_dir = os.path.dirname(sys.executable)
            else:
                _script_dir = os.path.dirname(os.path.abspath(__file__))
            log_dir = os.path.join(_script_dir, 'log')
            fpath = os.path.join(log_dir, filename)
            # v13.8: 二次校验：fpath 必须仍在 log_dir 内
            fpath_real = os.path.realpath(fpath)
            log_dir_real = os.path.realpath(log_dir)
            if not fpath_real.startswith(log_dir_real + os.sep) and fpath_real != log_dir_real:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': '路径越界拒绝访问。'}, status=403, command=command)
            if not os.path.exists(fpath):
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': f'文件不存在: {fpath}'}, status=404, command=command)
            try:
                with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
                    lines = collections.deque(f, maxlen=tail_n)
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'file': filename,
                        'log_dir': log_dir,
                        'lines_requested': tail_n,
                        'lines_returned': len(lines),
                        'content': ''.join(lines),
                    }
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request,
                    {'status': 'error', 'message': str(e)}, status=500, command=command)

        elif command == 'clear_cache_hint':
            # 返回清理浏览器 localStorage 的提示信息（前端"清理缓存"按钮已实现，此 API 仅作信息展示）
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'instruction': '如遇"未连接"或 token 失效问题，请点击主界面右上角"清理缓存"按钮，或访问 <URL>?reset=1',
                    'storage_keys': ['ark1_server_host', 'ark1_auth_token', 'ark1_http_port', 'ark1_http_base'],
                    'reset_url_example': f'{request.scheme}://{request.host}/?reset=1',
                    'frontend_button': 'index.html 右上角"清理缓存"按钮（id=clear-cache-btn）',
                }
            }, command=command)

        # === v15.0.12: FTS 全套 API 支持 ===
        elif command == 'fts_status':
            # 公开端点：FTS DB 综合状态（DB 加载、记录数、影子表、开关、cache 状态）
            # 用于前端 "FTS 状态" 面板和自动化检测
            try:
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': _fts_get_status_dict(),
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': f'获取 FTS 状态失败: {e}'
                }, status=500, command=command)

        elif command == 'fts_toggle':
            # GET: 读取当前 FTS 开关 (公开)
            # POST: 修改开关 (私有 - 受 CONFIG_WRITE_WHITELIST 保护)
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            if request.method == 'POST' or 'value' in params or 'enabled' in params:
                # 写路径 - 受 set_config 同样的白名单保护
                if chat_type not in ('friend', 'group'):
                    return log_and_create_api_response(request, {
                        'status': 'error', 'message': "chat_type 必须是 'friend' 或 'group'",
                    }, status=400, command=command)
                # 智能解析 value
                value_raw = params.get('value', params.get('enabled', ''))
                value_str = str(value_raw).strip().lower() if value_raw is not None else ''
                if value_str in ('true', '1', 'yes', 'on'):
                    enabled = True
                elif value_str in ('false', '0', 'no', 'off', ''):
                    enabled = False
                else:
                    return log_and_create_api_response(request, {
                        'status': 'error', 'message': f"value 必须是 true/false (收到: {value_raw!r})"
                    }, status=400, command=command)
                try:
                    result = _fts_set_toggle(chat_type, enabled)
                    return log_and_create_api_response(request, {
                        'status': 'success',
                        'data': {
                            'chat_type': chat_type,
                            'key': result['key'],
                            'old_value': result['old_value'],
                            'new_value': result['new_value'],
                            'message': f"已修改 {result['key']}: {result['old_value']!r} → {result['new_value']!r}",
                        }
                    }, command=command)
                except Exception as e:
                    return log_and_create_api_response(request, {
                        'status': 'error', 'message': f'保存 FTS 开关失败: {e}'
                    }, status=500, command=command)
            else:
                # 读路径 - 公开
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'toggles': _fts_get_status_dict()['toggles'],
                    }
                }, command=command)

        elif command == 'fts_query':
            # 按 msgid 列表批量查询 FTS DB
            # 参数: chat_type=friend|group, msgids=xxx,yyy,zzz (逗号分隔)
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            msgids_raw = (params.get('msgids', '') or params.get('msgid', '')).strip()
            if chat_type not in ('friend', 'group'):
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "chat_type 必须是 'friend' 或 'group'"
                }, status=400, command=command)
            if not msgids_raw:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "缺少 msgids 参数 (逗号分隔的 msgid 列表)"
                }, status=400, command=command)
            msgids = [m.strip() for m in msgids_raw.replace(';', ',').split(',') if m.strip()]
            if not msgids:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': 'msgids 解析后为空'
                }, status=400, command=command)
            db_name, _ = _get_fts_table_for_chat_type(chat_type)
            if not db_name:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'FTS DB 未加载（chat_type={chat_type}）',
                    'hint': f'请将 {_FTS_DB_BY_TYPE.get(chat_type, "?")} 放入工作目录 {WORK_DIR} 后重启 server'
                }, status=404, command=command)
            fts_map = query_fts_by_msgids(chat_type, msgids)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'chat_type': chat_type,
                    'db_name': db_name,
                    'requested_count': len(msgids),
                    'hit_count': len(fts_map),
                    'results': list(fts_map.values()),
                }
            }, command=command)

        elif command == 'fts_search':
            # FTS5 MATCH 全文搜索
            # 参数: chat_type=friend|group, q=query_string, limit=200
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            query = (params.get('q', '') or params.get('query', '')).strip()
            limit = int(params.get('limit', '200'))
            limit = max(1, min(limit, 5000))
            if chat_type not in ('friend', 'group'):
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "chat_type 必须是 'friend' 或 'group'"
                }, status=400, command=command)
            if not query:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 q 参数 (FTS5 搜索表达式)'
                }, status=400, command=command)
            db_name, _ = _get_fts_table_for_chat_type(chat_type)
            if not db_name:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'FTS DB 未加载（chat_type={chat_type}）',
                }, status=404, command=command)
            results = _fts_search_text(chat_type, query, limit=limit)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'chat_type': chat_type,
                    'db_name': db_name,
                    'query': query,
                    'limit': limit,
                    'hit_count': len(results),
                    'results': results,
                }
            }, command=command)

        elif command == 'fts_peer_query':
            # 按 peer_uid / peer_uin 查询 FTS DB
            # 参数: chat_type=friend|group, peer=xxx, limit=200
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            peer = (params.get('peer', '') or params.get('peer_uid', '') or params.get('peer_uin', '')).strip()
            limit = int(params.get('limit', '200'))
            limit = max(1, min(limit, 5000))
            if chat_type not in ('friend', 'group'):
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "chat_type 必须是 'friend' 或 'group'"
                }, status=400, command=command)
            if not peer:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 peer 参数 (peer_uid 或 peer_uin)'
                }, status=400, command=command)
            db_name, _ = _get_fts_table_for_chat_type(chat_type)
            if not db_name:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'FTS DB 未加载（chat_type={chat_type}）',
                }, status=404, command=command)
            results = query_fts_by_peer(chat_type, peer, limit=limit)
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'chat_type': chat_type,
                    'db_name': db_name,
                    'peer': peer,
                    'limit': limit,
                    'hit_count': len(results),
                    'results': results,
                }
            }, command=command)

        elif command == 'fts_inject':
            # 预览 FTS 注入（不修改主 DB，仅模拟 inject_fts_messages）
            # 参数: chat_type=friend|group, peer=xxx, limit=500
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            peer = (params.get('peer', '') or params.get('peer_id', '')).strip()
            limit = int(params.get('limit', '500'))
            limit = max(1, min(limit, 5000))
            if chat_type not in ('friend', 'group'):
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "chat_type 必须是 'friend' 或 'group'"
                }, status=400, command=command)
            if not peer:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 peer 参数'
                }, status=400, command=command)
            db_name, _ = _get_fts_table_for_chat_type(chat_type)
            if not db_name:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f'FTS DB 未加载（chat_type={chat_type}）',
                }, status=404, command=command)
            try:
                # 预览模式: existing_msgids=空 (FTS 全部都视为"主 DB 缺失" 用于预览)
                # 也可以传 exclude_msgids=xxx,yyy 排除主 DB 已有的 msgid
                exclude_raw = (params.get('exclude_msgids', '') or '').strip()
                existing_msgids = set()
                if exclude_raw:
                    existing_msgids = {m.strip() for m in exclude_raw.split(',') if m.strip()}
                fts_rows = inject_fts_messages(
                    chat_type, peer, existing_msgids,
                    start_ts=None, end_ts=None, limit=limit
                )
                # 转换为 JSON 友好格式（解包 row tuple）
                preview = []
                for (ts, s_uid, p_uid, content, mid) in fts_rows:
                    preview.append({
                        'msgid': mid,
                        'ts': ts,
                        'sender_uid': s_uid,
                        'peer_uid': p_uid,
                        'text': _extract_fts_plaintext(content) if _is_fts_plaintext_content(content) else content,
                        'is_fts_data': True,
                    })
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'chat_type': chat_type,
                        'db_name': db_name,
                        'peer': peer,
                        'limit': limit,
                        'inject_count': len(preview),
                        'is_injection_enabled': _is_fts_injection_enabled(chat_type),
                        'preview': preview,
                    }
                }, command=command)
            except Exception as e:
                import traceback
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': f'FTS 注入预览失败: {e}',
                    'details': traceback.format_exc()[:500]
                }, status=500, command=command)

        elif command == 'fts_apply_fallback':
            # 模拟 FTS 兜底（输入 text + msgid + chat_type，返回替换结果）
            # 用于单元测试 / 调试 / UI 模拟
            chat_type = (params.get('chat_type', '') or params.get('type', '')).strip().lower()
            text = params.get('text', '')
            msgid = (params.get('msgid', '') or params.get('msg_id', '')).strip()
            if chat_type not in ('friend', 'group', 'c2c'):
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': "chat_type 必须是 'friend' / 'group' / 'c2c'"
                }, status=400, command=command)
            if not msgid:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': '缺少 msgid 参数'
                }, status=400, command=command)
            try:
                result = _fts_preview_apply_fallback(text, msgid, chat_type)
                return log_and_create_api_response(request, {
                    'status': 'success',
                    'data': {
                        'chat_type': chat_type,
                        'msgid': msgid,
                        'is_injection_enabled': _is_fts_injection_enabled(
                            'friend' if chat_type == 'c2c' else chat_type
                        ),
                        **result,
                    }
                }, command=command)
            except Exception as e:
                return log_and_create_api_response(request, {
                    'status': 'error', 'message': f'FTS 兜底模拟失败: {e}'
                }, status=500, command=command)

        elif command == 'fts_strip_pinyin':
            # 手动触发 _strip_fts5_pinyin_triggers 清理 FTS5 pinyin 触发器
            # 参数: db=buddy_msg_fts.decrypt.db | group_msg_fts.decrypt.db | both
            db_filter = (params.get('db', '') or 'both').strip().lower()
            target_dbs = []
            if db_filter == 'both' or db_filter == 'all' or not db_filter:
                target_dbs = list(_FTS_DB_BY_TYPE.values())
            elif db_filter in _FTS_DB_BY_TYPE.values():
                target_dbs = [db_filter]
            elif db_filter in ('buddy', 'buddy_msg_fts'):
                target_dbs = ['buddy_msg_fts.decrypt.db']
            elif db_filter in ('group', 'group_msg_fts'):
                target_dbs = ['group_msg_fts.decrypt.db']
            else:
                return log_and_create_api_response(request, {
                    'status': 'error',
                    'message': f"db 参数必须是 'buddy' / 'group' / 'both' / 完整 DB 文件名（收到: {db_filter!r}）"
                }, status=400, command=command)
            results = []
            for db_name in target_dbs:
                con = DB_CONNECTIONS.get(db_name)
                if not con:
                    results.append({'db_name': db_name, 'status': 'skipped', 'reason': 'DB 未加载'})
                    continue
                try:
                    before = _strip_fts5_pinyin_triggers(con, db_name)
                    results.append({'db_name': db_name, 'status': 'success', 'details': before})
                except Exception as e:
                    results.append({'db_name': db_name, 'status': 'error', 'error': str(e)})
            return log_and_create_api_response(request, {
                'status': 'success',
                'data': {
                    'requested_dbs': target_dbs,
                    'results': results,
                }
            }, command=command)

        else:
            return log_and_create_api_response(request,
                {'status': 'error', 'message': f'Unknown command: {command}'},
                status=400, command=command)

    except Exception as e:
        import traceback
        error_msg = f"API Error: {e}\n{traceback.format_exc()}"
        print(error_msg); logger.error(error_msg)
        return log_and_create_api_response(request, 
            {'status': 'error', 'message': 'An internal server error occurred.', 'details': str(e)}, 
            status=500, command=command)

async def handle_http_get_root(request):
    """HTTP GET handler to serve the main index.html file.

    v15.0.6 修复：加 Cache-Control: no-store 强制每次都拿新版本
    - 根因：旧版无 cache 头，浏览器可能用缓存导致 v15.0.5 修复（applyDbStatus 重写）
      加载不到，UI 仍显示旧的"7 必需 + 0 可选"假象
    - 修复：no-store + must-revalidate，确保 HTML/JS 改动立即生效
    """
    index_path = get_resource_path('index.html')
    try:
        return web.FileResponse(index_path, headers={'Cache-Control': 'no-store, must-revalidate'})
    except FileNotFoundError: return web.Response(text="<h1>错误 404</h1><p>控制面板文件 (index.html) 未找到。</p>", status=404, content_type='text/html')

async def handle_http_get_ark_invest(request):
    """HTTP GET handler to serve the ark-invest.html file."""
    ark_path = get_resource_path('ark-invest.html')
    try: return web.FileResponse(ark_path)
    except FileNotFoundError: return web.Response(text="<h1>错误 404</h1><p>分析器文件 (ark-invest.html) 未找到。</p>", status=404, content_type='text/html')

async def handle_http_get_api_docs(request):
    """HTTP GET handler to serve the api_docs.html file."""
    api_docs_path = get_resource_path('api_docs.html')
    try: return web.FileResponse(api_docs_path)
    except FileNotFoundError: return web.Response(text="<h1>错误 404</h1><p>API文档文件 (api_docs.html) 未找到。</p>", status=404, content_type='text/html')

async def handle_http_get_db_editor(request):
    """HTTP GET handler to serve the db_editor.html file."""
    editor_path = get_resource_path('db_editor.html')
    try: return web.FileResponse(editor_path)
    except FileNotFoundError: return web.Response(text="<h1>错误 404</h1><p>数据库编辑器文件 (db_editor.html) 未找到。</p>", status=404, content_type='text/html')

async def handle_http_get_server_info_page(request):
    """HTTP GET handler to serve the server_info.html file."""
    info_path = get_resource_path('server_info.html')
    try: return web.FileResponse(info_path)
    except FileNotFoundError: return web.Response(text="<h1>错误 404</h1><p>连接信息页 (server_info.html) 未找到。</p>", status=404, content_type='text/html')

def _get_lan_ips():
    """获取本机所有非回环IPv4地址"""
    ips = []
    try:
        hostname = socket.gethostname()
        # 获取本机所有IP
        for info in socket.getaddrinfo(hostname, None):
            ip = info[4][0]
            if ip not in ips and not ip.startswith('127.') and ':' not in ip:
                ips.append(ip)
    except Exception:
        pass
    return ips

async def handle_http_get_server_info(request):
    """返回服务器公开信息（用于远程设备配置连接）"""
    info = {
        'remote_access_enabled': REMOTE_ACCESS_ENABLED,
        'http_port': global_args.http_port if global_args else 9060,
        'ws_port': global_args.ws_port if global_args else 8765,
        'lan_ips': LAN_IPS,
        'token_required': REMOTE_ACCESS_ENABLED and bool(ACCESS_TOKEN),
    }
    # 注意：不在此处返回token，token需通过 get_token 命令或页面提示获取
    return web.json_response(info)


# === v15.0: ARK VISION 仪表盘实现 ===

def _human_size(num_bytes: int) -> str:
    """v15.0: 字节数 → 人类可读字符串（KB/MB/GB/TB）"""
    try:
        n = float(num_bytes or 0)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024.0:
            return f"{n:.1f} {unit}" if unit != 'B' else f"{int(n)} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def _build_vision_system() -> dict:
    """v15.0: vision system 区域（版本 / uptime / 远程 / 主机）

    v15.0.1 修复：版本号去掉 "v" 前缀（vision.html 不再重复加）
    v15.0.1 修复：uptime 强制 int（避免显示 "xx.999999999秒"）
    """
    import time, platform
    try:
        _now = time.time()
        _elapsed = _now - _SERVER_START_TIME if _SERVER_START_TIME else 0
        # 强制 int：避免浮点精度问题（如 0.1+0.2=0.30000000000000004）
        uptime = int(_elapsed) if _elapsed >= 0 else 0
    except Exception:
        uptime = 0
    # 统一剥离 SERVER_VERSION 中的 "v" 前缀（避免前端拼出 "vv13.4.0"）
    _ver = str(SERVER_VERSION or '0.0.0')
    if _ver.lower().startswith('v'):
        _ver = _ver[1:]
    return {
        'version': _ver,
        'version_raw': _ver,  # 与 version 相同，前端不应再加 v
        'uptime_seconds': uptime,
        'remote_access_enabled': REMOTE_ACCESS_ENABLED,
        'auth_token_configured': bool(ACCESS_TOKEN),
        'host_info': {
            'platform': platform.platform(),
            'python': platform.python_version(),
            'processor': platform.processor() or 'unknown',
        },
    }


def _build_vision_connections() -> dict:
    """v15.0.1: vision connections 区域（API/WS/SSE/HTTP 实时连接数）

    用于 vision.html 的连接数指示面板。
    """
    import time
    global _api_call_count_window_start, _api_call_count_window
    now = time.time()
    # 60s 窗口自动重置
    if now - _api_call_count_window_start > 60.0:
        _api_call_count_window_start = now
        _api_call_count_window = 0
    try:
        ws_count = len(connected_clients) if 'connected_clients' in globals() else 0
    except Exception:
        ws_count = 0
    return {
        'api_calls_per_min': _api_call_count_window,
        'api_calls_total': _api_call_count_total,
        'http_active': _active_http_requests,
        'ws_clients': ws_count,
        'sse_subscribers': len(_vision_subscribers),
        'api_window_seconds': 60,
        'ts': now,
    }


def _build_vision_completeness() -> dict:
    """v15.0: vision completeness 区域（DB 加载进度）"""
    required_total = 0
    required_loaded = 0
    optional_total = 0
    optional_loaded = 0
    missing_required = []
    missing_optional = []

    # 必需 DB：所有 _OPTIONAL_DB_FILES 之外的
    required_names = [n for n in DB_CONNECTIONS.keys() if n not in _OPTIONAL_DB_FILES]
    for name in required_names:
        required_total += 1
        if name in DB_CONNECTIONS and DB_CONNECTIONS.get(name) is not None:
            required_loaded += 1
        else:
            missing_required.append(name)

    # 可选 DB：_OPTIONAL_DB_FILES 中存在的
    for name in _OPTIONAL_DB_FILES:
        optional_total += 1
        if name in DB_CONNECTIONS and DB_CONNECTIONS.get(name) is not None:
            optional_loaded += 1
        else:
            missing_optional.append(name)

    required_percent = (required_loaded / required_total * 100.0) if required_total else 100.0
    # 整体完备度 = required 70% 权重 + optional 30% 权重
    opt_pct = (optional_loaded / optional_total * 100.0) if optional_total else 100.0
    overall_percent = round(required_percent * 0.7 + opt_pct * 0.3, 1)

    return {
        'required_total': required_total,
        'required_loaded': required_loaded,
        'required_percent': round(required_percent, 1),
        'optional_total': optional_total,
        'optional_loaded': optional_loaded,
        'optional_percent': round(opt_pct, 1),
        'overall_percent': overall_percent,
        'missing_required': missing_required,
        'missing_optional': missing_optional,
    }


def _build_vision_databases() -> list:
    """v15.0: vision databases 区域（每 DB 一卡片）

    v15.0.1 修复：同时扫描文件系统，已加载 + 缺失 + 损坏 全部显示
    - 已加载 = 进程中有 DB_CONNECTIONS 条目且 conn 非 None
    - 缺失 = WORK_DIR 下没有这个 .db 文件
    - 损坏 = .db 文件存在但加载失败（conn=None 且文件存在）
    """
    result = []
    # 1) 收集"应有"DB 列表（必需 + 可选），防止可选 DB 未配置时漏显示
    expected_dbs = set()
    # 必需 DB：扫描 WORK_DIR 下所有 .db（decrypt.db / 普通 db）
    try:
        for fn in os.listdir(WORK_DIR):
            if fn.endswith('.db') and os.path.isfile(os.path.join(WORK_DIR, fn)):
                # 排除 .decrypt.db.bak 之类的备份
                expected_dbs.add(fn)
    except OSError:
        pass
    # 必需 DB：所有 .db 中不属于 _OPTIONAL_DB_FILES 的
    # 关键修复：即使 _OPTIONAL_DB_FILES 中的 DB 文件不存在也要显示（状态=缺失）
    for name in _OPTIONAL_DB_FILES:
        expected_dbs.add(name)
    # 实际加载的（可能在 _OPTIONAL_DB_FILES 之外的，比如 nt_msg.decrypt.db）
    for name in DB_CONNECTIONS.keys():
        expected_dbs.add(name)

    for name in sorted(expected_dbs):
        is_required = name not in _OPTIONAL_DB_FILES
        con = DB_CONNECTIONS.get(name)
        loaded = con is not None
        db_path = os.path.join(WORK_DIR, name)
        file_exists = os.path.exists(db_path)
        size_bytes = 0
        if file_exists:
            try:
                size_bytes = os.path.getsize(db_path)
            except OSError:
                size_bytes = 0
        # 状态判定
        if loaded:
            status = 'loaded'
        elif file_exists and size_bytes > 0:
            status = 'corrupted'  # 文件存在但加载失败（损坏）
        else:
            status = 'missing'  # 文件不存在
        table_count = 0
        tables_total_rows = 0
        key_tables = []
        if loaded:
            try:
                cur = con.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                table_names = [r[0] for r in cur.fetchall()]
                table_count = len(table_names)
                # 关键表（取前 5 张有数据的）
                for tn in table_names[:10]:
                    try:
                        cur.execute(f'SELECT COUNT(*) FROM "{tn}"')
                        rc = cur.fetchone()[0] or 0
                        tables_total_rows += rc
                        if rc > 0 and len(key_tables) < 5:
                            key_tables.append({'name': tn, 'row_count': rc})
                    except sqlite3.Error:
                        continue
            except sqlite3.Error:
                pass
        result.append({
            'name': name,
            'required': is_required,
            'loaded': loaded,
            'status': status,  # loaded / missing / corrupted
            'size_bytes': size_bytes,
            'size_human': _human_size(size_bytes),
            'table_count': table_count,
            'tables_total_rows': tables_total_rows,
            'key_tables': key_tables,
        })
    return result


def _build_vision_components() -> dict:
    """v15.0: vision components 区域（各组件健康状态）"""
    import time
    components = {}

    # HTTP
    http_port = global_args.http_port if global_args else 9060
    components['http'] = {
        'status': 'healthy' if global_args else 'unknown',
        'port': http_port,
        'details': f'HTTP server on port {http_port}',
    }

    # WebSocket
    ws_port = global_args.ws_port if global_args else 8765
    components['websocket'] = {
        'status': 'healthy' if global_args else 'unknown',
        'port': ws_port,
        'details': f'WebSocket server on port {ws_port}',
    }

    # Auth
    if REMOTE_ACCESS_ENABLED and ACCESS_TOKEN:
        components['auth'] = {
            'status': 'enabled',
            'details': f'远程访问已启用，token 长度 {len(ACCESS_TOKEN)}',
        }
    else:
        components['auth'] = {
            'status': 'disabled',
            'details': '本地访问模式（无需 token）',
        }

    # Remote access
    components['remote_access'] = {
        'status': 'enabled' if REMOTE_ACCESS_ENABLED else 'disabled',
        'details': f'LAN IPs: {", ".join(LAN_IPS[:3]) + ("..." if len(LAN_IPS) > 3 else "") if LAN_IPS else "无"}',
    }

    # Log system
    try:
        _script_dir = os.path.dirname(os.path.abspath(__file__)) if not getattr(sys, 'frozen', False) else os.path.dirname(sys.executable)
        log_dir = os.path.join(_script_dir, 'log')
        if os.path.exists(log_dir):
            log_files = [f for f in os.listdir(log_dir) if os.path.isfile(os.path.join(log_dir, f))]
            log_size_total = sum(os.path.getsize(os.path.join(log_dir, f)) for f in log_files)
            components['log_system'] = {
                'status': 'healthy',
                'log_dir': 'log/',
                'file_count': len(log_files),
                'total_size_human': _human_size(log_size_total),
            }
        else:
            components['log_system'] = {
                'status': 'warning',
                'log_dir': 'log/',
                'file_count': 0,
                'total_size_human': '0 B',
                'details': '日志目录不存在',
            }
    except Exception as e:
        components['log_system'] = {'status': 'error', 'details': str(e)[:100]}

    # Export engine
    components['export_engine'] = {
        'status': 'healthy',
        'details': '导出引擎就绪',
    }

    # Protobuf
    components['protobuf'] = {
        'status': 'healthy',
        'details': 'blackboxprotobuf 已加载',
    }

    # Vision
    components['vision'] = {
        'status': 'healthy',
        'subscribers': len(_vision_subscribers),
        'details': f'{len(_vision_subscribers)} 个活跃订阅者',
    }

    return components


def _build_vision_resources() -> dict:
    """v15.0: vision resources 区域（CPU/内存/磁盘/线程）"""
    import threading as _threading
    result = {
        'cpu_percent': 0.0,
        'memory_used_bytes': 0,
        'memory_total_bytes': 0,
        'memory_percent': 0.0,
        'disk_used_bytes': 0,
        'disk_total_bytes': 0,
        'disk_percent': 0.0,
        'open_files': 0,
        'threads': _threading.active_count(),
    }
    try:
        import psutil  # type: ignore
        try:
            result['cpu_percent'] = float(psutil.cpu_percent(interval=None))
        except Exception:
            pass
        try:
            vm = psutil.virtual_memory()
            result['memory_used_bytes'] = int(vm.used)
            result['memory_total_bytes'] = int(vm.total)
            result['memory_percent'] = float(vm.percent)
        except Exception:
            pass
        try:
            du = psutil.disk_usage(WORK_DIR)
            result['disk_used_bytes'] = int(du.used)
            result['disk_total_bytes'] = int(du.total)
            result['disk_percent'] = float(du.percent)
        except Exception:
            pass
        try:
            p = psutil.Process()
            result['open_files'] = len(p.open_files())
        except Exception:
            pass
    except ImportError:
        # 降级为 os/sys 近似值
        try:
            import shutil
            du = shutil.disk_usage(WORK_DIR)
            result['disk_used_bytes'] = int(du.used)
            result['disk_total_bytes'] = int(du.total)
            result['disk_percent'] = round(du.used / du.total * 100.0, 1) if du.total else 0.0
        except Exception:
            pass
        result['approx'] = True  # 标识为近似值
    return result


def _build_vision_live_events() -> dict:
    """v15.0: vision live_events 区域（最近事件统计）"""
    import time
    now = time.time()
    cutoff = now - 60.0
    recent = []
    counts = {}
    for ev in list(_vision_event_buffer):
        ts = ev.get('timestamp', 0)
        if ts >= cutoff:
            recent.append(ev)
            et = ev.get('type', 'unknown')
            counts[et] = counts.get(et, 0) + 1
    # 按时间倒序
    recent.sort(key=lambda x: x.get('timestamp', 0), reverse=True)
    return {
        'last_60s': counts,
        'recent_events': recent[:10],
    }


def _build_vision_snapshot() -> dict:
    """v15.0: 构造完整 vision snapshot（同时被 HTTP API 和 SSE 推流调用）"""
    import time
    now_ts = int(time.time())
    seq = int((time.time() % 1000) * 1000)  # 毫秒级序列号
    snapshot = {
        'snapshot_id': f'vs_{now_ts}_{seq:06d}',
        'timestamp': now_ts,
        'system': _build_vision_system(),
        'completeness': _build_vision_completeness(),
        'databases': _build_vision_databases(),
        'components': _build_vision_components(),
        'resources': _build_vision_resources(),
        'connections': _build_vision_connections(),
        'live_events': _build_vision_live_events(),
    }
    return snapshot


def _record_vision_event(event_type: str, detail: str = '') -> None:
    """v15.0: 记录 vision 事件到环形缓冲（供 live_events 显示）"""
    import time
    try:
        ev = {'timestamp': time.time(), 'type': event_type, 'detail': detail[:200]}
        _vision_event_buffer.append(ev)
        # 清理 60 秒前的
        cutoff = time.time() - 60.0
        while _vision_event_buffer and _vision_event_buffer[0].get('timestamp', 0) < cutoff:
            _vision_event_buffer.pop(0)
        # 限最大 200 条
        if len(_vision_event_buffer) > 200:
            del _vision_event_buffer[:len(_vision_event_buffer) - 200]
    except Exception:
        pass


async def handle_vision_stream(request):
    """v15.0: SSE 长连接推流（每 2 秒推一帧 snapshot，每 30 秒保活）"""
    if not _is_local_request(request.remote):
        return web.json_response({
            'status': 'error',
            'error_code': 'LOCAL_ONLY',
            'message': '本接口仅允许本机访问。',
        }, status=403)

    resp = web.StreamResponse(
        status=200,
        headers={
            'Content-Type': 'text/event-stream',
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection': 'keep-alive',
        },
    )
    await resp.prepare(request)
    _vision_subscribers.add(resp)
    _record_vision_event('vision_subscribe', f'subscribers={len(_vision_subscribers)}')
    logger.info(f"[Vision] SSE client subscribed from {request.remote} (total={len(_vision_subscribers)})")

    seq = 0
    last_snapshot_ts = 0.0
    try:
        while True:
            await asyncio.sleep(_VISION_STREAM_INTERVAL)
            now = asyncio.get_event_loop().time()
            try:
                snap = _build_vision_snapshot()
                seq += 1
                frame = f"event: snapshot\nid: vs_{int(now)}_{seq:04d}\ndata: {json.dumps(snap, ensure_ascii=False)}\n\n"
                await resp.write(frame.encode('utf-8'))
                last_snapshot_ts = now
            except (ConnectionResetError, asyncio.CancelledError, ConnectionError):
                break
            except Exception as e:
                logger.warning(f"[Vision] SSE write error: {e}")
                break
            # 30 秒无新订阅者活动时发保活帧（这里每 2 秒都在写，所以保活基本不需要）
            # 但保留逻辑以防 SSE 空闲被代理切断
            if now - last_snapshot_ts > _VISION_STREAM_HEARTBEAT:
                try:
                    hb = f"event: heartbeat\nid: hb_{int(now)}\ndata: {{\"timestamp\": {int(now)}}}\n\n"
                    await resp.write(hb.encode('utf-8'))
                    last_snapshot_ts = now
                except Exception:
                    break
    except (ConnectionResetError, asyncio.CancelledError, ConnectionError):
        pass
    finally:
        _vision_subscribers.discard(resp)
        _record_vision_event('vision_unsubscribe', f'subscribers={len(_vision_subscribers)}')
        logger.info(f"[Vision] SSE client disconnected (remaining={len(_vision_subscribers)})")
        try:
            await resp.write_eof()
        except Exception:
            pass
    return resp


async def handle_http_get_vision(request):
    """v15.0: GET /vision 返回 vision.html"""
    if not _is_local_request(request.remote):
        return web.json_response({
            'status': 'error',
            'error_code': 'LOCAL_ONLY',
            'message': '本接口仅允许本机访问。',
        }, status=403)
    vision_path = get_resource_path('vision.html')
    try:
        return web.FileResponse(vision_path, headers={'Cache-Control': 'no-cache'})
    except FileNotFoundError:
        return web.Response(
            text='<h1>404 - vision.html 未找到</h1><p>请确认 vision.html 与 server.py 在同一目录。</p>',
            status=404,
            content_type='text/html',
        )


def generate_access_token(length=24):
    """生成随机访问令牌"""
    import secrets
    return secrets.token_urlsafe(length)[:length]

async def main_server(host, ws_port, http_port, no_browser=False):
    # v13.10+: client_max_size 默认 1MB，protobuf BLOB 可能更大（base64 编码后 ~33% 膨胀）
    # 设为 50MB 足以应对几 MB 级别的原始 BLOB（base64 约 6.7MB）
    http_app = web.Application(client_max_size=50 * 1024 * 1024)
    
    # 添加CORS中间件 (使用 factory 模式兼容新版本 aiohttp)
    @web.middleware
    async def cors_middleware(request, handler):
        is_preflight = request.method == 'OPTIONS'
        if is_preflight:
            response = web.Response(status=204)
        else:
            try:
                response = await handler(request)
            except web.HTTPException as e:
                response = e
            except Exception as e:
                logger.error(f"[HTTP] Unhandled exception for {request.method} {request.path}: {e}", exc_info=True)
                response = web.json_response({
                    'status': 'error',
                    'message': f'服务器内部错误: {type(e).__name__}: {str(e)[:200]}'
                }, status=500)
        origin = request.headers.get('Origin', '')
        if not ALLOWED_ORIGINS or origin in ALLOWED_ORIGINS or '*' in ALLOWED_ORIGINS:
            if not ALLOWED_ORIGINS:
                response.headers['Access-Control-Allow-Origin'] = '*'
            else:
                response.headers['Access-Control-Allow-Origin'] = origin if origin else ALLOWED_ORIGINS[0]
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-Access-Token'
            response.headers['Access-Control-Expose-Headers'] = 'X-Access-Token'
        return response
    
    http_app.middlewares.append(cors_middleware)
    
    # 添加核心路由
    http_app.router.add_get('/', handle_http_get_root)
    http_app.router.add_get('/ark-invest', handle_http_get_ark_invest)
    http_app.router.add_get('/api-docs', handle_http_get_api_docs)
    http_app.router.add_get('/db-editor', handle_http_get_db_editor)
    http_app.router.add_get('/server-info', handle_http_get_server_info_page)
    http_app.router.add_get('/api', handle_api_request)
    # v13.10+: POST /api 支持大 BLOB protobuf_decode/encode（base64 上万字符会超 URL 长度）
    http_app.router.add_post('/api', handle_api_request)
    http_app.router.add_get('/server-info.json', handle_http_get_server_info)

    # v15.0: ARK VISION 仪表盘路由（仅本机访问）
    http_app.router.add_get('/vision', handle_http_get_vision)
    http_app.router.add_get('/api/vision/stream', handle_vision_stream)
    
    # 添加静态文件目录路由
    lib_path = get_resource_path(_LIB_DIR_NAME)
    http_app.router.add_static(f'/{_LIB_DIR_NAME}', lib_path, show_index=False)
    webfonts_path = get_resource_path(os.path.join(_LIB_DIR_NAME, 'webfonts'))
    if os.path.exists(webfonts_path):
        http_app.router.add_static('/webfonts', webfonts_path, show_index=False)
    # 共享连接配置脚本
    connection_js = get_resource_path('connection.js')
    if os.path.exists(connection_js):
        async def serve_connection_js(request):
            return web.FileResponse(connection_js)
        http_app.router.add_get('/connection.js', serve_connection_js)

    runner = web.AppRunner(http_app)
    await runner.setup()
    http_site = web.TCPSite(runner, host, http_port)
    
    await http_site.start()
    # ping_interval=20: 每20秒发送ping保持连接活跃（避免移动网络超时切断）
    # ping_timeout=20: ping等待pong超时20秒则认为连接断开
    ws_server = await websockets.serve(ws_handler, host, ws_port, ping_interval=20, ping_timeout=20)
    
    control_panel_url = f"http://localhost:{http_port}" if host in ('0.0.0.0', '::') else f"http://{host}:{http_port}"
    api_docs_url = f"{control_panel_url}/api-docs"
    if not no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(control_panel_url)).start()
    
    print("-" * 50)
    print("ARK-1 System Loading...")
    print(f"WebSocket服务器已启动, 监听: ws://{host}:{ws_port}")
    print(f"HTTP服务器已启动, 请在浏览器中打开: {control_panel_url}")
    print(f"Web API 文档与测试器: {api_docs_url}")
    if REMOTE_ACCESS_ENABLED and ACCESS_TOKEN:
        print(f"\n[LAN] 远程访问已启用 (LAN 模式)")
        print(f"   访问令牌: {ACCESS_TOKEN}")
        if LAN_IPS:
            print(f"   局域网 IP: {', '.join(LAN_IPS)}")
        print(f"   同局域网其他设备访问: http://{LAN_IPS[0] if LAN_IPS else '<本机IP>'}:{http_port}")
        print(f"   连接信息页: {control_panel_url}/server-info")
    print("\n请将3个数据库文件放在本程序所在的文件夹内。")
    print("导出文件将保存在数据库所在的文件夹下的 output 子目录中。")
    print("要关闭程序, 请直接关闭此命令行窗口。")
    print("-" * 50)
    logger.info("Web UI 服务器启动成功。")

    await asyncio.Future()

def setup_logging(use_debug_log, enable_audit=True):
    """
    配置日志系统：
    - ARK-1 (主logger): 记录所有日志，普通模式 INFO，debug 模式 DEBUG
    - ARK-1-OPS (操作审计): 记录关键操作（远程连接、数据库写入、导出等），普通模式也会记录
    - ARK-1-ACCESS (远程访问审计): 专门记录远程连接/认证/数据修改，独立文件

    所有日志文件都按 5MB 滚动，最多保留 10 个备份。
    """
    global logger, ops_logger, access_logger

    # 重新获取 logger 引用（防止多线程问题）
    logger = logging.getLogger('ARK-1')
    ops_logger = logging.getLogger('ARK-1-OPS')
    access_logger = logging.getLogger('ARK-1-ACCESS')

    # 清理已有 handler
    for lg in (logger, ops_logger, access_logger):
        for handler in list(lg.handlers):
            lg.removeHandler(handler)
        lg.setLevel(logging.DEBUG)
        lg.propagate = False

    if getattr(sys, 'frozen', False):
        script_dir = os.path.dirname(sys.executable)
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))

    log_dir = os.path.join(script_dir, 'log')
    os.makedirs(log_dir, exist_ok=True)

    # v13.9+: 启动时清理超过 2 天的旧日志（按修改时间）
    try:
        cutoff = time.time() - 2 * 86400  # 2 天前
        for fname in os.listdir(log_dir):
            if not (fname.startswith(('arklog-', 'arkops-', 'arkaccess-')) and fname.endswith('.log')):
                continue
            fpath = os.path.join(log_dir, fname)
            if os.path.isfile(fpath) and os.path.getmtime(fpath) < cutoff:
                os.remove(fpath)
    except Exception as _e:
        pass  # 清理失败不影响启动

    # 标准格式化器
    std_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(name)s - %(message)s')
    simple_formatter = logging.Formatter('%(asctime)s - %(message)s')

    # 1. 主日志（按模式切换级别）
    main_log_filename = f"arklog-{time.strftime('%Y%m%d-%H%M%S')}.log"
    main_log_path = os.path.join(log_dir, main_log_filename)
    main_handler = logging.handlers.RotatingFileHandler(
        main_log_path, maxBytes=5*1024*1024, backupCount=10, encoding='utf-8'
    )
    main_handler.setFormatter(std_formatter)
    main_handler.setLevel(logging.DEBUG if use_debug_log else logging.INFO)
    logger.addHandler(main_handler)

    # 2. 操作审计日志（始终记录关键操作，普通模式也启用）
    if enable_audit:
        ops_log_filename = f"arkops-{time.strftime('%Y%m%d-%H%M%S')}.log"
        ops_log_path = os.path.join(log_dir, ops_log_filename)
        ops_handler = logging.handlers.RotatingFileHandler(
            ops_log_path, maxBytes=5*1024*1024, backupCount=10, encoding='utf-8'
        )
        ops_handler.setFormatter(simple_formatter)
        ops_handler.setLevel(logging.INFO)
        ops_logger.addHandler(ops_handler)
        # 控制台 handler 始终显示关键操作（INFO 级别）
        ops_console = logging.StreamHandler()
        ops_console.setFormatter(simple_formatter)
        ops_console.setLevel(logging.INFO)
        ops_logger.addHandler(ops_console)

        # 3. 远程访问审计日志（独立文件，专门记录远程连接/认证/写操作）
        access_log_filename = f"arkaccess-{time.strftime('%Y%m%d-%H%M%S')}.log"
        access_log_path = os.path.join(log_dir, access_log_filename)
        access_handler = logging.handlers.RotatingFileHandler(
            access_log_path, maxBytes=5*1024*1024, backupCount=20, encoding='utf-8'
        )
        access_handler.setFormatter(simple_formatter)
        access_handler.setLevel(logging.INFO)
        access_logger.addHandler(access_handler)
        if use_debug_log:
            # debug 模式下也输出到控制台
            access_console = logging.StreamHandler()
            access_console.setFormatter(simple_formatter)
            access_console.setLevel(logging.INFO)
            access_logger.addHandler(access_console)

    logger.info(f"日志系统已启动。主日志: {os.path.basename(main_log_path)}")
    if enable_audit:
        logger.info(f"操作审计: {os.path.basename(ops_log_path)}")
        logger.info(f"远程访问审计: {os.path.basename(access_log_path)}")
    if use_debug_log:
        logger.info("调试日志模式已启用（DEBUG 级别）。")

def log_operation(category, action, details=""):
    """
    记录关键操作到审计日志（同时输出到主日志和操作审计 logger）
    category: 操作类别，如 'AUTH', 'DB_WRITE', 'EXPORT', 'CONFIG'
    action: 具体动作
    details: 详细信息

    v15.0.1: 同时写入 vision 事件缓冲，供 ARK VISION live_events 实时显示
    """
    msg = f"[{category}] {action}"
    if details:
        msg += f" | {details}"
    ops_logger.info(msg)
    # 远程访问相关也写到 access log
    if category in ('AUTH', 'REMOTE', 'DB_WRITE_REMOTE'):
        access_logger.info(msg)
    # v15.0.1: 写入 vision 事件缓冲
    try:
        # 跳过极频繁的低价值事件（避免缓冲被淹没）
        if action in ('HEARTBEAT',):
            return
        # 映射 category → vision event type
        ev_type = _vision_event_categories.get(category, None)
        if ev_type is None:
            # 尝试按 action 推断
            if 'DENY' in action or 'FAIL' in action:
                ev_type = 'auth_fail'
            elif 'EXPORT' in action or 'EXPORT' in category:
                ev_type = 'export'
            elif 'START' in action:
                ev_type = 'export_start'
            elif 'COMPLETE' in action or 'DONE' in action:
                ev_type = 'export_complete'
            elif 'CONNECT' in action:
                ev_type = 'ws_connect'
            elif 'CLOSE' in action or 'DISCONNECT' in action:
                ev_type = 'ws_disconnect'
            else:
                ev_type = 'event'
        # vision detail: action + details 摘要
        _d = str(details or '').replace('\n', ' ')[:200]
        _record_vision_event(ev_type, f"{action} | {_d}" if _d else action)
    except Exception:
        pass  # vision 记录失败不影响主流程

def perform_decryption(workdir, force_overwrite=False):
    """
    使用外部的 sqlcipher.exe 和 sqlite3.exe 通过直接管道方式解密数据库。
    此函数会处理覆盖逻辑、错误容忍和最终验证。
    新版本通过 Popen 手动管理进程管道，并设置 'cwd' 参数来解决非ASCII路径问题。
    成功或部分成功返回 True，发生致命错误返回 False。
    """
    config_path = os.path.join(workdir, 'decrypt.config')
    sqlcipher_path = os.path.join(workdir, 'sqlcipher.exe')
    sqlite3_path = os.path.join(workdir, 'sqlite3.exe')

    if not os.path.exists(sqlcipher_path) or not os.path.exists(sqlite3_path):
        msg = f"错误: 缺少 'sqlcipher.exe' 或 'sqlite3.exe'。请确保它们都在工作目录中: {workdir}"
        print(msg)
        logger.error(msg)
        return False

    if not os.path.exists(config_path):
        msg = f"错误: 未找到 'decrypt.config' 文件，无法获取解密参数。"
        print(msg)
        logger.error(msg)
        return False

    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            # 将所有PRAGMA命令合并为单行、分号分隔的字符串
            pragma_commands = "; ".join(line.strip() for line in f if line.strip())
    except Exception as e:
        msg = f"错误: 读取 'decrypt.config' 文件失败: {e}"
        print(msg)
        logger.error(msg)
        return False

    db_files_to_decrypt = [
        "nt_msg.clean.db",
        "profile_info.clean.db",
        "group_info.clean.db"
    ]
    
    overall_success = True

    for encrypted_db_name in db_files_to_decrypt:
        encrypted_path = os.path.join(workdir, encrypted_db_name)
        if not os.path.exists(encrypted_path):
            continue # 如果源数据库不存在则跳过

        decrypted_db_name = encrypted_db_name.replace('.clean.db', '.decrypt.db')
        decrypted_path = os.path.join(workdir, decrypted_db_name)

        if os.path.exists(decrypted_path) and not force_overwrite:
            overwrite = input(f"检测到已存在的解密后数据库 '{decrypted_db_name}'。是否要覆盖？ (y/N): ").strip().lower()
            if overwrite != 'y':
                print(f"跳过解密 '{encrypted_db_name}'，将使用现有文件。")
                logger.info(f"Skipping decryption for {encrypted_db_name}, using existing file.")
                continue
        
        if os.path.exists(decrypted_path):
             print(f"检测到已存在的 '{decrypted_db_name}'，将{'强制' if force_overwrite else ''}覆盖。")
             try:
                 os.remove(decrypted_path)
             except OSError as e:
                 msg = f"错误: 无法删除旧文件 '{decrypted_path}': {e}"
                 print(msg); logger.error(msg)
                 overall_success = False
                 continue

        print(f"正在使用管道解密 '{encrypted_db_name}'...")
        logger.info(f"Starting pipe decryption for {encrypted_db_name}...")
        
        # 修正：不再传递完整路径，而是使用相对文件名，并设置工作目录 (cwd)
        sqlcipher_args = ["sqlcipher.exe", encrypted_db_name, pragma_commands + ";", ".d"]
        sqlite3_args = ["sqlite3.exe", decrypted_db_name]

        proc1 = None
        proc2 = None
        try:
            # 在Windows下隐藏弹出的命令行窗口
            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0

            # 启动第一个进程 (sqlcipher)，使用二进制管道并设置工作目录
            proc1 = subprocess.Popen(
                sqlcipher_args,
                cwd=workdir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creation_flags
            )

            # 启动第二个进程 (sqlite3)，使用二进制管道并设置工作目录
            proc2 = subprocess.Popen(
                sqlite3_args,
                cwd=workdir,
                stdin=proc1.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creation_flags
            )

            # 关键步骤: 允许proc1在proc2关闭管道时接收到信号并终止
            proc1.stdout.close()

            # 等待第二个进程完成，并获取其二进制错误输出
            _, stderr2_bytes = proc2.communicate()
            
            # proc2结束后, proc1也应该结束了。我们等待它并获取其错误输出。
            stderr1_bytes = proc1.stderr.read()
            proc1.wait()
            
            # 将二进制错误输出解码为字符串
            stderr1 = stderr1_bytes.decode('utf-8', 'replace') if stderr1_bytes else ""
            stderr2 = stderr2_bytes.decode('utf-8', 'replace') if stderr2_bytes else ""
            full_stderr = stderr1 + stderr2

            if full_stderr and "PRAGMA cipher is no longer supported" not in full_stderr:
                print(f"解密 '{encrypted_db_name}' 时出现错误/警告信息:")
                # 在控制台打印错误以帮助调试
                print(full_stderr.strip())
                logger.warning(f"Stderr during decryption of {encrypted_db_name}:\n{full_stderr}")

            if proc1.returncode != 0:
                print(f"警告: sqlcipher.exe 执行时返回了错误 (代码: {proc1.returncode})。")
                logger.warning(f"sqlcipher.exe for {encrypted_db_name} exited with code {proc1.returncode}.")

            if proc2.returncode != 0:
                print(f"警告: sqlite3.exe 执行时返回了错误 (代码: {proc2.returncode})。将继续检查输出文件。")
                logger.warning(f"sqlite3.exe for {encrypted_db_name} exited with code {proc2.returncode}.")

            # 最终验证：检查文件是否成功生成且不为空
            if os.path.exists(decrypted_path) and os.path.getsize(decrypted_path) > 0:
                print(f"成功创建解密后的数据库: '{decrypted_db_name}'")
                logger.info(f"Successfully created decrypted database: {decrypted_db_name}")
            else:
                msg = f"错误: 解密 '{encrypted_db_name}' 失败。输出文件未生成或为空。"
                print(msg)
                logger.error(msg)
                overall_success = False

        except FileNotFoundError as e:
            msg = f"致命错误: 找不到执行文件: {e}。请确保 sqlcipher.exe 和 sqlite3.exe 都在工作目录中。"
            print(msg); logger.critical(msg)
            return False # 这是致命错误
        except Exception as e:
            msg = f"解密过程中发生未知错误: {e}"
            print(msg); logger.critical(msg, exc_info=True)
            return False # 这也是致命错误
        finally:
            # 确保子进程被终止，以防万一
            if proc1 and proc1.poll() is None: proc1.kill()
            if proc2 and proc2.poll() is None: proc2.kill()
    
    return overall_success



def manage_decryption_on_startup(workdir):
    """
    在无特定参数启动时，检查数据库状态并在需要时提示用户。
    """
    has_clean_db = any(os.path.exists(os.path.join(workdir, f)) for f in ["nt_msg.clean.db", "profile_info.clean.db"])
    if not has_clean_db:
        return True # 没有需要解密的文件，正常进行

    has_decrypt_db = any(os.path.exists(os.path.join(workdir, f)) for f in [_DB_FILENAME, _PROFILE_DB_FILENAME, _GROUP_INFO_DB_FILENAME])

    choice = ''
    if has_decrypt_db:
        print("\n" + "="*25 + " 数据库源选择 " + "="*25)
        print("检测到两种类型的数据库文件:")
        print("  1. 使用已存在的解密后数据库 (.decrypt.db)")
        print("  2. 从原始加密数据库 (.clean.db) 重新解密")
        print("     (需要工作目录中存在 'sqlcipher.exe', 'sqlite3.exe' 和 'decrypt.config')")
        print("="*68)
        while choice not in ['1', '2']:
            choice = input("请选择要使用的数据库源 [默认: 1]: ") or '1'
    else:
        print("\n未找到已解密的数据库, 将自动从原始加密数据库 (.clean.db) 进行解密。")
        choice = '2'

    if choice == '1':
        print("--> 已选择: 使用已存在的解密后数据库。\n")
        return True
    elif choice == '2':
        print("--> 已选择: 从原始加密数据库进行解密。\n")
        return perform_decryption(workdir, force_overwrite=False)
    
    return False

def setup_environment(workdir, use_debug_log):
    global PROFILE_MGR, CONFIG_MGR, DB_CON, GROUP_INFO_DB_CON, PROFILE_DB_CON, DB_CONNECTIONS, WORK_DIR, OUTPUT_DIR, DB_PATH, PROFILE_DB_PATH, GROUP_INFO_DB_PATH, CONFIG_PATH, TEMPLATE_DIR_PATH, NON_FRIENDS_CACHE_PATH, DB_FIELDS_CACHE, GROUP_UID_TO_UIN_MAP, GROUP_UIN_TO_UID_MAP
    
    if getattr(sys, 'frozen', False):
        WORK_DIR = os.path.dirname(sys.executable)
        script_dir = WORK_DIR
    else:
        WORK_DIR = workdir
        script_dir = os.path.dirname(os.path.abspath(__file__))
    
    DB_PATH = os.path.join(WORK_DIR, _DB_FILENAME)
    PROFILE_DB_PATH = os.path.join(WORK_DIR, _PROFILE_DB_FILENAME)
    GROUP_INFO_DB_PATH = os.path.join(WORK_DIR, _GROUP_INFO_DB_FILENAME)
    CONFIG_PATH = get_resource_path(_CONFIG_FILENAME)
    TEMPLATE_DIR_PATH = get_resource_path(_TEMPLATE_DIR_NAME)
    NON_FRIENDS_CACHE_PATH = os.path.join(script_dir, _NON_FRIENDS_CACHE_FILENAME)
    
    print(f"程序运行目录: {os.path.abspath(script_dir)}")
    logger.info(f"程序运行目录: {os.path.abspath(script_dir)}")
    print(f"数据工作目录: {os.path.abspath(WORK_DIR)}")
    logger.info(f"数据工作目录: {os.path.abspath(WORK_DIR)}")

    if not all(os.path.exists(p) for p in [DB_PATH, PROFILE_DB_PATH]):
        err_msg = f"\n错误：请确保 '{_DB_FILENAME}' 和 '{_PROFILE_DB_FILENAME}' 文件在以下目录中: \n{os.path.abspath(WORK_DIR)}"
        print(err_msg)
        logger.critical(err_msg.strip())
        if getattr(sys, 'frozen', False):
            print("\n提示: 您需要将3个数据库文件和生成的exe文件放在同一个文件夹下再运行。")
        return False
    
    try:
        # V6.7 FIX: Set text_factory after connection for compatibility with older Python versions.
        text_factory = lambda b: b.decode('utf-8', 'ignore')

        DB_CON = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        DB_CON.text_factory = text_factory
        DB_CONNECTIONS[_DB_FILENAME] = DB_CON

        PROFILE_DB_CON = sqlite3.connect(f"file:{PROFILE_DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        PROFILE_DB_CON.text_factory = text_factory
        DB_CONNECTIONS[_PROFILE_DB_FILENAME] = PROFILE_DB_CON

        if os.path.exists(GROUP_INFO_DB_PATH):
            GROUP_INFO_DB_CON = sqlite3.connect(f"file:{GROUP_INFO_DB_PATH}?mode=ro", uri=True, check_same_thread=False)
            GROUP_INFO_DB_CON.text_factory = text_factory
            DB_CONNECTIONS[_GROUP_INFO_DB_FILENAME] = GROUP_INFO_DB_CON
        else:
            msg = f"提示: 未在工作目录中找到 '{_GROUP_INFO_DB_FILENAME}'，部分群组功能将不可用。"
            print(msg); logger.info(msg)

        # === v13.5+: 加载可选数据库（缺失则静默跳过）===
        for opt_db in _OPTIONAL_DB_FILES:
            opt_path = os.path.join(WORK_DIR, opt_db)
            if os.path.exists(opt_path):
                try:
                    opt_con = sqlite3.connect(f"file:{opt_path}?mode=ro", uri=True, check_same_thread=False)
                    opt_con.text_factory = text_factory
                    DB_CONNECTIONS[opt_db] = opt_con
                    msg = f"已加载可选数据库: {opt_db}"
                    print(msg); logger.info(msg)
                except sqlite3.Error as e:
                    warn_msg = f"警告: 加载可选数据库 '{opt_db}' 失败: {e}"
                    print(warn_msg); logger.warning(warn_msg)
            else:
                # v13.5: 缺失则静默跳过（不弹错误）
                msg = f"未发现 {opt_db}，跳过加载"
                print(msg); logger.info(msg)
    except sqlite3.Error as e:
        err_msg = f"数据库连接失败: {e}"
        print(err_msg); logger.critical(err_msg)
        return False

    try:
        cur = DB_CON.cursor()
        # v1.1.1: include groups whose UIN is missing (e.g. dissolved groups).
        # The previous query required 40030 IS NOT NULL, so those groups never
        # entered the mapping and could not be listed or previewed at all.
        cur.execute(f'SELECT DISTINCT "{COL_GROUP_ID_UID}", "{COL_GROUP_ID_UIN}" FROM {TABLE_NAME_GROUP} WHERE "{COL_GROUP_ID_UID}" IS NOT NULL')
        for uid, uin in cur.fetchall():
            if uid is None:
                continue
            uin_key = None if uin in (None, '', 0, '0') else uin
            # A group can appear with both NULL and valid rows; keep the valid UIN.
            if uid not in GROUP_UID_TO_UIN_MAP or (
                GROUP_UID_TO_UIN_MAP.get(uid) in (None, '', 0, '0') and uin_key is not None
            ):
                GROUP_UID_TO_UIN_MAP[uid] = uin_key
            if uin_key is not None:
                GROUP_UIN_TO_UID_MAP[str(uin_key)] = uid
        msg = f"成功建立 {len(GROUP_UID_TO_UIN_MAP)} 个群聊的ID映射。"
        print(msg); logger.info(msg)
    except Exception as e: 
        warn_msg = f"警告: 建立群聊ID映射失败: {e}"
        print(warn_msg); logger.warning(warn_msg)

    PROFILE_MGR = ProfileManager(PROFILE_DB_PATH, GROUP_INFO_DB_PATH if GROUP_INFO_DB_CON else None)
    CONFIG_MGR = ConfigManager(CONFIG_PATH)
    PROFILE_MGR.load_data()
    DB_FIELDS_CACHE = get_db_fields()
    msg = f"成功扫描到 {len(DB_FIELDS_CACHE)} 个可导出字段。"
    print(msg); logger.info(msg)
    PROFILE_MGR.load_non_friends(CONFIG_MGR)
    OUTPUT_DIR = os.path.join(WORK_DIR, f"{PROFILE_MGR.my_qq}_output")
    print(f"默认输出目录: {os.path.abspath(OUTPUT_DIR)}")
    logger.info(f"默认输出目录: {os.path.abspath(OUTPUT_DIR)}")
    return True

# --- Command Line Interface (CLI) ---

def _resolve_target_ids(id_str, target_type):
    """将用户输入的ID字符串（QQ号/群号/UID，逗号分隔）解析为UID列表。"""
    if not id_str: return []
    
    all_friends = {**{u['qq']: u['uid'] for u in PROFILE_MGR.all_users.values() if 'qq' in u and u['qq']},
                   **{u['uid']: u['uid'] for u in PROFILE_MGR.all_users.values()}}
    all_groups = {**{g['uin']: g['id'] for g in PROFILE_MGR.chat_groups.values() if 'uin' in g and g['uin']},
                  **{g['id']: g['id'] for g in PROFILE_MGR.chat_groups.values()}}

    if id_str.lower() == 'all':
        if target_type == 'friend':
            return list(PROFILE_MGR.friend_uids)
        elif target_type == 'group':
            return list(PROFILE_MGR.chat_groups.keys())
        return []

    resolved_uids = set()
    for item_id in id_str.split(','):
        item_id = item_id.strip()
        found_uid = None
        if target_type == 'friend':
            found_uid = all_friends.get(item_id) or PROFILE_MGR.qq_to_uid_map.get(item_id)
        elif target_type == 'group':
            found_uid = all_groups.get(item_id) or PROFILE_MGR.uin_to_uid_map.get(item_id)
        
        if found_uid:
            resolved_uids.add(found_uid)
        else:
            msg = f"警告：无法识别的ID '{item_id}'，将被忽略。"
            print(msg); logger.warning(msg)
            
    return list(resolved_uids)

def run_list_friends():
    logger.info("[CLI] Executing 'list friends' command.")
    print("\n--- 好友列表 ---")
    for group_id, group_name in {**PROFILE_MGR.friend_groups, -1:"默认分组", -2:"非好友/临时会话"}.items():
        if group_id == -2: 
            users_in_group = [PROFILE_MGR.all_users[uid] for uid in PROFILE_MGR.non_friend_uids if uid in PROFILE_MGR.all_users]
        else:
            users_in_group = [u for u in PROFILE_MGR.all_users.values() if u.get('group_id') == group_id and u['is_friend']]

        if users_in_group:
            print(f"\n--- {group_name} ---")
            for user in sorted(users_in_group, key=lambda x: x.get('remark') or x.get('nickname')):
                remark = f" (备注: {user['remark']})" if user['remark'] else ""
                print(f"  {user.get('nickname', '[无昵称]')}{remark}\n    QQ: {user.get('qq', 'N/A')} | UID: {user['uid']}")
                
def run_list_groups():
    logger.info("[CLI] Executing 'list groups' command.")
    print("\n--- 群聊列表 ---")
    for group in sorted(PROFILE_MGR.chat_groups.values(), key=lambda x: x.get('name')):
        print(f"  {group['name']} (成员: {group.get('current_members', 'N/A')})\n    群号: {group.get('uin') or 'N/A'} | UID: {group['id']}")

def run_list_db_schema():
    logger.info("[CLI] Executing 'list schema' command.")
    print("\n--- 数据库结构 ---")
    for db_name, db_con in DB_CONNECTIONS.items():
        if db_con:
            print(f"\n--- 数据库: {db_name} ---")
            schema = _scan_db_schema(db_con)
            for table in schema:
                print(f"  表: {table['name']}")
                for col in table['columns']:
                    desc = f" ({col['desc']})" if col['desc'] else ""
                    print(f"    - {col['name']}{desc}")

def run_list_fields(args):
    filter_arg = args[0].lower() if args else 'all'
    logger.info(f"[CLI] Executing 'list fields' command with filter: {filter_arg}.")
    print("\n--- 可导出字段列表 ---")
    
    categories = {
        "通用消息": {"desc": "适用于私聊和群聊的消息核心字段 (来自 nt_msg.db)", "fields": {}},
        "个人资料": {"desc": "适用于私聊和群聊发送者的个人信息 (来自 profile_info.db)", "fields": {}},
        "群成员": {"desc": "仅适用于群聊中发送者的成员信息 (来自 group_info.db)", "fields": {}},
        "群信息": {"desc": "群聊的通用信息 (来自 group_info.db)", "fields": {}},
        "群通知": {"desc": "群通知/系统消息相关字段 (来自 group_info.db)", "fields": {}},
        "群精华": {"desc": "群精华消息相关字段 (来自 group_info.db)", "fields": {}},
    }

    # Categorize fields
    for code, desc in FIELD_DESCRIPTIONS.items():
        key = None
        if code.startswith('4'): key = "通用消息"
        elif code in ["1000", "1002", "20002", "64003", "64007", "64008", "64009", "64010", "64016", "64023", "64035", "64029"]: key = "群成员"
        elif code.startswith('61'): key = "群通知"
        elif code.startswith('675'): key = "群精华"
        elif code.startswith('60'): key = "群信息"
        elif code.startswith('1') or code.startswith('2') or code.startswith('3'): key = "个人资料"
        
        if key:
            categories[key]["fields"][code] = desc

    display_categories = []
    if filter_arg == 'all':
        display_categories = categories.keys()
    elif filter_arg == 'c2c':
        display_categories = ["通用消息", "个人资料"]
    elif filter_arg == 'group':
        display_categories = ["通用消息", "个人资料", "群成员", "群信息", "群通知", "群精华"]
    else:
        print(f"错误: 未知的筛选器 '{filter_arg}'. 可用: all, c2c, group")
        return

    for cat_name in display_categories:
        category = categories[cat_name]
        print(f"\n--- {cat_name}: {category['desc']} ---")
        if not category['fields']:
            print("  (无可用字段)")
            continue
        sorted_fields = sorted(category['fields'].items(), key=lambda item: int(item[0]))
        for code, desc in sorted_fields:
            print(f"  {code:<8} - {desc}")
    
    print("\n提示: 在使用 --custom-fields 时，请使用英文逗号分隔以上字段代码。")

def run_direct_export_cli(args):
    logger.info(f"[CLI] Executing direct export. Mode: {args.mode}, Format: {args.format}, Friends: {args.friends}, Groups: {args.groups}")
    print("\n--- 开始直接导出 ---")
    friend_uids = _resolve_target_ids(args.friends, 'friend') if args.friends else []
    group_uids = _resolve_target_ids(args.groups, 'group') if args.groups else []
    
    if not friend_uids and not group_uids:
        print("错误：未提供有效的好友或群聊ID。请使用 --friends 或 --groups 参数。")
        return

    targets = [{'type': 'friend', 'id': uid} for uid in friend_uids] + \
              [{'type': 'group', 'id': uid} for uid in group_uids]

    start_ts = _parse_flexible_timestamp(args.start, is_end_time=False)
    end_ts = _parse_flexible_timestamp(args.end, is_end_time=True)

    if (args.start and start_ts is None) or (args.end and end_ts is None):
        print("导出中止，因为提供了无效的时间格式。")
        return
    
    custom_fields = args.custom_fields.split(',') if args.custom_fields else None
    
    params = {
        'mode': args.mode,
        'targets': targets,
        'time_range': {'start': start_ts, 'end': end_ts},
        'export_format': args.format,
        'custom_fields': custom_fields,
        'create_group_dirs': args.group_dirs,
        'location': args.location
    }
    run_export_logic(params, print, source="CLI")

def run_export_group_extra_cli(args):
    logger.info(f"[CLI] Executing extra group data export. Group: {args.group}, Type: {args.type}")
    print("\n--- 开始导出群组附加数据 ---")
    group_uid = _resolve_target_ids(args.group, 'group')
    if not group_uid:
        print(f"错误：无法找到群 '{args.group}'。"); return
    
    run_export_extra_task(None, None, {"group_id": group_uid[0], "data_type": args.type}, output_location=args.location)

def run_raw_export_cli(args):
    logger.info(f"[CLI] Executing raw data export. DB: {args.db}, Table: {args.table}")
    print("\n--- 开始原始数据导出 ---")
    params = {
        'db_name': args.db,
        'table_name': args.table,
        'columns': args.columns.split(','),
        'format': args.raw_format,
        'parse_protobuf': args.parse_pb
    }
    run_raw_export_task(None, None, params, is_cli=True, output_location=args.location, source="CLI")


class CommandLineInterface:
    def __init__(self):
        self.prompt = "ARK-1 CLI> "

    def run(self):
        print("\n欢迎使用 ARK-1 交互式命令行界面。输入 'help' 查看可用命令。")
        while True:
            try:
                line = input(self.prompt)
                if not line: continue
                parts = shlex.split(line)
                command = parts[0].lower()
                args = parts[1:]
                
                cmd_func = getattr(self, f"do_{command.replace('-', '_')}", None)
                if cmd_func:
                    logger.info(f"[CLI-Interactive] Command: {command}, Args: {' '.join(args)}")
                    cmd_func(args)
                else:
                    print(f"未知命令: '{command}'. 输入 'help' 获取帮助。")
            except (EOFError, KeyboardInterrupt):
                print("\n再见！")
                break
            except Exception as e:
                print(f"处理命令时发生错误: {e}")
    
    def do_help(self, args):
        print("\n--- ARK-1 CLI 帮助 ---")
        help_text = {
            'help': "显示此帮助信息。",
            'list': "列出好友/群聊/数据库结构/可导出字段。\n  用法: list <friends|groups|schema|fields> [filter]\n"
                    "  [filter] for fields: c2c | group",
            'decrypt': "手动执行数据库解密流程。\n  用法: decrypt [--overwrite]",
            'export': "执行标准聊天记录导出。\n"
                      "  用法: export <mode> --friends <IDs> --groups <IDs> [--format <fmt>] [--group-dirs] [--location <path>]\n"
                      "  [--custom-fields <f1,f2,...>] [--start <time>] [--end <time>] [...]\n"
                      "  <IDs>: QQ号/群号或UID, 逗号分隔, 或 'all'\n"
                      "  <fmt>: md | txt | html | json-custom | csv-custom\n"
                      "  --start/--end: 'YYYY-MM-DD' 或 \"YYYY-MM-DD HH:MM:SS\"\n"
                      "  --custom-fields <f1,f2,...>: 自定义格式需指定字段",
            'export_extra': "导出群附加数据 (如成员列表)。\n"
                            "  用法: export_extra --group <ID> --type <type> [--location <path>]\n"
                            "  <type>: members | essences | notifications | bulletins",
            'export_raw': "从数据库原始导出。\n"
                          "  用法: export_raw --db <db> --table <table> --columns <c1,c2> [--format <fmt>] [--location <path>]\n  [--raw-format] [--parse-pb]\n"
                          "  <db>: " + " | ".join(DB_CONNECTIONS.keys()),
            'config': "查看或修改配置。\n  用法: config <key> [new_value]",
            'set': "设定工作目录或导出目录。\n  用法: set <workdir|outputdir> <路径>",
            'db-status': "显示所有数据库的状态信息。\n  用法: db-status",
            'db-tables': "列出指定数据库的所有表和视图。\n  用法: db-tables <db_name>",
            'db-query': "执行SQL语句。\n  用法: db-query <db_name> <sql>",
            'db-update': "更新指定单元格的值。\n  用法: db-update <db_name> <table> <rowid> <column> <value>\n  使用 null 表示空值。",
            'db-data': "分页预览表数据。\n  用法: db-data <db_name> <table> [page]\n  page 默认为 1。",
            'ping': "显示服务器心跳（启动时间、运行时长）。\n  用法: ping",
            'version': "显示服务器版本、Python、平台、运行目录等系统信息。\n  用法: version",
            'logs': "列出日志目录下的所有日志文件。\n  用法: logs",
            'tail': "查看指定日志文件最后 N 行（默认 50，最多 1000）。\n  用法: tail <filename|latest> [N]",
            'cache-hint': "显示浏览器清理缓存的说明（对应 /api?command=clear_cache_hint）。\n  用法: cache-hint",
            'webui': "在当前CLI模式下，启动Web UI服务器。",
            # v15.0.12: FTS 全套 CLI
            'fts-status': "显示 FTS DB 综合状态（加载、记录数、影子表、开关、cache 状态）。\n  用法: fts-status",
            'fts-toggle': "切换 FTS 注入开关（持久化到 export_config.json）。\n  用法: fts-toggle <friend|group> <on|off>\n  示例: fts-toggle friend on",
            'fts-query': "按 msgid 列表查询 FTS DB（批量）。\n  用法: fts-query <friend|group> <msgid1,msgid2,...>",
            'fts-search': "FTS5 MATCH 全文搜索。\n  用法: fts-search <friend|group> <query> [limit]\n  示例: fts-search group 'hello*' 50",
            'fts-peer': "按 peer_uid/peer_uin 查询 FTS DB。\n  用法: fts-peer <friend|group> <peer> [limit]",
            'fts-inject': "预览 FTS 注入（不修改主 DB）。\n  用法: fts-inject <friend|group> <peer> [limit]",
            'fts-strip': "手动清理 FTS5 pinyin 触发器。\n  用法: fts-strip <buddy|group|both>",
            'fts-apply-fallback': "模拟 FTS 兜底：输入 text + msgid，返回替换后文本。\n  用法: fts-apply-fallback <friend|group> <msgid> <text>",
            'remote': "[v15.0.13] 显示/设置远程访问状态。\n  用法:\n"
                      "    remote                       # 显示当前状态（LAN IP、token、remote_access）\n"
                      "    remote on                    # 启用远程访问（持久化到 export_config.json，需重启 Web UI 生效）\n"
                      "    remote off                   # 禁用远程访问\n"
                      "    remote host <addr>           # 改主机地址（0.0.0.0 / localhost / IP）",
            'token': "[v15.0.13] 显示/重新生成访问令牌（用于远程设备鉴权）。\n  用法:\n"
                     "    token                        # 显示当前 token\n"
                     "    token regenerate             # 重新生成 token（持久化到 export_config.json）",
            'cors': "[v15.0.13] 显示/设置 CORS 来源白名单。\n  用法:\n"
                    "    cors                         # 显示当前 ALLOWED_ORIGINS\n"
                    "    cors add <origin>            # 添加白名单（可重复执行添加多个）\n"
                    "    cors remove <origin>         # 移除白名单\n"
                    "    cors clear                   # 清空（恢复\"允许所有\"，默认行为）",
            'port': "[v15.0.13] 显示/设置 HTTP/WebSocket 端口。\n  用法:\n"
                    "    port                         # 显示当前 HTTP/WS 端口\n"
                    "    port http <N>                # 改 HTTP 端口（需重启 Web UI 生效）\n"
                    "    port ws <N>                  # 改 WebSocket 端口（需重启 Web UI 生效）",
            'exit': "退出命令行界面。"
        }
        for cmd, desc in help_text.items():
            print(f"\n{cmd}:\n{textwrap.indent(desc, '  ')}")
        print("\n----------------------")
            
    def do_list(self, args):
        if not args:
            print("错误：请指定要列出的类型: 'friends', 'groups', 'schema', 或 'fields'."); return
        list_type = args[0].lower()
        if list_type == 'friends': run_list_friends()
        elif list_type == 'groups': run_list_groups()
        elif list_type == 'schema': run_list_db_schema()
        elif list_type == 'fields': run_list_fields(args[1:])
        else: print(f"错误: 未知的列表类型 '{list_type}'.")

    def do_decrypt(self, args):
        """手动触发数据库解密流程。"""
        force_overwrite = '--overwrite' in args
        print("正在手动执行数据库解密...")
        if perform_decryption(WORK_DIR, force_overwrite=force_overwrite):
            print("解密流程完成。您可能需要重启程序或使用 'set workdir' 重新加载数据。")
        else:
            print("解密流程失败。")
    
    def _parse_and_run(self, args, runner_func, prog_name):
        try:
            if prog_name == 'export':
                parser = argparse.ArgumentParser(prog=prog_name, description='导出命令')
                parser.add_argument('mode', choices=['individual', 'timeline'])
                parser.add_argument('--friends', type=str)
                parser.add_argument('--groups', type=str)
                parser.add_argument('--format', type=str, default='md')
                parser.add_argument('--start', type=str)
                parser.add_argument('--end', type=str)
                parser.add_argument('--custom-fields', type=str)
                parser.add_argument('--group-dirs', action='store_true')
                parser.add_argument('--location', type=str)
            elif prog_name == 'export_extra':
                parser = argparse.ArgumentParser(prog=prog_name)
                parser.add_argument('--group', required=True)
                parser.add_argument('--type', required=True, choices=['members','essences','notifications','bulletins'])
                parser.add_argument('--location', type=str)
            elif prog_name == 'export_raw':
                parser = argparse.ArgumentParser(prog=prog_name)
                parser.add_argument('--db', required=True)
                parser.add_argument('--table', required=True)
                parser.add_argument('--columns', required=True)
                parser.add_argument('--raw-format', default='json', choices=['json', 'csv'])
                parser.add_argument('--parse-pb', action='store_true')
                parser.add_argument('--location', type=str)
            
            parsed_args = parser.parse_args(args)
            runner_func(parsed_args)
        except SystemExit:
            print(f"{prog_name} 命令参数错误，请检查。")
        except Exception as e:
            import traceback
            print(f"执行 {prog_name} 时发生错误: {e}\n{traceback.format_exc()}")

    def do_export(self, args): self._parse_and_run(args, run_direct_export_cli, 'export')
    def do_export_extra(self, args): self._parse_and_run(args, run_export_group_extra_cli, 'export_extra')
    def do_export_raw(self, args): self._parse_and_run(args, run_raw_export_cli, 'export_raw')
    
    def do_config(self, args):
        if len(args) == 0:
            print("当前配置:"); [print(f"  {k}: {v}") for k, v in CONFIG_MGR.config.items()]
        elif len(args) == 1:
            key = args[0]
            print(f"{key}: {CONFIG_MGR.config.get(key, '未知配置项')}")
        elif len(args) >= 2:
            key, value_str = args[0], " ".join(args[1:])
            if key in CONFIG_MGR.config:
                original_type = type(CONFIG_MGR.config[key])
                try:
                    if original_type == bool: new_value = value_str.lower() in ['true', '1', 'yes']
                    else: new_value = original_type(value_str)
                    CONFIG_MGR.config[key] = new_value; CONFIG_MGR.save_config()
                    print(f"配置 '{key}' 已更新为 '{new_value}'.")
                except ValueError: print(f"错误: 无法将 '{value_str}' 转换为所需类型 ({original_type.__name__}).")
            else: print(f"错误: 未知的配置项 '{key}'")
    
    def do_set(self, args):
        global WORK_DIR, OUTPUT_DIR
        if len(args) < 2:
            print("错误: set 命令需要两个参数。 用法: set <workdir|outputdir> <路径>")
            return
        
        variable = args[0].lower()
        path = " ".join(args[1:])

        if variable == 'workdir':
            print(f"正在尝试将工作目录更改为: {path}...")
            previous_work_dir = WORK_DIR
            if setup_environment(path, global_args.log):
                print("工作目录已成功更新，所有数据已重新加载。")
            else:
                print("错误: 无法初始化新的工作目录。请确保路径正确且包含所需的数据库文件。")
                print("正在恢复到先前的工作目录...")
                if setup_environment(previous_work_dir, global_args.log):
                     print("已成功恢复。")
                else:
                     print("严重错误: 无法恢复到先前的工作目录，程序状态可能不稳定。")

        elif variable == 'outputdir':
            OUTPUT_DIR = os.path.abspath(os.path.normpath(path))
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            print(f"导出目录已更新为: {OUTPUT_DIR}")
        else:
            print(f"错误: 未知的变量 '{variable}'。可用: workdir, outputdir")

    def do_db_status(self, args):
        """CLI 交互: 显示数据库状态"""
        run_db_status_cli()

    def do_db_tables(self, args):
        """CLI 交互: 列出数据库表"""
        if not args:
            print("错误: 请指定数据库名称。用法: db-tables <db_name>"); return
        run_db_tables_cli(args[0])

    def do_db_query(self, args):
        """CLI 交互: 执行SQL查询"""
        if len(args) < 2:
            print("错误: 请指定数据库名称和SQL语句。用法: db-query <db_name> <sql>"); return
        run_db_query_cli(args[0], ' '.join(args[1:]))

    def do_db_update(self, args):
        """CLI 交互: 更新单元格"""
        if len(args) < 5:
            print("错误: 参数不足。用法: db-update <db_name> <table> <rowid> <column> <value>"); return
        run_db_update_cli(args[0], args[1], args[2], args[3], args[4])

    def do_db_data(self, args):
        """CLI 交互: 分页预览数据"""
        if len(args) < 2:
            print("错误: 请指定数据库和表名。用法: db-data <db_name> <table> [page]"); return
        page = int(args[2]) if len(args) > 2 else 1
        run_db_data_cli(args[0], args[1], page)

    def do_ping(self, args):
        """CLI: 心跳/启动时长"""
        import time as _t
        uptime = round(_t.time() - _SERVER_START_TIME, 1) if _SERVER_START_TIME else '?'
        print(f"pong: True")
        print(f"server_time: {int(_t.time())}")
        print(f"uptime_seconds: {uptime}")
        print(f"version: {SERVER_VERSION}")
        print(f"workdir: {WORK_DIR}")

    def do_version(self, args):
        """CLI: 详细系统信息（对应 /api?command=system_info）"""
        import platform, sys as _sys
        print(f"version: {SERVER_VERSION}")
        print(f"python: {_sys.version.split()[0]}")
        print(f"platform: {platform.platform()}")
        print(f"workdir: {WORK_DIR}")
        print(f"outputdir: {OUTPUT_DIR}")
        print(f"remote_access: {REMOTE_ACCESS_ENABLED}")
        if global_args:
            print(f"http_port: {global_args.http_port}")
            print(f"ws_port: {global_args.ws_port}")
        print(f"log_to_console: {LOG_TO_CONSOLE}")

    def do_logs(self, args):
        """CLI: 列出日志文件"""
        log_dir = os.path.join(WORK_DIR, 'log')
        if not os.path.exists(log_dir):
            print(f"日志目录不存在: {log_dir}（可能未启用 --log）")
            return
        files = []
        for fn in sorted(os.listdir(log_dir), reverse=True):
            fpath = os.path.join(log_dir, fn)
            if os.path.isfile(fpath):
                files.append((fn, os.path.getsize(fpath), os.path.getmtime(fpath)))
        if not files:
            print("日志目录为空。"); return
        print(f"日志目录: {log_dir} (共 {len(files)} 个文件，最多显示前 20):")
        print(f"  {'文件名':<40} {'大小(KB)':>10}  {'修改时间':<20}")
        for fn, sz, mt in files[:20]:
            print(f"  {fn:<40} {sz/1024:>10.2f}  {datetime.fromtimestamp(mt).strftime('%Y-%m-%d %H:%M:%S')}")

    def do_tail(self, args):
        """CLI: 查看日志最后 N 行"""
        import collections
        if not args:
            print("错误: 请指定文件名（用 'latest' 表示最近一个）。用法: tail <filename|latest> [N]"); return
        log_dir = os.path.join(WORK_DIR, 'log')
        if not os.path.exists(log_dir):
            print(f"日志目录不存在: {log_dir}"); return
        target = args[0]
        if target.lower() == 'latest':
            files = sorted(
                [f for f in os.listdir(log_dir) if os.path.isfile(os.path.join(log_dir, f))],
                key=lambda f: os.path.getmtime(os.path.join(log_dir, f)),
                reverse=True
            )
            if not files:
                print("日志目录为空。"); return
            filename = files[0]
        else:
            filename = target
        try:
            n = int(args[1]) if len(args) > 1 else 50
            n = max(1, min(n, 1000))
        except ValueError:
            print(f"错误: 行数必须是 1-1000 的整数"); return
        fpath = os.path.join(log_dir, filename)
        if not os.path.exists(fpath):
            print(f"文件不存在: {fpath}"); return
        try:
            with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
                lines = collections.deque(f, maxlen=n)
            print(f"--- {filename} (最后 {len(lines)} 行) ---")
            print(''.join(lines), end='')
            print("--- END ---")
        except Exception as e:
            print(f"读取失败: {e}")

    def do_cache_hint(self, args):
        """CLI: 显示浏览器清理缓存说明（对应 /api?command=clear_cache_hint）"""
        print("""=== 浏览器缓存清理说明 ===

如遇"未连接"或 token 失效问题，请按以下方法清理：

1. 主界面右上角"清理缓存"按钮（id=clear-cache-btn）
   - 自动清理 localStorage 并重载页面

2. URL 参数强制清理
   - 在任何 URL 后加 ?reset=1 即可清理 localStorage

3. 浏览器开发者工具手动清理
   - F12 打开 DevTools
   - Application 标签 → Storage → Clear site data

4. 快捷键硬刷新
   - Ctrl+Shift+R (Windows/Linux) / Cmd+Shift+R (Mac)

涉及的 localStorage 键:
  - ark1_server_host    缓存的 WebSocket 地址 (host:port)
  - ark1_auth_token    缓存的访问令牌
  - ark1_http_port      缓存的 HTTP 端口
  - ark1_http_base      缓存的 HTTP base URL
""")

    # === v15.0.12: FTS 全套 CLI 命令 ===
    def do_fts_status(self, args):
        """CLI: 显示 FTS DB 综合状态 (对应 /api?command=fts_status)
        用法: fts-status"""
        try:
            status = _fts_get_status_dict()
        except Exception as e:
            print(f"错误: 获取 FTS 状态失败: {e}"); return
        print("\n=== FTS DB 状态 (v15.0.12) ===")
        for chat_type, info in status['chat_types'].items():
            print(f"\n[{chat_type}]")
            print(f"  DB 名称:    {info['db_name']}")
            print(f"  加载状态:   {'✓ loaded' if info['loaded'] else '✗ not loaded'}")
            print(f"  记录数:     {info['record_count'] if info['record_count'] is not None else 'N/A'}")
            print(f"  文件大小:   {info['file_size_bytes']:,} bytes ({info['file_size_bytes']/1024/1024:.2f} MB)" if info['file_size_bytes'] else "  文件大小:   0")
            if info['shadow_tables']:
                print(f"  影子表:     {sum(1 for v in info['shadow_tables'].values() if v)}/4 存在")
        print("\n[FTS 注入开关]")
        t = status['toggles']
        print(f"  fts_inject_friend:        {t['fts_inject_friend']}")
        print(f"  fts_inject_group:         {t['fts_inject_group']}")
        print(f"  injection_enabled_friend: {t['injection_enabled_friend']} (开关+DB 已加载)")
        print(f"  injection_enabled_group:  {t['injection_enabled_group']} (开关+DB 已加载)")
        print("\n[Cache 状态]")
        c = status['cache']
        if c['active']:
            print(f"  当前激活:     True")
            print(f"  chat_types:   {c['chat_types_cached']}")
            print(f"  总记录数:     {c['total_records_cached']}")
        else:
            print(f"  当前激活:     False (export 期间才会预取)")
        print("---")

    def do_fts_toggle(self, args):
        """CLI: 切换 FTS 注入开关 (对应 /api?command=fts_toggle)
        用法: fts-toggle <friend|group> <on|off>"""
        if len(args) < 2:
            print("错误: 参数不足。用法: fts-toggle <friend|group> <on|off>")
            print("示例: fts-toggle friend on")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group'):
            print(f"错误: chat_type 必须是 'friend' 或 'group'，收到: {chat_type!r}")
            return
        val_str = args[1].lower()
        if val_str in ('on', 'true', '1', 'yes'):
            enabled = True
        elif val_str in ('off', 'false', '0', 'no'):
            enabled = False
        else:
            print(f"错误: 开关值必须是 on/off (收到: {val_str!r})")
            return
        try:
            result = _fts_set_toggle(chat_type, enabled)
            print(f"✓ {result['key']}: {result['old_value']!r} → {result['new_value']!r}")
            # 同步显示"是否真正生效"（开关+DB 已加载）
            real = _is_fts_injection_enabled(chat_type)
            print(f"  实际注入启用: {real} (需要 开关+DB 已加载)")
        except Exception as e:
            print(f"错误: 保存失败: {e}")

    def do_fts_query(self, args):
        """CLI: 按 msgid 列表查询 FTS DB (对应 /api?command=fts_query)
        用法: fts-query <friend|group> <msgid1,msgid2,...>"""
        if len(args) < 2:
            print("错误: 参数不足。用法: fts-query <friend|group> <msgid1,msgid2,...>")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group'):
            print(f"错误: chat_type 必须是 'friend' 或 'group'"); return
        msgids = [m.strip() for m in args[1].replace(';', ',').split(',') if m.strip()]
        if not msgids:
            print("错误: msgids 解析后为空"); return
        db_name, _ = _get_fts_table_for_chat_type(chat_type)
        if not db_name:
            print(f"错误: FTS DB 未加载（chat_type={chat_type}, 期望 {_FTS_DB_BY_TYPE.get(chat_type)}）")
            return
        fts_map = query_fts_by_msgids(chat_type, msgids)
        print(f"\n=== FTS Query ({chat_type}={db_name}) ===")
        print(f"请求 msgid: {len(msgids)}, 命中: {len(fts_map)}")
        for mid in msgids:
            hit = fts_map.get(mid)
            if hit:
                text_preview = hit['text'][:60].replace('\n', '\\n')
                print(f"  ✓ {mid}: [{hit['ts']}] {text_preview}")
            else:
                print(f"  ✗ {mid}: (无数据)")
        print("---")

    def do_fts_search(self, args):
        """CLI: FTS5 MATCH 全文搜索 (对应 /api?command=fts_search)
        用法: fts-search <friend|group> <query> [limit]"""
        if len(args) < 2:
            print("错误: 参数不足。用法: fts-search <friend|group> <query> [limit]")
            print("示例: fts-search group 'hello*' 50")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group'):
            print(f"错误: chat_type 必须是 'friend' 或 'group'"); return
        query = args[1]
        limit = int(args[2]) if len(args) > 2 else 50
        db_name, _ = _get_fts_table_for_chat_type(chat_type)
        if not db_name:
            print(f"错误: FTS DB 未加载"); return
        results = _fts_search_text(chat_type, query, limit=limit)
        print(f"\n=== FTS Search ({chat_type}={db_name}) ===")
        print(f"query: {query!r}, limit: {limit}, 命中: {len(results)}")
        for r in results[:50]:
            text_preview = r['text'][:80].replace('\n', '\\n')
            print(f"  [{r['ts']}] {r['msgid'][:20]}...: {text_preview}")
        if len(results) > 50:
            print(f"  ... 仅显示前 50，共 {len(results)} 条")
        print("---")

    def do_fts_peer(self, args):
        """CLI: 按 peer 查询 FTS DB (对应 /api?command=fts_peer_query)
        用法: fts-peer <friend|group> <peer_uid_or_uin> [limit]"""
        if len(args) < 2:
            print("错误: 参数不足。用法: fts-peer <friend|group> <peer> [limit]")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group'):
            print(f"错误: chat_type 必须是 'friend' 或 'group'"); return
        peer = args[1]
        limit = int(args[2]) if len(args) > 2 else 50
        db_name, _ = _get_fts_table_for_chat_type(chat_type)
        if not db_name:
            print(f"错误: FTS DB 未加载"); return
        results = query_fts_by_peer(chat_type, peer, limit=limit)
        print(f"\n=== FTS Peer Query ({chat_type}={db_name}) ===")
        print(f"peer: {peer}, limit: {limit}, 命中: {len(results)}")
        for r in results[:50]:
            text_preview = r['text'][:60].replace('\n', '\\n')
            print(f"  [{r['ts']}] {r['msgid'][:20]}...: {text_preview}")
        if len(results) > 50:
            print(f"  ... 仅显示前 50，共 {len(results)} 条")
        print("---")

    def do_fts_inject(self, args):
        """CLI: 预览 FTS 注入 (对应 /api?command=fts_inject，不修改主 DB)
        用法: fts-inject <friend|group> <peer> [limit]"""
        if len(args) < 2:
            print("错误: 参数不足。用法: fts-inject <friend|group> <peer> [limit]")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group'):
            print(f"错误: chat_type 必须是 'friend' 或 'group'"); return
        peer = args[1]
        limit = int(args[2]) if len(args) > 2 else 50
        db_name, _ = _get_fts_table_for_chat_type(chat_type)
        if not db_name:
            print(f"错误: FTS DB 未加载"); return
        fts_rows = inject_fts_messages(chat_type, peer, set(), start_ts=None, end_ts=None, limit=limit)
        print(f"\n=== FTS Inject Preview ({chat_type}={db_name}) ===")
        print(f"peer: {peer}, limit: {limit}")
        print(f"is_injection_enabled: {_is_fts_injection_enabled(chat_type)}")
        print(f"注入消息数: {len(fts_rows)}")
        for (ts, s_uid, p_uid, content, mid) in fts_rows[:50]:
            text = _extract_fts_plaintext(content) if _is_fts_plaintext_content(content) else content
            text_preview = text[:60].replace('\n', '\\n')
            print(f"  [{ts}] {mid[:20]}... sender={s_uid[:20]}: {text_preview}")
        if len(fts_rows) > 50:
            print(f"  ... 仅显示前 50，共 {len(fts_rows)} 条")
        print("---")

    def do_fts_strip(self, args):
        """CLI: 手动清理 FTS5 pinyin 触发器 (对应 /api?command=fts_strip_pinyin)
        用法: fts-strip <buddy|group|both>"""
        if not args:
            db_filter = 'both'
        else:
            db_filter = args[0].lower()
        target_dbs = []
        if db_filter in ('both', 'all', ''):
            target_dbs = list(_FTS_DB_BY_TYPE.values())
        elif db_filter in ('buddy', 'buddy_msg_fts'):
            target_dbs = ['buddy_msg_fts.decrypt.db']
        elif db_filter in ('group', 'group_msg_fts'):
            target_dbs = ['group_msg_fts.decrypt.db']
        else:
            print(f"错误: db 参数必须是 buddy/group/both (收到: {db_filter!r})")
            return
        print(f"\n=== FTS5 pinyin 触发器清理 ===")
        for db_name in target_dbs:
            con = DB_CONNECTIONS.get(db_name)
            if not con:
                print(f"  ✗ {db_name}: DB 未加载，跳过")
                continue
            try:
                result = _strip_fts5_pinyin_triggers(con, db_name)
                print(f"  ✓ {db_name}: 清理成功")
                if isinstance(result, dict) and result:
                    for k, v in result.items():
                        print(f"      {k}: {v}")
            except Exception as e:
                print(f"  ✗ {db_name}: 清理失败: {e}")
        print("---")

    def do_fts_apply_fallback(self, args):
        """CLI: 模拟 FTS 兜底 (对应 /api?command=fts_apply_fallback)
        用法: fts-apply-fallback <friend|group> <msgid> <text..."""
        if len(args) < 3:
            print("错误: 参数不足。用法: fts-apply-fallback <friend|group> <msgid> <text>")
            print("示例: fts-apply-fallback friend 7130545219116905603 '[解码失败-B64] gvYT...'")
            return
        chat_type = args[0].lower()
        if chat_type not in ('friend', 'group', 'c2c'):
            print(f"错误: chat_type 必须是 friend/group/c2c"); return
        msgid = args[1]
        text = ' '.join(args[2:])  # 文本可能含空格
        try:
            result = _fts_preview_apply_fallback(text, msgid, chat_type)
        except Exception as e:
            print(f"错误: 模拟失败: {e}"); return
        print(f"\n=== FTS Fallback 模拟 (chat_type={chat_type}, msgid={msgid}) ===")
        print(f"  原始文本:    {result['original'][:200]!r}")
        print(f"  兜底后文本:  {result['fallback_text'][:200]!r}")
        print(f"  是否替换:    {result['is_replaced']}")
        print(f"  原因:        {result['reason']}")
        print(f"  FTS 命中:    {'有' if result['fts_hit'] else '无'}")
        if result['fts_hit']:
            hit = result['fts_hit']
            print(f"  命中预览:    [{hit.get('ts')}] {hit.get('text', '')[:80].replace(chr(10), ' / ')}")
        print("---")

    # ============================================================
    # v15.0.13: 跨设备访问 / Token / CORS / Port CLI 命令
    # ============================================================

    def do_remote(self, args):
        """CLI: 显示/设置远程访问状态

        用法:
            remote                       # 显示当前状态
            remote on                    # 启用远程访问
            remote off                   # 禁用远程访问
            remote host <addr>           # 改主机地址
        """
        # 0) 子命令为空 → 显示状态
        if not args:
            print("\n=== 远程访问状态 (v15.0.13) ===")
            print(f"  remote_access_enabled: {REMOTE_ACCESS_ENABLED}")
            print(f"  host:                  {global_args.host if global_args else 'localhost'}")
            print(f"  http_port:             {global_args.http_port if global_args else 9060}")
            print(f"  ws_port:               {global_args.ws_port if global_args else 8765}")
            print(f"  access_token:          {ACCESS_TOKEN or '(空)'}")

            # 列出 LAN IP（如果是 LAN 模式）
            if REMOTE_ACCESS_ENABLED and global_args and global_args.host in ('0.0.0.0', '::'):
                print("\n  LAN IP 列表（手机扫码用）:")
                try:
                    from server import _get_lan_ips as _scan_ips
                    for ip in _scan_ips():
                        url = f"http://{ip}:{global_args.http_port}"
                        print(f"    - {url}")
                except Exception as e:
                    print(f"    (扫描失败: {e})")
            else:
                print("\n  LAN IP 列表: (远程访问未启用，仅本机可访问)")
            print("---")
            return

        sub = args[0].lower()

        if sub == 'on':
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['remote_access_enabled'] = True
                CONFIG_MGR.save_config(cfg)
                print("✓ 已将 remote_access_enabled = True 写入 export_config.json")
                print("  ⚠  需重启 Web UI 生效（exit CLI 后用 --lan 重新启动）")
            except Exception as e:
                print(f"错误: 启用远程访问失败: {e}")
            return

        if sub == 'off':
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['remote_access_enabled'] = False
                CONFIG_MGR.save_config(cfg)
                print("✓ 已将 remote_access_enabled = False 写入 export_config.json")
                print("  ⚠  需重启 Web UI 生效")
            except Exception as e:
                print(f"错误: 禁用远程访问失败: {e}")
            return

        if sub == 'host':
            if len(args) < 2:
                print("错误: 参数不足。用法: remote host <addr>")
                return
            new_host = args[1]
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['host'] = new_host
                CONFIG_MGR.save_config(cfg)
                print(f"✓ 已将 host = {new_host!r} 写入 export_config.json")
                print("  ⚠  需重启 Web UI 生效")
            except Exception as e:
                print(f"错误: 设置 host 失败: {e}")
            return

        print(f"错误: 未知子命令 '{sub}'。用法: remote [on|off|host <addr>]")

    def do_token(self, args):
        """CLI: 显示/重新生成访问令牌

        用法:
            token                        # 显示当前 token
            token regenerate             # 重新生成 token（持久化到 export_config.json）
        """
        # 0) 子命令为空 → 显示
        if not args:
            print("\n=== 访问令牌 (v15.0.13) ===")
            if not ACCESS_TOKEN:
                print("  access_token: (空) — 远程访问未启用，生成也无意义")
                print("  提示: 先用 'remote on' 启用远程访问")
            else:
                print(f"  access_token: {ACCESS_TOKEN}")
                print(f"  长度:         {len(ACCESS_TOKEN)} 字符")
                print(f"  remote_access_enabled: {REMOTE_ACCESS_ENABLED}")
                print("\n  在远程设备上：")
                print(f"    1. 打开 http://<server_ip>:{global_args.http_port if global_args else 9060}/server-info")
                print(f"    2. 扫码或复制 token 填入前端")
            print("---")
            return

        sub = args[0].lower()

        if sub == 'regenerate':
            try:
                new_token = generate_access_token()
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                old_token = cfg.get('access_token', '')
                cfg['access_token'] = new_token
                CONFIG_MGR.save_config(cfg)
                print(f"\n✓ 重新生成成功")
                print(f"  旧 token: {old_token[:8]}...{old_token[-4:] if old_token else '(空)'} (长度 {len(old_token)})")
                print(f"  新 token: {new_token[:8]}...{new_token[-4:]} (长度 {len(new_token)})")
                print(f"  ⚠  新 token 已持久化到 export_config.json")
                print(f"  ⚠  重启 Web UI 后才会真正生效（所有已登录设备会失效）")
            except Exception as e:
                print(f"错误: 重新生成 token 失败: {e}")
            return

        print(f"错误: 未知子命令 '{args[0]}'。用法: token [regenerate]")

    def do_cors(self, args):
        """CLI: 显示/设置 CORS 来源白名单

        用法:
            cors                         # 显示当前 ALLOWED_ORIGINS
            cors add <origin>            # 添加白名单
            cors remove <origin>         # 移除白名单
            cors clear                   # 清空（恢复"允许所有"）
        """
        # 0) 子命令为空 → 显示
        if not args:
            print("\n=== CORS 来源白名单 (v15.0.13) ===")
            if not ALLOWED_ORIGINS:
                print("  ALLOWED_ORIGINS: (空) — 允许所有来源 (Access-Control-Allow-Origin: *)")
                print("  推荐生产环境: 显式列出允许的 origin，避免被任意网站跨域调用")
            else:
                print(f"  ALLOWED_ORIGINS ({len(ALLOWED_ORIGINS)} 个):")
                for i, origin in enumerate(ALLOWED_ORIGINS, 1):
                    print(f"    {i}. {origin}")
            print("\n  当前 HTTP 响应头（来自 cors_middleware）:")
            print("    Access-Control-Allow-Origin: <匹配 origin>")
            print("    Access-Control-Allow-Methods: GET, POST, OPTIONS")
            print("    Access-Control-Allow-Headers: Content-Type, X-Access-Token")
            print("    Access-Control-Expose-Headers: X-Access-Token")
            print("---")
            return

        sub = args[0].lower()

        if sub == 'add':
            if len(args) < 2:
                print("错误: 参数不足。用法: cors add <origin>")
                print("  示例: cors add https://example.com")
                return
            new_origin = args[1]
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                origins = list(cfg.get('allowed_origins', []))
                if new_origin in origins:
                    print(f"  ⚠ {new_origin!r} 已在白名单中（无需重复添加）")
                else:
                    origins.append(new_origin)
                    cfg['allowed_origins'] = origins
                    CONFIG_MGR.save_config(cfg)
                    print(f"✓ 已添加 {new_origin!r} 到 allowed_origins")
                    print(f"  当前白名单 ({len(origins)} 个): {origins}")
                    print("  ⚠  需重启 Web UI 生效")
            except Exception as e:
                print(f"错误: 添加 origin 失败: {e}")
            return

        if sub == 'remove':
            if len(args) < 2:
                print("错误: 参数不足。用法: cors remove <origin>")
                return
            target = args[1]
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                origins = list(cfg.get('allowed_origins', []))
                if target in origins:
                    origins.remove(target)
                    cfg['allowed_origins'] = origins
                    CONFIG_MGR.save_config(cfg)
                    print(f"✓ 已移除 {target!r}")
                    print(f"  当前白名单 ({len(origins)} 个): {origins}")
                else:
                    print(f"  ⚠ {target!r} 不在白名单中（无需移除）")
                    print(f"  当前白名单: {origins or '(空，允许所有)'}")
            except Exception as e:
                print(f"错误: 移除 origin 失败: {e}")
            return

        if sub == 'clear':
            try:
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['allowed_origins'] = []
                CONFIG_MGR.save_config(cfg)
                print("✓ 已清空 allowed_origins（恢复\"允许所有\"）")
                print("  ⚠  需重启 Web UI 生效")
            except Exception as e:
                print(f"错误: 清空 origin 失败: {e}")
            return

        print(f"错误: 未知子命令 '{args[0]}'。用法: cors [add|remove|clear] [<origin>]")

    def do_port(self, args):
        """CLI: 显示/设置 HTTP/WebSocket 端口

        用法:
            port                         # 显示当前 HTTP/WS 端口
            port http <N>                # 改 HTTP 端口（需重启）
            port ws <N>                  # 改 WebSocket 端口（需重启）
        """
        # 0) 子命令为空 → 显示
        if not args:
            print("\n=== Web 服务器端口 (v15.0.13) ===")
            print(f"  http_port: {global_args.http_port if global_args else 9060}")
            print(f"  ws_port:   {global_args.ws_port if global_args else 8765}")
            print(f"  host:      {global_args.host if global_args else 'localhost'}")
            # 检查端口占用
            try:
                if global_args:
                    if is_port_in_use(global_args.http_port, global_args.host):
                        print(f"  ⚠ http_port {global_args.http_port} 已被占用")
                    if is_port_in_use(global_args.ws_port, global_args.host):
                        print(f"  ⚠ ws_port {global_args.ws_port} 已被占用")
            except Exception:
                pass
            print("\n  修改后需重启 Web UI 生效：")
            print("    1. exit CLI")
            print("    2. python server.py --http_port <N> --ws_port <N>")
            print("---")
            return

        sub = args[0].lower()

        if sub == 'http':
            if len(args) < 2:
                print("错误: 参数不足。用法: port http <N>")
                return
            try:
                new_port = int(args[1])
                if not (1 <= new_port <= 65535):
                    print("错误: 端口必须在 1-65535 范围内")
                    return
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['http_port'] = new_port
                CONFIG_MGR.save_config(cfg)
                print(f"✓ 已将 http_port = {new_port} 写入 export_config.json")
                print("  ⚠  需重启 Web UI 生效")
            except ValueError:
                print(f"错误: 端口必须是整数，收到: {args[1]!r}")
            except Exception as e:
                print(f"错误: 设置 http_port 失败: {e}")
            return

        if sub == 'ws':
            if len(args) < 2:
                print("错误: 参数不足。用法: port ws <N>")
                return
            try:
                new_port = int(args[1])
                if not (1 <= new_port <= 65535):
                    print("错误: 端口必须在 1-65535 范围内")
                    return
                if not CONFIG_MGR:
                    print("错误: CONFIG_MGR 未初始化"); return
                cfg = CONFIG_MGR.load_config()
                cfg['ws_port'] = new_port
                CONFIG_MGR.save_config(cfg)
                print(f"✓ 已将 ws_port = {new_port} 写入 export_config.json")
                print("  ⚠  需重启 Web UI 生效")
            except ValueError:
                print(f"错误: 端口必须是整数，收到: {args[1]!r}")
            except Exception as e:
                print(f"错误: 设置 ws_port 失败: {e}")
            return

        print(f"错误: 未知子命令 '{args[0]}'。用法: port [http|ws] <N>")

    def do_webui(self, args):
        print("正在启动 Web UI...")
        try:
            if is_port_in_use(global_args.ws_port, global_args.host) or is_port_in_use(global_args.http_port, global_args.host):
                print(f"\n错误: 端口 {global_args.ws_port} 或 {global_args.http_port} 已被占用。")
            else:
                asyncio.run(main_server(global_args.host, global_args.ws_port, global_args.http_port, global_args.no_browser))
        except KeyboardInterrupt:
            print("\n服务器已关闭。")
        except Exception as e:
            print(f"启动Web UI时发生错误: {e}")
        finally:
            print("正在退出程序...")
            sys.exit(0)

    def do_exit(self, args):
        print("再见！"); sys.exit(0)

def run_db_status_cli():
    """CLI: 显示所有数据库状态"""
    logger.info("[CLI] Executing 'db status' command.")
    print("\n--- 数据库状态 ---")
    db_status_list = []
    for name in DB_CONNECTIONS.keys():
        db_con = DB_CONNECTIONS.get(name)
        info = {"name": name, "status": "normal", "tables": 0, "size_bytes": 0}
        db_path = os.path.join(WORK_DIR, name)
        if os.path.exists(db_path):
            try:
                info["size_bytes"] = os.path.getsize(db_path)
            except OSError:
                info["size_bytes"] = 0
        else:
            info["status"] = "error"
            info["error_msg"] = "文件不存在"
            db_status_list.append(info)
            continue
        if db_con:
            try:
                cur = db_con.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
                info["tables"] = len(cur.fetchall())
            except sqlite3.Error:
                info["status"] = "error"
                info["error_msg"] = "无法读取数据库结构"
        else:
            info["status"] = "warning"
            info["error_msg"] = "未建立连接"
        db_status_list.append(info)
    
    status_icons = {"normal": "✓", "warning": "⚠", "error": "✗"}
    for db in db_status_list:
        icon = status_icons.get(db["status"], "?")
        size_str = f"{db['size_bytes'] / 1024 / 1024:.2f} MB" if db['size_bytes'] > 0 else "N/A"
        print(f"  {icon} {db['name']} | 状态: {db['status']} | 表数: {db['tables']} | 大小: {size_str}")
        if db.get("error_msg"):
            print(f"        原因: {db['error_msg']}")
    print(f"\n总计: {len(db_status_list)} 个数据库")
    logger.info("[CLI] 'db status' command completed.")

def run_db_tables_cli(db_name):
    """CLI: 列出指定数据库的所有表"""
    logger.info(f"[CLI] Executing 'db tables' command for: {db_name}")
    db_con = DB_CONNECTIONS.get(db_name) or _get_editor_db_connection(db_name)
    if not db_con:
        print(f"\n错误: 无法打开数据库 '{db_name}'。")
        logger.error(f"Failed to open database '{db_name}'.")
        return
    try:
        cur = db_con.cursor()
        cur.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY type, name")
        rows = cur.fetchall()
        print(f"\n--- 数据库 '{db_name}' 的表和视图 ---")
        for name, obj_type in rows:
            print(f"  [{obj_type.upper()}] {name}")
        print(f"\n总计: {len(rows)} 个对象")
        logger.info(f"[CLI] Listed {len(rows)} objects in '{db_name}'.")
    except sqlite3.Error as e:
        print(f"错误: {e}")
        logger.error(f"Error listing tables: {e}")

def run_db_query_cli(db_name, sql):
    """CLI: 执行SQL查询"""
    logger.info(f"[CLI] Executing SQL on '{db_name}': {sql}")
    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        print(f"\n错误: 无法打开数据库 '{db_name}'。")
        return
    try:
        cur = db_con.cursor()
        cur.execute(sql)
        sql_upper = sql.upper().strip()
        if sql_upper.startswith('SELECT') or sql_upper.startswith('PRAGMA') or sql_upper.startswith('EXPLAIN'):
            rows = cur.fetchall()
            columns = [desc[0] for desc in cur.description] if cur.description else []
            print(f"\n--- 查询结果 ({len(rows)} 行) ---")
            if columns:
                print(" | ".join(columns))
                print("-" * (len(" | ".join(columns))))
            for row in rows[:50]:
                print(" | ".join(str(v)[:100] for v in row))
            if len(rows) > 50:
                print(f"... 仅显示前 50 行，共 {len(rows)} 行。")
        else:
            db_con.commit()
            affected = cur.rowcount if cur.rowcount >= 0 else 0
            print(f"\n执行成功，影响了 {affected} 行。")
        logger.info("[CLI] SQL execution completed.")
    except sqlite3.Error as e:
        print(f"SQL 错误: {e}")
        logger.error(f"SQL error: {e}")

def run_db_update_cli(db_name, table_name, rowid, column, value):
    """CLI: 更新指定单元格"""
    logger.info(f"[CLI] Executing 'db update' on '{db_name}.{table_name}': rowid={rowid}, {column}={value}")
    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        print(f"\n错误: 无法打开数据库 '{db_name}'。")
        return
    try:
        rowid = int(rowid)
    except (ValueError, TypeError):
        print(f"错误: 无效的 rowid: {rowid}")
        return
    if value.lower() == 'null':
        value = None
    try:
        cur = db_con.cursor()
        cur.execute(f'SELECT COUNT(*) FROM "{table_name}" WHERE rowid = ?', (rowid,))
        if cur.fetchone()[0] == 0:
            print(f"错误: rowid={rowid} 在表 '{table_name}' 中不存在。")
            return
        sql = f'UPDATE "{table_name}" SET "{column}" = ? WHERE rowid = ?'
        cur.execute(sql, (value, rowid))
        db_con.commit()
        affected = cur.rowcount
        print(f"\n更新成功，影响了 {affected} 行。")
        logger.info(f"[CLI] Updated {affected} row(s) in '{db_name}.{table_name}'.")
    except sqlite3.Error as e:
        print(f"SQL 错误: {e}")
        logger.error(f"SQL error: {e}")

def run_db_data_cli(db_name, table_name, page=1):
    """CLI: 分页预览表数据"""
    logger.info(f"[CLI] Executing 'db data' on '{db_name}.{table_name}' page {page}")
    db_con = _get_editor_db_connection(db_name)
    if not db_con:
        print(f"\n错误: 无法打开数据库 '{db_name}'。")
        return
    page_size = 200
    try:
        offset = (page - 1) * page_size
        cur = db_con.cursor()
        cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        total_count = cur.fetchone()[0]
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        cur.execute(f'SELECT rowid AS __ark_rowid__, * FROM "{table_name}" LIMIT {page_size} OFFSET {offset}')
        rows = cur.fetchall()
        columns = [desc[0] for desc in cur.description] if cur.description else []
        print(f"\n--- 表 '{table_name}' (第 {page}/{total_pages} 页, 共 {total_count} 行) ---")
        display_cols = [c for c in columns if c != '__ark_rowid__']
        if display_cols:
            print(" | ".join(display_cols[:8]))
            print("-" * 80)
        for row in rows[:20]:
            row_dict = dict(row)
            vals = [str(row_dict.get(c, ''))[:60] for c in display_cols[:8]]
            print(" | ".join(vals))
        if len(rows) > 20:
            print(f"... 仅显示前 20 行，当前页共 {len(rows)} 行。")
        if display_cols and len(display_cols) > 8:
            print(f"注意: 仅显示前 8 列，共 {len(display_cols)} 列。")
        logger.info(f"[CLI] Displayed data preview for '{db_name}.{table_name}'.")
    except sqlite3.Error as e:
        print(f"错误: {e}")
        logger.error(f"Error: {e}")

def start_interactive_cli():
    cli = CommandLineInterface()
    cli.run()
    
if __name__ == "__main__":
    # v13.8: 跨设备访问模式初始化
    # Python 3.13 不允许在模块顶层 if 块中使用 global 关键字（如果变量已在模块级赋值过）
    # 此处直接赋值即可，因为模块顶层的 if 块与模块共享同一作用域
    # 之前缺失 global 声明，导致 REMOTE_ACCESS_ENABLED 等只在 __main__ 局部命名空间生效
    # 模块全局仍为 False，server_info API 返回 remote_access_enabled: false
    parser = argparse.ArgumentParser(
        description="QQ NT 聊天记录导出工具 - Web UI & CLI. 默认启动 Web UI.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    # --- Mode Selection ---
    group_mode = parser.add_argument_group('运行模式')
    group_mode.add_argument('--cli', action='store_true', help='启动交互式命令行界面 (CLI)，不启动Web UI。')
    group_mode.add_argument('--sqlcipher', action='store_true', help='启动时强制执行SQLCipher解密流程。')
    group_mode.add_argument('--overwrite', action='store_true', help='与 --sqlcipher 配合使用，强制覆盖已存在的解密后数据库。')
    group_mode.add_argument('--no-browser', action='store_true', help='启动Web UI，但不自动打开浏览器。')
    group_mode.add_argument('--log', action='store_true', help='启用调试模式: 在控制台显示WebSocket通信,并记录详细的调试日志到文件。')
    group_mode.add_argument('--no-audit', action='store_true', help='禁用操作审计日志（默认启用）。审计日志记录远程连接、数据库写入、导出等关键操作。')

    # --- v15.0.12: FTS 全套 CLI 启动参数 ---
    group_fts = parser.add_argument_group('FTS 全文索引 (v15.0.12+)')
    group_fts.add_argument('--fts-friend', choices=['on', 'off'],
                            help='启动时启用/禁用私聊 FTS 注入（写入 export_config.json fts_inject_friend）。')
    group_fts.add_argument('--fts-group', choices=['on', 'off'],
                            help='启动时启用/禁用群聊 FTS 注入（写入 export_config.json fts_inject_group）。')
    group_fts.add_argument('--fts-strip-on-startup', action='store_true',
                            help='启动时自动对 FTS DB 跑一次 _strip_fts5_pinyin_triggers 清理 pinyin 触发器。')
    group_fts.add_argument('--fts-search', type=str, metavar='QUERY',
                            help='启动时执行一次 FTS5 全文搜索（一次性查询后退出）。格式: --fts-search "<query>"\n'
                                 '需要同时提供 --fts-chat-type <friend|group> 和可选的 --fts-search-limit <N>。')
    group_fts.add_argument('--fts-chat-type', choices=['friend', 'group'],
                            help='配合 --fts-search 使用，指定 chat_type。')
    group_fts.add_argument('--fts-search-limit', type=int, default=50,
                            help='配合 --fts-search 使用，限制返回条数（默认 50）。')
    
    # --- Listing ---
    group_list = parser.add_argument_group('列表与信息功能 (CLI模式)')
    group_list.add_argument('--list-friends', action='store_true', help='列出所有好友并退出。')
    group_list.add_argument('--list-groups', action='store_true', help='列出所有群聊并退出。')
    group_list.add_argument('--list-schema', action='store_true', help='列出所有数据库的表和字段结构并退出。')
    group_list.add_argument('--list-fields', nargs='?', const='all', default=None,
                            help='列出所有可导出的字段并退出。可选参数: c2c, group。')


    # --- Standard Export ---
    group_export = parser.add_argument_group('标准聊天记录导出 (CLI模式)')
    group_export.add_argument('--mode', choices=['individual', 'timeline'], help='导出模式: individual(独立文件) 或 timeline(时间线合并)。')
    group_export.add_argument('--friends', type=str, help='要导出的好友UID或QQ号, 多个用逗号分隔。使用 "all" 导出全部好友。')
    group_export.add_argument('--groups', type=str, help='要导出的群聊UID或群号, 多个用逗号分隔。使用 "all" 导出全部群聊。')
    group_export.add_argument('--format', type=str, default='md', help='导出格式 (md, txt, html, json-custom, csv-custom)。默认: md。')
    group_export.add_argument('--start', type=str, help="开始时间 (格式: 'YYYY-MM-DD' 或 'YYYY-MM-DD HH:MM:SS')。")
    group_export.add_argument('--end', type=str, help="结束时间 (格式: 'YYYY-MM-DD' 或 'YYYY-MM-DD HH:MM:SS')。")
    group_export.add_argument('--custom-fields', type=str, help="自定义导出格式(json-custom, csv-custom)所需的字段, 逗号分隔。")
    group_export.add_argument('--group-dirs', action='store_true', help='为每个好友分组创建独立的导出文件夹 (仅限 individual 模式)。')


    # --- Advanced Export ---
    group_adv_export = parser.add_argument_group('高级数据导出 (CLI模式)')
    group_adv_export.add_argument('--export-extra', action='store_true', help='触发群组附加数据导出模式。需搭配 --group 和 --type 使用。')
    group_adv_export.add_argument('--group', type=str, help='[附加导出] 指定目标群聊的ID (群号或UID)。')
    group_adv_export.add_argument('--type', choices=['members','essences','notifications','bulletins'], help='[附加导出] 指定要导出的数据类型。')
    
    group_adv_export.add_argument('--export-raw', action='store_true', help='触发数据库原始数据导出模式。需搭配 --db, --table, --columns 使用。')
    group_adv_export.add_argument('--db', type=str, help='[原始导出] 目标数据库文件名 (如 nt_msg.decrypt.db)。')
    group_adv_export.add_argument('--table', type=str, help='[原始导出] 目标数据表名。')
    group_adv_export.add_argument('--columns', type=str, help='[原始导出] 要导出的列名, 逗号分隔。')
    group_adv_export.add_argument('--raw-format', default='json', choices=['json', 'csv'], help='[原始导出] 原始数据导出格式。默认: json。')
    group_adv_export.add_argument('--parse-pb', action='store_true', help='[原始导出] 尝试解析Protobuf二进制字段。')
    
    # --- Database Management ---
    group_db = parser.add_argument_group('数据库管理 (CLI模式)')
    group_db.add_argument('--db-status', action='store_true', help='显示所有数据库的状态信息并退出。')
    group_db.add_argument('--db-tables', type=str, metavar='DB_NAME', help='列出指定数据库的所有表并退出。')
    # nargs > 1 时不指定 metavar（Python 3.13 argparse 兼容：单个 metavar 字符串会被按空格 split 后重复 N 次）
    group_db.add_argument('--db-query', type=str, nargs=2, help='执行SQL查询。参数: <db_name> <sql>。')
    group_db.add_argument('--db-update', type=str, nargs=5, help='更新指定单元格的值。参数: <db_name> <table> <rowid> <column> <value>。使用 null 表示空值。')
    group_db.add_argument('--db-data', type=str, nargs='+', help='分页预览指定表的数据。参数: <db_name> <table> [page]，page 默认为1。')
    
    # --- Web Server & Common ---
    group_web = parser.add_argument_group('Web 服务器与通用配置')
    group_web.add_argument('--host', type=str, default='localhost', help='主机地址。默认: localhost。使用 0.0.0.0 监听所有网卡。')
    group_web.add_argument('--lan', action='store_true', help='[快捷] 启用局域网访问模式：相当于 --host 0.0.0.0 --remote-access。')
    group_web.add_argument('--remote-access', action='store_true', help='启用跨设备远程访问模式（需要令牌认证）。')
    group_web.add_argument('--auth-token', type=str, help='指定自定义访问令牌（默认自动生成）。')
    group_web.add_argument('--allow-origin', action='append', default=[], help='允许的CORS来源（可多次指定）。默认：允许所有。')
    group_web.add_argument('--ws_port', type=int, default=8765, help='WebSocket服务器端口。默认: 8765。')
    group_web.add_argument('--http_port', type=int, default=9060, help='HTTP服务器端口。默认: 9060。')
    group_web.add_argument('--workdir', type=str, default='.', help='数据库文件所在的工作目录。默认: 当前目录。')
    group_web.add_argument('--location', type=str, help='指定一个自定义的根导出目录，覆盖默认位置。')
    group_web.add_argument('--api-action', type=str, choices=['save', 'download', 'json'],
                           help='[v13.4+] 启动时设置 API export 模式 (覆盖 export_config.json 中的 api_export_action)。\n'
                                '  save: 保存到磁盘并返回 JSON log\n'
                                '  download: 直接下载生成的第一个文件（Content-Type 由文件后缀推断）\n'
                                '  json: 强制返回 JSON（包含 files 列表），文件仍保存到磁盘\n'
                                '  默认行为：每次请求读取 export_config.json 的 api_export_action。')
    group_web.add_argument('--log-tail', type=int, default=0,
                           help='[v13.4+] 启动后自动打印最近 N 行日志（0 表示不打印，最大 1000）。仅当 --log 启用时生效。')


    args = parser.parse_args()
    global_args = args
    LOG_TO_CONSOLE = args.log
    # 记录服务器启动时间（用于 /api?command=ping 的 uptime 计算）
    # 注意：此块在模块顶层执行（非 main() 函数内），直接赋值模块全局变量
    _SERVER_START_TIME = time.time()
    
    # 跨设备访问模式初始化
    if args.lan:
        args.host = '0.0.0.0'
        args.remote_access = True
    if args.remote_access:
        REMOTE_ACCESS_ENABLED = True
        ACCESS_TOKEN = args.auth_token if args.auth_token else generate_access_token()
        ALLOWED_ORIGINS = args.allow_origin or []
        # 尝试自动获取局域网IP
        if args.host in ('0.0.0.0', ''):
            LAN_IPS = _get_lan_ips()
        logger.info(f"远程访问模式已启用。Token: {ACCESS_TOKEN[:8]}***, LAN IPs: {LAN_IPS}")
    else:
        # 本地模式下，仍允许 host=0.0.0.0 但不启用 token
        if args.host in ('0.0.0.0', ''):
            LAN_IPS = _get_lan_ips()
    
    workdir_to_use = args.workdir
    if getattr(sys, 'frozen', False) and args.workdir == '.':
        workdir_to_use = os.path.dirname(sys.executable)
    
    # 尽可能早地设置日志记录器
    setup_logging(args.log, enable_audit=not args.no_audit)
    # 抑制 websockets 库的 handshake 错误日志（非 WebSocket 客户端连接导致）
    for name in ('websockets', 'websockets.server', 'websockets.asyncio.server'):
        ws_logger = logging.getLogger(name)
        ws_logger.setLevel(logging.CRITICAL)
        ws_logger.addHandler(logging.NullHandler())

    # --- v13.4+ 新增：--api-action / --log-tail 启动参数生效 ---
    # --api-action: 启动时强制设置 API export 模式
    if getattr(args, 'api_action', None):
        try:
            cfg = CONFIG_MGR.load_config() if CONFIG_MGR else None
            if cfg is None:
                # 还没初始化 CONFIG_MGR（极少见，命令行早期流程），跳过
                print(f"[启动参数] --api-action={args.api_action}：CONFIG_MGR 未初始化，将在 main() 中再应用。")
            else:
                old = cfg.get('api_export_action', 'save')
                cfg['api_export_action'] = args.api_action
                CONFIG_MGR.save_config()
                print(f"[启动参数] --api-action 已设置 api_export_action: {old!r} -> {args.api_action!r}")
                logger.info(f"[启动参数] --api-action={args.api_action}")
        except Exception as e:
            print(f"[启动参数] --api-action 应用失败: {e}")
    # --log-tail: 启动后自动打印最近 N 行日志
    if getattr(args, 'log_tail', None) and args.log_tail > 0:
        try:
            import collections as _col
            n = max(1, min(args.log_tail, 1000))
            log_dir = os.path.join(args.workdir, 'log')
            if not os.path.exists(log_dir):
                print(f"[--log-tail] 日志目录不存在: {log_dir}")
            else:
                files = sorted(
                    [f for f in os.listdir(log_dir) if os.path.isfile(os.path.join(log_dir, f))],
                    key=lambda f: os.path.getmtime(os.path.join(log_dir, f)),
                    reverse=True
                )
                if not files:
                    print(f"[--log-tail] 日志目录为空: {log_dir}")
                else:
                    latest = files[0]
                    fpath = os.path.join(log_dir, latest)
                    with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
                        lines = _col.deque(f, maxlen=n)
                    print(f"\n=== [{latest}] 最后 {len(lines)} 行 ===")
                    print(''.join(lines), end='')
                    print("=== END ===\n")
        except Exception as e:
            print(f"[--log-tail] 失败: {e}")

    action_args = [
        args.cli, args.list_friends, args.list_groups, args.list_schema, 
        args.list_fields, args.mode, args.export_extra, args.export_raw,
        args.db_status, args.db_tables, args.db_query, args.db_update, args.db_data
    ]
    is_direct_action = any(arg for arg in action_args if arg is not None and arg is not False)

    # --- 解密流程处理 ---
    decryption_ok = True
    # 模式1: 使用 --sqlcipher 参数强制解密
    if args.sqlcipher:
        print("\n--> 已通过参数 --sqlcipher 启动解密流程。")
        logger.info("Decryption flow started via --sqlcipher flag.")
        if not perform_decryption(workdir_to_use, force_overwrite=args.overwrite):
            print("\n数据库解密流程失败。")
            logger.error("Decryption flow failed.")
            decryption_ok = False
        else:
            print("\n解密流程完成。")
            logger.info("Decryption flow completed.")
    # 模式2: 无任何操作参数（双击启动），进入交互式选择
    elif not is_direct_action:
        if not manage_decryption_on_startup(workdir_to_use):
            decryption_ok = False

    if not decryption_ok:
        input("按回车键退出...")
        sys.exit(1)

    # --- 环境设置与主程序启动 ---
    if not setup_environment(workdir_to_use, args.log):
        input("环境初始化失败, 按回车键退出...")
        sys.exit(1)

    # === v15.0.12: FTS 启动参数处理 (必须在 setup_environment 之后，CONFIG_MGR/DB_CONNECTIONS 已初始化) ===
    if args.fts_friend is not None or args.fts_group is not None or args.fts_strip_on_startup or args.fts_search:
        _handle_fts_startup_args(args)

    # 根据参数执行相应操作
    if not is_direct_action:
        # 默认启动Web UI
        if args.location:
            OUTPUT_DIR = os.path.abspath(os.path.normpath(args.location))
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            print(f"导出目录已指定为: {OUTPUT_DIR}")
            logger.info(f"导出目录已指定为: {OUTPUT_DIR}")
        try:
            if is_port_in_use(args.ws_port, args.host) or is_port_in_use(args.http_port, args.host):
                 msg = f"\n错误: 端口 {args.ws_port} 或 {args.http_port} 已被占用。"
                 print(msg); logger.critical(msg.strip())
                 input("按回车键退出...")
            else: asyncio.run(main_server(args.host, args.ws_port, args.http_port, args.no_browser))
        except KeyboardInterrupt:
            msg = "\n服务器正在关闭..."
            print(msg); logger.info(msg.strip())
        except OSError as e:
            if e.errno in (10048, 98):
                msg = f"\n错误: 端口 {args.ws_port} 或 {args.http_port} 已被占用。"
                print(msg); logger.critical(msg.strip())
                input("按回车键退出...")
            else: raise
    else:
        # 执行CLI指定的直接操作
        if args.location:
            OUTPUT_DIR = os.path.abspath(os.path.normpath(args.location))
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            print(f"导出目录已指定为: {OUTPUT_DIR}")
            logger.info(f"导出目录已指定为: {OUTPUT_DIR}")

        if args.list_friends: run_list_friends()
        elif args.list_groups: run_list_groups()
        elif args.list_schema: run_list_db_schema()
        elif args.list_fields is not None: run_list_fields([args.list_fields])
        elif args.mode: run_direct_export_cli(args)
        elif args.export_extra:
            if not all([args.group, args.type]):
                print("错误: --export-extra 必须与 --group 和 --type 参数一同使用。"); sys.exit(1)
            ns = argparse.Namespace(group=args.group, type=args.type, location=args.location)
            run_export_group_extra_cli(ns)
        elif args.export_raw:
            if not all([args.db, args.table, args.columns]):
                print("错误: --export-raw 必须与 --db, --table, --columns 参数一同使用。"); sys.exit(1)
            ns = argparse.Namespace(db=args.db, table=args.table, columns=args.columns, raw_format=args.raw_format, parse_pb=args.parse_pb, location=args.location)
            run_raw_export_cli(ns)
        elif args.cli: start_interactive_cli()
        elif args.db_status: run_db_status_cli()
        elif args.db_tables: run_db_tables_cli(args.db_tables)
        elif args.db_query: run_db_query_cli(args.db_query[0], args.db_query[1])
        elif args.db_update: run_db_update_cli(args.db_update[0], args.db_update[1], args.db_update[2], args.db_update[3], args.db_update[4])
        elif args.db_data:
            db_name = args.db_data[0]
            table_name = args.db_data[1]
            page = int(args.db_data[2]) if len(args.db_data) > 2 else 1
            run_db_data_cli(db_name, table_name, page)
    
    for con in DB_CONNECTIONS.values():
        if con: con.close()
    msg = "数据库连接已关闭。程序退出。"
    print(msg); logger.info(msg)
    print(msg); logger.info(msg)
