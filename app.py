#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, sys, time, random, requests, subprocess, ctypes, json, pathlib
from datetime import datetime
from zoneinfo import ZoneInfo
from seleniumbase import SB

try:
    import xray_proxy
except ImportError:
    xray_proxy = None

# Environment variable configuration (values can be entered in quotation marks directly in a private repository)
EMAIL         = os.environ.get("EMAIL") or ""           # Email is required for login and notifications
PASSWORD      = os.environ.get("PASSWORD") or ""        # Primary password login method; required
TG_CHAT_ID    = os.environ.get("TG_CHAT_ID") or ""      # Telegram chat ID; leave blank to disable notifications. Must be set with the bot token
TG_BOT_TOKEN  = os.environ.get("TG_BOT_TOKEN") or ""    # TG bot token 

BASE_URL = "https://bot-hosting.net"

DEFER_TELEGRAM = False  # main() sends one grouped summary instead

# Send Telegram notification
def send_telegram_message(message: str):
    if DEFER_TELEGRAM:
        return
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("⚠️ Telegram is not configured; skipping notification")
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message}, timeout=10)
        print("✅ Telegram notification sent")
    except Exception as e:
        print(f"❌ Failed to send Telegram notification: {e}")

# Notification format
def format_notification(status: str, extra: str = "", error: str = "", expiry_date: str = "") -> str:
    now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y-%m-%d %H:%M:%S")
    if '@' in EMAIL:
        name, domain = EMAIL.split('@', 1)
        if len(name) > 4:
            masked_email = f"{name[:2]}****{name[-2:]}@{domain}"
        else:
            masked_email = f"{name}@{domain}"
    else:
        masked_email = EMAIL[:2] + '****' 
    
    lines = [
        "🇫🇮 Bot-hosting Renewal Notification",
        "",
        f"{status}",
        f"👤 Login account: {masked_email}",
    ]
    if expiry_date:
        lines.append(f"📅 Expiration date: {expiry_date}")
    if extra:
        lines.append(extra)
    if error:
        lines.append(f"⚠️ Error: {error}")
    lines.append(f"⏱️ Login time: {now}")
    return "\n".join(lines)


# ---------- Multiple users with a sticky node per user ----------
import hashlib as _hashlib

NODE_STATE_FILE = os.environ.get("NODE_STATE_FILE", ".node-state.json")

def parse_accounts(raw, fallback_id="", fallback_password=""):
    """Parse the ACCOUNTS secret: one ``email|password`` per line.

    A JSON list of {"email": ..., "password": ...} objects is also
    accepted. Only the first ``|`` separates login from password, so
    passwords may contain ``|`` or ``:``. Without ACCOUNTS, the single
    fallback login/password secrets are used. Duplicate logins are
    dropped, keeping the first.
    """
    raw = (raw or "").strip()
    accounts = []
    if raw:
        if raw.startswith("["):
            try:
                entries = json.loads(raw)
            except Exception:
                raise ValueError("ACCOUNTS is not valid JSON") from None
            if not isinstance(entries, list):
                raise ValueError("ACCOUNTS JSON must be a list")
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("each ACCOUNTS JSON entry must be an object")
                login = str(entry.get("email") or entry.get("username") or "").strip()
                password = str(entry.get("password") or "")
                if not login or not password:
                    raise ValueError("each ACCOUNTS JSON entry needs email and password")
                accounts.append((login, password))
        else:
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "|" not in line:
                    raise ValueError("each ACCOUNTS line must look like email|password")
                login, password = line.split("|", 1)
                login, password = login.strip(), password.strip()
                if not login or not password:
                    raise ValueError("each ACCOUNTS line must look like email|password")
                accounts.append((login, password))
    elif fallback_id and fallback_password:
        accounts = [(fallback_id.strip(), fallback_password)]
    seen, unique = set(), []
    for login, password in accounts:
        key = login.lower()
        if key not in seen:
            seen.add(key)
            unique.append((login, password))
    return unique

def mask_login(login):
    if "@" in login:
        name, domain = login.split("@", 1)
        if len(name) > 4:
            return f"{name[:2]}****{name[-2:]}@{domain}"
        return f"{name}@{domain}"
    return login[:2] + "****"

def _state_key(login):
    return _hashlib.sha256(login.strip().lower().encode()).hexdigest()

