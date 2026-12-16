#!/usr/bin/env python3
"""Script pedagógico para inspeccionar el historial de eventos ADK y comparar consumo de tokens (Versión Actual vs. Versión Nueva Optimizada)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# Configurar entorno Vertex AI por defecto igual que agents-cli playground
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "tu-proyecto-gcp")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import app, configurar_modo_tokens

# Tarifas de referencia Gemini Flash (USD por 1 millón de tokens)
PRECIO_INPUT_POR_M = 0.30
PRECIO_CACHED_POR_M = 0.03  # 90% de descuento en tokens servidos desde caché
PRECIO_OUTPUT_POR_M = 2.50  # Incluye tokens de salida + razonamiento (thoughts)

PROMPT_LABORATORIO = (
    "Escribe un guion de cortometraje de suspenso psicológico de máximo 6 cuartillas "
    "titulado 'El Eco del Servidor'. Dos ingenieros de guardia nocturna en un centro "
    "de datos subterráneo descubren que el sistema de respaldo está respondiendo "
    "mensajes con audio grabado 10 minutos en el futuro."
)

RUTA_SESSION_DB = Path(__file__).resolve().parent / "app" / ".adk" / "session.db"


@dataclass
class EventoMetrica:
    paso: int
    autor: str
    herramientas: list[str]
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thought_tokens: int
    total_tokens: int
    cache_name: str = ""


@dataclass
class ResumenEjecucion:
    etiqueta: str
    session_id: str
    latencia_seg: float = 0.0
    eventos: list[EventoMetrica] = field(default_factory=list)

    @property
    def total_input(self) -> int:
        return sum(e.input_tokens for e in self.eventos)

    @property
    def total_cached(self) -> int:
        return sum(e.cached_tokens for e in self.eventos)

    @property
    def total_output(self) -> int:
        return sum(e.output_tokens for e in self.eventos)

    @property
    def total_thoughts(self) -> int:
        return sum(e.thought_tokens for e in self.eventos)

    @property
    def gran_total(self) -> int:
        return sum(e.total_tokens for e in self.eventos)

    @property
    def costo_usd(self) -> float:
        input_no_cache = max(0, self.total_input - self.total_cached)
        costo_in = (input_no_cache / 1_000_000) * PRECIO_INPUT_POR_M
        costo_cache = (self.total_cached / 1_000_000) * PRECIO_CACHED_POR_M
        costo_out = (
            (self.total_output + self.total_thoughts) / 1_000_000
        ) * PRECIO_OUTPUT_POR_M
        return costo_in + costo_cache + costo_out


def imprimir_tabla_eventos(resumen: ResumenEjecucion) -> None:
    """Imprime el desglose turno por turno de una sesión para los alumnos."""
    print(f"\n{'=' * 108}")
    print(
        f" SESIÓN: {resumen.session_id} | MODO: {resumen.etiqueta} "
        + (f"| TIEMPO: {resumen.latencia_seg:.1f}s" if resumen.latencia_seg else "")
    )
    print(f"{'=' * 108}")
    print(
        f"{'#':<3} | {'Autor (Sub-Agente)':<22} | {'Herramientas Invocadas':<32} | "
        f"{'Input':>8} | {'Cached':>7} | {'Output':>7} | {'Thought':>7} | {'Total':>8}"
    )
    print(f"{'-' * 108}")

    for ev in resumen.eventos:
        tools_str = ", ".join(ev.herramientas) if ev.herramientas else "(respuesta texto)"
        if len(tools_str) > 30:
            tools_str = tools_str[:29] + "…"
        print(
            f"{ev.paso:<3} | {ev.autor:<22} | {tools_str:<32} | "
            f"{ev.input_tokens:>8,} | {ev.cached_tokens:>7,} | {ev.output_tokens:>7,} | "
            f"{ev.thought_tokens:>7,} | {ev.total_tokens:>8,}"
        )

    print(f"{'-' * 108}")
    print(
        f"{'':<3} | {'TOTAL ACUMULADO':<22} | {f'{len(resumen.eventos)} llamadas al LLM':<32} | "
        f"{resumen.total_input:>8,} | {resumen.total_cached:>7,} | {resumen.total_output:>7,} | "
        f"{resumen.total_thoughts:>7,} | {resumen.gran_total:>8,}"
    )
    print(f" Costo estimado de la corrida: ${resumen.costo_usd:.5f} USD")
    print(f"{'=' * 108}\n")


def inspeccionar_historial_sqlite(
    db_path: Path = RUTA_SESSION_DB, session_filter: str | None = None
) -> None:
    """MÉTODO 1: Lee el historial de eventos directamente desde app/.adk/session.db (SQLite)."""
    if not db_path.exists():
        print(f"No se encontró la base de datos de sesiones en: {db_path}")
        return

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    query_sessions = "SELECT id, app_name, create_time FROM sessions ORDER BY create_time ASC"
    sessions = cur.execute(query_sessions).fetchall()

    print(f"\n📂 Base de datos inspeccionada: {db_path}")
    print(f"   Sesiones encontradas: {len(sessions)}")

    for sess_id, app_name, create_time in sessions:
        if session_filter and not sess_id.startswith(session_filter):
            continue

        cur.execute(
            "SELECT event_data FROM events WHERE session_id = ? ORDER BY timestamp ASC",
            (sess_id,),
        )
        rows = cur.fetchall()
        resumen = ResumenEjecucion(
            etiqueta=f"SQLite ({app_name} | {create_time})",
            session_id=sess_id,
        )

        paso = 0
        for (raw_json,) in rows:
            data: dict[str, Any] = json.loads(raw_json)
            author = data.get("author", "unknown")
            usage = data.get("usage_metadata")
            if not usage:
                continue

            paso += 1
            parts = (data.get("content") or {}).get("parts") or []
            tools = [
                p["function_call"]["name"]
                for p in parts
                if isinstance(p, dict) and p.get("function_call")
            ]
            cache_meta = data.get("cache_metadata") or {}

            resumen.eventos.append(
                EventoMetrica(
                    paso=paso,
                    autor=author,
                    herramientas=tools,
                    input_tokens=usage.get("prompt_token_count") or 0,
                    cached_tokens=usage.get("cached_content_token_count") or 0,
                    output_tokens=usage.get("candidates_token_count") or 0,
                    thought_tokens=usage.get("thoughts_token_count") or 0,
                    total_tokens=usage.get("total_token_count") or 0,
                    cache_name=cache_meta.get("cache_name") or "",
                )
            )

        if resumen.eventos:
            imprimir_tabla_eventos(resumen)

    conn.close()


async def ejecutar_corrida_en_vivo(
    modo: str, prompt: str
) -> ResumenEjecucion:
    """MÉTODO 2: Captura el historial de eventos en vivo desde Runner.run_async()."""
    configurar_modo_tokens(modo)
    etiqueta = (
        "VERSIÓN ACTUAL (include_contents='default', sin ContextCache)"
        if modo == "actual"
        else "VERSIÓN NUEVA (include_contents='none' + ContextCacheConfig)"
    )

    session_service = InMemorySessionService()
    runner = Runner(
        app=app,
        session_service=session_service,
    )
    session = await session_service.create_session(
        app_name=app.name,
        user_id="alumno_demo",
    )

    resumen = ResumenEjecucion(etiqueta=etiqueta, session_id=session.id)
    mensaje = types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt)],
    )

    print(f"\n🚀 Ejecutando {etiqueta}...")
    t0 = time.perf_counter()
    paso = 0

    async for event in runner.run_async(
        user_id="alumno_demo",
        session_id=session.id,
        new_message=mensaje,
    ):
        # Cada evento que proviene de una respuesta del modelo incluye event.usage_metadata
        if event.usage_metadata:
            paso += 1
            calls = event.get_function_calls()
            tool_names = [c.name for c in calls] if calls else []
            in_tok = event.usage_metadata.prompt_token_count or 0
            cached_tok = event.usage_metadata.cached_content_token_count or 0
            out_tok = event.usage_metadata.candidates_token_count or 0
            th_tok = event.usage_metadata.thoughts_token_count or 0
            tot_tok = event.usage_metadata.total_token_count or 0
            cache_name = (
                event.cache_metadata.cache_name
                if getattr(event, "cache_metadata", None)
                and event.cache_metadata.cache_name
                else ""
            )

            metrica = EventoMetrica(
                paso=paso,
                autor=event.author,
                herramientas=tool_names,
                input_tokens=in_tok,
                cached_tokens=cached_tok,
                output_tokens=out_tok,
                thought_tokens=th_tok,
                total_tokens=tot_tok,
                cache_name=cache_name,
            )
            resumen.eventos.append(metrica)
            print(
                f"   [Evento #{paso}] {event.author:<20} | "
                f"in={in_tok:>6,} (cached={cached_tok:>5,}) | "
                f"out={out_tok:>5,} | thought={th_tok:>5,}"
            )

    resumen.latencia_seg = time.perf_counter() - t0
    imprimir_tabla_eventos(resumen)
    return resumen


def imprimir_comparativa_alumnos(
    actual: ResumenEjecucion, optimizado: ResumenEjecucion
) -> None:
    """Imprime el cuadro comparativo final A/B para proyectar en clase."""
    ahorro_in = actual.total_input - optimizado.total_input
    pct_in = (ahorro_in / actual.total_input * 100) if actual.total_input else 0.0

    ahorro_tot = actual.gran_total - optimizado.gran_total
    pct_tot = (ahorro_tot / actual.gran_total * 100) if actual.gran_total else 0.0

    ahorro_usd = actual.costo_usd - optimizado.costo_usd
    pct_usd = (ahorro_usd / actual.costo_usd * 100) if actual.costo_usd else 0.0

    in_doc_actual = sum(
        e.input_tokens for e in actual.eventos if e.autor == "script_doctor"
    )
    in_doc_opt = sum(
        e.input_tokens for e in optimizado.eventos if e.autor == "script_doctor"
    )
    ahorro_doc = in_doc_actual - in_doc_opt
    pct_doc = (ahorro_doc / in_doc_actual * 100) if in_doc_actual else 0.0

    print("\n" + "╔" + "═" * 98 + "╗")
    print(
        "║"
        + " COMPARATIVA A/B DE TOKENS Y COSTOS (MISMO PROMPT DE ENTRADA) ".center(98)
        + "║"
    )
    print("╠" + "═" * 38 + "╦" + "═" * 18 + "╦" + "═" * 18 + "╦" + "═" * 21 + "╣")
    print(
        f"║ {'Métrica':<36} ║ {'Versión Actual':>16} ║ {'Versión Nueva':>16} ║ {'Diferencia / Ahorro':>19} ║"
    )
    print("╠" + "═" * 38 + "╬" + "═" * 18 + "╬" + "═" * 18 + "╬" + "═" * 21 + "╣")
    print(
        f"║ {'Llamadas al LLM (Turnos)':<36} ║ {len(actual.eventos):>16} ║ {len(optimizado.eventos):>16} ║ {len(optimizado.eventos) - len(actual.eventos):>+19} ║"
    )
    print(
        f"║ {'Input Tokens Totales (Prompt)':<36} ║ {actual.total_input:>16,} ║ {optimizado.total_input:>16,} ║ {-ahorro_in:>+11,} ({-pct_in:>+5.1f}%) ║"
    )
    print(
        f"║ {'Input Tokens en script_doctor':<36} ║ {in_doc_actual:>16,} ║ {in_doc_opt:>16,} ║ {-ahorro_doc:>+11,} ({-pct_doc:>+5.1f}%) ║"
    )
    print(
        f"║ {'Tokens Servidos de Caché':<36} ║ {actual.total_cached:>16,} ║ {optimizado.total_cached:>16,} ║ {optimizado.total_cached - actual.total_cached:>+19,} ║"
    )
    print(
        f"║ {'Output + Thought Tokens':<36} ║ {actual.total_output + actual.total_thoughts:>16,} ║ {optimizado.total_output + optimizado.total_thoughts:>16,} ║ {(optimizado.total_output + optimizado.total_thoughts) - (actual.total_output + actual.total_thoughts):>+19,} ║"
    )
    print(
        f"║ {'Total Tokens de la Sesión':<36} ║ {actual.gran_total:>16,} ║ {optimizado.gran_total:>16,} ║ {-ahorro_tot:>+11,} ({-pct_tot:>+5.1f}%) ║"
    )
    print(
        f"║ {'Costo Estimado (USD / 1 guion)':<36} ║ ${actual.costo_usd:>15.5f} ║ ${optimizado.costo_usd:>15.5f} ║ -${ahorro_usd:>9.5f} ({-pct_usd:>+5.1f}%) ║"
    )
    print(
        f"║ {'Costo Proyectado (1,000 guiones)':<36} ║ ${actual.costo_usd * 1000:>15.2f} ║ ${optimizado.costo_usd * 1000:>15.2f} ║ -${ahorro_usd * 1000:>9.2f} USD     ║"
    )
    print("╚" + "═" * 38 + "╩" + "═" * 18 + "╩" + "═" * 18 + "╩" + "═" * 21 + "╝\n")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspector de eventos ADK y Benchmark A/B de tokens para alumnos."
    )
    parser.add_argument(
        "--historial",
        action="store_true",
        help="Lee app/.adk/session.db y muestra el historial de eventos y tokens de todas las sesiones.",
    )
    parser.add_argument(
        "--session",
        type=str,
        default=None,
        help="Filtra por prefijo de ID de sesión al usar --historial (ej. 2a1b8014 o 545efdc4).",
    )
    parser.add_argument(
        "--comparar",
        action="store_true",
        help="Ejecuta en vivo la Versión Actual vs. Versión Nueva con el mismo prompt y compara tokens.",
    )
    parser.add_argument(
        "--prompt",
        type=str,
        default=PROMPT_LABORATORIO,
        help="Prompt personalizado para la prueba comparativa.",
    )
    args = parser.parse_args()

    if args.historial or args.session:
        inspeccionar_historial_sqlite(session_filter=args.session)
        return

    if args.comparar:
        res_actual = await ejecutar_corrida_en_vivo("actual", args.prompt)
        res_optimizado = await ejecutar_corrida_en_vivo("optimizado", args.prompt)
        imprimir_comparativa_alumnos(res_actual, res_optimizado)
        # Dejar el agente en modo optimizado al terminar
        configurar_modo_tokens("optimizado")
        return

    parser.print_help()


if __name__ == "__main__":
    asyncio.run(main())
