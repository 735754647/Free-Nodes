import base64
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yaml

from subbench.cli import build_parser, run
from subbench.identity import v2ray_uri_key
from subbench.parsers import parse_uri
from subbench.sources import SourceResult, SourceSpec


class CliDeduplicationTests(unittest.TestCase):
    def test_all_sources_are_deduplicated_before_every_remaining_node_is_tested(self):
        uri = "vless://user@example.com:443?security=tls&type=ws&sni=cdn.example.com&path=/edge#first"
        proxy = {**parse_uri(uri, "first").clash, "name": "duplicate", "sni": "cdn.example.com"}
        specs = [SourceSpec("first", "https://example.com/one"), SourceSpec("second", "https://example.com/two")]
        reality = "vless://reality-user@example.com:443?security=reality&pbk=key&sid=01&type=tcp"
        results = [
            SourceResult(specs[0], "\n".join([uri, uri.replace("user@", "other@"), reality, reality + "&spx=/"])),
            SourceResult(specs[1], yaml.safe_dump({"proxies": [proxy]})),
        ]
        tested = []

        def benchmark(nodes):
            tested.extend(nodes)
            for node in nodes:
                node.latency_ms = 100
            return nodes

        with TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "mihomo"
            binary.touch()
            args = build_parser().parse_args([
                "--mihomo", str(binary), "--output", str(root / "output"),
                "--workdir", str(root),
            ])
            with (
                patch.dict(os.environ, {
                    "MAX_NODES": "0", "MAX_OUTPUT_NODES": "0", "SPEED_TEST_ENABLED": "0",
                    "TCP_PREFILTER_ENABLED": "0", "ALIYUN_FC_ENABLED": "0",
                    "LATENCY_TEST_ATTEMPTS": "2", "MAX_LATENCY_MS": "3000",
                }),
                patch("subbench.cli.load_sources", return_value=specs),
                patch("subbench.cli.fetch_sources", return_value=results),
                patch("subbench.cli.MihomoBenchmark") as engine,
            ):
                engine.return_value.__enter__.return_value.benchmark.side_effect = benchmark
                self.assertEqual(run(args), 0)
                self.assertEqual(engine.call_args.kwargs["latency_attempts"], 2)
                self.assertFalse(engine.call_args.kwargs["speed_enabled"])
            report = json.loads((root / "output/report.json").read_text(encoding="utf-8"))
            raw = (root / "output/v2ray-raw.txt").read_text(encoding="utf-8")
            decoded = base64.b64decode((root / "output/v2ray.txt").read_text(encoding="ascii")).decode()
        self.assertEqual(len(tested), 3)
        self.assertEqual({node.clash["uuid"] for node in tested}, {"user", "other", "reality-user"})
        self.assertEqual(report["v2ray_node_count"], 3)
        self.assertEqual(report["node_count"], len(tested))
        self.assertEqual(decoded, raw)
        self.assertEqual(len(raw.splitlines()), len(tested))
        self.assertEqual(len({v2ray_uri_key(uri) for uri in raw.splitlines()}), len(tested))


if __name__ == "__main__":
    unittest.main()
