#!/usr/bin/env python3
"""Ejecuta 2 historias idénticas contra el Agente desplegado en GCP Vertex AI Agent Engine y registra la telemetría de tokens en la nube."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import google.auth
from google.auth.transport.requests import Request
import httpx

HISTORIAS_PRUEBA = [
    (
        "Historia 1: El Eco del Servidor",
        "Escribe un guion de cortometraje de suspenso psicológico de máximo 6 cuartillas "
        "titulado 'El Eco del Servidor'. Dos ingenieros de guardia nocturna en un centro "
        "de datos subterráneo descubren que el sistema de respaldo está respondiendo "
        "mensajes con audio grabado 10 minutos en el futuro.",
    ),
    (
        "Historia 2: Cierre de Mercado",
        "Escribe un guion de cortometraje de thriller financiero de máximo 6 cuartillas "
        "titulado 'Cierre de Mercado'. Una auditora forense descubre a las 23:50 que el "
        "algoritmo de liquidez del banco central está vendiendo reservas a una cuenta "
        "fantasma antes del toque de queda bancario.",
    ),
]

PRECIO_INPUT_POR_M = 0.30
PRECIO_CACHED_POR_M = 0.03
PRECIO_OUTPUT_POR_M = 2.50

BASE_DIR = Path(__file__).resolve().parent
METADATA_PATH = BASE_DIR / "deployment_metadata.json"
ARTIFACTS_DIR = BASE_DIR / "artifacts"


def obtener_token_gcp() -> str:
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
    return str(credentials.token)


def leer_resource_name() -> tuple[str, str]:
    data = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    resource_name = data["remote_agent_runtime_id"]
    parts = resource_name.split("/")
    location = parts[3]
    return resource_name, location


def calcular_costo_usd(
    in_tok: int, cached_tok: int, out_tok: int, th_tok: int
) -> float:
    in_no_cache = max(0, in_tok - cached_tok)
    return (
        (in_no_cache / 1_000_000) * PRECIO_INPUT_POR_M
        + (cached_tok / 1_000_000) * PRECIO_CACHED_POR_M
        + ((out_tok + th_tok) / 1_000_000) * PRECIO_OUTPUT_POR_M
    )


def ejecutar_historia_en_gcp(
    resource_name: str, location: str, titulo: str, prompt: str
) -> dict[str, Any]:
    token = obtener_token_gcp()
    base_url = f"https://{location}-aiplatform.googleapis.com/v1/{resource_name}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=600.0) as client:
        # 1. Crear sesión remota en Vertex AI Agent Engine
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

        print(
            f"\n☁️  [GCP Agent Engine] Ejecutando '{titulo}' | Session ID: {session_id}"
        )
        t0 = time.perf_counter()
        eventos: list[dict[str, Any]] = []
        paso = 0

        # 2. Invocar async_stream_query en GCP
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

                paso += 1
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
                    "paso": paso,
                    "autor": author,
                    "herramientas": tools,
                    "input_tokens": in_tok,
                    "cached_tokens": cached_tok,
                    "output_tokens": out_tok,
                    "thought_tokens": th_tok,
                    "total_tokens": tot_tok,
                }
                eventos.append(ev_info)
                print(
                    f"   [Evento GCP #{paso}] {author:<20} | "
                    f"in={in_tok:>6,} (cached={cached_tok:>5,}) | "
                    f"out={out_tok:>5,} | thought={th_tok:>5,}"
                )

        duracion = time.perf_counter() - t0
        tot_in = sum(e["input_tokens"] for e in eventos)
        tot_cached = sum(e["cached_tokens"] for e in eventos)
        tot_out = sum(e["output_tokens"] for e in eventos)
        tot_th = sum(e["thought_tokens"] for e in eventos)
        gran_tot = sum(e["total_tokens"] for e in eventos)
        in_doc = sum(
            e["input_tokens"]
            for e in eventos
            if e["autor"] == "script_doctor"
        )
        costo = calcular_costo_usd(tot_in, tot_cached, tot_out, tot_th)

        print(
            f"   ✅ Finalizado en {duracion:.1f}s | Turnos={len(eventos)} | "
            f"Input={tot_in:,} (Cached={tot_cached:,}, script_doctor={in_doc:,}) | "
            f"Total={gran_tot:,} | Costo=${costo:.5f} USD"
        )

        return {
            "titulo": titulo,
            "session_id": session_id,
            "resource_name": resource_name,
            "duracion_seg": round(duracion, 2),
            "turnos": len(eventos),
            "total_input": tot_in,
            "total_cached": tot_cached,
            "input_script_doctor": in_doc,
            "total_output": tot_out,
            "total_thoughts": tot_th,
            "gran_total": gran_tot,
            "costo_usd": round(costo, 6),
            "eventos": eventos,
        }


def comparar_fases_gcp() -> None:
    f_actual = ARTIFACTS_DIR / "telemetria_gcp_actual.json"
    f_nueva = ARTIFACTS_DIR / "telemetria_gcp_optimizado.json"
    if not f_actual.exists() or not f_nueva.exists():
        print("Faltan archivos de telemetría para comparar.")
        return

    d_act = json.loads(f_actual.read_text(encoding="utf-8"))
    d_nue = json.loads(f_nueva.read_text(encoding="utf-8"))

    print("\n" + "╔" + "═" * 104 + "╗")
    print(
        "║"
        + " TELEMETRÍA EN GCP AGENT ENGINE: VERSIÓN ACTUAL vs. VERSIÓN NUEVA (2 HISTORIAS) ".center(
            104
        )
        + "║"
    )
    print("╠" + "═" * 42 + "╦" + "═" * 18 + "╦" + "═" * 18 + "╦" + "═" * 23 + "╣")
    print(
        f"║ {'Métrica (Promedio / Total 2 Historias)':<40} ║ {'GCP Actual':>16} ║ {'GCP Optimizado':>16} ║ {'Diferencia / Ahorro':>21} ║"
    )
    print("╠" + "═" * 42 + "╬" + "═" * 18 + "╬" + "═" * 18 + "╬" + "═" * 23 + "╣")

    in_act = sum(c["total_input"] for c in d_act["corridas"])
    in_nue = sum(c["total_input"] for c in d_nue["corridas"])
    diff_in = in_nue - in_act
    pct_in = (diff_in / in_act * 100) if in_act else 0.0

    doc_act = sum(c["input_script_doctor"] for c in d_act["corridas"])
    doc_nue = sum(c["input_script_doctor"] for c in d_nue["corridas"])
    diff_doc = doc_nue - doc_act
    pct_doc = (diff_doc / doc_act * 100) if doc_act else 0.0

    cac_act = sum(c["total_cached"] for c in d_act["corridas"])
    cac_nue = sum(c["total_cached"] for c in d_nue["corridas"])

    full_act = in_act - cac_act
    full_nue = in_nue - cac_nue
    diff_full = full_nue - full_act
    pct_full = (diff_full / full_act * 100) if full_act else 0.0

    tot_act = sum(c["gran_total"] for c in d_act["corridas"])
    tot_nue = sum(c["gran_total"] for c in d_nue["corridas"])
    diff_tot = tot_nue - tot_act
    pct_tot = (diff_tot / tot_act * 100) if tot_act else 0.0

    usd_act = sum(c["costo_usd"] for c in d_act["corridas"])
    usd_nue = sum(c["costo_usd"] for c in d_nue["corridas"])
    diff_usd = usd_nue - usd_act
    pct_usd = (diff_usd / usd_act * 100) if usd_act else 0.0

    print(
        f"║ {'Input Tokens Totales (2 guiones)':<40} ║ {in_act:>16,} ║ {in_nue:>16,} ║ {diff_in:>+13,} ({pct_in:>+5.1f}%) ║"
    )
    print(
        f"║ {'Input Tokens en script_doctor (2 guiones)':<40} ║ {doc_act:>16,} ║ {doc_nue:>16,} ║ {diff_doc:>+13,} ({pct_doc:>+5.1f}%) ║"
    )
    print(
        f"║ {'Tokens Servidos de Caché (-90% tarifa)':<40} ║ {cac_act:>16,} ║ {cac_nue:>16,} ║ {cac_nue - cac_act:>+21,} ║"
    )
    print(
        f"║ {'Input Tokens a Precio Completo':<40} ║ {full_act:>16,} ║ {full_nue:>16,} ║ {diff_full:>+13,} ({pct_full:>+5.1f}%) ║"
    )
    print(
        f"║ {'Total Tokens Consumidos (2 guiones)':<40} ║ {tot_act:>16,} ║ {tot_nue:>16,} ║ {diff_tot:>+13,} ({pct_tot:>+5.1f}%) ║"
    )
    print(
        f"║ {'Costo Real GCP (2 guiones en USD)':<40} ║ ${usd_act:>15.5f} ║ ${usd_nue:>15.5f} ║ {diff_usd:>+12.5f} ({pct_usd:>+5.1f}%) ║"
    )
    print("╚" + "═" * 42 + "╩" + "═" * 18 + "╩" + "═" * 18 + "╩" + "═" * 23 + "╝\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--fase",
        choices=["actual", "optimizado", "comparar"],
        required=True,
        help="Fase a ejecutar contra GCP Agent Engine o 'comparar' para ver tabla final.",
    )
    args = parser.parse_args()

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.fase == "comparar":
        comparar_fases_gcp()
        return

    resource_name, location = leer_resource_name()
    print(
        f"=== EJECUTANDO FASE '{args.fase.upper()}' EN GCP ({resource_name}) ==="
    )
    corridas = []
    for titulo, prompt in HISTORIAS_PRUEBA:
        res = ejecutar_historia_en_gcp(resource_name, location, titulo, prompt)
        corridas.append(res)

    out_file = ARTIFACTS_DIR / f"telemetria_gcp_{args.fase}.json"
    out_file.write_text(
        json.dumps(
            {
                "fase": args.fase,
                "resource_name": resource_name,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "corridas": corridas,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\n💾 Telemetría de GCP guardada en: {out_file}")


if __name__ == "__main__":
    main()