def load_node_state(path=None):
    """Remembered successful node per user, restored from the Actions cache."""
    try:
        data = json.loads(pathlib.Path(path or NODE_STATE_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_node_state(state, path=None):
    try:
        target = pathlib.Path(path or NODE_STATE_FILE)
        target.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Could not save node state: {exc}")

def row_assignment(position, total_nodes):
    """Initial node for a user: user 1 -> node 1, user 2 -> node 2, ..."""
    if total_nodes <= 0:
        return 0
    return ((position - 1) % total_nodes) + 1

def choose_start_index(position, total_nodes, preferred_index, used_indices):
    """Start on the remembered/assigned node, avoiding nodes another user
    already used in this run when an unused node exists."""
    if total_nodes <= 0:
        return 0
    preferred = preferred_index if 1 <= (preferred_index or 0) <= total_nodes else row_assignment(position, total_nodes)
    for offset in range(total_nodes):
        candidate = ((preferred - 1 + offset) % total_nodes) + 1
        if candidate not in used_indices:
            return candidate
    return preferred

def next_candidate(current, total_nodes, tried_indices, used_indices):
    """Next node after a Turnstile/node failure, wrapping around.

    Nodes already tried for this user are never repeated; nodes another
    user used in this run are avoided while an unused node remains.
    """
    order = [((current + offset) % total_nodes) + 1 for offset in range(total_nodes)]
    for candidate in order:
        if candidate not in tried_indices and candidate not in used_indices:
            return candidate
    for candidate in order:
        if candidate not in tried_indices:
            return candidate
    return 0

def preferred_index_for(login, position, fingerprints, state):
    """Remembered successful node for this user, else its row assignment."""
    entry = state.get(_state_key(login)) or {}
    fingerprint = entry.get("node_fingerprint") or ""
    if fingerprint in fingerprints:
        return fingerprints.index(fingerprint) + 1
    return row_assignment(position, len(fingerprints))

def remember_node(login, node_index, fingerprints, state):
    if 1 <= node_index <= len(fingerprints):
        state[_state_key(login)] = {
            "node_fingerprint": fingerprints[node_index - 1],
            "node_index": node_index,
            "login_masked": mask_login(login),
        }
        save_node_state(state)


# ---------- Basic utilities ----------
def js(sb, script, default=None, errors=None):
    try:
        result = sb.execute_script(script)
        return default if result is None else result
    except Exception as e:
        if errors is not None:
            errors.append(f"execute_script: {type(e).__name__}: {e}")
        try:
            result = sb.cdp.evaluate("(function(){ " + script + " })()")
            return default if result is None else result
        except Exception as e2:
            if errors is not None:
                errors.append(f"cdp.evaluate: {type(e2).__name__}: {e2}")
            return default

# Diagnostic snapshot when Turnstile cannot be located
def diag_turnstile_dom(sb, errors=None):
    snap = js(sb, """
        var out = [];
        var ifr = document.querySelectorAll('iframe');
        out.push('top-doc iframes: ' + ifr.length);
        for (var i = 0; i < ifr.length; i++) {
            var r = ifr[i].getBoundingClientRect();
            out.push('iframe w=' + Math.round(r.width) + ' h=' + Math.round(r.height) + ' src=' + (ifr[i].src || '').slice(0, 90));
        }
        var ts = document.querySelectorAll('[class*="turnstile"], [id*="turnstile"], input[name="cf-turnstile-response"]');
        out.push('turnstile-ish elements: ' + ts.length);
        for (var j = 0; j < ts.length; j++) {
            var rr = ts[j].getBoundingClientRect();
            var cls = (typeof ts[j].className === 'string') ? ts[j].className : (ts[j].getAttribute('class') || '');
            out.push(' - ' + ts[j].tagName + ' class=' + cls + ' w=' + Math.round(rr.width) + ' h=' + Math.round(rr.height));
        }
        out.push('window.turnstile=' + (typeof window.turnstile) + ' readyState=' + document.readyState);
        return out.join('\\n');
    """, "")
    for line in str(snap).splitlines():
        print("   [diag] " + line)
    if errors:
        for err in errors:
            print("   [diag][exec-error] " + str(err)[:200])

# Page-injected script
# Turnstile token (official JS API or hidden form field); empty string if not passed
TURNSTILE_TOKEN_JS = """
try { if (window.turnstile && window.turnstile.getResponse) {
        var t = window.turnstile.getResponse(); if (t) return t; } } catch (e) {}
var el = document.querySelector('input[name="cf-turnstile-response"]');
return el ? (el.value || '') : '';
"""

TURNSTILE_EXISTS_JS = """
return document.querySelector(
    'input[name="cf-turnstile-response"], iframe[src*="challenges.cloudflare.com"], .cf-turnstile'
) !== null;
"""
TS_COORDS_JS = """
function findWidget(root) {
    var els = root.querySelectorAll(
        'iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [id*="cf-chl"]');
    for (var i = 0; i < els.length; i++) {
        var r = els[i].getBoundingClientRect();
        if (r.width > 50 && r.height > 20) return els[i];
    }
    var all = root.querySelectorAll('*');
    for (var j = 0; j < all.length; j++) {
        if (all[j].shadowRoot) {
            var f = findWidget(all[j].shadowRoot);
            if (f) return f;
        }
    }
    return null;
}
function boxFromTokenInput() {
    var el = document.querySelector('input[name="cf-turnstile-response"]');
    var cur = el ? el.parentElement : null;
    for (var k = 0; k < 6 && cur; k++) {
        var r = cur.getBoundingClientRect();
        if (r.width > 100 && r.width < 600 && r.height > 30 && r.height < 140) return cur;
        cur = cur.parentElement;
    }
    return null;
}
var hit = findWidget(document) || boxFromTokenInput();
if (!hit) return null;
var hr = hit.getBoundingClientRect();
return {cx: Math.round(hr.x + 30), cy: Math.round(hr.y + hr.height / 2)};
"""

# Turnstile is rendered asynchronously; poll until the component appears
def wait_turnstile_present(sb, timeout=12):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if js(sb, TURNSTILE_EXISTS_JS, False):
            return True
        time.sleep(1)
    return False

def _activate_window():
    if os.name == "nt":
        return

    for cls in ["chrome", "chromium", "Chromium", "Chrome", "google-chrome"]:
        try:
            r = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", cls], capture_output=True, text=True, timeout=3)
            wids = [w for w in r.stdout.strip().split("\n") if w.strip()]
            if wids:
                subprocess.run(["xdotool", "windowactivate", "--sync", wids[0]], timeout=3, stderr=subprocess.DEVNULL)
                time.sleep(0.2)
                return
        except Exception:
            pass
    try:
        subprocess.run(["xdotool", "getactivewindow", "windowactivate"], timeout=3, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def _windows_mouse_click(x: int, y: int):
    try:
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.08)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
    except Exception:
        pass

def _xdotool_click(x: int, y: int):
    if os.name == "nt":
        _windows_mouse_click(x, y)
        return

    _activate_window()
    try:
        subprocess.run(["xdotool", "mousemove", "--sync", str(x), str(y)], timeout=3, stderr=subprocess.DEVNULL)
        time.sleep(0.15)
        subprocess.run(["xdotool", "click", "1"], timeout=2, stderr=subprocess.DEVNULL)
    except Exception:
        os.system(f"xdotool mousemove {x} {y} click 1 2>/dev/null")

def turnstile_token(sb) -> str:
    token = js(sb, TURNSTILE_TOKEN_JS, "")
    return token if isinstance(token, str) else ""

def _click_turnstile(sb, locate_timeout=10) -> bool:
    coords = None
    errors = []
    deadline = time.time() + locate_timeout
    while time.time() < deadline:
        coords = js(sb, TS_COORDS_JS, None, errors)
        if coords:
            break
        time.sleep(1)
    if not coords:
        print("⚠️ Unable to locate Turnstile coordinates; printing diagnostics:")
        diag_turnstile_dom(sb, errors)
        return False

    try:
        wi = js(sb, "return '' + (window.screenX || 0) + '|' + (window.screenY || 0) + '|' +"
                    " window.outerHeight + '|' + window.innerHeight;", "")
        parts = str(wi).split("|")
        sx, sy = int(parts[0] or 0), int(parts[1] or 0)
        bar = int(parts[2] or 800) - int(parts[3] or 768)
        ax = int(coords["cx"]) + sx
        ay = int(coords["cy"]) + sy + bar
        print(f"🖱️ OS-level Turnstile click ({ax}, {ay})")
        _xdotool_click(ax, ay)
        time.sleep(3)
        return True
    except Exception as e:
        print(f"⚠️ OS-level click failed: {e}")
        return False

def click_turnstile(sb) -> bool:
    if _click_turnstile(sb):
        return True
    coords = js(sb, TS_COORDS_JS)
    if coords:
        try:
            if hasattr(sb, "cdp") and hasattr(sb.cdp, "gui_click_x_y"):
                print(f"🖱️ Clicking Turnstile at coordinates ({coords['cx']},{coords['cy']})")
                sb.cdp.gui_click_x_y(int(coords["cx"]), int(coords["cy"]))
                return True
        except Exception as e:
            print(f"⚠️ Coordinate click failed: {e}")
    try:
        if hasattr(sb, "cdp") and hasattr(sb.cdp, "click_captcha"):
            print("🖱️ Falling back to CDP click ...")
            sb.cdp.click_captcha()
            return True
        print("⚠️ The current SeleniumBase version does not provide sb.cdp.click_captcha")
    except Exception as e:
        print(f"⚠️ click_captcha error: {e}")
    return False

def solve_turnstile(sb, timeout=90, tag="Turnstile", first_wait=8) -> bool:
    if turnstile_token(sb):
        return True

    deadline = time.time() + timeout
    next_click = time.time() + first_wait
    clicks = 0
    while time.time() < deadline:
        if turnstile_token(sb):
            print(f"✅ {tag} passed (token obtained)")
            return True
        if time.time() >= next_click:
            clicks += 1
            print(f"🖱️ Attempt {clicks}: clicking the Turnstile verification box...")
            click_turnstile(sb)
            next_click = time.time() + 10 + random.uniform(0, 3)
        time.sleep(2)
    ok = bool(turnstile_token(sb))
    print(f"{'✅' if ok else '❌'} {tag}{' passed' if ok else ' not passed'}")
    return ok

def handle_turnstile(sb) -> bool:
    print("🛡️ Handling Turnstile verification...")
    return solve_turnstile(sb, timeout=90, tag="Turnstile", first_wait=8)
    
# Get the current outgoing IP
def get_current_ip(proxy_server: str = "") -> str:
    proxies = None
    if proxy_server:
        proxies = {"http": proxy_server, "https": proxy_server}
    response = requests.get("https://api.ip.sb/ip", proxies=proxies, timeout=15)
    response.raise_for_status()
    return response.text.strip()

# Format time
def format_countdown(countdown_str: str) -> str:
    try:
        h, m, _ = countdown_str.split(':')
        h = int(h)
        m = int(m)
        if h > 0:
            return f"{h}h{m}min"
        else:
            return f"{m}min"
    except:
        return countdown_str

# Normalize date to YYYY/MM/DD
def normalize_date(date_str: str) -> str:
    parts = date_str.split('/')
    if len(parts) == 3:
        if len(parts[2]) == 4:   # MM/DD/YYYY
            return f"{parts[2]}/{int(parts[0]):02d}/{int(parts[1]):02d}"
        if len(parts[0]) == 4:   # YYYY/MM/DD
            return f"{parts[0]}/{int(parts[1]):02d}/{int(parts[2]):02d}"
    return date_str

DATE_RE = r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})"
def extract_expiry_date(page_source: str) -> str:
    patterns = [
        r"[Ee]xpires\s*[:\-]?\s*" + DATE_RE,   # Prefer matches containing "Expires"
        DATE_RE,                                # Fallback match
    ]
    
    for pattern in patterns:
        match = re.search(pattern, page_source)
        if match:
            # match.group(1) now correctly retrieves the complete date string
            return normalize_date(match.group(1))
            
    return None

