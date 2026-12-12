from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit


def _decode(value: str) -> str:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8")


def _json_value(value: str) -> Any:
    try:
        return json.loads(value) if value else ""
    except ValueError:
        return value


def v2ray_uri_key(uri: str) -> str:
    """Compare exported profiles, independent of labels and URI serialization.

    Transport defaults follow v2rayN 8.0.4 BaseFmt/VmessFmt and the fields in
    ConfigDbHandler.CompareProfileItem. Preserve additional security settings
    and SS plugin options so distinct connection configurations are not lost.
    """
    parsed = urlsplit(uri)
    scheme = parsed.scheme.lower()
    if scheme == "vmess":
        data = json.loads(_decode(uri.split("://", 1)[1].split("#", 1)[0]))
        query = {
            "type": str(data.get("net") or "tcp"),
            "security": str(data.get("tls") or ""),
            "sni": str(data.get("sni") or ""),
            "alpn": str(data.get("alpn") or ""),
            "fp": str(data.get("fp") or ""),
            "host": str(data.get("host") or ""),
            "path": str(data.get("path") or ""),
            "headerType": str(data.get("type") or "none"),
            "mode": str(data.get("type") or ""),
            "authority": str(data.get("host") or ""),
            "serviceName": str(data.get("path") or ""),
            "seed": str(data.get("path") or ""),
            "extra": str(data.get("extra") or ""),
            "insecure": str(data.get("insecure") or data.get("allowInsecure") or ""),
        }
        identity: dict[str, Any] = {
            "scheme": scheme,
            "server": str(data["add"]).strip().lower(),
            "port": int(data["port"]),
            "credential": str(data["id"]),
            "cipher": str(data.get("scy") or "auto"),
            "alter_id": int(data.get("aid") or 0),
        }
        for key in ("pcs", "vcn", "ech", "pqv"):
            if data.get(key):
                identity[key] = data[key]
    elif scheme in {"vless", "trojan", "ss"}:
        query = {key: values[0] for key, values in parse_qs(parsed.query, keep_blank_values=True).items()}
        if scheme == "ss":
            raw = uri.split("://", 1)[1].split("#", 1)[0].split("?", 1)[0]
            if "@" not in raw:
                raw = _decode(raw)
            credential, endpoint = raw.rsplit("@", 1)
            if ":" not in credential:
                credential = _decode(credential)
            method, password = credential.split(":", 1)
            parsed = urlsplit(f"ss://{endpoint}")
            identity = {"cipher": unquote(method), "credential": unquote(password)}
        else:
            identity = {"credential": unquote(parsed.netloc.rsplit("@", 1)[0])}
        identity.update(scheme=scheme, server=parsed.hostname, port=parsed.port)
        if scheme == "vless":
            identity.update(encryption=query.get("encryption", "none"), flow=query.get("flow", ""))
        if scheme == "ss" and query.get("plugin"):
            identity["plugin"] = query["plugin"]
    else:
        return uri.split("#", 1)[0]

    network = query.get("type") or "tcp"
    if network == "raw":
        network = "tcp"
    security = query.get("security", "tls" if scheme == "trojan" else "")
    identity.update(
        network=network,
        security=security if security in {"tls", "reality"} else "",
        sni=query.get("sni", ""),
        alpn=query.get("alpn", ""),
        fingerprint=query.get("fp", ""),
        public_key=query.get("pbk", ""),
        short_id=query.get("sid", ""),
        insecure=any(query.get(key, "").lower() in {"1", "true", "yes", "on"} for key in ("insecure", "allowInsecure")),
    )
    if network == "tcp":
        identity.update(
            header=query.get("headerType", "none"),
            host=query.get("host", ""),
            path=query.get("path", ""),
        )
    elif network in {"ws", "httpupgrade", "xhttp"}:
        identity.update(host=query.get("host", ""), path=query.get("path", "/"))
        if network == "xhttp":
            identity.update(mode=query.get("mode", ""), extra=_json_value(query.get("extra", "")))
    elif network == "grpc":
        identity.update(
            authority=query.get("authority", ""),
            service=query.get("serviceName", ""),
            mode=query.get("mode", "gun"),
        )
    elif network == "kcp":
        identity.update(header=query.get("headerType", "none"), seed=query.get("seed", ""))

    # Reality's optional crawler path (spx) is not a server identity field.
    for key in ("pcs", "vcn", "ech", "pqv"):
        if query.get(key):
            identity[key] = query[key]
    if query.get("fm"):
        identity["finalmask"] = _json_value(query["fm"])
    return json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
