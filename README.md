<div align="center">

# 🤖 Bot-hosting Auto Renew

**Automated free-plan renewal with GitHub Actions**

[![GitHub Actions](https://img.shields.io/badge/GitHub-Actions-2088FF?style=for-the-badge&logo=github-actions&logoColor=white)](https://github.com/features/actions)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Xray](https://img.shields.io/badge/Proxy-Xray-16A085?style=for-the-badge)](https://github.com/XTLS/Xray-core)

*Keep your Bot-hosting service renewal workflow organized and automated.*

</div>

---

## ✨ Features

- 🤖 Automated sign-in and renewal checks using GitHub Actions.
- 🛡️ Cloudflare Turnstile detection and browser interaction. Verification is controlled by Cloudflare and is not guaranteed.
- 🌐 Optional Xray proxy support for multiple configured nodes.
- 🔎 Xray configuration validation and real outbound HTTPS connectivity checks.
- 🔁 Node failover handling for retryable browser/proxy outcomes. A new connection does not guarantee that a website verification challenge will be accepted.
- 📬 Optional Telegram notifications with masked account details and Tehran-local timestamps.
- ⏰ Daily scheduled execution and manual workflow dispatch.
- 🧾 Diagnostic artifacts and workflow history retained for seven days.

## 🔐 GitHub Secrets

Open **Settings → Secrets and variables → Actions** and add:

| Secret | Status | Description |
| :--- | :---: | :--- |
| `ACCOUNTS` | Optional | Multiple users, one `email|password` per line. Takes priority over `EMAIL` + `PASSWORD`. |
| `EMAIL` | Required* | Email address used to sign in to Bot-hosting. |
| `PASSWORD` | Required | Password for your account. |
| `NODE_LINK` | Optional | One or more supported proxy links. Put each complete link on a separate line. |
| `TG_BOT_TOKEN` | Optional | Telegram bot token for notifications. |
| `TG_CHAT_ID` | Optional | Telegram user or group ID that receives notifications. |

Both Telegram secrets must be configured to enable notifications.

\* Required only when `ACCOUNTS` is not set.

## 👥 Multiple Users, One Sticky Node Each

Add an `ACCOUNTS` secret with one user per line:

```text
first@example.com|password1
second@example.com|password2
```

- Only the first `|` separates the login from the password, so passwords may contain `|` or `:`. A JSON list such as `[{"email": "a@example.com", "password": "..."}]` is also accepted.
- If `ACCOUNTS` is set it takes priority; otherwise the single `EMAIL` + `PASSWORD` secrets keep working as before.
- Users are processed strictly one at a time, each in a fresh browser. If one user fails, the run continues with the next user.
- **Each user gets a different node.** Initially nodes are assigned in order: user 1 → node 1, user 2 → node 2, and so on (wrapping around if there are more users than nodes).
- **The successful node is remembered between daily runs** (in the GitHub Actions cache, keyed by a hash of the login and a fingerprint of the node link, never the credentials themselves). Tomorrow the same user starts on the same node, even if you reorder `NODE_LINK`.
- The node only changes when Turnstile (or the node itself) fails for that user; then that user retries on the next node, and the node that finally succeeds becomes the remembered one. A node another user already used in the same run is avoided while an unused node remains.
- One grouped Telegram summary reports every user with a masked login, the outcome and the node used.

## 🌍 Xray Proxy Configuration

The `NODE_LINK` secret accepts complete links using:

- `vless://`
- `vmess://`
- `trojan://`
- `socks5://`

You can provide multiple links, one per line. The workflow checks nodes in order and selects the first one that passes:

1. 🧩 Link parsing and Xray configuration validation.
2. 🚀 Xray startup and local proxy-port checks.
3. 🔗 A real outbound HTTPS connectivity test.

Invalid or unreachable nodes are skipped. If no configured node passes these checks, renewal continues with a direct connection.

> **Important:** A successful HTTPS connectivity test confirms that the proxy can reach the internet. It does not test or guarantee acceptance by Cloudflare Turnstile.

### ⚙️ Xray Details

- Xray is downloaded from the latest release of [`patterniha/Xray-core`](https://github.com/patterniha/Xray-core).
- The downloaded archive is checked against its SHA-256 checksum.
- Supported transports include TCP, WebSocket, gRPC, HTTPUpgrade and XHTTP, when compatible parameters are present in the share link.
- TLS and REALITY settings are parsed from the supplied link and validated by Xray.

**Local proxy endpoints**

| Type | Address |
| :--- | :--- |
| HTTP | `127.0.0.1:1081` |
| SOCKS | `127.0.0.1:1080` |

## 🚀 Setup

1. Fork this repository and enable workflows from the **Actions** tab.
2. Add the required secrets under **Settings → Secrets and variables → Actions**.
3. Review the schedule in [`.github/workflows/renew.yml`](.github/workflows/renew.yml).
4. Start the workflow manually from **Actions → Auto Renew Bot-hosting → Run workflow** to verify your setup.

## ⏰ Schedule & Retention

- 🕖 Daily schedule: **19:07 Asia/Tehran** (`37 15 * * *` UTC).
- ▶️ Manual runs are available through GitHub Actions.
- 🧾 Diagnostic artifacts are retained for **7 days**.
- 🧹 Workflow run history older than **7 days** is automatically cleaned up.

GitHub may delay scheduled workflows, so the run is not guaranteed to start at the exact scheduled minute.

## 📁 Project Structure

| File | Purpose |
| :--- | :--- |
| `app.py` | Browser automation, sign-in, Turnstile interaction and renewal workflow. |
| `xray_proxy.py` | Xray download, checksum verification, node validation, connectivity checks and proxy lifecycle. |
| `.github/workflows/renew.yml` | Schedule, dependencies, Xray setup, diagnostics, retention and cleanup. |

## ⚠️ Disclaimer

This project is provided for educational and personal automation purposes. Use it responsibly and comply with the service provider's terms and all applicable laws. The project does not guarantee uninterrupted service availability or successful website verification.

---

<div align="center">

**Made with ❤️ for a simpler renewal workflow**

</div>