# Prefer extracting the expiration date from the DOM's st-meta element (independent of page language)
def get_expiry_from_dom(sb) -> str:
    for selector in ['span.st-meta', '.st-meta', '[class*="st-meta"]']:
        try:
            if sb.is_element_present(selector):
                match = re.search(DATE_RE, sb.get_text(selector))
                if match:
                    return normalize_date(match.group(1))
        except Exception:
            pass
    return None


# ---------- Renewal diagnostics (post-click only) ----------
DIAGNOSTICS_DIR = "renewal-diagnostics"

def _safe_text(value, limit=12000):
    """Remove likely credentials/tokens before writing diagnostic artifacts."""
    value = str(value or "")
    value = re.sub(r"(?i)(authorization|cookie|set-cookie|password|token|secret|api[_-]?key)(\s*[:=]\s*)([^,\s;]+)", r"\1\2[REDACTED]", value)
    value = re.sub(r"(?i)(cf-turnstile-response|access_token|refresh_token)", r"\1=[REDACTED]", value)
    value = re.sub(r"(?i)(https?://[^?\s]+)\?[^\s\"']+", r"\1?[QUERY_REDACTED]", value)
    return value[:limit]

def _renewal_dom_state(sb):
    script = r"""
    const visible = (el) => {
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
    };
    const clean = (s) => (s || '').replace(/\s+/g, ' ').trim().slice(0, 1200);
    const dialogs = [...document.querySelectorAll('[role="dialog"], [aria-modal="true"]')]
      .filter(visible).map(el => clean(el.innerText));
    const alerts = [...document.querySelectorAll('[role="alert"], [role="status"], .toast, [class*="toast"], [class*="alert"], [class*="notification"]')]
      .filter(visible).map(el => clean(el.innerText)).filter(Boolean);
    const buttons = [...document.querySelectorAll('button')]
      .filter(visible).map(el => ({
        text: clean(el.innerText),
        disabled: !!el.disabled,
        ariaDisabled: el.getAttribute('aria-disabled'),
        className: String(el.className || '').slice(0, 300)
      })).slice(0, 80);
    const bodyText = clean(document.body ? document.body.innerText : '');
    return {
      url: location.origin + location.pathname,
      title: document.title,
      readyState: document.readyState,
      bodyText: bodyText.slice(0, 10000),
      dialogs, alerts, buttons
    };
    """
    try:
        return sb.execute_script(script) or {}
    except Exception as exc:
        return {"capture_error": f"{type(exc).__name__}: {exc}"}

