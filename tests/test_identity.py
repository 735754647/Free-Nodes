import base64
import json
import unittest
from copy import deepcopy
from urllib.parse import urlencode

from subbench.identity import v2ray_uri_key
from subbench.parsers import parse_clash_proxy, parse_uri


class IdentityTests(unittest.TestCase):
    def vless(self, **query):
        return "vless://user@example.com:443?" + urlencode(query)

    def vmess(self, **changes):
        data = {
            "add": "example.com", "port": "443", "id": "user",
            "net": "ws", "host": "cdn.example.com", "path": "/edge",
            "tls": "tls", "sni": "cdn.example.com", **changes,
        }
        return "vmess://" + base64.urlsafe_b64encode(json.dumps(data).encode()).decode()

    def test_redundant_yaml_sni_does_not_defeat_candidate_deduplication(self):
        uri = self.vless(type="ws", security="tls", sni="cdn.example.com", path="/edge")
        first = parse_uri(uri, "uri")
        proxy = {**first.clash, "name": "yaml label", "sni": "cdn.example.com", "skip-cert-verify": False}
        original = deepcopy(proxy)
        second = parse_clash_proxy(proxy, "yaml")
        self.assertEqual(first.canonical_key(), second.canonical_key())
        self.assertEqual(proxy, original)
        second = parse_clash_proxy({**proxy, "servername": "different.example.com"}, "yaml")
        self.assertNotEqual(first.canonical_key(), second.canonical_key())

    def test_redundant_trojan_servername_does_not_defeat_deduplication(self):
        first = parse_uri("trojan://secret@example.com:443?sni=cdn.example.com", "uri")
        second = parse_clash_proxy({**first.clash, "servername": "cdn.example.com"}, "yaml")
        self.assertEqual(first.canonical_key(), second.canonical_key())

    def test_query_order_encoding_labels_and_defaults(self):
        first = "vless://user@example.com:443?type=ws&path=%2fedge&security=none#one"
        second = "vless://user@example.com:443?encryption=none&path=/edge&type=ws#two"
        self.assertEqual(v2ray_uri_key(first), v2ray_uri_key(second))
        self.assertEqual(v2ray_uri_key(self.vless()), v2ray_uri_key(self.vless(type="raw", headerType="none")))

    def test_vmess_json_defaults_names_and_serialization(self):
        first = self.vmess(ps="one", port=443)
        second = self.vmess(ps="two", v="2", aid="0", scy="auto", type="none", fp="", alpn="")
        self.assertEqual(v2ray_uri_key(first), v2ray_uri_key(second))

    def test_shadowsocks_base64_forms_share_identity(self):
        credential = base64.urlsafe_b64encode(b"aes-128-gcm:secret").decode().rstrip("=")
        full = base64.urlsafe_b64encode(b"aes-128-gcm:secret@example.com:443").decode()
        self.assertEqual(v2ray_uri_key(f"ss://{credential}@example.com:443#one"), v2ray_uri_key(f"ss://{full}#two"))

    def test_real_connection_differences_are_preserved(self):
        base = dict(type="ws", security="tls", sni="cdn.example.com", path="/edge", host="cdn.example.com", fp="chrome", alpn="h2")
        first = self.vless(**base)
        variants = [
            first.replace("user@", "another@"),
            first.replace(":443?", ":8443?"),
            *(self.vless(**{**base, key: value}) for key, value in {
                "path": "/other", "sni": "other.example.com", "host": "other.example.com",
                "fp": "firefox", "alpn": "http/1.1", "security": "none",
            }.items()),
        ]
        for variant in variants:
            with self.subTest(variant_index=variants.index(variant)):
                self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(variant))

    def test_grpc_defaults_and_uri_only_fields(self):
        base = dict(type="grpc", serviceName="edge")
        first = self.vless(**base)
        self.assertEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**base, mode="gun")))
        for changes in ({"authority": "edge.example.com"}, {"mode": "multi"}, {"serviceName": "other"}):
            second = self.vless(**{**base, **changes})
            self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(second))
            self.assertNotEqual(parse_uri(first, "test").canonical_key(), parse_uri(second, "test").canonical_key())

    def test_reality_keys_are_preserved_but_spider_path_is_ignored(self):
        base = dict(type="tcp", security="reality", pbk="public-key", sid="01", flow="xtls-rprx-vision")
        first = self.vless(**base)
        self.assertEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**base, spx="/")))
        for key, value in {"pbk": "another-key", "sid": "02", "flow": ""}.items():
            self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**{**base, key: value})))

    def test_xhttp_json_serialization_and_transport_values(self):
        base = dict(type="xhttp", path="/edge", host="cdn.example.com", mode="auto")
        first = self.vless(**base, extra='{"a":1,"b":2}')
        self.assertEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**base, extra='{ "b": 2, "a": 1 }')))
        self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**base, extra='{"a":2,"b":2}')))
        self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(self.vless(**{**base, "mode": "stream-up"}, extra='{"a":1,"b":2}')))

    def test_passwords_and_plugins_remain_distinct(self):
        first = "trojan://secret@example.com:443?sni=example.com"
        self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(first.replace("secret@", "other@")))
        first = "ss://aes-128-gcm:secret@example.com:443"
        self.assertNotEqual(v2ray_uri_key(first), v2ray_uri_key(first + "?plugin=obfs-local%3Bobfs%3Dhttp"))

    def test_yaml_connection_fields_survive_conversion_before_deduplication(self):
        for scheme in ("vless", "vmess", "trojan"):
            proxy = {
                "type": scheme, "name": "first", "server": "example.com", "port": 443,
                "uuid": "user", "password": "secret", "tls": True,
                "servername": "cdn.example.com", "sni": "cdn.example.com",
                "network": "grpc", "grpc-opts": {"grpc-service-name": "edge"},
                "client-fingerprint": "chrome", "alpn": ["h2"],
            }
            first = parse_clash_proxy(proxy, "yaml")
            changes = [
                {"grpc-opts": {"grpc-service-name": "other"}},
                {"grpc-opts": {"grpc-service-name": "edge", "grpc-authority": "other.example.com"}},
                {"grpc-opts": {"grpc-service-name": "edge", "grpc-mode": "multi"}},
                {"client-fingerprint": "firefox"}, {"alpn": ["http/1.1"]},
                {"skip-cert-verify": True},
            ]
            for change in changes:
                with self.subTest(scheme=scheme, changed_field=next(iter(change))):
                    second = parse_clash_proxy({**proxy, **change}, "yaml")
                    self.assertNotEqual(first.canonical_key(), second.canonical_key())

    def test_yaml_ss_plugins_are_preserved(self):
        proxy = {"name": "ss", "type": "ss", "server": "example.com", "port": 443, "cipher": "aes-128-gcm", "password": "secret"}
        first = parse_clash_proxy(proxy, "yaml")
        second = parse_clash_proxy({**proxy, "plugin": "v2ray-plugin", "plugin-opts": {"mode": "websocket", "path": "/edge", "tls": True}}, "yaml")
        self.assertNotEqual(first.canonical_key(), second.canonical_key())
        self.assertEqual(parse_uri(second.uri, "round-trip").clash["plugin-opts"], second.clash["plugin-opts"])

    def test_clash_only_nodes_preserve_credentials_and_transport_fields(self):
        proxy = {"name": "one", "type": "anytls", "server": "example.com", "port": 443, "password": "secret"}
        first = parse_clash_proxy(proxy, "first-source")
        same = parse_clash_proxy({**proxy, "name": "two"}, "other-source")
        other = parse_clash_proxy({**proxy, "password": "other"}, "other-source")
        self.assertEqual(first.canonical_key(), same.canonical_key())
        self.assertNotEqual(first.canonical_key(), other.canonical_key())


if __name__ == "__main__":
    unittest.main()
