"""Convert supported upstream subscription payloads to Clash-like proxies.

The publisher keeps one internal shape so probing, filtering, and both output
formats use the same node data.  This module deliberately ignores sing-box
selector/direct/urltest outbounds and rejects malformed or ambiguous entries.
"""
import base64
import binascii
import json
import re
import urllib.parse as url

import yaml


_PROXY_TYPES = {
    "anytls", "hysteria2", "http", "shadowsocks", "socks", "trojan",
    "vless", "vmess",
}
_CONTROL_TYPES = {"direct", "block", "dns", "selector", "urltest", "shadowtls"}


def _int_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _text(value):
    return value if isinstance(value, str) else str(value)


def _query(q, key, default=""):
    value = q.get(key, [default])
    return value[0] if value else default


def _b64(value):
    raw = value.encode() if isinstance(value, str) else value
    raw += b"=" * (-len(raw) % 4)
    for decoder in (lambda value: base64.b64decode(value, validate=True),
                    lambda value: base64.b64decode(value, altchars=b"-_", validate=True)):
        try:
            return decoder(raw).decode("utf-8-sig")
        except (ValueError, UnicodeDecodeError, binascii.Error):
            continue
    raise ValueError("invalid base64 payload")


def _tls_fields(proxy, tls, required=False):
    if tls is None:
        if required:
            raise ValueError("missing sing-box tls")
        return
    if not isinstance(tls, dict) or type(tls.get("enabled")) is not bool:
        raise ValueError("invalid sing-box tls")
    if set(tls) - {"enabled", "server_name", "insecure", "utls", "reality"}:
        raise ValueError("unsupported sing-box tls options")
    if not tls["enabled"]:
        if set(tls) - {"enabled"}:
            raise ValueError("options on disabled tls")
        return
    if "insecure" in tls and type(tls["insecure"]) is not bool:
        raise ValueError("invalid sing-box tls verification mode")
    proxy["tls"] = True
    if tls.get("server_name"):
        proxy["servername"] = _text(tls["server_name"])
    if tls.get("insecure") is True:
        proxy["skip-cert-verify"] = True
    utls = tls.get("utls")
    if utls is not None and (not isinstance(utls, dict) or set(utls) != {"enabled", "fingerprint"} or type(utls["enabled"]) is not bool):
        raise ValueError("unsupported sing-box utls")
    if isinstance(utls, dict) and utls["enabled"] and utls.get("fingerprint"):
        proxy["client-fingerprint"] = _text(utls["fingerprint"])
    elif isinstance(utls, dict) and utls["enabled"]:
        raise ValueError("missing sing-box fingerprint")
    elif isinstance(utls, dict) and utls.get("fingerprint"):
        raise ValueError("fingerprint on disabled utls")
    reality = tls.get("reality")
    if reality is not None and (not isinstance(reality, dict) or set(reality) - {"enabled", "public_key", "short_id"} or type(reality.get("enabled")) is not bool):
        raise ValueError("unsupported sing-box reality")
    if isinstance(reality, dict) and reality["enabled"]:
        if not reality.get("public_key"):
            raise ValueError("missing sing-box reality public key")
        opts = {}
        if reality.get("public_key"):
            opts["public-key"] = _text(reality["public_key"])
        if reality.get("short_id"):
            opts["short-id"] = _text(reality["short_id"])
        if opts:
            proxy["reality-opts"] = opts