def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)

def _capture_renewal_evidence(sb, label, diagnostics):
    os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
    state = _renewal_dom_state(sb)
    state = json.loads(_safe_text(json.dumps(state, ensure_ascii=False), 30000))
    diagnostics.append(f"\n===== {label.upper()} =====")
    diagnostics.append(json.dumps(state, ensure_ascii=False, indent=2))
    try:
        sb.save_screenshot(os.path.join(DIAGNOSTICS_DIR, f"renewal-{label}.png"))
    except Exception as exc:
        diagnostics.append(f"screenshot error: {type(exc).__name__}: {exc}")
    try:
        source = sb.get_page_source()
        # Avoid persisting form values, hidden challenge responses, and embedded scripts.
        source = re.sub(r'(?is)(<input\b[^>]*\bvalue\s*=\s*)(["\']).*?\2', r'\1"\2[REDACTED]\2', source)
        source = re.sub(r'(?is)<script\b[^>]*>.*?</script>', '<script>[SCRIPT OMITTED]</script>', source)
        with open(os.path.join(DIAGNOSTICS_DIR, f"renewal-{label}.html"), "w", encoding="utf-8") as handle:
            handle.write(_safe_text(source, 200000))
    except Exception as exc:
        diagnostics.append(f"HTML snapshot error: {type(exc).__name__}: {exc}")
    return state

