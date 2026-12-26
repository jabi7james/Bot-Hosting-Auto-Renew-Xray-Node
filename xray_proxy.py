#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install, configure, start and stop Xray for GitHub Actions."""

import base64
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN_DIR = ROOT / "bin"
RUNTIME_DIR = ROOT / ".runtime"
CONFIG_FILE = RUNTIME_DIR / "xray.json"
PID_FILE = RUNTIME_DIR / "xray.pid"
LOG_FILE = RUNTIME_DIR / "xray.log"
STATE_FILE = RUNTIME_DIR / "state.json"
SOCKS_PORT = 1080
HTTP_PORT = 1081
XRAY_REPOSITORY = "patterniha/Xray-core"
GITHUB_API = f"https://api.github.com/repos/{XRAY_REPOSITORY}/releases/latest"


class ProxySetupError(Exception):
    pass


def fetch(url, timeout=30):
    headers = {
        "User-Agent": "Bot-hosting-Auto-RenewX",
        "Accept": "application/vnd.github+json",
    }
    # Authenticate GitHub API requests to avoid the much lower anonymous rate limit.
    # Do not send the token to release-download hosts or other external domains.
    if urllib.parse.urlsplit(url).hostname == "api.github.com":
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse_authority(uri):
    parsed = urllib.parse.urlsplit(uri)
    if not parsed.hostname or not parsed.port:
        raise ProxySetupError("The proxy URI must include a valid server host and port.")
    return parsed


