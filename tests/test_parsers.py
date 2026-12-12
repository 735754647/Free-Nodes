import base64
import json
import unittest

import yaml

from subbench.models import Node
from subbench.parsers import clash_to_uri, parse_document, parse_uri


class ParserTests(unittest.TestCase):
    def test_vless_ws(self):
        node = parse_uri(
            "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=none&security=tls&type=ws&host=cdn.example.com&path=%2Fws&sni=example.com#demo",
            "test",
        )
        self.assertEqual(node.clash["type"], "vless")
        self.assertEqual(node.clash["ws-opts"]["headers"]["Host"], "cdn.example.com")
        self.assertTrue(node.clash["tls"])

    def test_vless_xhttp_options_are_preserved(self):
        node = parse_uri(
            "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=none&security=tls&type=xhttp&path=%2Fedge&mode=auto&extra=%7B%22xPaddingBytes%22%3A%22100-200%22%7D#demo",
            "test",
        )
        self.assertEqual(node.clash["network"], "xhttp")
        self.assertEqual(node.clash["xhttp-opts"]["path"], "/edge")
        self.assertEqual(node.clash["xhttp-opts"]["mode"], "auto")
        self.assertEqual(node.clash["xhttp-opts"]["extra"]["xPaddingBytes"], "100-200")

    def test_vless_xhttp_invalid_extra_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "invalid XHTTP extra"):
            parse_uri(
                "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=none&type=xhttp&extra=not-json",
                "test",
            )

    def test_vless_non_none_encryption_is_rejected_for_mihomo(self):
        with self.assertRaisesRegex(ValueError, "unsupported VLESS encryption"):
            parse_uri(
                "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=mlkem768x25519plus.native.0rtt.secret",
                "test",
            )

    def test_document_reports_skipped_vless_encryption(self):
        skipped: list[str] = []
        nodes = parse_document(
            "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=mlkem768x25519plus.native.0rtt.secret",
            "test-source",
            skipped,
        )
        self.assertEqual(nodes, [])
        self.assertEqual(len(skipped), 1)
        self.assertIn("test-source", skipped[0])

    def test_clash_vless_non_none_encryption_is_rejected(self):
        skipped: list[str] = []
        nodes = parse_document(
            "proxies:\n"
            "  - name: bad\n"
            "    type: vless\n"
            "    server: example.com\n"
            "    port: 443\n"
            "    uuid: 00000000-0000-4000-8000-000000000001\n"
            "    encryption: mlkem768x25519plus.native.0rtt.secret\n",
            "test",
            skipped,
        )
        self.assertEqual(nodes, [])
        self.assertEqual(len(skipped), 1)

    def test_vmess_base64_subscription(self):
        payload = {
            "v": "2",
            "ps": "demo",
            "add": "example.com",
            "port": "443",
            "id": "00000000-0000-4000-8000-000000000001",
            "aid": "0",
            "scy": "auto",
            "net": "ws",
            "host": "cdn.example.com",
            "path": "/ws",
            "tls": "tls",
        }
        uri = "vmess://" + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        subscription = base64.b64encode(uri.encode()).decode()
        nodes = parse_document(subscription, "test")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].scheme, "vmess")
        self.assertEqual(nodes[0].clash["network"], "ws")

    def test_clash_yaml(self):
        text = """
proxies:
  - name: demo
    type: trojan
    server: example.com
    port: 443
    password: secret
    sni: example.com
"""
        nodes = parse_document(text, "test")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].clash["type"], "trojan")
        self.assertIn("trojan://", nodes[0].uri)

    def test_clash_xhttp_round_trip_keeps_path(self):
        text = """
proxies:
  - name: demo
    type: vless
    server: example.com
    port: 443
    uuid: 00000000-0000-4000-8000-000000000001
    network: xhttp
    xhttp-opts:
      path: /edge
      mode: auto
"""
        nodes = parse_document(text, "test")
        self.assertEqual(len(nodes), 1)
        self.assertIn("type=xhttp", nodes[0].uri)
        self.assertIn("path=%2Fedge", nodes[0].uri)

    def test_duplicate_fragments_share_key(self):
        first = parse_uri(
            "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=none&type=tcp#one",
            "a",
        )
        second = parse_uri(
            "vless://00000000-0000-4000-8000-000000000001@example.com:443?encryption=none&type=tcp#two",
            "b",
        )
        self.assertEqual(first.canonical_key(), second.canonical_key())

    def test_uri_and_yaml_defaults_share_deduplication_key(self):
        uri_node = parse_uri(
            "vmess://eyJhZGQiOiJFeGFtcGxlLmNvbSIsInBvcnQiOiI0NDMiLCJpZCI6IjAwMDAwMDAwLTAwMDAtNDAwMC04MDAwLTAwMDAwMDAwMDAwMSIsImFpZCI6IjAiLCJzY3kiOiJhdXRvIiwibmV0IjoidGNwIn0=",
            "uri",
        )
        yaml_node = parse_document(
            "proxies:\n"
            "  - name: another label\n"
            "    type: vmess\n"
            "    server: example.com\n"
            "    port: 443\n"
            "    uuid: 00000000-0000-4000-8000-000000000001\n",
            "yaml",
        )[0]
        self.assertEqual(uri_node.canonical_key(), yaml_node.canonical_key())

    def test_deduplication_keeps_different_transport_parameters(self):
        first = Node(
            uri="",
            scheme="vmess",
            name="one",
            clash={
                "name": "one",
                "type": "vmess",
                "server": "example.com",
                "port": 443,
                "uuid": "id",
                "network": "ws",
                "ws-opts": {"path": "/one"},
            },
            source="one",
        )
        second = Node(
            uri="",
            scheme="vmess",
            name="two",
            clash={
                **first.clash,
                "name": "two",
                "ws-opts": {"path": "/two"},
            },
            source="two",
        )
        self.assertNotEqual(first.canonical_key(), second.canonical_key())

    def test_shadowsocks_legacy_cipher_is_normalized(self):
        credential = base64.urlsafe_b64encode(b"chacha20-poly1305:secret").decode().rstrip("=")
        node = parse_uri(f"ss://{credential}@example.com:443#legacy", "test")
        self.assertEqual(node.clash["cipher"], "chacha20-ietf-poly1305")
        reparsed = parse_uri(node.uri, "test")
        self.assertEqual(reparsed.clash["cipher"], "chacha20-ietf-poly1305")

    def test_invalid_shadowsocks_cipher_is_rejected(self):
        credential = base64.urlsafe_b64encode(b"ss:secret").decode().rstrip("=")
        with self.assertRaisesRegex(ValueError, "unsupported Shadowsocks cipher"):
            parse_uri(f"ss://{credential}@example.com:443#invalid", "test")


class VmessCipherTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "add": "example.com",
            "port": "443",
            "id": "00000000-0000-4000-8000-000000000001",
            "net": "grpc",
            "path": "service",
            "tls": "tls",
            "sni": "cdn.example.com",
            "fp": "chrome",
            "custom": "preserved",
        }
        self.proxy = {
            "name": "demo",
            "type": "vmess",
            "server": self.payload["add"],
            "port": 443,
            "uuid": self.payload["id"],
            "alterId": 0,
        }

    def uri(self, payload):
        encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        return f"vmess://{encoded}#fragment"

    def decode(self, uri):
        encoded = uri.split("://", 1)[1].split("#", 1)[0]
        return json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))

    def test_missing_cipher_defaults_to_auto_in_both_formats(self):
        for document in (self.uri(self.payload), yaml.safe_dump({"proxies": [self.proxy]})):
            with self.subTest(document_type=document[:8]):
                node, = parse_document(document, "test")
                self.assertEqual(node.clash["cipher"], "auto")
                self.assertEqual(self.decode(node.uri)["scy"], "auto")

    def test_normalized_cipher_is_preserved_in_both_subscription_formats(self):
        cases = [
            (None, "auto"), ("", "auto"), ("  ", "auto"), (" AUTO ", "auto"),
            (" NONE ", "none"), ("None", "none"), ("zero", "zero"), ("aes-128-cfb", "aes-128-cfb"),
            ("aes-128-gcm", "aes-128-gcm"), ("chacha20-poly1305", "chacha20-poly1305"),
        ]
        for cipher, expected in cases:
            with self.subTest(cipher=cipher):
                payload = {**self.payload, "scy": cipher}
                node = parse_uri(self.uri(payload), "test")
                self.assertEqual(node.clash["cipher"], expected)
                self.assertEqual(self.decode(node.uri), {**payload, "scy": expected})
                self.assertTrue(node.uri.endswith("#fragment"))
                document = yaml.safe_dump({"proxies": [{**self.proxy, "cipher": cipher}]})
                clash_node, = parse_document(document, "test")
                self.assertEqual(clash_node.clash["cipher"], expected)
                self.assertEqual(self.decode(clash_node.uri)["scy"], expected)

    def test_invalid_cipher_is_reported_without_discarding_valid_nodes(self):
        for cipher in ("null", "unknown", "aes-256-gcm", False, 0, [], {}):
            documents = [
                self.uri({**self.payload, "scy": cipher}) + "\n" + self.uri(self.payload),
                yaml.safe_dump({"proxies": [{**self.proxy, "cipher": cipher}, self.proxy]}),
            ]
            for document in documents:
                with self.subTest(cipher=cipher, document_type=document[:8]):
                    skipped = []
                    nodes = parse_document(document, "test-source", skipped)
                    self.assertEqual(len(nodes), 1)
                    self.assertEqual(nodes[0].clash["cipher"], "auto")
                    self.assertEqual(len(skipped), 1)
                    self.assertIn("test-source: unsupported VMess cipher", skipped[0])

    def test_direct_clash_export_does_not_stringify_null_cipher(self):
        uri = clash_to_uri({**self.proxy, "cipher": None})
        self.assertEqual(self.decode(uri)["scy"], "auto")
        with self.assertRaisesRegex(ValueError, "unsupported VMess cipher"):
            clash_to_uri({**self.proxy, "cipher": "null"})


if __name__ == "__main__":
    unittest.main()