def _transport_fields(proxy, transport):
    if transport is None:
        return
    if not isinstance(transport, dict):
        raise ValueError("invalid sing-box transport")
    kind = transport.get("type", "")
    if kind == "ws":
        if set(transport) - {"type", "path", "headers"}:
            raise ValueError("unsupported sing-box websocket options")
        if transport.get("path") is not None and not isinstance(transport["path"], str):
            raise ValueError("invalid sing-box websocket path")
        if transport.get("headers") is not None and (not isinstance(transport["headers"], dict) or set(transport["headers"]) - {"Host"}):
            raise ValueError("unsupported sing-box websocket headers")
        proxy["network"] = "ws"
        ws = {}
        if transport.get("path") is not None:
            ws["path"] = _text(transport["path"])
        headers = transport.get("headers")
        if isinstance(headers, dict) and headers.get("Host"):
            ws["headers"] = {"Host": _text(headers["Host"])}
        proxy["ws-opts"] = ws
    elif kind == "grpc":
        if set(transport) - {"type", "service_name"}:
            raise ValueError("unsupported sing-box grpc options")
        proxy["network"] = "grpc"
        proxy["grpc-opts"] = {
            "grpc-service-name": _text(transport.get("service_name", ""))
        }
    else:
        raise ValueError("unsupported sing-box transport")


def singbox_outbound(outbound):
    """Return one Clash-like proxy or None for a non-proxy outbound."""
    if not isinstance(outbound, dict):
        return None
    kind = _text(outbound.get("type", "")).lower()
    if kind in _CONTROL_TYPES or kind not in _PROXY_TYPES:
        return None
    host = outbound.get("server")
    port = _int_port(outbound.get("server_port"))
    tag = outbound.get("tag")
    if not host or not isinstance(host, str) or port is None or not tag:
        return None
    mapped = {"shadowsocks": "ss", "socks": "socks5"}.get(kind, kind)
    fields = {"type", "tag", "server", "server_port", "tls", "transport"}
    fields |= {
        "vless": {"uuid", "flow"}, "vmess": {"uuid", "alterId", "security"},
        "shadowsocks": {"method", "password"}, "anytls": {"password"},
        "hysteria2": {"password", "obfs"}, "trojan": {"password"},
        "http": {"username", "password"}, "socks": {"username", "password", "version"},
    }.get(kind, set())
    if set(outbound) - fields:
        raise ValueError("unsupported sing-box outbound options")
    proxy = {"name": _text(tag), "type": mapped, "server": _text(host), "port": port}
    if mapped in ("vless", "vmess"):
        if not outbound.get("uuid"):
            return None
        proxy["uuid"] = _text(outbound["uuid"])
        if mapped == "vmess":
            proxy["alterId"] = int(outbound.get("alterId", 0))
            proxy["cipher"] = _text(outbound.get("security", "auto"))
        elif outbound.get("flow"):
            if not isinstance(outbound.get("tls"), dict) or outbound["tls"].get("enabled") is not True:
                raise ValueError("vless flow requires tls")
            if outbound["flow"] != "xtls-rprx-vision":
                raise ValueError("unsupported vless flow")
            proxy["flow"] = _text(outbound["flow"])
    elif mapped in ("ss", "anytls", "hysteria2", "trojan"):
        if not outbound.get("password"):
            return None
        proxy["password"] = _text(outbound["password"])
        if mapped == "ss":
            if not outbound.get("method"):
                return None
            proxy["cipher"] = _text(outbound["method"])
        if mapped == "hysteria2" and isinstance(outbound.get("obfs"), dict):
            obfs = outbound["obfs"]
            if set(obfs) - {"type", "password"}:
                raise ValueError("unsupported sing-box hysteria obfuscation")
            if obfs.get("type"):
                proxy["obfs"] = _text(obfs["type"])
                if obfs.get("password") is not None:
                    proxy["obfs-password"] = _text(obfs["password"])
    elif mapped in ("http", "socks5"):
        if outbound.get("username") is not None:
            proxy["username"] = _text(outbound["username"])
        if outbound.get("password") is not None:
            proxy["password"] = _text(outbound["password"])
        if mapped == "socks5" and str(outbound.get("version", "5")) != "5":
            return None
    _tls_fields(proxy, outbound.get("tls"), required=mapped in ("anytls", "hysteria2", "trojan"))
    _transport_fields(proxy, outbound.get("transport"))
    return proxy


