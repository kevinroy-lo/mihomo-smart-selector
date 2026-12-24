# Adapted from subweb/deploy/gateway/app.py (81c1e3ad6028). No DNS pinning.
import base64,json,urllib.parse
def uri_host(host):
    return '[' + host + ']' if ':' in host and not host.startswith('[') else host

def outbound_to_uri(ob):
    """把 sing-box outbound 转成客户端可导入的 URI；SCE 不支持的协议在此兜底。"""
    kind = ob.get("type")
    host = str(ob.get("server") or "").strip()
    if not host:
        return None
    port = int(ob.get("server_port") or 443)
    tag = str(ob.get("tag") or kind)
    name = urllib.parse.quote(tag, safe="")
    tls = ob.get("tls") or {}
    sni = str(tls.get("server_name") or host)
    tr = ob.get("transport") or {}
    insecure = bool(tls.get("insecure"))

    if kind in ("hysteria2", "anytls"):
        q = [("sni", sni)]
        if insecure:
            q.append(("insecure", "1"))
        obfs = ob.get("obfs") or {}
        if obfs.get("type"):
            q.append(("obfs", str(obfs["type"])))
            q.append(("obfs-password", str(obfs.get("password") or "")))
        address = "[" + host + "]" if ":" in host else host
        return "{}://{}@{}:{}?{}#{}".format(
            kind, urllib.parse.quote(str(ob.get("password") or ""), safe=""),
            address, port, urllib.parse.urlencode(q), name)

    if kind == "vless":
        q = [("encryption", "none"), ("type", tr.get("type") or "tcp")]
        reality = tls.get("reality") or {}
        if reality.get("enabled"):
            q.append(("security", "reality"))
            if reality.get("public_key"):
                q.append(("pbk", str(reality["public_key"])))
            if reality.get("short_id"):
                q.append(("sid", str(reality["short_id"])))
            if sni:
                q.append(("sni", sni))
        elif tls.get("enabled"):
            q.append(("security", "tls"))
            if sni:
                q.append(("sni", sni))
            if insecure:
                q.append(("allowInsecure", "1"))
        else:
            q.append(("security", "none"))
        fp = (tls.get("utls") or {}).get("fingerprint")
        if fp:
            q.append(("fp", str(fp)))
        if ob.get("flow"):
            q.append(("flow", str(ob["flow"])))
        if tr.get("type") == "ws":
            # Transport type is set once above.
            q.append(("path", str(tr.get("path") or "/")))
            ws_host = (tr.get("headers") or {}).get("Host")
            if ws_host:
                q.append(("host", str(ws_host)))
        elif tr.get("type") == "grpc":
            # Transport type is set once above.
            q.append(("serviceName", str(tr.get("service_name") or "")))
        return "vless://{}@{}:{}?{}#{}".format(
            urllib.parse.quote(str(ob.get("uuid") or ""), safe=""),
            "[" + host + "]" if ":" in host else host, port, urllib.parse.urlencode(q), name)

    if kind == "trojan":
        q = [("security", "tls"), ("sni", sni)]
        if insecure:
            q.append(("allowInsecure", "1"))
        return "trojan://{}@{}:{}?{}#{}".format(
            urllib.parse.quote(str(ob.get("password") or ""), safe=""),
            uri_host(host), port, urllib.parse.urlencode(q), name)

    if kind == "vmess":
        payload = {"v": "2", "ps": tag, "add": host, "port": str(port),
                   "id": str(ob.get("uuid") or ""), "aid": "0", "scy": "auto",
                   "net": tr.get("type") or "tcp", "type": "none", "host": ""}
        if tr.get("type") == "ws":
            payload["path"] = str(tr.get("path") or "/")
            payload["host"] = str((tr.get("headers") or {}).get("Host") or "")
        if tls.get("enabled"):
            payload["tls"] = "tls"
            payload["sni"] = sni
        return "vmess://" + base64.b64encode(
            json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii") + "#" + name

    if kind in ("http", "socks"):
        # 原样传递：Open-Box 用这些字段连通后才标记 alive，字符串 "null"/"None"
        # 也可能是机场真实凭据，不能擅自清空。
        user = str(ob.get("username") or "")
        pw = str(ob.get("password") or "")
        auth = ""
        if user or pw:
            auth = "{}:{}@".format(urllib.parse.quote(user, safe=""),
                                   urllib.parse.quote(pw, safe=""))
        if kind == "http":
            scheme = "https" if tls.get("enabled") else "http"
        else:
            scheme = "socks5"
        address = "[" + host + "]" if ":" in host else host
        # TLS HTTP proxies need the SNI and cert policy in the link: without
        # them Shadowrocket verifies the certificate against the IP (often a
        # shared/IP-only cert) and every delay test fails at TLS.
        q = []
        if tls.get("enabled"):
            if sni:
                q.append(("sni", sni))
                if sni != host:
                    q.append(("peer", sni))
            if insecure:
                q.append(("allowInsecure", "1"))
        query = ("?" + urllib.parse.urlencode(q)) if q else ""
        return f"{scheme}://{auth}{address}:{port}{query}#{name}"

    if kind == "shadowsocks":
        method = str(ob.get("method") or "")
        pw = str(ob.get("password") or "")
        token = base64.urlsafe_b64encode(f"{method}:{pw}".encode("utf-8")).decode("ascii")
        return f"ss://{token}@{uri_host(host)}:{port}#{name}"

    return None