def _collect_browser_logs(sb, diagnostics):
    os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
    driver = getattr(sb, "driver", None)
    if driver is None:
        diagnostics.append("Browser logs unavailable: Selenium driver not exposed.")
        return
    for log_type, filename in (("browser", "browser-console.log"), ("performance", "network-log.json")):
        try:
            entries = driver.get_log(log_type)
            cleaned = []
            for entry in entries:
                message = _safe_text(entry.get("message", ""), 5000)
                cleaned.append({
                    "level": entry.get("level"),
                    "timestamp": entry.get("timestamp"),
                    "message": message
                })
            _write_json(os.path.join(DIAGNOSTICS_DIR, filename), cleaned)
            diagnostics.append(f"Collected {len(cleaned)} {log_type} log entries.")
        except Exception as exc:
            diagnostics.append(f"{log_type} log unavailable: {type(exc).__name__}: {exc}")

def _classify_renewal(current_expiry, new_expiry, page_text, click_succeeded):
    text = (page_text or "").lower()
    success_patterns = (
        "renewal successful", "successfully renewed", "plan renewed",
        "renewal completed", "subscription renewed"
    )
    failure_patterns = (
        "renewal failed", "unable to renew", "failed to renew",
        "something went wrong", "already renewed", "not eligible",
        "cannot renew", "could not renew"
    )
    if new_expiry and current_expiry and new_expiry != current_expiry:
        return "success", f"Expiration date changed: {current_expiry} -> {new_expiry}"
    if any(pattern in text for pattern in success_patterns):
        return "success", "A renewal success message was found in the page."
    if re.search(r"(?:Renewal cooldown|Renew in)\s+\d{1,2}:\d{2}:\d{2}", page_text or "", re.I):
        return "success", "A renewal cooldown appeared after the click."
    if any(pattern in text for pattern in failure_patterns):
        return "failure", "A renewal failure/rejection message was found in the page."
    if not click_succeeded:
        return "failure", "The final renewal button could not be clicked."
    return "unknown", "No confirmed success or failure signal was found."

def _save_diagnostics_summary(lines, result=None):
    os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
    with open(os.path.join(DIAGNOSTICS_DIR, "renewal-diagnostics.txt"), "w", encoding="utf-8") as handle:
        handle.write(_safe_text("\n".join(lines), 50000))
        if result:
            handle.write("\n\nFINAL RESULT\n" + _safe_text(result, 5000) + "\n")

def _capture_checkpoint(sb, label, node_tag=""):
    """Save a sanitized screenshot and page snapshot at an important workflow stage."""
    full_label = f"{node_tag}-{label}" if node_tag else label
    notes = [f"Checkpoint: {full_label}"]
    try:
        _capture_renewal_evidence(sb, f"checkpoint-{full_label}", notes)
        _save_diagnostics_summary(notes)
        print(f"📸 Diagnostic checkpoint saved: {full_label}")
    except Exception as exc:
        os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
        with open(os.path.join(DIAGNOSTICS_DIR, f"checkpoint-{full_label}.txt"), "w", encoding="utf-8") as handle:
            handle.write(f"Checkpoint capture failed: {type(exc).__name__}: {exc}\n")
        print(f"⚠️ Could not capture checkpoint {full_label}: {exc}")

def _looks_like_credential_error(sb) -> bool:
    try:
        txt = (sb.get_page_text() or "").lower()
    except Exception:
        return False
    return any(k in txt for k in (
        "invalid email", "invalid password", "incorrect password",
        "wrong password", "invalid credentials", "user not found"
    ))