def decode_vmess(uri):
    payload = uri[len("vmess://"):].split("#", 1)[0]
    payload = payload.split("?", 1)[0]
    payload += "=" * (-len(payload) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
    except Exception as exc:
        raise ProxySetupError("Invalid VMess link: its Base64 JSON payload could not be decoded.") from exc
    host = data.get("add") or data.get("address")
    port = int(data.get("port") or 0)
    user_id = data.get("id") or ""
    if not host or not port or not user_id:
        raise ProxySetupError("Invalid VMess link: address, port or UUID is missing.")
    return {
        "protocol": "vmess", "host": host, "port": port, "id": user_id,
        "aid": int(data.get("aid") or 0), "vmess_security": data.get("scy") or "auto",
        "security": "tls" if str(data.get("tls") or "").lower() in ("tls", "true", "1") else "none",
        "network": (data.get("net") or "tcp").lower(),
        "mode": data.get("mode") or "",
        "path": data.get("path") or "/", "host_header": data.get("host") or "",
        "sni": data.get("sni") or data.get("host") or "",
        "service_name": data.get("path") or "", "name": data.get("ps") or "VMess",
        "fp": data.get("fp") or "", "alpn": data.get("alpn") or "",
    }


def parse_link(uri):
    uri = uri.strip()
    if uri.lower().startswith("vmess://"):
        return decode_vmess(uri)
    if not re.match(r"^(vless|trojan|socks5)://", uri, re.I):
        raise ProxySetupError("Unsupported link scheme. Supported: VLESS, VMess, Trojan and SOCKS5.")

    parsed = parse_authority(uri)
    scheme = parsed.scheme.lower()
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    get = lambda key, default="": (query.get(key) or [default])[0]
    fragment = urllib.parse.unquote(parsed.fragment) if parsed.fragment else scheme.upper()

    if scheme == "socks5":
        return {
            "protocol": "socks", "host": parsed.hostname, "port": parsed.port,
            "username": urllib.parse.unquote(parsed.username or ""),
            "password": urllib.parse.unquote(parsed.password or ""), "name": fragment,
        }

    user = urllib.parse.unquote(parsed.username or "")
    if not user:
        raise ProxySetupError(f"Invalid {scheme.upper()} link: user ID/password is missing.")
    network = (get("type", "tcp") or "tcp").lower()
    aliases = {"httpupgrade": "httpupgrade", "http-upgrade": "httpupgrade"}
    network = aliases.get(network, network)
    if network not in ("tcp", "raw", "ws", "grpc", "httpupgrade", "xhttp"):
        raise ProxySetupError(f"Unsupported transport: {network}.")
    if network == "raw":
        network = "tcp"

    security = (get("security", "none") or "none").lower()
    if security not in ("none", "tls", "reality"):
        raise ProxySetupError(f"Unsupported transport security: {security}.")

    result = {
        "protocol": scheme, "host": parsed.hostname, "port": parsed.port,
        "id": user, "network": network, "security": security, "name": fragment,
        "sni": get("sni") or get("serverName") or parsed.hostname,
        "fp": get("fp") or "", "alpn": get("alpn") or "",
        "path": get("path") or "/", "host_header": get("host") or "",
        "service_name": get("serviceName") or get("service_name") or "",
        "flow": get("flow") or "", "mode": get("mode") or "",
        "vmess_security": "auto",
    }
    if security == "reality":
        result["public_key"] = get("pbk") or get("publicKey")
        result["short_id"] = get("sid") or get("shortId")
        if not result["public_key"]:
            raise ProxySetupError("REALITY link is missing the public key (pbk).")
    if scheme == "trojan":
        result["password"] = user
    return result


def build_stream(node):
    if node["protocol"] == "socks":
        return None
    network = node["network"]
    stream = {"network": network, "security": node["security"]}
    if network == "ws":
        ws = {"path": node["path"]}
        if node["host_header"]:
            ws["headers"] = {"Host": node["host_header"]}
        stream["wsSettings"] = ws
    elif network == "grpc":
        stream["grpcSettings"] = {"serviceName": node["service_name"]}
    elif network == "xhttp":
        xhttp = {"path": node["path"]}
        if node.get("mode"):
            xhttp["mode"] = node["mode"]
        if node["host_header"]:
            xhttp["host"] = node["host_header"]
        stream["xhttpSettings"] = xhttp
    elif network == "httpupgrade":
        upgrade = {"path": node["path"]}
        if node["host_header"]:
            upgrade["host"] = node["host_header"]
        stream["httpupgradeSettings"] = upgrade

    if node["security"] == "tls":
        tls = {"serverName": node["sni"], "allowInsecure": False}
        if node["fp"]:
            tls["fingerprint"] = node["fp"]
        if node["alpn"]:
            tls["alpn"] = [part.strip() for part in node["alpn"].split(",") if part.strip()]
        stream["tlsSettings"] = tls
    elif node["security"] == "reality":
        stream["realitySettings"] = {
            "serverName": node["sni"],
            "fingerprint": node["fp"] or "chrome",
            "publicKey": node["public_key"],
            "shortId": node.get("short_id", ""),
        }
    return stream


def build_config(node):
    if node["protocol"] == "socks":
        server = {"address": node["host"], "port": node["port"]}
        if node["username"] or node["password"]:
            server["users"] = [{"user": node["username"], "pass": node["password"]}]
        outbound = {"tag": "proxy", "protocol": "socks", "settings": {"servers": [server]}}
    elif node["protocol"] == "trojan":
        settings = {"servers": [{"address": node["host"], "port": node["port"], "password": node["password"]}]}
        outbound = {"tag": "proxy", "protocol": "trojan", "settings": settings, "streamSettings": build_stream(node)}
    elif node["protocol"] == "vless":
        # patterniha/Xray-core removed the legacy settings.vnext format.
        # Current VLESS outbound settings use flat fields directly under settings.
        settings = {
            "address": node["host"],
            "port": node["port"],
            "id": node["id"],
            "encryption": "none",
        }
        if node.get("flow"):
            settings["flow"] = node["flow"]
        outbound = {
            "tag": "proxy", "protocol": "vless",
            "settings": settings,
            "streamSettings": build_stream(node),
        }
    else:
        outbound = {
            "tag": "proxy", "protocol": "vmess",
            "settings": {"vnext": [{"address": node["host"], "port": node["port"],
                                     "users": [{"id": node["id"], "alterId": node["aid"],
                                                "security": node.get("vmess_security", "auto")}]}]},
            "streamSettings": build_stream(node),
        }

    return {
        "log": {"loglevel": "debug"},
        "inbounds": [
            {"tag": "local-socks", "listen": "127.0.0.1", "port": SOCKS_PORT,
             "protocol": "socks", "settings": {"auth": "noauth", "udp": True}},
            {"tag": "local-http", "listen": "127.0.0.1", "port": HTTP_PORT,
             "protocol": "http", "settings": {}},
        ],
        "outbounds": [outbound, {"tag": "direct", "protocol": "freedom"}],
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"type": "field", "inboundTag": ["local-socks", "local-http"], "outboundTag": "proxy"}
        ]},
    }


