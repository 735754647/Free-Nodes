import unittest
from unittest.mock import patch

import requests

from subbench.parsers import parse_document
from subbench.sources import (
    SourceSpec,
    _extract_cfmem_subscription_urls,
    _is_cfmem_landing_page,
    fetch_sources,
)
from test_sources import DummyResponse


HOME = "https://www.cfmem.com/"
SUBSCRIPTION_PAGE = "https://www.cfmem.com/free-subscription/"
TOKEN = "a" * 64
MIHOMO_URL = f"https://nodebuf.com/node-sub/{TOKEN}/mihomo"
V2RAY_URL = f"https://nodebuf.com/node-sub/{TOKEN}/v2ray"
ARTICLE_HTML = (
    f'<a href="{V2RAY_URL}">V2Ray \u8ba2\u9605\u94fe\u63a5</a>'
    f'<a href="{MIHOMO_URL}">Clash \u8ba2\u9605\u94fe\u63a5</a>'
)
MIHOMO_SUBSCRIPTION = """proxies:
  - name: anytls
    type: anytls
    server: anytls.example
    port: 443
    password: secret
    sni: anytls.example
  - name: hysteria
    type: hysteria
    server: hysteria.example
    port: 443
    auth-str: secret
    up: 10 Mbps
    down: 50 Mbps
"""
V2RAY_SUBSCRIPTION = "vless://id@example.com:443?encryption=none#sample"


class CfmemSourceTests(unittest.TestCase):
    def test_only_recognizes_cfmem_homepage(self):
        self.assertTrue(_is_cfmem_landing_page(HOME))
        self.assertTrue(_is_cfmem_landing_page("https://cfmem.com"))
        self.assertFalse(_is_cfmem_landing_page(SUBSCRIPTION_PAGE))
        self.assertFalse(_is_cfmem_landing_page(HOME + "?page=2"))
        self.assertFalse(_is_cfmem_landing_page("https://cfmem.com.example.org/"))

    def test_extracts_and_prioritizes_only_supported_nodebuf_formats(self):
        document = (
            ARTICLE_HTML
            + f'<a href="https://nodebuf.com/node-sub/{TOKEN}/singbox">Sing-box</a>'
            + f'<a href="https://evil.example/node-sub/{TOKEN}/mihomo">bad host</a>'
            + f'<a href="https://nodebuf.com/node-sub/{TOKEN}/unknown">unknown</a>'
        )
        self.assertEqual(
            _extract_cfmem_subscription_urls(document, SUBSCRIPTION_PAGE),
            [MIHOMO_URL, V2RAY_URL],
        )

    def test_rejects_subscription_page_without_supported_nodebuf_links(self):
        with self.assertRaisesRegex(ValueError, "did not expose"):
            _extract_cfmem_subscription_urls(
                f'<a href="https://nodebuf.com/node-sub/{TOKEN}/singbox">Sing-box</a>',
                SUBSCRIPTION_PAGE,
            )

    def test_parser_preserves_anytls_and_hysteria_yaml_nodes(self):
        nodes = parse_document(MIHOMO_SUBSCRIPTION, "CFmem")
        self.assertEqual([node.scheme for node in nodes], ["anytls", "hysteria"])
        self.assertEqual(nodes[0].uri, "")
        self.assertEqual(nodes[0].clash["password"], "secret")
        self.assertEqual(nodes[1].clash["auth-str"], "secret")

    def test_fetches_public_subscription_page_and_mihomo_subscription(self):
        responses = [DummyResponse(ARTICLE_HTML), DummyResponse(MIHOMO_SUBSCRIPTION)]
        with patch("subbench.sources.requests.get", side_effect=responses) as requester:
            result = fetch_sources([SourceSpec("CFmem", HOME)], workers=1)[0]
        self.assertIsNone(result.error)
        self.assertEqual(result.text, MIHOMO_SUBSCRIPTION)
        self.assertEqual(
            [call.args[0] for call in requester.call_args_list],
            [SUBSCRIPTION_PAGE, MIHOMO_URL],
        )

    def test_falls_back_to_v2ray_when_mihomo_has_no_supported_nodes(self):
        responses = [
            DummyResponse(ARTICLE_HTML),
            DummyResponse("<html>access denied</html>"),
            DummyResponse(V2RAY_SUBSCRIPTION),
        ]
        with patch("subbench.sources.requests.get", side_effect=responses) as requester:
            result = fetch_sources(
                [SourceSpec("CFmem", HOME)], workers=1, retries=1, retry_backoff_seconds=0,
            )[0]
        self.assertIsNone(result.error)
        self.assertEqual(result.text, V2RAY_SUBSCRIPTION)
        self.assertEqual(
            [call.args[0] for call in requester.call_args_list],
            [SUBSCRIPTION_PAGE, MIHOMO_URL, V2RAY_URL],
        )

    def test_reports_subscription_page_without_supported_links(self):
        with patch("subbench.sources.requests.get", return_value=DummyResponse("<html>empty</html>")):
            result = fetch_sources([SourceSpec("CFmem", HOME)], workers=1)[0]
        self.assertIsNone(result.text)
        self.assertIn("did not expose a supported nodebuf subscription URL", result.error or "")


if __name__ == "__main__":
    unittest.main()
