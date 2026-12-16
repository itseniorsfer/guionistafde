#!/usr/bin/env python3
"""Classroom FinOps & Telemetry Benchmark — Screenwriter Agent (English Edition).

Compares token consumption, cached input tokens (-90% cost), and latency between:
  - `legacy` mode:    `include_contents="default"`, `context_cache_config=None`
  - `optimized` mode: `include_contents="none"`,    `ContextCacheConfig(min_tokens=1024, ...)`

Usage:
  uv run --env-file .env python benchmark_students.py --mode both
  uv run --env-file .env python benchmark_students.py --mode optimized
  uv run --env-file .env python benchmark_students.py --inspect-db
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "your-gcp-project-id")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import app, configure_token_mode

# Reference Gemini Flash pricing (USD per 1M tokens)
PRICE_INPUT_PER_M = 0.30
PRICE_CACHED_PER_M = 0.03  # 90% discount on cached input tokens
PRICE_OUTPUT_PER_M = 2.50  # Output + thinking tokens

LAB_PROMPT = (
    "Write a psychological thriller short-film screenplay of maximum 6 pages "
    "titled 'The Server Echo'. Two night-shift SRE engineers in an underground "
    "data center discover their backup cluster is replying to incident tickets "
    "with voice logs recorded 10 minutes in the future."
)

SESSION_DB_PATH = Path(__file__).resolve().parent / "app" / ".adk" / "session.db"


@dataclass
class EventMetric:
    step: int
    author: str
    tools: list[str]
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thought_tokens: int
    total_tokens: int


@dataclass
class RunSummary:
    label: str
    session_id: str
    latency_s: float = 0.0
    events: list[EventMetric] = field(default_factory=list)

    @property
    def total_input(self) -> int:
        return sum(e.input_tokens for e in self.events)

    @property
    def total_cached(self) -> int:
        return sum(e.cached_tokens for e in self.events)

    @property
    def total_output(self) -> int:
        return sum(e.output_tokens for e in self.events)

    @property
    def total_thoughts(self) -> int:
        return sum(e.thought_tokens for e in self.events)

    @property
    def grand_total(self) -> int:
        return sum(e.total_tokens for e in self.events)

    @property
    def cost_usd(self) -> float:
        uncached_in = max(0, self.total_input - self.total_cached)
        cost_in = (uncached_in / 1_000_000) * PRICE_INPUT_PER_M
        cost_cache = (self.total_cached / 1_000_000) * PRICE_CACHED_PER_M
        cost_out = ((self.total_output + self.total_thoughts) / 1_000_000) * PRICE_OUTPUT_PER_M
        return cost_in + cost_cache + cost_out


async def run_benchmark(mode: str, prompt: str) -> RunSummary:
    configure_token_mode(mode)
    session_service = InMemorySessionService()
    runner = Runner(app=app, session_service=session_service, auto_create_session=True)
    session_id = f"bench-{mode}-{int(time.time())}"
    summary = RunSummary(label=mode, session_id=session_id)

    t0 = time.perf_counter()
    step = 0
    async for event in runner.run_async(
        user_id="student_bench",
        session_id=session_id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=prompt)]),
    ):
        um = getattr(event, "usage_metadata", None)
        if um is None:
            continue
        step += 1
        fn_calls = [fc.name for fc in event.get_function_calls()] if hasattr(event, "get_function_calls") else []
        summary.events.append(
            EventMetric(
                step=step,
                author=getattr(event, "author", "unknown"),
                tools=fn_calls,
                input_tokens=getattr(um, "prompt_token_count", 0) or 0,
                cached_tokens=getattr(um, "cached_content_token_count", 0) or 0,
                output_tokens=getattr(um, "candidates_token_count", 0) or 0,
                thought_tokens=getattr(um, "thoughts_token_count", 0) or 0,
                total_tokens=getattr(um, "total_token_count", 0) or 0,
            )
        )

    summary.latency_s = time.perf_counter() - t0
    return summary


def inspect_session_db() -> None:
    if not SESSION_DB_PATH.exists():
        print(f"No ADK session database found at {SESSION_DB_PATH}. Run `agents-cli playground` first.")
        return
    conn = sqlite3.connect(SESSION_DB_PATH)
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT session_id, author, timestamp, length(event_data) FROM events ORDER BY timestamp"
    ).fetchall()
    print(f"Found {len(rows)} event(s) in {SESSION_DB_PATH}:")
    for sid, author, ts, size in rows[:40]:
        print(f"  sess={sid[:8]} | author={author:<20} | ts={ts} | bytes={size}")
    conn.close()


def print_summary(s: RunSummary) -> None:
    print(f"\n=== RUN SUMMARY: {s.label.upper()} ({s.session_id}) ===")
    print(f"  LLM Turns      : {len(s.events)}")
    print(f"  Latency        : {s.latency_s:.1f}s")
    print(f"  Input Tokens   : {s.total_input:,} (Cached: {s.total_cached:,})")
    print(f"  Output Tokens  : {s.total_output:,} (Thoughts: {s.total_thoughts:,})")
    print(f"  Total Tokens   : {s.grand_total:,}")
    print(f"  Est. Cost / 1k : ${s.cost_usd * 1000:.2f} USD")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark legacy vs. optimized token modes on Screenwriter Agent.")
    parser.add_argument("--mode", choices=["legacy", "optimized", "both"], default="optimized")
    parser.add_argument("--prompt", default=LAB_PROMPT)
    parser.add_argument("--inspect-db", action="store_true", help="Inspect local app/.adk/session.db events")
    args = parser.parse_args()

    if args.inspect_db:
        inspect_session_db()
        return

    modes = ["legacy", "optimized"] if args.mode == "both" else [args.mode]
    summaries = []
    for m in modes:
        print(f"\nRunning benchmark in '{m}' mode...")
        s = await run_benchmark(m, args.prompt)
        print_summary(s)
        summaries.append(s)

    if len(summaries) == 2:
        leg, opt = summaries
        delta_tok = ((opt.grand_total - leg.grand_total) / max(1, leg.grand_total)) * 100
        delta_usd = ((opt.cost_usd - leg.cost_usd) / max(1e-9, leg.cost_usd)) * 100
        print("\n=== COMPARISON (LEGACY -> OPTIMIZED) ===")
        print(json.dumps({"token_delta_pct": round(delta_tok, 1), "cost_delta_pct": round(delta_usd, 1)}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
