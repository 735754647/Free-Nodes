import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import requests

from subbench.sources import (
    SourceSpec,
    _extract_v2nodes_subscription_url,
    fetch_sources,
)


class DummyResponse:
    def __init__(self, text: str):
        self.content = text.encode("utf-8")
        self.encoding = "utf-8"

    def raise_for_status(self) -> None:
        return None

    def close(self) -> None:
        return None

    def iter_content(self, chunk_size: int):
        del chunk_size
        yield self.content


class SourceTests(unittest.TestCase):
    def test_extracts_v2nodes_subscription_from_landing_page(self):
        url = "https://www.v2nodes.com/subscriptions/country/all/?key=ABC123"
        document = f'<input data-config="{url}" value="{url}">'
        self.assertEqual(_extract_v2nodes_subscription_url(document), url)

    def test_v2nodes_landing_page_resolves_current_key_before_download(self):
        subscription_url = (
            "https://www.v2nodes.com/subscriptions/country/all/?key=ABC123"
        )
        responses = [
            DummyResponse(f'<input value="{subscription_url}">'),
            DummyResponse("vless://example"),
        ]
        with patch("subbench.sources.requests.get", side_effect=responses) as requester:
            results = fetch_sources(
                [SourceSpec(name="V2Nodes", url="https://www.v2nodes.com/")],
                workers=1,
            )

        self.assertEqual(results[0].text, "vless://example")
        self.assertIsNone(results[0].error)
        self.assertEqual(requester.call_count, 2)
        self.assertEqual(requester.call_args_list[1].args[0], subscription_url)

    def test_v2nodes_missing_subscription_link_is_reported(self):
        with patch(
            "subbench.sources.requests.get",
            return_value=DummyResponse("<html>No subscription here</html>"),
        ) as requester:
            results = fetch_sources(
                [SourceSpec(name="V2Nodes", url="https://www.v2nodes.com/")],
                workers=1,
            )

        self.assertIsNone(results[0].text)
        self.assertIn("did not contain a subscription link", results[0].error or "")
        self.assertEqual(requester.call_count, 1)

    def test_retries_transient_source_failures(self):
        responses = [requests.Timeout("temporary timeout"), DummyResponse("vless://example")]
        with patch("subbench.sources.requests.get", side_effect=responses) as requester:
            results = fetch_sources(
                [SourceSpec(name="retry-source", url="https://example.com/source")],
                workers=1,
                retries=1,
                retry_backoff_seconds=0,
            )

        self.assertEqual(results[0].text, "vless://example")
        self.assertIsNone(results[0].error)
        self.assertEqual(requester.call_count, 2)

    def test_retry_and_final_failure_logs_identify_source_without_leaking_private_url(self):
        url = "https://example.com/sub/private-token?key=private-key"
        error = requests.ConnectTimeout(f"Connection timed out for {url}")
        output = io.StringIO()
        with (
            patch("subbench.sources.requests.get", side_effect=error) as requester,
            redirect_stdout(output),
        ):
            result = fetch_sources(
                [SourceSpec(name=url, url=url)], workers=1,
                retries=3, retry_backoff_seconds=0,
            )[0]
        self.assertEqual(requester.call_count, 4)
        self.assertIsNone(result.text)
        self.assertEqual(result.error, "subscription: ConnectTimeout")
        log = output.getvalue()
        self.assertIn("Source example.com [subscription] attempt 1/4", log)
        self.assertIn("Source fetch failed for example.com: subscription: ConnectTimeout", log)
        self.assertNotIn("private-token", log)
        self.assertNotIn("private-key", log)


if __name__ == "__main__":
    unittest.main()
