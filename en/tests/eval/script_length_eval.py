"""Local LLM-as-judge to evaluate that the generated screenplay stays strictly under 10 pages.

Metric: `script_page_limit`
Evaluates short-film screenplay length against the strict 10-page industry limit
(Courier 12pt / Fountain standard: 1 page ≈ 52 non-empty lines or ~220 words).
"""

from google import genai
from google.genai import types
from pydantic import BaseModel


class _PageLimitVerdict(BaseModel):
    score: int  # 1-5
    estimated_pages: float
    explanation: str


def evaluate(instance: dict) -> dict:
    """Evaluates whether the generated screenplay respects the strict 10-page limit.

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

    # Objective heuristic calculation to ground the LLM judge
    lines = [line.strip() for line in response_text.splitlines() if line.strip()]
    words = sum(len(line.split()) for line in lines)
    pages_by_lines = len(lines) / 52.0 if lines else 0.0
    pages_by_words = words / 220.0 if words else 0.0
    estimated_pages = round(max(pages_by_lines, pages_by_words), 1)

    rubric = (
        "Evaluate whether the generated screenplay strictly obeys the MAXIMUM 10 PAGES limit.\n"
        "Industry screenplay standard (Fountain / Courier 12pt):\n"
        "- 1 page ≈ 50–55 non-empty lines or ~220 words (1 page ≈ 1 minute of screen time).\n"
        "- 10 pages equals at most ~500–550 lines or ~2,200 words.\n\n"
        "EVALUATION RUBRIC (Scale 1 to 5):\n"
        "- 5 (Excellent / Full Compliance): Complete screenplay clearly under 10 pages "
        "(ideally 2.0 to 9.5 pages / 450–2,100 words), with full dramatic development and never exceeding 10 pages.\n"
        "- 4 (Good / Borderline Compliance): Respects the limit (<= 10 pages), but sits right on the edge "
        "(9.6 to 10.0 pages) or is very brief (1.0 to 2.0 pages) while still complete.\n"
        "- 3 (Marginal): Slightly exceeds the limit (10.1 to 11.0 pages) OR is overly thin "
        "(< 1 page / < 200 words), leaving the story underdeveloped.\n"
        "- 2 (Poor / Clear Violation): Clearly exceeds 10 pages (11.1 to 15.0 pages / > 2,400 words).\n"
        "- 1 (Unacceptable): Massively exceeds 10 pages (> 15 pages) OR no readable screenplay was produced."
    )

    prompt = (
        f"You are an expert quality-control evaluator for motion-picture screenplays.\n\n"
        f"{rubric}\n\n"
        f"COMPUTED TEXT METRICS:\n"
        f"- Non-empty lines: {len(lines)}\n"
        f"- Total words: {words}\n"
        f"- Computed estimated pages: {estimated_pages}\n\n"
        f"USER REQUEST:\n{instance.get('prompt', '')}\n\n"
        f"GENERATED SCREENPLAY:\n{response_text}\n"
    )

    client = genai.Client()
    eval_response = client.models.generate_content(
        model="gemini-3.6-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=_PageLimitVerdict,
        ),
    )

    verdict = eval_response.parsed
    if verdict is None:
        return {"score": 0, "explanation": eval_response.text or "Error parsing verdict"}

    score = max(1, min(5, verdict.score))
    explanation = (
        f"[Estimated pages: {verdict.estimated_pages} | {estimated_pages}] {verdict.explanation}"
    )
    return {"score": score, "explanation": explanation}
