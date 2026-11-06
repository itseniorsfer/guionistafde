"""Local LLM-as-judge para evaluar que el guion generado sea menor a 10 páginas (cuartillas).

Métrica: `script_page_limit`
Evalúa la extensión del guion cinematográfico asegurando que no exceda
el límite de 10 cuartillas (estándar de la industria: 1 página ≈ 52 líneas útiles o ~220 palabras).
"""

from google import genai
from google.genai import types
from pydantic import BaseModel


class _PageLimitVerdict(BaseModel):
    score: int  # 1-5
    estimated_pages: float
    explanation: str


def evaluate(instance: dict) -> dict:
    """Evalúa si la respuesta generada respeta el límite estricto de menos de 10 páginas.

    Args:
        instance: Diccionario con 'prompt', 'response', 'reference' y 'agent_data'.

    Returns:
        Diccionario con 'score' (1-5) y 'explanation'.
    """
    raw_response = instance.get("response", "") or ""
    if isinstance(raw_response, dict):
        parts = raw_response.get("parts") or []
        response_text = "\n".join(
            p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")
        )
    else:
        response_text = str(raw_response)

    # Cálculo objetivo / heurístico de apoyo para el juez:
    lines = [line.strip() for line in response_text.splitlines() if line.strip()]
    words = sum(len(line.split()) for line in lines)
    pages_by_lines = len(lines) / 52.0 if lines else 0.0
    pages_by_words = words / 220.0 if words else 0.0
    estimated_pages = round(max(pages_by_lines, pages_by_words), 1)

    rubric = (
        "Evalúa si el guion generado cumple estrictamente con ser MENOR A 10 PÁGINAS (máximo 10 cuartillas).\n"
        "Estándar de la industria del guion (Fountain / Courier 12pt):\n"
        "- 1 página ≈ 50-55 líneas o ~220 palabras (1 página ≈ 1 minuto en pantalla).\n"
        "- 10 páginas equivalen como máximo a unas 500-550 líneas de guion o unas 2,200 palabras.\n\n"
        "RÚBRICA DE EVALUACIÓN (Escala 1 a 5):\n"
        "- 5 (Excelente / Cumplimiento Total): El guion completo tiene una extensión claramente menor a 10 páginas "
        "(idealmente entre 2.0 y 9.5 cuartillas / 450 - 2,100 palabras). Tiene desarrollo dramático suficiente y "
        "no excede jamás las 10 cuartillas.\n"
        "- 4 (Bueno / Cumplimiento en el límite): Cumple el límite (< 10 páginas), pero está muy cerca del límite "
        "(9.6 a 10.0 páginas) o es un cortometraje muy breve (1.0 a 2.0 páginas), aunque completo.\n"
        "- 3 (Marginal / Regular): Excede ligeramente el límite (entre 10.1 y 11.0 páginas) O es excesivamente escueto "
        "(menos de 1 página / < 200 palabras), dejando la historia sin desarrollar.\n"
        "- 2 (Deficiente / Incumplimiento Claro): Supera con claridad las 10 páginas (11.1 a 15.0 páginas / > 2,400 palabras), "
        "ignorando la restricción de cortometraje compacto.\n"
        "- 1 (Inaceptable): Supera masivamente las 10 páginas (> 15 páginas) O no se generó ningún guion legible."
    )

    prompt = (
        f"Eres un evaluador experto de control de calidad para guiones cinematográficos.\n\n"
        f"{rubric}\n\n"
        f"DATOS COMPUTADOS DEL TEXTO:\n"
        f"- Líneas útiles: {len(lines)}\n"
        f"- Total de palabras: {words}\n"
        f"- Páginas estimadas calculadas: {estimated_pages}\n\n"
        f"SOLICITUD DEL USUARIO:\n{instance.get('prompt', '')}\n\n"
        f"GUION GENERADO:\n{response_text}\n"
    )

    client = genai.Client()
    eval_response = client.models.generate_content(
        model="gemini-3.6-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,  # Determinismo en la evaluación
            response_mime_type="application/json",
            response_schema=_PageLimitVerdict,
        ),
    )

    verdict = eval_response.parsed
    if verdict is None:
        return {"score": 0, "explanation": eval_response.text or "Error parsing verdict"}

    score = max(1, min(5, verdict.score))
    explanation = (
        f"[Páginas estimadas: {verdict.estimated_pages} | {estimated_pages}] {verdict.explanation}"
    )
    return {"score": score, "explanation": explanation}