def _uri_proxy(link):
    parsed = url.urlsplit(link.strip())
    scheme = parsed.scheme.lower()
    name = url.unquote(parsed.fragment or "") or scheme
    q = url.parse_qs(parsed.query, keep_blank_values=True)
    if any(len(values) != 1 for values in q.values()):
        return None
    host = parsed.hostname
    port = parsed.port
    if scheme == "vmess":
        payload = json.loads(_b64(parsed.path or parsed.netloc))
        if not isinstance(payload, dict):
            return None
        if set(payload) - {"v", "ps", "add", "port", "id", "aid", "scy", "net", "type", "host", "path", "tls", "sni", "fp"}:
            return None
        if payload.get("net", "tcp") not in ("tcp", "ws") or payload.get("type", "none") != "none":
            return None
        host = payload.get("add")
        port = _int_port(payload.get("port"))
        if not host or port is None or not payload.get("id"):
            return None
        proxy = {"name": url.unquote(payload.get("ps", name)), "type": "vmess",
                 "server": _text(host), "port": port, "uuid": _text(payload["id"]),
                 "alterId": int(payload.get("aid", 0)),
                 "cipher": _text(payload.get("scy", "auto"))}
        if payload.get("tls"):
            proxy["tls"] = True
            if payload.get("sni"):
                proxy["servername"] = _text(payload["sni"])
        if payload.get("net") == "ws":
            proxy["network"] = "ws"
            proxy["ws-opts"] = {"path": payload.get("path", "/")}
            if payload.get("host"):
                proxy["ws-opts"]["headers"] = {"Host": payload["host"]}
        return proxy
    if scheme == "ss" and not host:
        decoded = _b64((parsed.netloc or parsed.path).split("#", 1)[0])
        if "@" in decoded:
            credentials, address = decoded.rsplit("@", 1)
            method, password = credentials.split(":", 1)
            host, port_text = address.rsplit(":", 1)
            port = _int_port(port_text)
        else:
            return None
        return {"name": name, "type": "ss", "server": host, "port": port,
                "cipher": method, "password": password} if port else None
    if scheme == "ss":
        encoded = parsed.username or ""
        credentials = _b64(url.unquote(encoded))
        method, password = credentials.split(":", 1)
        return {"name": name, "type": "ss", "server": host, "port": port,
                "cipher": method, "password": password} if host and port else None
    if scheme in ("socks", "socks5", "http", "https"):
        if not host or port is None:
            return None
        kind = "socks5" if scheme.startswith("socks") else "http"
        proxy = {"name": name, "type": kind, "server": host, "port": port}
        if parsed.username is not None:
            proxy["username"] = url.unquote(parsed.username)
        if parsed.password is not None:
            proxy["password"] = url.unquote(parsed.password)
        if scheme == "https":
            proxy["tls"] = True
        return proxy
    if scheme in ("hy2", "hysteria2", "anytls", "trojan", "vless"):
        if not host or port is None:
            return None
        allowed = {"encryption", "security", "sni", "allowInsecure", "insecure", "fp", "flow", "pbk", "sid", "type", "path", "host", "serviceName"}
        if set(q) - allowed:
            return None
        user = url.unquote(parsed.username or "")
        kind = "hysteria2" if scheme in ("hy2", "hysteria2") else scheme
        proxy = {"name": name, "type": kind, "server": host, "port": port}
        if kind == "vless":
            if not user:
                return None
            proxy["uuid"] = user
        else:
            if not user:
                return None
            proxy["password"] = user
        security = _query(q, "security")
        if kind in ("vless", "trojan") and security in ("tls", "reality"):
            proxy["tls"] = True
        elif kind in ("vless", "trojan") and security not in ("", "none"):
            return None
        if kind in ("trojan", "anytls", "hysteria2") and security not in ("", "tls"):
            return None
        if kind == "hysteria2" and any(k in q for k in ("obfs", "obfs-password")):
            return None
        if kind in ("anytls", "hysteria2") and any(k in q for k in ("type", "path", "host", "serviceName")):
            return None
        transport = _query(q, "type", "tcp")
        if kind == "trojan" and transport != "tcp":
            return None
        if kind == "vless" and transport not in ("tcp", "ws", "grpc"):
            return None
        if kind == "vless" and transport == "grpc" and security not in ("tls", "reality"):
            return None
        if (_query(q, "allowInsecure") not in ("", "0", "false", "1", "true")
                or _query(q, "insecure") not in ("", "0", "false", "1", "true")
                or (_query(q, "allowInsecure") in ("1", "true") and _query(q, "insecure") in ("1", "true"))):
            return None
        if _query(q, "sni"):
            proxy["servername"] = _query(q, "sni")
        if _query(q, "allowInsecure") in ("1", "true") or _query(q, "insecure") in ("1", "true"):
            proxy["skip-cert-verify"] = True
        if _query(q, "fp"):
            proxy["client-fingerprint"] = _query(q, "fp")
        if _query(q, "flow"):
            if kind != "vless" or _query(q, "flow") != "xtls-rprx-vision" or security not in ("tls", "reality"):
                return None
            proxy["flow"] = _query(q, "flow")
        if security == "reality":
            proxy["reality-opts"] = {}
            if _query(q, "pbk"):
                proxy["reality-opts"]["public-key"] = _query(q, "pbk")
            if _query(q, "sid"):
                proxy["reality-opts"]["short-id"] = _query(q, "sid")
        transport = _query(q, "type", "tcp")
        if transport == "ws":
            if kind != "vless" or security not in ("tls", "reality"):
                return None
            proxy["network"] = "ws"
            proxy["ws-opts"] = {"path": _query(q, "path", "/")}
            if _query(q, "host"):
                proxy["ws-opts"]["headers"] = {"Host": _query(q, "host")}
        elif transport == "grpc":
            if kind != "vless" or security not in ("tls", "reality"):
                return None
            proxy["network"] = "grpc"
            proxy["grpc-opts"] = {"grpc-service-name": _query(q, "serviceName")}
        return proxy
    return None


