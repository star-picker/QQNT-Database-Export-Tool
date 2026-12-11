# Security Policy

[简体中文](SECURITY.md) | **English**

## Supported Versions

| Version | Supported |
|---|---|
| 1.1.x | ✅ Security updates |
| 1.0.x | ⚠️ Critical fixes only |
| < 1.0 | ❌ |

## Reporting a Vulnerability

**Do not report security issues in public issues.**

Use GitHub private vulnerability reporting:

<https://github.com/star-picker/QQNT-Database-Export-Tool/security/advisories/new>

Please include:

- Affected version (release tag, or `SERVER_VERSION` in `server.py`)
- OS and Python version
- Reproduction steps and a minimal sample (**never attach real databases or keys**)
- Impact (read/write, auth bypass, XSS, path traversal, ...)
- Relevant logs (sanitized)

## Response Timeline

| Stage | Target |
|---|---|
| Acknowledgement | Within 72 hours |
| Initial assessment | Within 7 days |
| Fix and disclosure | Coordinated based on severity; advisory after the fix |

Please do not disclose details before a fix is released. We will credit reporters in the advisory if desired.

## Scope

ARK-1 reads local chat databases and exposes HTTP/WebSocket services when `--lan` / `--remote-access` is enabled. In scope:

- Malicious database files causing code execution, path traversal or arbitrary file access
- Auth bypass, token leakage, CSRF/DNS rebinding in remote mode
- XSS in the web UI or exported HTML
- Path traversal in file browsing/export
- Known high-severity vulnerabilities in dependencies

Out of scope:

- Attacks requiring physical access or an already-compromised OS
- Vulnerabilities in the QQ client itself
- Legal disputes about database decryption itself
- Privacy issues that require real user data to reproduce

## Recommendations

- Never commit `decrypt.config`, `*.db`, `log/` or `output/`, and never upload them publicly.
- Use remote access only on trusted LANs and rotate the token regularly.
- Use official releases or build from this repository; do not run unknown executables.