def install_xray():
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    binary = BIN_DIR / "xray"
    if binary.exists() and os.access(binary, os.X_OK):
        return binary

    machine = platform.machine().lower()
    asset_by_arch = {
        "x86_64": "Xray-linux-64.zip",
        "amd64": "Xray-linux-64.zip",
        "aarch64": "Xray-linux-arm64-v8a.zip",
        "arm64": "Xray-linux-arm64-v8a.zip",
    }
    asset_name = asset_by_arch.get(machine)
    if not asset_name:
        raise ProxySetupError(f"Unsupported runner architecture: {machine}")

    release = json.loads(fetch(GITHUB_API))
    assets = {asset["name"]: asset["browser_download_url"] for asset in release.get("assets", [])}
    checksum_name = asset_name + ".dgst"
    if asset_name not in assets or checksum_name not in assets:
        raise ProxySetupError(f"Official Xray release {release.get('tag_name')} lacks the expected Linux assets.")

    archive = fetch(assets[asset_name], timeout=120)
    checksum_text = fetch(assets[checksum_name]).decode("utf-8", "replace")
    match = re.search(r"(?i)\b([a-f0-9]{64})\b", checksum_text)
    if not match:
        raise ProxySetupError("Could not read the SHA-256 checksum from the official release.")
    actual = hashlib.sha256(archive).hexdigest()
    if actual.lower() != match.group(1).lower():
        raise ProxySetupError("Xray archive SHA-256 verification failed.")

    temp_zip = BIN_DIR / "xray-download.zip"
    temp_zip.write_bytes(archive)
    try:
        with zipfile.ZipFile(temp_zip) as bundle:
            member = next((name for name in bundle.namelist() if Path(name).name == "xray"), None)
            if not member:
                raise ProxySetupError("The official Xray archive does not contain the xray executable.")
            extracted = bundle.read(member)
            binary.write_bytes(extracted)
    finally:
        temp_zip.unlink(missing_ok=True)
    binary.chmod(0o700)
    print(f"Xray {release.get('tag_name', 'latest')} from {XRAY_REPOSITORY} installed and SHA-256 verified.")
    return binary


def wait_for_port(process, port, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise ProxySetupError("Xray exited during startup. Check the local Xray log.")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.25)
    raise ProxySetupError(f"Xray did not open local proxy port {port} in time.")


def test_egress():
    """Verify that the selected node can carry real HTTPS traffic through Xray."""
    checks = [
        ("https://api.ipify.org", "IP-check endpoint"),
        ("https://www.cloudflare.com/cdn-cgi/trace", "Cloudflare connectivity endpoint"),
        ("https://www.google.com/generate_204", "Google connectivity endpoint"),
    ]
    failures = []
    for url, label in checks:
        result = subprocess.run(
            ["curl", "-fsS", "--connect-timeout", "8", "--max-time", "18",
             "--proxy", f"http://127.0.0.1:{HTTP_PORT}", url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if result.returncode == 0:
            print(f"Connection test passed through the node ({label}).")
            return
        err = (result.stderr or "").lower()
        if "timed out" in err or "timeout" in err:
            reason = "connection timed out"
        elif "could not resolve" in err or "resolve host" in err:
            reason = "DNS resolution failed"
        elif "connection refused" in err:
            reason = "connection refused"
        elif "ssl" in err or "tls" in err or "certificate" in err:
            reason = "TLS/SSL handshake failed"
        elif "proxy" in err or "tunnel" in err:
            reason = "proxy tunnel failed"
        else:
            reason = f"HTTPS request failed (curl exit {result.returncode})"
        failures.append(f"{label}: {reason}")
    raise ProxySetupError("Node connection test failed: " + "; ".join(failures))


def stop_process(process):
    if process is None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def stop_running_xray():
    """Stop the currently running Xray process using PID_FILE without deleting binary or state."""
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="ascii").strip())
            try:
                os.killpg(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            for _ in range(20):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.25)
                except ProcessLookupError:
                    break
            else:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        except (ValueError, OSError):
            pass
        PID_FILE.unlink(missing_ok=True)