def _link_payload(text):
    links = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "://" not in line:
            continue
        try:
            proxy = _uri_proxy(line)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError):
            proxy = None
        if proxy:
            links.append(proxy)
    return links


def parse_payload(raw):
    """Parse Clash YAML, sing-box JSON, URI lines, or Base64 URI lines."""
    if isinstance(raw, str):
        raw = raw.encode()
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > 4194304:
        raise ValueError("large source")
    raw = bytes(raw)
    text = raw.decode("utf-8-sig", errors="strict").strip()
    obj = None
    if text.startswith(("{", "[")):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = None
    if isinstance(obj, dict) and isinstance(obj.get("outbounds"), list):
        return [p for p in (singbox_outbound(x) for x in obj["outbounds"][:5000]) if p]
    if isinstance(obj, dict) and isinstance(obj.get("proxies"), list):
        return [dict(x) for x in obj["proxies"][:5000] if isinstance(x, dict)]
    if text and "://" in text:
        links = _link_payload(text)
        if links:
            return links
        if any(re.match(r"(?i)(vmess|vless|ss|trojan|hysteria2|hy2|anytls|socks5?|https?)://", line.strip()) for line in text.splitlines()):
            raise ValueError("unsupported or lossy proxy URI")
    try:
        if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)) for t in yaml.scan(raw)):
            raise ValueError("yaml references")
        y = yaml.safe_load(raw)
        if isinstance(y, dict) and isinstance(y.get("outbounds"), list):
            return [p for p in (singbox_outbound(x) for x in y["outbounds"][:5000]) if p]
        if isinstance(y, dict) and isinstance(y.get("proxies"), list):
            return [dict(x) for x in y["proxies"][:5000] if isinstance(x, dict)]
    except yaml.YAMLError:
        pass
    try:
        decoded = _b64("".join(text.split()))
    except (ValueError, UnicodeDecodeError):
        decoded = ""
    if decoded and decoded != text:
        links = _link_payload(decoded)
        if links:
            return links
        if decoded and any(re.match(r"(?i)(vmess|vless|ss|trojan|hysteria2|hy2|anytls|socks5?|https?)://", line.strip()) for line in decoded.splitlines()):
            raise ValueError("unsupported or lossy proxy URI")
    raise ValueError("unsupported subscription format")
