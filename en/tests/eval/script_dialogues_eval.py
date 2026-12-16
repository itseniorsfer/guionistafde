"""Local LLM-as-judge to evaluate presence and quality of Fountain screenplay dialogue.

Metric: `script_dialogues_presence`
Evaluates whether the agent produced authentic, actor-playable dramatic dialogue in
standard Fountain screenplay format (ALL CAPS character cues above spoken lines,
real verbal exchange, concise parentheticals) rather than a prose synopsis.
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
    """Evaluates whether the generated screenplay contains authentic, properly formatted dialogue.

    Args:
        instance: Dictionary containing 'prompt', 'response', 'reference', and 'agent_data'.

    Returns:
        Dictionary with 'score' (1-5) and 'explanation'.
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
        "Evaluate whether the generated output contains authentic, properly formatted MOTION-PICTURE DIALOGUE.\n\n"
        "SCREENPLAY DIALOGUE FORMAT REQUIREMENTS:\n"
        "1. Character names in ALL CAPS on their own line above their spoken lines (e.g., MARA, DEVON).\n"
        "2. Optional brief parentheticals in parentheses (e.g., (low voice)).\n"
        "3. Direct spoken lines with distinct character voice and subtext.\n"
        "4. Active verbal back-and-forth across scenes.\n"
        "5. Indirect speech ('Mara told him to leave') or novel prose ('\"Hello,\" she said') is NOT acceptable.\n\n"
        "EVALUATION RUBRIC (Scale 1 to 5):\n"
        "- 5 (Excellent / Full Professional Dialogue): Rich, natural, actor-playable dialogue throughout, "
        "with ALL CAPS character cues, dramatic conflict, and distinct voices.\n"
        "- 4 (Good / Effective Dialogue): Real screenplay dialogue in most scenes with minor summary moments.\n"
        "- 3 (Acceptable / Sparse or Hybrid): Some spoken lines, but sparse relative to action or formatted like novel prose.\n"
        "- 2 (Poor / Minimal or Indirect): Mostly narrative summary with only 1–2 isolated lines.\n"
        "- 1 (Unacceptable / Zero Dialogue): Pure synopsis, outline, or prose with zero spoken character lines."
    )

    prompt = (
        f"You are an expert script analyst and dramaturge specializing in screenplay quality assurance.\n\n"
        f"{rubric}\n\n"
        f"USER REQUEST:\n{instance.get('prompt', '')}\n\n"
        f"GENERATED SCREENPLAY TEXT:\n{response_text}\n"
    )

    client = genai.Client()
    eval_response = client.models.generate_content(
        model="gemini-3.6-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=_DialogueVerdict,
        ),
    )

    verdict = eval_response.parsed
    if verdict is None:
        return {"score": 0, "explanation": eval_response.text or "Error parsing verdict"}

    score = max(1, min(5, verdict.score))
    explanation = (
        f"[Dialogues detected: {verdict.dialogues_detected} | Format: {verdict.format_adherence}] "
        f"{verdict.explanation}"
    )
    return {"score": score, "explanation": explanation}
