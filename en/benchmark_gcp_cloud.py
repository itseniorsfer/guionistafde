#!/usr/bin/env python3
"""Runs 2 identical test premises against the deployed GCP Vertex AI Agent Engine and records live cloud token telemetry."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import google.auth
import httpx
from google.auth.transport.requests import Request

TEST_STORIES = [
    (
        "Story 1: The Server Echo",
        "Write a psychological thriller short-film screenplay of maximum 6 pages "
        "titled 'The Server Echo'. Two night-shift SRE engineers in an underground "
        "data center discover their backup cluster is answering incident tickets "
        "with audio logs recorded 10 minutes in the future.",
    ),
    (
        "Story 2: Market Close",
        "Write a financial thriller short-film screenplay of maximum 6 pages "
        "titled 'Market Close'. A forensic auditor discovers at 23:50 that the "
        "central bank's liquidity algorithm is quietly routing sovereign reserves "
        "to a phantom account before the midnight clearing freeze.",
    ),
]

PRICE_INPUT_PER_M = 0.30
PRICE_CACHED_PER_M = 0.03
PRICE_OUTPUT_PER_M = 2.50

BASE_DIR = Path(__file__).resolve().parent
METADATA_PATH = BASE_DIR / "deployment_metadata.json"
ARTIFACTS_DIR = BASE_DIR / "artifacts"


def get_gcp_token() -> str:
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
    return str(credentials.token)


def read_resource_name() -> tuple[str, str]:
    data = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    resource_name = data["remote_agent_runtime_id"]
    parts = resource_name.split("/")
    location = parts[3]
    return resource_name, location


def calculate_cost_usd(
    in_tok: int, cached_tok: int, out_tok: int, th_tok: int
) -> float:
    uncached_in = max(0, in_tok - cached_tok)
    return (
        (uncached_in / 1_000_000) * PRICE_INPUT_PER_M
        + (cached_tok / 1_000_000) * PRICE_CACHED_PER_M
        + ((out_tok + th_tok) / 1_000_000) * PRICE_OUTPUT_PER_M
    )


def run_story_on_gcp(
    resource_name: str, location: str, title: str, prompt: str
) -> dict[str, Any]:
    token = get_gcp_token()
    base_url = f"https://{location}-aiplatform.googleapis.com/v1/{resource_name}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=600.0) as client:
        # 1. Create remote session on Vertex AI Agent Engine
        resp_sess = client.post(
            f"{base_url}:query",
            headers=headers,
            json={
                "class_method": "async_create_session",
                "input": {"user_id": "gcp_telemetry_bench"},
            },
        )
        resp_sess.raise_for_status()
        sess_data = resp_sess.json().get("output", {})
        session_id = sess_data.get("id", "unknown")

        print(f"\n☁️  [GCP Agent Engine] Running '{title}' | Session ID: {session_id}")
        t0 = time.perf_counter()
        events: list[dict[str, Any]] = []
        step = 0

        # 2. Stream query on GCP Agent Engine
        with client.stream(
            "POST",
            f"{base_url}:streamQuery?alt=sse",
            headers=headers,
            json={
                "class_method": "async_stream_query",
                "input": {
                    "user_id": "gcp_telemetry_bench",
                    "session_id": session_id,
                    "message": prompt,
                },
            },
        ) as stream:
            stream.raise_for_status()
            for line in stream.iter_lines():
                line_str = line.strip()
                if not line_str:
                    continue
                if line_str.startswith("data:"):
                    line_str = line_str[len("data:") :].strip()
                try:
                    ev = json.loads(line_str)
                except json.JSONDecodeError:
                    continue

                usage = ev.get("usage_metadata")
                if not usage:
                    continue

                step += 1
                author = ev.get("author", "unknown")
                parts = (ev.get("content") or {}).get("parts") or []
                tools = [
                    p["function_call"]["name"]
                    for p in parts
                    if isinstance(p, dict) and p.get("function_call")
                ]
                in_tok = usage.get("prompt_token_count") or 0
                cached_tok = usage.get("cached_content_token_count") or 0
                out_tok = usage.get("candidates_token_count") or 0
                th_tok = usage.get("thoughts_token_count") or 0
                tot_tok = usage.get("total_token_count") or 0

                ev_info = {
                    "step": step,
                    "author": author,
                    "tools": tools,
                    "input_tokens": in_tok,
                    "cached_tokens": cached_tok,
                    "output_tokens": out_tok,
                    "thought_tokens": th_tok,
                    "total_tokens": tot_tok,
                }
                events.append(ev_info)
                print(
                    f"   [GCP Event #{step}] {author:<20} | "
                    f"in={in_tok:>6,} (cached={cached_tok:>5,}) | "
                    f"out={out_tok:>5,} | thought={th_tok:>5,}"
                )

        duration = time.perf_counter() - t0
        tot_in = sum(e["input_tokens"] for e in events)
        tot_cached = sum(e["cached_tokens"] for e in events)
        tot_out = sum(e["output_tokens"] for e in events)
        tot_th = sum(e["thought_tokens"] for e in events)
        grand_tot = sum(e["total_tokens"] for e in events)
        in_doc = sum(e["input_tokens"] for e in events if e["author"] == "script_doctor")
        cost = calculate_cost_usd(tot_in, tot_cached, tot_out, tot_th)

        print(
            f"   ✅ Completed in {duration:.1f}s | Turns={len(events)} | "
            f"Input={tot_in:,} (Cached={tot_cached:,}, script_doctor={in_doc:,}) | "
            f"Total={grand_tot:,} | Cost=${cost:.5f} USD"
        )

        return {
            "title": title,
            "session_id": session_id,
            "resource_name": resource_name,
            "duration_s": round(duration, 2),
            "turns": len(events),
            "total_input": tot_in,
            "total_cached": tot_cached,
            "input_script_doctor": in_doc,
            "total_output": tot_out,
            "total_thoughts": tot_th,
            "grand_total": grand_tot,
            "cost_usd": round(cost, 6),
            "events": events,
        }


def compare_gcp_phases() -> None:
    f_legacy = ARTIFACTS_DIR / "gcp_telemetry_legacy.json"
    f_opt = ARTIFACTS_DIR / "gcp_telemetry_optimized.json"
    if not f_legacy.exists() or not f_opt.exists():
        print("Missing telemetry files to compare. Run --phase legacy and --phase optimized first.")
        return

    d_leg = json.loads(f_legacy.read_text(encoding="utf-8"))
    d_opt = json.loads(f_opt.read_text(encoding="utf-8"))

    print("\n" + "╔" + "═" * 104 + "╗")
    print(
        "║"
        + " GCP AGENT ENGINE TELEMETRY: LEGACY vs. OPTIMIZED (2 STORIES) ".center(104)
        + "║"
    )
    print("╠" + "═" * 42 + "╦" + "═" * 18 + "╦" + "═" * 18 + "╦" + "═" * 23 + "╣")
    print(
        f"║ {'Metric (Total Across 2 Stories)':<40} ║ {'GCP Legacy':>16} ║ {'GCP Optimized':>16} ║ {'Delta / Savings':>21} ║"
    )
    print("╠" + "═" * 42 + "╬" + "═" * 18 + "╬" + "═" * 18 + "╬" + "═" * 23 + "╣")

    in_leg = sum(c["total_input"] for c in d_leg["runs"])
    in_opt = sum(c["total_input"] for c in d_opt["runs"])
    diff_in = in_opt - in_leg
    pct_in = (diff_in / in_leg * 100) if in_leg else 0.0

    doc_leg = sum(c["input_script_doctor"] for c in d_leg["runs"])
    doc_opt = sum(c["input_script_doctor"] for c in d_opt["runs"])
    diff_doc = doc_opt - doc_leg
    pct_doc = (diff_doc / doc_leg * 100) if doc_leg else 0.0

    cac_leg = sum(c["total_cached"] for c in d_leg["runs"])
    cac_opt = sum(c["total_cached"] for c in d_opt["runs"])

    full_leg = in_leg - cac_leg
    full_opt = in_opt - cac_opt
    diff_full = full_opt - full_leg
    pct_full = (diff_full / full_leg * 100) if full_leg else 0.0

    tot_leg = sum(c["grand_total"] for c in d_leg["runs"])
    tot_opt = sum(c["grand_total"] for c in d_opt["runs"])
    diff_tot = tot_opt - tot_leg
    pct_tot = (diff_tot / tot_leg * 100) if tot_leg else 0.0

    usd_leg = sum(c["cost_usd"] for c in d_leg["runs"])
    usd_opt = sum(c["cost_usd"] for c in d_opt["runs"])
    diff_usd = usd_opt - usd_leg
    pct_usd = (diff_usd / usd_leg * 100) if usd_leg else 0.0

    print(f"║ {'Total Input Tokens (2 scripts)':<40} ║ {in_leg:>16,} ║ {in_opt:>16,} ║ {diff_in:>+13,} ({pct_in:>+5.1f}%) ║")
    print(f"║ {'script_doctor Input Tokens (2 scripts)':<40} ║ {doc_leg:>16,} ║ {doc_opt:>16,} ║ {diff_doc:>+13,} ({pct_doc:>+5.1f}%) ║")
    print(f"║ {'Cached Tokens Served (-90% rate)':<40} ║ {cac_leg:>16,} ║ {cac_opt:>16,} ║ {cac_opt - cac_leg:>+21,} ║")
    print(f"║ {'Full-Price Input Tokens':<40} ║ {full_leg:>16,} ║ {full_opt:>16,} ║ {diff_full:>+13,} ({pct_full:>+5.1f}%) ║")
    print(f"║ {'Total Tokens Consumed (2 scripts)':<40} ║ {tot_leg:>16,} ║ {tot_opt:>16,} ║ {diff_tot:>+13,} ({pct_tot:>+5.1f}%) ║")
    print(f"║ {'Actual GCP Cost (2 scripts, USD)':<40} ║ ${usd_leg:>15.5f} ║ ${usd_opt:>15.5f} ║ {diff_usd:>+12.5f} ({pct_usd:>+5.1f}%) ║")
    print("╚" + "═" * 42 + "╩" + "═" * 18 + "╩" + "═" * 18 + "╩" + "═" * 23 + "╝\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--phase",
        choices=["legacy", "optimized", "compare"],
        required=True,
        help="Phase to run against GCP Agent Engine, or 'compare' to render the final savings table.",
    )
    args = parser.parse_args()

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.phase == "compare":
        compare_gcp_phases()
        return

    resource_name, location = read_resource_name()
    print(f"=== RUNNING PHASE '{args.phase.upper()}' ON GCP ({resource_name}) ===")
    runs = []
    for title, prompt in TEST_STORIES:
        res = run_story_on_gcp(resource_name, location, title, prompt)
        runs.append(res)

    out_file = ARTIFACTS_DIR / f"gcp_telemetry_{args.phase}.json"
    out_file.write_text(
        json.dumps(
            {
                "phase": args.phase,
                "resource_name": resource_name,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "runs": runs,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\n💾 GCP telemetry saved to: {out_file}")


if __name__ == "__main__":
    main()
