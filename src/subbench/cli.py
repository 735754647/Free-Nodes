from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .benchmark import MihomoBenchmark, write_mihomo_config
from .countries import country_name_zh
from .models import Node
from .output import prepare_names, write_outputs
from .parsers import parse_document
from .prefilter import aliyun_tcp_prefilter, normalize_aliyun_url, tcp_prefilter
from .sources import fetch_sources, load_sources, source_log_name


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _bool_env(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _filter_benchmarked_nodes(
    nodes: list[Node],
    max_latency: int,
    min_speed: float,
    require_speed: bool = True,
) -> list[Node]:
    return [
        node
        for node in nodes
        if node.error is None
        and node.latency_ms is not None
        and node.latency_ms <= max_latency
        and (
            not require_speed
            or (node.speed_mbps is not None and node.speed_mbps >= min_speed)
        )
    ]


def _country_flag(country_code: str) -> str:
    code = country_code.upper()
    if len(code) != 2 or not code.isalpha():
        return "🏳️"
    return "".join(chr(ord(character) + 127397) for character in code)


def _rename_nodes_by_country(nodes: list[Node]) -> None:
    counters: dict[tuple[str, str], int] = {}
    for node in nodes:
        country_code = str(node.metadata.get("country_code", "UN")).upper()
        if len(country_code) != 2 or not country_code.isalpha():
            country_code = "UN"
        protocol = node.scheme.upper()
        key = (country_code, protocol)
        counters[key] = counters.get(key, 0) + 1
        node.name = (
            f"{_country_flag(country_code)} {country_name_zh(country_code)}"
            f" | {protocol} | {counters[key]:03d}"
        )
        if node.clash:
            node.clash["name"] = node.name


def run(args: argparse.Namespace) -> int:
    source_specs = load_sources(args.sources)
    if not source_specs:
        raise RuntimeError("No sources configured. Add URLs to config/sources.txt or SOURCE_URLS.")

    source_results = fetch_sources(
        source_specs,
        timeout_seconds=_float_env("SOURCE_TIMEOUT_SECONDS", 60.0),
        workers=_int_env("FETCH_WORKERS", 4),
        retries=_int_env("SOURCE_RETRIES", 3),
        retry_backoff_seconds=_float_env("SOURCE_RETRY_BACKOFF_SECONDS", 2.0),
    )
    nodes: list[Node] = []
    source_errors: list[dict[str, str]] = []
    skipped_nodes: list[str] = []
    successful_sources = 0
    for result in source_results:
        if result.error:
            source_errors.append({"source": result.source.name, "error": result.error})
            continue
        parsed_nodes = parse_document(result.text or "", result.source.name, skipped_nodes)
        if not parsed_nodes:
            error = "Source did not contain supported nodes."
            source_errors.append({"source": result.source.name, "error": error})
            print(f"Source parse failed for {source_log_name(result.source)}: {error}", flush=True)
            continue
        nodes.extend(parsed_nodes)
        successful_sources += 1
        print(
            f"Source result for {source_log_name(result.source)}: {len(parsed_nodes)} supported nodes.",
            flush=True,
        )

    print(
        f"Fetched {successful_sources}/{len(source_results)} sources with supported nodes; "
        f"{len(source_errors)} failed; parsed {len(nodes)} candidate nodes.",
        flush=True,
    )
    if skipped_nodes:
        print(
            f"Skipped {len(skipped_nodes)} nodes with unsupported Mihomo encryption parameters.",
            flush=True,
        )

    unique: dict[str, Node] = {}
    for node in nodes:
        unique.setdefault(node.canonical_key(), node)
    print(
        f"Candidate deduplication: {len(nodes)} parsed, "
        f"{len(nodes) - len(unique)} duplicates removed, {len(unique)} unique nodes.",
        flush=True,
    )
    nodes = list(unique.values())
    max_nodes = _int_env("MAX_NODES", 0)
    if max_nodes > 0:
        nodes = nodes[:max_nodes]
    if not nodes:
        raise RuntimeError("Sources were fetched, but no supported nodes were found.")
    for node in nodes:
        node.metadata.setdefault("original_name", node.name)

    mihomo = Path(args.mihomo)
    benchmark_performed = False
    speed_test_enabled = _bool_env("SPEED_TEST_ENABLED", False)
    if args.skip_benchmark:
        print("Benchmark skipped; publishing parsed nodes.")
    elif not mihomo.exists():
        raise RuntimeError(f"Mihomo binary not found: {mihomo}")
    else:
        benchmark_performed = True
        if _bool_env("TCP_PREFILTER_ENABLED", False):
            nodes = tcp_prefilter(
                nodes,
                timeout_seconds=_float_env("TCP_CONNECT_TIMEOUT_SECONDS", 3.0),
                workers=_int_env("TCP_PREFILTER_WORKERS", 128),
                attempts=_int_env("TCP_CONNECT_ATTEMPTS", 2),
            )
        if not nodes:
            print("No nodes passed the TCP prefilter; publishing an empty subscription.")
        else:
            prepare_names(nodes)
            workdir = Path(args.workdir)
            with MihomoBenchmark(
                binary=mihomo,
                workdir=workdir,
                nodes=nodes,
                latency_url=os.environ.get("LATENCY_TEST_URL", "https://www.google.com/generate_204"),
                speed_url=os.environ.get(
                    "SPEED_TEST_URL",
                    "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/release/country.mmdb",
                ),
                geo_url=os.environ.get(
                    "GEOIP_TEST_URLS",
                    "https://www.cloudflare.com/cdn-cgi/trace,https://api.country.is/",
                ),
                timeout_ms=_int_env("LATENCY_TIMEOUT_MS", 8000),
                speed_bytes=_int_env("SPEED_TEST_BYTES", 1_000_000),
                speed_limit=_int_env("SPEED_TEST_LIMIT", 0),
                speed_timeout_seconds=_int_env("SPEED_TIMEOUT_SECONDS", 8),
                workers=_int_env("BENCHMARK_WORKERS", 48),
                speed_enabled=speed_test_enabled,
                geo_workers=_int_env("GEOIP_WORKERS", 64),
                latency_attempts=_int_env("LATENCY_TEST_ATTEMPTS", 2),
            ) as benchmark:
                write_mihomo_config(workdir / "mihomo-nodes.yaml", nodes)
                nodes = benchmark.benchmark(nodes)

    max_latency = _int_env("MAX_LATENCY_MS", 3000)
    min_speed = _float_env("MIN_SPEED_MBPS", 0.1)
    if benchmark_performed:
        nodes = _filter_benchmarked_nodes(
            nodes,
            max_latency,
            min_speed,
            require_speed=speed_test_enabled,
        )
        if not _bool_env("ALIYUN_FC_ENABLED", True):
            print("Aliyun FC TCP prefilter disabled.", flush=True)
        else:
            aliyun_fc_raw = os.environ.get("ALIYUN_FC_URL", "")
            aliyun_fc_url = normalize_aliyun_url(aliyun_fc_raw)
            if aliyun_fc_raw.strip() and not aliyun_fc_url:
                print(
                    "Aliyun FC TCP prefilter skipped: ALIYUN_FC_URL must contain only the exact http:// or https:// URL.",
                    flush=True,
                )
            if aliyun_fc_url and nodes:
                nodes = aliyun_tcp_prefilter(
                    nodes,
                    url=aliyun_fc_url,
                    timeout_seconds=_float_env("ALIYUN_FC_TIMEOUT_SECONDS", 10.0),
                    interval_seconds=_float_env("ALIYUN_FC_INTERVAL_SECONDS", 0.2),
                    interval_jitter_seconds=_float_env("ALIYUN_FC_JITTER_SECONDS", 0.1),
                    max_consecutive_errors=_int_env("ALIYUN_FC_MAX_CONSECUTIVE_ERRORS", 3),
                    workers=_int_env("ALIYUN_FC_WORKERS", 10),
                )
    nodes.sort(
        key=lambda node: (
            node.speed_mbps is None,
            -(node.speed_mbps or 0),
            node.latency_ms is None,
            node.latency_ms or 10**9,
        )
    )
    max_output_nodes = _int_env("MAX_OUTPUT_NODES", 0)
    if max_output_nodes > 0:
        nodes = nodes[:max_output_nodes]
    if benchmark_performed:
        _rename_nodes_by_country(nodes)
    if not nodes:
        failures = "; ".join(node.error or "unknown error" for node in unique.values() if node.error)
        source_errors.append(
            {
                "source": "benchmark",
                "error": f"No nodes passed the configured latency/speed filters. {failures[:1000]}",
            }
        )
        print("No nodes passed the configured latency/speed filters; publishing an empty subscription.")

    write_outputs(Path(args.output), nodes, source_errors)
    print(f"Published {len(nodes)} nodes; {successful_sources}/{len(source_specs)} sources supplied candidates.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", nargs="?", default="run")
    parser.add_argument("--sources", type=Path, default=Path("config/sources.txt"))
    parser.add_argument("--output", type=Path, default=Path("public"))
    parser.add_argument("--workdir", type=Path, default=Path(".work"))
    parser.add_argument("--mihomo", type=Path, default=Path(".bin/mihomo"))
    parser.add_argument("--skip-benchmark", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return run(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