def sanitize_xray_diagnostic(output):
    """Keep useful Xray validation errors while masking node credentials and endpoints."""
    text = output or ""
    # Remove complete proxy links before applying narrower value-based redactions.
    text = re.sub(r"(?i)\b(?:vless|vmess|trojan|socks5)://[^\s'\"<>]+", "[REDACTED_LINK]", text)
    # Mask credential-like values, including JSON and key=value diagnostics.
    sensitive_keys = (
        r"uuid|password|passwd|pass|user(?:name)?|id|publicKey|public_key|"
        r"shortId|short_id|pbk|token|secret|authorization"
    )
    text = re.sub(
        rf'(?i)(["\']?(?:{sensitive_keys})["\']?\s*[:=]\s*["\']?)[^"\'\s,}}\]]+',
        r'\1[REDACTED]',
        text,
    )
    # Mask endpoint values but preserve the field name and the surrounding error.
    endpoint_keys = r"address|serverName|server_name|host|hostname|sni"
    text = re.sub(
        rf'(?i)(["\']?(?:{endpoint_keys})["\']?\s*[:=]\s*["\']?)[^"\'\s,}}\]]+',
        r'\1[REDACTED_HOST]',
        text,
    )
    text = re.sub(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}\b", "[REDACTED_UUID]", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[REDACTED_IP]", text)
    # Avoid leaking URI query parameters or long encoded credentials in diagnostics.
    text = re.sub(r"(?i)([?&](?:uuid|password|pass|id|pbk|sid|token)=)[^&\s]+", r"\1[REDACTED]", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "Xray returned no diagnostic output."
    return "\n".join(line[:300] for line in lines[:12])


def _parse_links_from_env():
    raw_links = os.environ.get("NODE_LINK", "").strip()
    if not raw_links:
        return []
    return [
        line.strip() for line in raw_links.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _save_state(links, current_index):
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps({"links": links, "current_index": current_index}, ensure_ascii=False),
        encoding="utf-8",
    )
    STATE_FILE.chmod(0o600)


def _load_state():
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            links = data.get("links") or []
            current_index = int(data.get("current_index") or 0)
            if links:
                return links, current_index
        except Exception:
            pass
    links = _parse_links_from_env()
    try:
        current_index = int(os.environ.get("SELECTED_NODE_INDEX", "0") or 0)
    except ValueError:
        current_index = 0
    return links, current_index


def _write_github_env(entries: dict):
    github_env = os.environ.get("GITHUB_ENV", "").strip()
    if not github_env:
        return
    with open(github_env, "a", encoding="utf-8") as env:
        for k, v in entries.items():
            env.write(f"{k}={v}\n")


def _try_start_from_index(links, start_index, binary):
    """Test nodes starting from 1-based start_index and start Xray on the first working one."""
    return _try_start_order(links, range(start_index, len(links) + 1), binary)


def _try_start_order(links, order, binary):
    """Test nodes in the given 1-based order; start Xray on the first working one."""
    for index in order:
        link = links[index - 1]
        process = None
        log_handle = None
        print(f"\n========== Testing node {index}/{len(links)} ==========")
        try:
            node = parse_link(link)
            config = build_config(node)
            print(
                "Config candidate: "
                f"protocol={node['protocol'].upper()}, "
                f"transport={node.get('network', 'tcp').upper()}, "
                f"security={node.get('security', 'none').upper()}, "
                f"flow={'set' if node.get('flow') else 'empty'}, "
                f"port={node['port']}."
            )

            CONFIG_FILE.write_text(
                json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            CONFIG_FILE.chmod(0o600)

            validation = subprocess.run(
                [str(binary), "run", "-test", "-config", str(CONFIG_FILE)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=25,
            )
            if validation.returncode:
                print(f"[CONFIG INVALID] Node {index}: Xray rejected this configuration.")
                print("Validation diagnostic: " + sanitize_xray_diagnostic(validation.stdout))
                continue
            print(f"[CONFIG VALID] Node {index}: Xray configuration is valid.")

            log_handle = open(LOG_FILE, "w", encoding="utf-8")
            process = subprocess.Popen(
                [str(binary), "run", "-config", str(CONFIG_FILE)],
                stdin=subprocess.DEVNULL, stdout=log_handle,
                stderr=subprocess.STDOUT, start_new_session=True,
            )
            PID_FILE.write_text(str(process.pid), encoding="ascii")
            try:
                wait_for_port(process, SOCKS_PORT, timeout=15)
                wait_for_port(process, HTTP_PORT, timeout=15)
            except Exception as startup_error:
                log_handle.flush()
                try:
                    tail = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-5000:]
                except OSError:
                    tail = ""
                print(f"❌ Node {index}: Xray could not start its local proxy: {startup_error}")
                if tail.strip():
                    print("Xray startup diagnostic: " + sanitize_xray_diagnostic(tail))
                stop_process(process)
                process = None
                PID_FILE.unlink(missing_ok=True)
                continue
            finally:
                if log_handle:
                    log_handle.close()
                    log_handle = None

            print(f"✅ Node {index}: Xray started; testing real outbound HTTPS connectivity.")
            try:
                test_egress()
            except ProxySetupError as connection_error:
                print(f"[CONNECTION FAILED] Node {index}: {connection_error}")
                stop_process(process)
                process = None
                PID_FILE.unlink(missing_ok=True)
                continue

            return (node, process, index)

        except (ProxySetupError, ValueError, KeyError, OSError,
                subprocess.SubprocessError) as exc:
            print(f"[CONNECTION FAILED] Node {index} failed: {exc}")
            if process is not None:
                stop_process(process)
            PID_FILE.unlink(missing_ok=True)
            if log_handle:
                log_handle.close()

    return None


def start(start_index=1):
    links = _parse_links_from_env()
    if not links:
        _write_github_env({"IS_PROXY": "false"})
        print("NODE_LINK is empty or contains no usable proxy links; continuing without a proxy.")
        return False

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    _save_state(links, max(0, start_index - 1))
    try:
        binary = install_xray()
    except Exception as exc:
        print(f"Xray installation failed: {exc}")
        print("No node can be tested; continuing without a proxy.")
        _write_github_env({"IS_PROXY": "false"})
        return False

    selected = _try_start_from_index(links, start_index, binary)
    if selected is None:
        _write_github_env({"IS_PROXY": "false"})
        print(
            f"❌ None of the {len(links)} supplied node(s) passed both "
            "configuration validation and outbound connectivity. "
            "Continuing renewal directly without a proxy."
        )
        return False

    node, process, index = selected
    _save_state(links, index)
    _write_github_env({
        "IS_PROXY": "true",
        "PROXY_SERVER": f"http://127.0.0.1:{HTTP_PORT}",
        "SELECTED_NODE_INDEX": str(index),
    })
    print(f"[CONNECTED] Node {index}/{len(links)}: outbound HTTPS connectivity verified through the node.")
    print(f"Xray proxy is ready (local HTTP port {HTTP_PORT}, SOCKS port {SOCKS_PORT}).")
    print(f"Selected protocol: {node['protocol'].upper()}, transport: {node.get('network', 'tcp').upper()}.")
    return True


def switch_to_next_node():
    """Stop the current Xray node and switch to the next working config in NODE_LINK."""
    stop_running_xray()
    links, current_index = _load_state()
    if not links:
        return {"ok": False, "reason": "no_links", "total": 0}

    next_index = current_index + 1
    if next_index > len(links):
        return {"ok": False, "reason": "no_more_nodes", "total": len(links)}

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    try:
        binary = install_xray()
    except Exception as exc:
        print(f"Xray binary unavailable during node switch: {exc}")
        return {"ok": False, "reason": "xray_install_failed", "total": len(links)}

    selected = _try_start_from_index(links, next_index, binary)
    if selected is None:
        _save_state(links, len(links))
        return {"ok": False, "reason": "no_working_nodes", "total": len(links)}

    node, process, index = selected
    _save_state(links, index)
    proxy_url = f"http://127.0.0.1:{HTTP_PORT}"
    print(f"[SWITCHED] Node {index}/{len(links)}: outbound HTTPS connectivity verified through the new node.")
    print(f"Selected protocol: {node['protocol'].upper()}, transport: {node.get('network', 'tcp').upper()}.")
    return {
        "ok": True,
        "proxy_server": proxy_url,
        "index": index,
        "total": len(links),
        "protocol": node["protocol"].upper(),
        "transport": node.get("network", "tcp").upper(),
    }


def get_node_fingerprints():
    """Stable fingerprints of the configured nodes, in NODE_LINK order.

    Only hashes are exposed, never the links themselves, so callers can
    remember which node belongs to a user across runs even if the order
    of NODE_LINK changes.
    """
    return [hashlib.sha256(link.encode()).hexdigest() for link in _parse_links_from_env()]


def start_node(index):
    """Start Xray on exactly node ``index`` (1-based), with no scanning.

    Returns a dict like switch_to_next_node(). The caller decides which
    node to try next, which keeps per-user node assignment exact.
    """
    links = _parse_links_from_env()
    if not links or not (1 <= index <= len(links)):
        return {"ok": False, "reason": "no_such_node", "total": len(links)}
    stop_running_xray()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    try:
        binary = install_xray()
    except Exception as exc:
        print(f"Xray binary unavailable: {exc}")
        return {"ok": False, "reason": "xray_install_failed", "total": len(links)}
    selected = _try_start_order(links, [index], binary)
    if selected is None:
        return {"ok": False, "reason": "node_unreachable", "total": len(links), "index": index}
    node, process, selected_index = selected
    _save_state(links, selected_index)
    print(f"[CONNECTED] Node {selected_index}/{len(links)}: outbound HTTPS connectivity verified through the node.")
    return {
        "ok": True,
        "proxy_server": f"http://127.0.0.1:{HTTP_PORT}",
        "index": selected_index,
        "total": len(links),
        "protocol": node["protocol"].upper(),
        "transport": node.get("network", "tcp").upper(),
    }


def stop():
    stop_running_xray()
    shutil.rmtree(RUNTIME_DIR, ignore_errors=True)
    shutil.rmtree(BIN_DIR, ignore_errors=True)
    print("Xray process and temporary files cleaned up.")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "start"
    try:
        if command == "start":
            if not start():
                sys.exit(2)
        elif command == "next":
            res = switch_to_next_node()
            if not res.get("ok"):
                sys.exit(2)
            _write_github_env({
                "IS_PROXY": "true",
                "PROXY_SERVER": res["proxy_server"],
                "SELECTED_NODE_INDEX": str(res["index"]),
            })
        elif command == "stop":
            stop()
        else:
            raise ProxySetupError("Usage: python3 xray_proxy.py [start|next|stop]")
    except (ProxySetupError, urllib.error.URLError, OSError, ValueError, KeyError,
            zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print(f"Xray setup failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()