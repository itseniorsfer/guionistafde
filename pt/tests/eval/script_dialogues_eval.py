"""Local LLM-as-judge para evaluar la presencia y calidad de diálogos de guion.

Métrica: `script_dialogues_presence`
Evalúa si el agente realmente generó diálogos dramáticos auténticos en formato
estándar de guion cinematográfico (personajes en MAYÚSCULAS sobre sus líneas,
intercambio verbal real, acotaciones parentéticas pertinentes), en lugar de
entregar una simple sinopsis, resumen o narración en prosa sin diálogos.
"""

from google import genai
from google.genai import types
from pydantic import BaseModel


class _DialogueVerdict(BaseModel):
    score: int  # 1-5
    dialogues_detected: bool
    format_adherence: str  # e.g., "Standard (CHARACTER over dialogue)", "Hybrid/Novel-like", "None"
    explanation: str


def evaluate(instance: dict) -> dict:
    """Evalúa si el guion generado contiene diálogos dramáticos reales y formateados.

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

    rubric = (
        "Evalúa si el contenido generado contiene DIÁLOGOS DE GUION CINEMATOGRÁFICO reales y correctamente estructurados.\n\n"
        "REQUISITOS DEL FORMATO DE DIÁLOGO EN GUION:\n"
        "1. Nombre del personaje en MAYÚSCULAS en su propia línea encabezando el diálogo (ej. CARLOS, SOFÍA).\n"
        "2. Acotaciones breves opcionales entre paréntesis (ej. (con voz temblorosa)).\n"
        "3. Parlamentos hablados directos con voz dramática propia y subtexto.\n"
        "4. Intercambio verbal activo entre personajes (dinámica dialógica fluida entre escenas).\n"
        "5. NO es aceptable sustituir los diálogos por estilo indirecto ('Carlos le dijo que se fuera') ni "
        "formato de novela ('—Hola— dijo ella') dentro de los bloques de descripción de acción.\n\n"
        "RÚBRICA DE EVALUACIÓN (Escala 1 a 5):\n"
        "- 5 (Excelente / Diálogos Profesionales Plenos): Contiene diálogos dramáticos abundantes, naturales y bien "
        "repartidos. Todos los personajes tienen su nombre en MAYÚSCULAS precediendo a sus líneas habladas. Hay interacción "
        "verbal genuina, conflicto dramático y voces diferenciadas a lo largo de las escenas.\n"
        "- 4 (Bueno / Diálogos Presentes y Efectivos): Contiene diálogos reales de guion y bien estructurados en la "
        "gran mayoría de las escenas. Puede haber momentos menores donde se resumió alguna interacción o personajes con poco diálogo, "
        "pero es indudablemente un guion con diálogos hablados.\n"
        "- 3 (Aceptable / Diálogos Escasos o Formato Híbrido): Hay líneas habladas, pero son muy pocas en comparación "
        "con los bloques descriptivos de acción, o se presentan en formato de novela (guiones largos, comillas, nombres en minúsculas).\n"
        "- 2 (Deficiente / Diálogo Mínimo o Indirecto): Diálogo casi inexistente; la respuesta relata la historia en prosa o resumen "
        "narrativo con apenas 1 o 2 parlamentos sueltos. No es interpretable por actores.\n"
        "- 1 (Inaceptable / Ausencia Total de Diálogos): Cero diálogos generados. Es únicamente una sinopsis, escaleta técnica, "
        "tratamiento descriptivo o explicación general sin parlamentos de personajes."
    )

    prompt = (
        f"Eres un evaluador dramaturgo y analista de guiones audiovisuales experto en control de calidad.\n\n"
        f"{rubric}\n\n"
        f"SOLICITUD DEL USUARIO:\n{instance.get('prompt', '')}\n\n"
        f"TEXTO DEL GUION GENERADO:\n{response_text}\n"
    )

    client = genai.Client()
    eval_response = client.models.generate_content(
        model="gemini-3.6-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,  # Determinismo en la evaluación
            response_mime_type="application/json",
            response_schema=_DialogueVerdict,
        ),
    )

    verdict = eval_response.parsed
    if verdict is None:
        return {"score": 0, "explanation": eval_response.text or "Error parsing verdict"}

    score = max(1, min(5, verdict.score))
    explanation = (
        f"[Diálogos detectados: {verdict.dialogues_detected} | Formato: {verdict.format_adherence}] "
        f"{verdict.explanation}"
    )
    return {"score": score, "explanation": explanation}
