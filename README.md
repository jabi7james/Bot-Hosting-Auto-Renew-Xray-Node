<div align="center">

# 🤖 Bot-hosting Auto Renew

**Automated free-plan renewal with GitHub Actions**

[![English](https://img.shields.io/badge/🇬🇧_English-Read-2563EB?style=for-the-badge)](#english-version)
[![Persian](https://img.shields.io/badge/🇮🇷_Persian-Read-16A34A?style=for-the-badge)](#persian-version)
[![GitHub Actions](https://img.shields.io/badge/GitHub-Actions-2088FF?style=flat-square&logo=github-actions&logoColor=white)](https://github.com/features/actions)

</div>

<a id="english-version"></a>
## 🇬🇧 English

## 🚀 Bot-hosting Auto Renewal

This is an automated script based on GitHub Actions that periodically logs in and automatically renews the [Bot-hosting](https://bot-hosting.net) service.

> 🛡️ **Cloudflare CAPTCHA protection is enabled for the renewal process on this service.**
>
> GitHub Actions servers may encounter difficulties passing the verification step because their IP addresses are widely known. For a more reliable verification process, it is recommended to use a **WS TLS configuration** in the GitHub Actions Secret named `NODE_LINK`.
>
> 💡 **This configuration is optional.**

### 🔐 Secrets Configuration

| Secret Name | Required | Description |
|-------------|----------|-------------|
| EMAIL | ✅ Yes | Email address used for login and notifications. Required. |
| PASSWORD | ✅ Yes | Login password. Required; set it from the avatar in the top-right corner of the dashboard. |
| NODE_LINK | ❌ No | Optional Xray proxy link: vless://, vmess://, trojan:// or socks5:// |
| TG_BOT_TOKEN | ❌ No | Telegram Bot Token (used to send notifications) |
| TG_CHAT_ID | ❌ No | Telegram Chat ID (user or group ID that receives notifications) |

━━━━━━━━━━━━━━━━━━━━━━

## ⚙️ Deployment Steps
1. Fork this project and enable workflows in the Actions menu.
2. Go to `Settings` ➡ `Secrets and variables` ➡ `Actions` and add the required secrets listed above.
3. Go to the Actions menu and manually run the workflow once. Adjust the cron schedule in [renew.yml](.github/workflows/renew.yml) according to your service's expiration date.

## 📝 Notes
* All required variables must be configured.
* `NODE_LINK` supports VLESS, VMess, Trojan and SOCKS5 links through Xray. VLESS/VMess/Trojan links support TCP, WebSocket, gRPC, HTTPUpgrade and XHTTP transports where supported by the link format; TLS and REALITY settings are validated by Xray.
* Automatic renewal does not mean unlimited abuse of the free service. Using multiple accounts is not recommended.
* Cron execution times are not guaranteed to be exact. Adjust the schedule according to the actual expiration time. You can also pause and re-enable Actions in the repository settings.

## ⚠️ Disclaimer
* This program is for learning and informational purposes only and is not intended for profit. If you redistribute it, you must credit the source.
* When using this program, you must comply with the laws and regulations of the country where the deployment server is located and the user's country. The program author is not responsible for any improper use.

---

<a id="persian-version"></a>
## 🇮🇷 Persian

### 🚀 تمدید خودکار Bot-hosting

این پروژه یک اسکریپت خودکار مبتنی بر GitHub Actions است که در بازه‌های زمانی مشخص وارد حساب کاربری شده و سرویس [Bot-hosting](https://bot-hosting.net) را به‌صورت خودکار تمدید می‌کند.

> 🛡️ **محافظت (کپچا) Cloudflare برای فرایند Renew در این سرویس فعال است.**
>
> ممکن است سرورهای GitHub Actions به دلیل شناخته‌شده بودن IPهایشان، در عبور از مرحله تأیید با مشکل مواجه شوند. پیشنهاد می‌شود برای عبور مطمئن‌تر از این مرحله، از یک کانفیگ **WS TLS** در بخش Secrets با نام `NODE_LINK` استفاده کنید.
>
> 💡 **البته تنظیم این بخش اختیاری است.**

### 🔐 تنظیم Secrets

| نام Secret | الزامی | توضیحات |
|-------------|----------|-------------|
| EMAIL | ✅ بله | آدرس ایمیلی که برای ورود و دریافت اعلان‌ها استفاده می‌شود. وارد کردن آن الزامی است. |
| PASSWORD | ✅ بله | رمز عبور ورود به حساب. وارد کردن آن الزامی است؛ می‌توانید آن را از بخش آواتار در گوشه بالا سمت راست داشبورد تنظیم کنید. |
| NODE_LINK | ❌ خیر | لینک پراکسی Xray؛ فقط vless:// ، vmess:// ، trojan:// یا socks5:// |
| TG_BOT_TOKEN | ❌ خیر | توکن ربات تلگرام برای ارسال اعلان‌ها |
| TG_CHAT_ID | ❌ خیر | شناسه چت تلگرام؛ شناسه کاربر یا گروهی که اعلان‌ها را دریافت می‌کند |

━━━━━━━━━━━━━━━━━━━━━━

## ⚙️ مراحل راه‌اندازی

1. از این پروژه Fork بگیرید و Workflowها را از منوی Actions فعال کنید.
2. به مسیر `Settings` ➡ `Secrets and variables` ➡ `Actions` بروید و Secretهای موردنیاز فهرست‌شده در بالا را اضافه کنید.
3. به منوی Actions بروید و Workflow را یک بار به‌صورت دستی اجرا کنید. زمان‌بندی cron را در فایل [renew.yml](.github/workflows/renew.yml) متناسب با تاریخ انقضای سرویس خود تنظیم کنید.

## 📝 نکات

* تمام متغیرهای الزامی باید تنظیم شده باشند.
* `NODE_LINK` از طریق Xray از لینک‌های VLESS، VMess، Trojan و SOCKS5 پشتیبانی می‌کند. برای VLESS/VMess/Trojan، ترنسپورت‌های TCP، WebSocket، gRPC، HTTPUpgrade و XHTTP (در صورت پشتیبانی لینک) قابل استفاده‌اند؛ تنظیمات TLS و REALITY توسط Xray اعتبارسنجی می‌شوند.
* تمدید خودکار به معنی مجاز بودن استفاده نامحدود یا سوءاستفاده از سرویس رایگان نیست. استفاده از چندین حساب کاربری توصیه نمی‌شود.
* زمان اجرای cron تضمین‌شده و کاملاً دقیق نیست. زمان‌بندی را بر اساس زمان واقعی انقضای سرویس تنظیم کنید. همچنین می‌توانید Actions را از تنظیمات مخزن متوقف کرده و دوباره فعال کنید.

## ⚠️ سلب مسئولیت

* این برنامه صرفاً با اهداف آموزشی و اطلاع‌رسانی ارائه شده و برای کسب درآمد طراحی نشده است. در صورت بازنشر آن، باید به منبع اصلی اشاره کنید.
* هنگام استفاده از این برنامه، باید قوانین و مقررات کشور محل استقرار سرور و کشور محل استفاده کاربر را رعایت کنید. نویسنده برنامه مسئولیتی در قبال استفاده نادرست از آن ندارد.