def run_renewal_attempt(proxy_server: str, is_proxy: bool, node_tag: str = ""):
    """Run one full browser login + renewal attempt.

    Returns (outcome, stage_title, detail):
      - outcome == "success": renewal completed or not yet due (TG already sent)
      - outcome == "unknown": renewal clicked but status unclear (TG already sent)
      - outcome == "retry_node": Turnstile or proxy/Cloudflare blocked this node; caller should switch node
      - outcome == "fatal": non-retryable failure
    """
    HEADLESS = os.environ.get("HEADLESS", "false").lower() == "true"
    sb_kwargs = {"uc": True, "headless": HEADLESS, "locale_code": "en-US"}

    if is_proxy:
        print(f"🔗 Using proxy: {proxy_server}")
        sb_kwargs["proxy"] = proxy_server
    else:
        print("🍭 No proxy in use; connecting directly")

    try:
        ip = get_current_ip(proxy_server if is_proxy else "")
        print(f"📍 Current outgoing IP: {ip}")
    except Exception as e:
        print(f"⚠️ Failed to get outgoing IP: {e}")

    try:
        with SB(**sb_kwargs) as sb:
            login_ok = False
            credential_error = False

            print("🚀 Starting browser...")
            try:
                print(f"🌐 Visiting {BASE_URL}/login")
                sb.open(f"{BASE_URL}/login")
                sb.wait_for_ready_state_complete()
                sb.sleep(3)
                _capture_checkpoint(sb, "01-login-page", node_tag)
                sb.click('button[type="submit"]')  # Click the Continue with email button
                sb.sleep(12)  # Wait for the page to load
                print("📧 Entering email...")
                sb.input('input[type="email"]', EMAIL)
                sb.sleep(1)
                print("🔑 Entering password...")
                sb.input('input[type="password"]', PASSWORD)
                sb.sleep(3)
                _capture_checkpoint(sb, "02-credentials-entered", node_tag)

                if wait_turnstile_present(sb):
                    turnstile_passed = handle_turnstile(sb)
                    if not turnstile_passed:
                        print("❌ Turnstile verification on the login page failed; trying a fallback click...")
                        try:
                            sb.cdp.click_captcha()  # Try clicking Turnstile verification again
                            sb.sleep(4)
                            turnstile_passed = bool(turnstile_token(sb))
                        except Exception as e:
                            print(f"⚠️ Fallback click failed: {e}")
                        if not turnstile_passed:
                            _capture_checkpoint(sb, "03-login-turnstile-failed", node_tag)
                            print("❌ Login stopped: Turnstile verification was not completed.")
                            return ("retry_node", "❌ Login failed", "Turnstile verification failed")
                else:
                    print("ℹ️ Turnstile not detected")

                sb.sleep(1)
                _capture_checkpoint(sb, "04-login-before-submit", node_tag)
                sb.click('button[type="submit"]')  # Click the login button
                print("🖱️ Submitting the login button")
                sb.sleep(6)  # Wait for the page to load
                sb.wait_for_ready_state_complete()
                sb.open(f"{BASE_URL}/dash/billings")
                sb.wait_for_ready_state_complete()
                sb.sleep(3)
                _capture_checkpoint(sb, "05-after-login", node_tag)
                current_url = sb.get_current_url()
                current_title = sb.get_title()
                print(f"📝 Current URL: {current_url}, Title: {current_title}")

                if "/dash/billings" in current_url and "/login" not in current_url and "error=" not in current_url:
                    login_ok = True
                    print("✅ Password login successful; reached the billing page")
                else:
                    print(f"❌ Password login did not reach the billing page. Current URL: {current_url}")
                    credential_error = _looks_like_credential_error(sb)
            except Exception as e:
                print(f"❌ Password login process exception: {type(e).__name__}: {str(e)[:150]}")
                credential_error = _looks_like_credential_error(sb)

            if not login_ok:
                _capture_checkpoint(sb, "06-login-not-reached-billing", node_tag)
                if credential_error:
                    return ("fatal", "❌ Login failed", "Invalid email or password")
                return ("retry_node", "❌ Login failed", "Password login failed (possible Cloudflare/proxy block)")

            # Extract the current expiration date
            sb.sleep(3)
            try:
                page_source = sb.get_page_text() + "\n" + sb.get_page_source()
            except Exception:
                page_source = sb.get_page_source()
            current_expiry = get_expiry_from_dom(sb) or extract_expiry_date(page_source)
            if current_expiry:
                print(f"📅 Current expiration date: {current_expiry}")
            else:
                print("⚠️ Could not extract the current expiration date")

            # Find the external renewal button
            outer_renew_selector = None
            countdown_text = None
            possible_selectors = [
                'type:button("Renew free plan")',
                'button:contains("Renew free plan")',
                '[class*="btn btn-primary btn-sm"]',
            ]

            for selector in possible_selectors:
                try:
                    if sb.is_element_visible(selector):
                        button_text = sb.get_text(selector)
                        match = re.search(r"(?:Renew in|Renewal cooldown)\s+(\d{1,2}:\d{2}:\d{2})", button_text, re.I)
                        if match:
                            countdown_text = match.group(1)
                            print(f"⏳ Renewal cooldown is active; it is not time to renew yet: '{button_text}'")
                            break
                        elif "Renew" in button_text:
                            outer_renew_selector = selector
                            print(f"✅ Renewal button is available: '{button_text}'")
                            break
                except Exception:
                    pass

            # Click the external renewal button and wait for the modal
            if outer_renew_selector:
                print("🔄 Clicking the external renewal button and waiting for the verification window...")
                try:
                    sb.sleep(2)
                    sb.click(outer_renew_selector)
                    sb.sleep(15)  # Wait for the modal to load
                    _capture_checkpoint(sb, "07-renewal-modal", node_tag)
                except Exception as e:
                    print(f"❌ Failed to click the external button: {e}")
                    return ("retry_node", "❌ Renewal failed", "Error clicking the external renewal button")

                # Handle Turnstile in the modal
                turnstile_passed = True
                if wait_turnstile_present(sb):
                    turnstile_passed = handle_turnstile(sb)
                    if not turnstile_passed:
                        print("❌ Turnstile verification failed; trying a fallback click...")
                        try:
                            sb.cdp.click_captcha()
                            sb.sleep(4)
                            turnstile_passed = bool(turnstile_token(sb))
                        except Exception as e:
                            print(f"⚠️ Fallback click failed: {e}")
                else:
                    print("ℹ️ Turnstile not detected")

                if not turnstile_passed:
                    _capture_checkpoint(sb, "08-renewal-turnstile-failed", node_tag)
                    print("❌ Turnstile verification ultimately failed on this node")
                    return ("retry_node", "❌ Renewal failed", "Turnstile verification failed")

                # Click the renewal button inside modal
                os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
                diagnostics = [
                    "Post-click renewal diagnostics",
                    f"Node tag: {node_tag or 'direct'}",
                    f"Current expiration date: {current_expiry or 'not detected'}",
                    "Final-button selector: div[role='dialog'] button.btn-primary"
                ]
                _capture_renewal_evidence(sb, "before", diagnostics)
                click_succeeded = False
                click_error = ""
                try:
                    selector = 'div[role="dialog"] button.btn-primary'
                    sb.click(selector, timeout=8)
                    click_succeeded = True
                    print("✅ Renewal button click command completed")
                except Exception as e:
                    click_error = f"{type(e).__name__}: {e}"
                    diagnostics.append("Final renewal button click error: " + click_error)
                    print(f"❌ Failed to click the renewal button: {click_error}")

                print("🔎 Monitoring the renewal result for up to 30 seconds...")
                observed_states = []
                deadline = time.time() + 30
                last_signature = None
                while time.time() < deadline:
                    state = _renewal_dom_state(sb)
                    signature = (
                        state.get("bodyText", ""),
                        json.dumps(state.get("alerts", []), sort_keys=True),
                        json.dumps(state.get("dialogs", []), sort_keys=True)
                    )
                    if signature != last_signature:
                        observed_states.append({
                            "elapsed_seconds": round(30 - max(0, deadline - time.time()), 1),
                            "alerts": state.get("alerts", []),
                            "dialogs": state.get("dialogs", []),
                            "bodyText": state.get("bodyText", "")[:3000]
                        })
                        last_signature = signature
                    live_text = state.get("bodyText", "")
                    live_expiry = get_expiry_from_dom(sb) or extract_expiry_date(live_text)
                    live_cooldown = re.search(
                        r"(?:Renewal cooldown|Renew in)\s+(\d{1,2}:\d{2}:\d{2})",
                        live_text, re.I
                    )
                    if (live_expiry and current_expiry and live_expiry != current_expiry) or live_cooldown:
                        break
                    time.sleep(2)

                _capture_renewal_evidence(sb, "after", diagnostics)
                diagnostics.append("Observed UI changes:")
                diagnostics.append(json.dumps(observed_states, ensure_ascii=False, indent=2))
                _collect_browser_logs(sb, diagnostics)

                try:
                    sb.refresh()
                    sb.wait_for_ready_state_complete()
                    sb.sleep(3)
                except Exception as e:
                    diagnostics.append(f"Reload error: {type(e).__name__}: {e}")

                try:
                    new_page_text = sb.get_page_text() + "\n" + sb.get_page_source()
                except Exception:
                    new_page_text = sb.get_page_source()
                new_expiry = get_expiry_from_dom(sb) or extract_expiry_date(new_page_text)
                new_match = re.search(
                    r"(?:Renewal cooldown|Renew in)\s+(\d{1,2}:\d{2}:\d{2})",
                    new_page_text, re.I
                )
                result, reason = _classify_renewal(
                    current_expiry, new_expiry, new_page_text, click_succeeded
                )
                diagnostics.extend([
                    f"Click command succeeded: {click_succeeded}",
                    f"Click error: {click_error or 'none'}",
                    f"Expiration before: {current_expiry or 'not detected'}",
                    f"Expiration after reload: {new_expiry or 'not detected'}",
                    f"Cooldown after reload: {new_match.group(1) if new_match else 'not detected'}",
                    f"Final classification: {result}",
                    f"Classification reason: {reason}",
                ])
                _capture_renewal_evidence(sb, "verified", diagnostics)
                _save_diagnostics_summary(diagnostics, f"{result.upper()}: {reason}")

                if result == "success":
                    print(f"✅ Renewal confirmed: {reason}")
                    if new_match:
                        new_countdown = new_match.group(1)
                        extra = f"⏱️ Time until renewal is available: {format_countdown(new_countdown)} later"
                    else:
                        extra = "Expiration/cooldown state confirms the renewal."
                    send_telegram_message(format_notification(
                        "✅ Renewal successful", extra=extra,
                        expiry_date=new_expiry or "(not available)"
                    ))
                    return ("success", "", reason)
                elif result == "failure":
                    print(f"❌ Renewal failed: {reason}")
                    send_telegram_message(format_notification(
                        "❌ Renewal failed", error=reason,
                        expiry_date=new_expiry or current_expiry or "(not available)"
                    ))
                    return ("fatal_notified", "❌ Renewal failed", reason)
                else:
                    print(f"⚠️ Renewal result is unknown: {reason}")
                    send_telegram_message(format_notification(
                        "⚠️ Renewal result unknown",
                        extra="Diagnostic artifacts were saved. Please inspect the workflow artifacts.",
                        expiry_date=new_expiry or current_expiry or "(not available)"
                    ))
                    return ("unknown", "", reason)

            else:
                if countdown_text:
                    friendly = format_countdown(countdown_text)
                    print(f"⏳ It is not time to renew yet. Countdown: {countdown_text} ({friendly})")
                    send_telegram_message(
                        format_notification(
                            "⏳ Not time to renew yet",
                            extra=f"⏱️ Time until renewal is available: {friendly} later",
                            expiry_date=current_expiry or "(not available)"
                        )
                    )
                else:
                    print("ℹ️ Renewal button or countdown not found; status unknown")
                    send_telegram_message(
                        format_notification(
                            "ℹ️ No renewal needed",
                            extra="Current status is unknown; please check manually",
                            expiry_date=current_expiry or "(not available)"
                        )
                    )
                return ("success", "", "")

    except Exception as exc:
        msg = f"Browser/proxy error: {type(exc).__name__}: {str(exc)[:150]}"
        print(f"❌ {msg}")
        if is_proxy:
            return ("retry_node", "❌ Login failed", msg)
        return ("fatal", "❌ Login failed", msg)


