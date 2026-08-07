#!/usr/bin/env python3
"""
Repeated HTTP load script for Wells Fargo Rewards TNC page.

The URL fragment (#/tnc) is handled in the browser only; servers never receive it.
This script simulates a TNC visit by requesting the SPA shell and the Terms API.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable


DEFAULT_BASE_URL = "https://wfbk-dr-gofarrewards.epsilon.com"
DEFAULT_PAGE_URL = f"{DEFAULT_BASE_URL}/"
DEFAULT_TNC_API = f"{DEFAULT_BASE_URL}/Terms/GetTnC"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
)


@dataclass
class RequestResult:
    ok: bool
    status: int | None
    latency_ms: float
    error: str | None = None


@dataclass
class LoadStats:
    total: int = 0
    success: int = 0
    failed: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    status_counts: dict[int, int] = field(default_factory=dict)
    errors: dict[str, int] = field(default_factory=dict)

    def record(self, result: RequestResult) -> None:
        self.total += 1
        self.latencies_ms.append(result.latency_ms)
        if result.ok:
            self.success += 1
        else:
            self.failed += 1

        if result.status is not None:
            self.status_counts[result.status] = self.status_counts.get(result.status, 0) + 1

        if result.error:
            self.errors[result.error] = self.errors.get(result.error, 0) + 1

    def summary(self, elapsed_s: float) -> str:
        lines = [
            "",
            "=== Load Test Summary ===",
            f"Elapsed:     {elapsed_s:.2f}s",
            f"Requests:    {self.total}",
            f"Success:     {self.success}",
            f"Failed:      {self.failed}",
            f"Throughput:  {self.total / elapsed_s:.2f} req/s" if elapsed_s > 0 else "Throughput:  n/a",
        ]

        if self.latencies_ms:
            sorted_lat = sorted(self.latencies_ms)
            p95_index = max(0, int(len(sorted_lat) * 0.95) - 1)
            lines.extend(
                [
                    f"Latency avg: {statistics.mean(sorted_lat):.1f} ms",
                    f"Latency min: {min(sorted_lat):.1f} ms",
                    f"Latency max: {max(sorted_lat):.1f} ms",
                    f"Latency p95: {sorted_lat[p95_index]:.1f} ms",
                ]
            )

        if self.status_counts:
            lines.append("Status codes:")
            for code, count in sorted(self.status_counts.items()):
                lines.append(f"  {code}: {count}")

        if self.errors:
            lines.append("Errors:")
            for message, count in sorted(self.errors.items(), key=lambda item: item[1], reverse=True):
                lines.append(f"  {message}: {count}")

        return "\n".join(lines)


def http_get(url: str, timeout: float) -> RequestResult:
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            latency_ms = (time.perf_counter() - start) * 1000
            return RequestResult(ok=200 <= response.status < 400, status=response.status, latency_ms=latency_ms)
    except urllib.error.HTTPError as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        return RequestResult(ok=False, status=exc.code, latency_ms=latency_ms, error=f"HTTP {exc.code}")
    except Exception as exc:  # noqa: BLE001 - surface all transport errors in summary
        latency_ms = (time.perf_counter() - start) * 1000
        return RequestResult(ok=False, status=None, latency_ms=latency_ms, error=str(exc))


def http_post_json(url: str, payload: dict, timeout: float) -> RequestResult:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            latency_ms = (time.perf_counter() - start) * 1000
            return RequestResult(ok=200 <= response.status < 400, status=response.status, latency_ms=latency_ms)
    except urllib.error.HTTPError as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        return RequestResult(ok=False, status=exc.code, latency_ms=latency_ms, error=f"HTTP {exc.code}")
    except Exception as exc:  # noqa: BLE001
        latency_ms = (time.perf_counter() - start) * 1000
        return RequestResult(ok=False, status=None, latency_ms=latency_ms, error=str(exc))


def build_workload(mode: str, page_url: str, tnc_api: str) -> Callable[[], list[RequestResult]]:
    if mode == "page":
        return lambda: [http_get(page_url, timeout=30)]

    if mode == "api":
        return lambda: [http_post_json(tnc_api, {}, timeout=30)]

    if mode == "tnc":
        def run_tnc_flow() -> list[RequestResult]:
            page_result = http_get(page_url, timeout=30)
            api_result = http_post_json(tnc_api, {}, timeout=30)
            return [page_result, api_result]

        return run_tnc_flow

    raise ValueError(f"Unknown mode: {mode}")


def run_load(
    workload: Callable[[], list[RequestResult]],
    *,
    requests: int,
    concurrency: int,
    delay_ms: int,
    verbose: bool,
) -> LoadStats:
    stats = LoadStats()
    request_index = 0

    def single_iteration() -> list[RequestResult]:
        nonlocal request_index
        request_index += 1
        if delay_ms > 0 and request_index > 1:
            time.sleep(delay_ms / 1000)
        return workload()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(single_iteration) for _ in range(requests)]
        for future in as_completed(futures):
            for result in future.result():
                stats.record(result)
                if verbose:
                    status = result.status if result.status is not None else "ERR"
                    print(f"[{'OK' if result.ok else 'FAIL'}] status={status} latency={result.latency_ms:.1f}ms")

    return stats


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run repeated HTTP requests against the Wells Fargo Rewards TNC endpoints.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_PAGE_URL,
        help="SPA page URL (hash fragments like #/tnc are ignored by HTTP).",
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_TNC_API,
        help="Terms API URL used by the TNC page.",
    )
    parser.add_argument(
        "--mode",
        choices=("page", "api", "tnc"),
        default="tnc",
        help="page=GET shell only, api=POST Terms/GetTnC only, tnc=both (closest to #/tnc).",
    )
    parser.add_argument("-n", "--requests", type=int, default=100, help="Number of iterations to run.")
    parser.add_argument("-c", "--concurrency", type=int, default=5, help="Parallel workers.")
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=0,
        help="Delay before each iteration (per worker), in milliseconds.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print one line per HTTP response.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])

    if args.requests < 1:
        print("Error: --requests must be >= 1", file=sys.stderr)
        return 2
    if args.concurrency < 1:
        print("Error: --concurrency must be >= 1", file=sys.stderr)
        return 2

    workload = build_workload(args.mode, args.url, args.api_url)

    print("Starting load test")
    print(f"  Target page: {args.url}")
    print(f"  Target API:  {args.api_url}")
    print(f"  Mode:        {args.mode}")
    print(f"  Requests:    {args.requests}")
    print(f"  Concurrency: {args.concurrency}")
    print(f"  Delay:       {args.delay_ms} ms")
    print("Note: #/tnc is a client-side route; HTTP never sends the hash to the server.")

    started = time.perf_counter()
    stats = run_load(
        workload,
        requests=args.requests,
        concurrency=args.concurrency,
        delay_ms=args.delay_ms,
        verbose=args.verbose,
    )
    elapsed = time.perf_counter() - started

    print(stats.summary(elapsed))
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
