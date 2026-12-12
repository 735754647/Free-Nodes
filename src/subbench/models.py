from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .identity import v2ray_uri_key


@dataclass
class Node:
    uri: str
    scheme: str
    name: str
    clash: dict[str, Any] | None
    source: str
    latency_ms: int | None = None
    speed_mbps: float | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def canonical_key(self) -> str:
        if self.uri and self.scheme in {"vless", "vmess", "trojan", "ss"}:
            return v2ray_uri_key(self.uri)
        if self.clash:
            normalized = _canonical_proxy(self.clash)
            return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

        parsed = urlsplit(self.uri)
        return urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path, parsed.query, ""))

    def report_dict(self) -> dict[str, Any]:
        server = self.clash.get("server") if self.clash else None
        port = self.clash.get("port") if self.clash else None
        return {
            "name": self.name,
            "type": self.scheme,
            "server": server,
            "port": port,
            "source": self.source,
            "original_name": self.metadata.get("original_name"),
            "country_code": self.metadata.get("country_code"),
            "exit_ip": self.metadata.get("exit_ip"),
            "tcp_connect_ms": self.metadata.get("tcp_connect_ms"),
            "aliyun_tcp_reachable": self.metadata.get("aliyun_tcp_reachable"),
            "latency_ms": self.latency_ms,
            "speed_mbps": self.speed_mbps,
            "error": self.error,
        }


def _canonical_proxy(proxy: dict[str, Any]) -> dict[str, Any]:
    """Normalize equivalent URI/YAML defaults before deduplication."""
    normalized = {
        key: value
        for key, value in proxy.items()
        if key not in {"name", "dialer-proxy"}
    }
    scheme = str(normalized.get("type", "")).strip().lower()
    if scheme:
        normalized["type"] = scheme
    if isinstance(normalized.get("server"), str):
        normalized["server"] = normalized["server"].strip().lower()
    if "port" in normalized:
        try:
            normalized["port"] = int(normalized["port"])
        except (TypeError, ValueError):
            pass

    # URI parsers include these defaults while many Clash YAML sources omit them.
    # They describe the same node and should not defeat deduplication.
    normalized.pop("udp", None)
    if str(normalized.get("network", "tcp")).strip().lower() == "tcp":
        normalized.pop("network", None)
    if scheme == "vless":
        if str(normalized.get("encryption", "none")).strip().lower() == "none":
            normalized.pop("encryption", None)
    elif scheme == "vmess":
        if str(normalized.get("cipher", "auto")).strip().lower() == "auto":
            normalized.pop("cipher", None)
        try:
            if int(normalized.get("alterId", 0) or 0) == 0:
                normalized.pop("alterId", None)
        except (TypeError, ValueError):
            pass

    for key in ("tls", "skip-cert-verify"):
        if normalized.get(key) is False:
            normalized.pop(key, None)
    for key in ("sni", "servername", "client-fingerprint"):
        if normalized.get(key) in {None, ""}:
            normalized.pop(key, None)
    if normalized.get("sni") == normalized.get("servername"):
        # Sources may supply both names. Remove only the redundant alias, not
        # a different SNI or an alias-only value that needs parser validation.
        if scheme in {"vless", "vmess"}:
            normalized.pop("sni", None)
        elif scheme == "trojan":
            normalized.pop("servername", None)
    return normalized