# Main flow
def _attempt(proxy_server, is_proxy, node_tag):
    outcome, stage_title, detail = run_renewal_attempt(proxy_server, is_proxy, node_tag=node_tag)
    if outcome == "success":
        return "success", detail
    if outcome == "unknown":
        return "unknown", detail
    if outcome == "retry_node":
        return "retry_node", detail
    return "failure", detail or stage_title


def main():
    global EMAIL, PASSWORD, DEFER_TELEGRAM
    print("#" * 25)
    print("   Bot-hosting Automatic Renewal")
    print("#" * 25)
    DEFER_TELEGRAM = True

    try:
        accounts = parse_accounts(os.environ.get("ACCOUNTS", ""), EMAIL, PASSWORD)
    except ValueError as exc:
        print(f"❌ {exc}")
        sys.exit(1)
    if not accounts:
        print("❌ No accounts configured. Set the ACCOUNTS secret (one email|password per line) or EMAIL + PASSWORD.")
        sys.exit(1)

    fingerprints = xray_proxy.get_node_fingerprints() if xray_proxy is not None else []
    total_nodes = len(fingerprints)
    state = load_node_state()
    used_indices = set()
    results = []

    for position, (login, password) in enumerate(accounts, start=1):
        EMAIL, PASSWORD = login, password
        masked = mask_login(login)
        print(f"\n👤 User {position}/{len(accounts)}: {masked}")
        outcome, detail, node_index = "failure", "not attempted", 0

        if total_nodes == 0:
            print("🍭 No Xray nodes configured; connecting directly")
            outcome, detail = _attempt("", False, "direct")
            if outcome == "retry_node":
                outcome = "failure"
        else:
            preferred = preferred_index_for(login, position, fingerprints, state)
            current = choose_start_index(position, total_nodes, preferred, used_indices)
            print(f"📌 Assigned node for {masked}: node{current} of {total_nodes}")
            tried = set()
            attempted_browser = False
            while current and len(tried) < total_nodes:
                tried.add(current)
                started = xray_proxy.start_node(current)
                if not started.get("ok"):
                    print(f"❌ Node {current} could not be started ({started.get('reason')}); trying the next node")
                    current = next_candidate(current, total_nodes, tried, used_indices)
                    continue
                node_index = started["index"]
                used_indices.add(node_index)
                attempted_browser = True
                print(f"\n🚀 Attempt for {masked} on node{node_index}")
                outcome, detail = _attempt(started["proxy_server"], True, f"node{node_index}")
                if outcome != "retry_node":
                    break
                print(f"🔁 {detail} -> switching {masked} to the next node")
                current = next_candidate(node_index, total_nodes, tried, used_indices)
            used_indices.update(tried)
            if outcome == "retry_node":
                outcome = "failure"
                detail = f"{detail} (all {total_nodes} node(s) tried)"
            if not attempted_browser:
                print("⚠️ No configured node could be started; trying a direct connection")
                outcome, detail = _attempt("", False, "direct")
                if outcome == "retry_node":
                    outcome = "failure"
                node_index = 0

        if outcome == "success" and node_index:
            remember_node(login, node_index, fingerprints, state)
            print(f"💾 Remembered node{node_index} for {masked}; tomorrow starts on the same node")
        results.append((masked, outcome, detail, node_index))
        print(f"🏁 {masked}: {outcome} (node{node_index or 'direct'}) {detail}")

    save_node_state(state)
    icons = {"success": "✅", "not_due": "⏳", "unknown": "⚠️", "failure": "❌"}
    lines = ["🇫🇮 Bot-hosting Renewal Notification", ""]
    for masked, outcome, detail, node_index in results:
        lines.append(f"{icons.get(outcome, 'ℹ️')} {masked} — {outcome} — node{node_index or 'direct'}")
        if detail:
            lines.append(f"   {str(detail)[:200]}")
    lines.append(f"⏱️ {datetime.now(ZoneInfo('Asia/Tehran')).strftime('%Y-%m-%d %H:%M:%S')} Asia/Tehran")
    DEFER_TELEGRAM = False
    send_telegram_message("\n".join(lines))

    if any(outcome == "failure" for _, outcome, _, _ in results):
        sys.exit(1)
    if any(outcome == "unknown" for _, outcome, _, _ in results):
        sys.exit(2)
    print("🏁 Script execution completed")


if __name__ == "__main__":
    main()
