# 局域网与远程访问 / LAN and Remote Access

[**中文**](#中文) | [English](#english)

---

## 中文

默认情况下 ARK-1 只监听 localhost，其他设备无法访问。需要手机、平板或另一台电脑访问时，使用局域网模式。

### 启动

    python server.py --lan

等价于：

    python server.py --host 0.0.0.0 --remote-access

也可以手动指定 Token：

    python server.py --host 0.0.0.0 --remote-access --auth-token 你的固定Token

启动后打开 /server-info 页面，可以看到：

- 本机访问地址
- 局域网 IP 与端口
- 带 Token 的访问链接
- 当前连接状态

### 端口

| 端口 | 用途 |
|---|---|
| 9060 | HTTP / Web UI / API |
| 8765 | WebSocket（预览、导出进度、VISION） |

端口被占用时可以用 --http_port / --ws_port 修改：

    python server.py --lan --http_port 9600 --ws_port 9765

### Token 认证

远程访问模式要求 Token。浏览器访问带 Token 的链接后，前端会把 Token 保存在 localStorage；也可以在 URL 里带 token=... 参数。

命令行访问示例：

    curl -H "Authorization: Bearer 你的Token" "http://192.168.1.10:9060/api?command=system_info"

修改 Token 后，旧页面需要重新从 /server-info 获取新链接，或清除 localStorage。

### 防火墙

Windows 首次启动可能弹出防火墙提示，需要允许专用网络访问。也可以手动放行：

    netsh advfirewall firewall add rule name="ARK-1 HTTP" dir=in action=allow protocol=TCP localport=9060
    netsh advfirewall firewall add rule name="ARK-1 WS" dir=in action=allow protocol=TCP localport=8765

只允许专用网络，不要对公用网络开放。

### 远程模式下不可用的页面

/vision 与 /api/vision/stream 仅允许本机访问；远程访问会返回 403 LOCAL_ONLY。这是刻意设计，避免把实时事件流暴露给其他设备。

### 安全边界

- 远程访问默认关闭；只有显式加 --lan / --remote-access 才开放。
- Token 是唯一认证手段，泄露后任何人都能访问你的聊天数据。
- 程序本身不提供 HTTPS；不要直接暴露到公网。
- 如果确实需要公网访问，请放在 HTTPS 反向代理（如 Caddy / Nginx）后面，并加额外认证。
- 不要在公共 Wi-Fi 下开启局域网模式。
- 使用完毕后关闭程序，或改回默认的 localhost 模式。

### 常见问题

**手机打不开**

1. 确认电脑和手机在同一局域网。
2. 确认用 --lan 启动。
3. 检查防火墙是否放行 9060/8765。
4. 使用 /server-info 里的 IP，而不是 localhost。

**提示 401 / auth_error**

Token 不正确或已过期。重新打开 /server-info 的带 Token 链接，或清除浏览器 localStorage 后重试。

**能打开页面但预览不动**

WebSocket 8765 可能被防火墙拦截，或 --ws_port 与前端配置不一致。

---

## English

By default ARK-1 only listens on localhost. Use LAN mode to access it from a phone, tablet or another computer.

### Start

    python server.py --lan

Equivalent to:

    python server.py --host 0.0.0.0 --remote-access

Or set a fixed token:

    python server.py --host 0.0.0.0 --remote-access --auth-token your-token

Open /server-info to see:

- Local URL
- LAN IP and ports
- Tokenized URL
- Connection state

### Ports

| Port | Purpose |
|---|---|
| 9060 | HTTP / Web UI / API |
| 8765 | WebSocket (preview, export progress, VISION) |

If a port is taken, change it:

    python server.py --lan --http_port 9600 --ws_port 9765

### Token authentication

Remote mode requires a token. After opening the tokenized URL, the frontend stores it in localStorage; it can also be passed as token=... in the URL.

Command-line example:

    curl -H "Authorization: Bearer your-token" "http://192.168.1.10:9060/api?command=system_info"

After changing the token, reload the link from /server-info or clear localStorage.

### Firewall

Windows may prompt on first start; allow private networks. Or add rules manually:

    netsh advfirewall firewall add rule name="ARK-1 HTTP" dir=in action=allow protocol=TCP localport=9060
    netsh advfirewall firewall add rule name="ARK-1 WS" dir=in action=allow protocol=TCP localport=8765

Allow private networks only, never public networks.

### Pages unavailable remotely

/vision and /api/vision/stream are local-only; remote access returns 403 LOCAL_ONLY. This is intentional to avoid exposing the live event stream.

### Security boundaries

- Remote access is off by default; only --lan / --remote-access opens it.
- The token is the only authentication factor; anyone with it can read your chats.
- The program does not provide HTTPS; never expose it directly to the internet.
- For internet access, put it behind an HTTPS reverse proxy (Caddy / Nginx) with additional authentication.
- Do not enable LAN mode on public Wi-Fi.
- Stop the program when done, or return to localhost mode.

### Troubleshooting

**Phone cannot connect**

1. Make sure both devices are on the same LAN.
2. Start with --lan.
3. Allow 9060/8765 in the firewall.
4. Use the IP from /server-info, not localhost.

**401 / auth_error**

The token is wrong or stale. Reopen the tokenized URL from /server-info, or clear localStorage.

**Page loads but preview does not update**

WebSocket 8765 may be blocked, or --ws_port does not match the frontend config.
