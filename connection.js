// ARK-1 跨设备连接配置
// Copyright (C) 2025-2026 star-picker
// SPDX-License-Identifier: AGPL-3.0-or-later
// 优先级：URL 参数 > localStorage > 默认 localhost
(function() {
    function getParam(name) {
        const url = new URL(window.location.href);
        return url.searchParams.get(name);
    }
    function getStorage(key) {
        try { return localStorage.getItem(key); } catch (e) { return null; }
    }
    function setStorage(key, value) {
        try { localStorage.setItem(key, value); } catch (e) {}
    }
    function clearStorage() {
        try {
            localStorage.removeItem('ark1_server_host');
            localStorage.removeItem('ark1_auth_token');
            localStorage.removeItem('ark1_http_port');
        } catch (e) {}
    }

    // 如果 URL 带 ?reset=1，清除旧的 localStorage 配置
    if (getParam('reset') === '1') {
        clearStorage();
        console.log('[ARK1] 已重置连接配置');
    }

    // 服务器地址（host:port）
    // 优先级：URL 参数 > 当前访问 host（如果不是 localhost）> localStorage > 默认 localhost
    // 注意：当用户通过 localhost/127.0.0.1 访问时，必须忽略 localStorage 中可能存在的
    //      远程访问残留配置（如 LAN IP），否则会导致"未连接"故障
    const savedHost = getStorage('ark1_server_host');
    const paramHost = getParam('server');
    const currentHostname = window.location.hostname || '';
    const isLocalAccess = currentHostname === 'localhost' ||
                          currentHostname === '127.0.0.1' ||
                          currentHostname === '' ||
                          currentHostname === '::1';
    let serverHost;
    if (paramHost) {
        // URL 参数最高优先
        serverHost = paramHost;
    } else if (isLocalAccess) {
        // 本机访问：直接用 localhost 端口 8765，忽略 localStorage 脏数据
        serverHost = 'localhost:8765';
    } else if (savedHost) {
        // 远程访问：可用 localStorage（保留用户偏好）
        serverHost = savedHost;
    } else {
        // 远程访问但 localStorage 为空：用当前 host（这样用户用 IP 远程访问能连上）
        serverHost = currentHostname + ':8765';
    }

    // 访问令牌
    const savedToken = getStorage('ark1_auth_token');
    const paramToken = getParam('token');
    const authToken = paramToken || savedToken || '';

    // HTTP base（用于 API 请求）
    let httpBase = getStorage('ark1_http_base') || '';
    if (paramHost) {
        // 从 ?server= 中解析 HTTP 端口（默认 http 9060）
        const parts = serverHost.split(':');
        const httpHost = parts[0];
        const httpPort = getParam('http_port') || getStorage('ark1_http_port') || '9060';
        httpBase = `http://${httpHost}:${httpPort}`;
    } else if (window.location.protocol === 'http:' || window.location.protocol === 'https:') {
        // 当前页面是从服务器加载的，使用同源
        httpBase = window.location.protocol + '//' + window.location.host;
    } else {
        httpBase = 'http://localhost:9060';
    }

    // WebSocket URL
    const wsProtocol = httpBase.startsWith('https') ? 'wss' : 'ws';
    const wsURL = `${wsProtocol}://${serverHost}`;

    // 当前是否已失效（被 auth_error 标记过）
    let authFailed = false;

    // 暴露到全局
    window.ARK1_CONFIG = {
        serverHost,
        authToken,
        httpBase,
        wsURL,
        setServer: function(host, token, httpPort) {
            setStorage('ark1_server_host', host);
            if (token) setStorage('ark1_auth_token', token);
            if (httpPort) setStorage('ark1_http_port', httpPort);
        },
        clearServer: function() {
            clearStorage();
            authFailed = true;
        },
        isAuthFailed: function() { return authFailed; },
        // 在页面顶部显示 token 失效横幅（重置后清除）
        showAuthErrorBanner: function(message) {
            if (document.getElementById('ark-auth-error-banner')) return;
            const banner = document.createElement('div');
            banner.id = 'ark-auth-error-banner';
            banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:10000;padding:14px 20px;background:#dc3545;color:#fff;font-family:"Microsoft YaHei",sans-serif;font-size:14px;text-align:center;box-shadow:0 2px 8px rgba(0,0,0,0.3);line-height:1.6;';
            // 同时保存 token 到一个安全位置，用户复制后可以查
            banner.innerHTML = `
                <div style="font-weight:bold;font-size:15px;margin-bottom:6px;">❌ 认证失败</div>
                <div style="font-size:12px;margin-bottom:8px;opacity:0.95;">${message || '访问令牌已过期或不匹配'}</div>
                <div style="font-size:12px;margin-bottom:10px;opacity:0.9;">可能原因：服务器已重启、token 已变更、或手机缓存了旧 token。请返回服务器重新扫码获取最新 token。</div>
                <a href="/server-info" style="display:inline-block;padding:8px 18px;background:#fff;color:#dc3545;text-decoration:none;border-radius:4px;font-weight:bold;margin-right:8px;">前往连接信息页重新扫码</a>
                <a href="javascript:void(0)" onclick="if(window.ARK1_CONFIG){window.ARK1_CONFIG.clearServer();location.href=location.pathname+'?reset=1';}" style="display:inline-block;padding:8px 18px;background:rgba(255,255,255,0.2);color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;border:1px solid rgba(255,255,255,0.5);">清除缓存重试</a>
            `;
            document.body.insertBefore(banner, document.body.firstChild);
        }
    };

    console.log('[ARK1 Config]', window.ARK1_CONFIG);
})();
