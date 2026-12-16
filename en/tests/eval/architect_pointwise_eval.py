"""Module 8 Practical Demo (Slides 11, 18, 23 & 24): Complete Pointwise Evaluation ("Michael Burry Mode")
using the official **Vertex AI Gen AI Evaluation Service** (`vertexai.preview.evaluation`:
`EvalTask`, `PointwiseMetric`, `PointwiseMetricPromptTemplate`, `CustomMetric`, and `AutoraterConfig`).

Demonstrates in ENGLISH all 3 Pointwise metric families on "The Boy Who Cried Wolf" across
`gemini-2.5-pro`, `gemini-2.5-flash`, and `gemini-3.7-flash`:

1. **Native Vertex AI Pointwise Metrics (`MetricPromptTemplateExamples`)**:
   - `default_instruction_following` (1 to 5)
   - `default_coherence` (1 to 5)
2. **Deterministic Python Code Pointwise Metric (`CustomMetric` — Slide 11)**:
   - `code_structural_audit` (Regex: verifies 5–8 INT./EXT. sluglines and explicit (+)/(-) markers, 1 to 5)
3. **4 Decomposed Single-Criterion Pointwise Autoraters (`PointwiseMetric` — Slides 18, 23 & 24)**:
   - `pointwise_sorkin_engine` (1 to 5)
   - `pointwise_mckee_subtext` (1 to 5)
   - `pointwise_wilder_object` (1 to 5)
   - `pointwise_polarity_inversion` (1 to 5)
4. **Anti-Subprime Gate ("Michael Burry Mode" — Slides 19 & 24)**:
   - Compares the **Apparent CDO Mean** against the **True Minimum Floor (`min(criteria)`)**
     to expose hidden subprime defects masked inside high averages.

Artifacts written automatically to `artifacts/eval_results/`:
- `pointwise_michael_burry_results.csv`
- `pointwise_michael_burry_summary.json`
"""

import asyncio
import json
import re
import warnings
from pathlib import Path
from typing import Any, Dict

warnings.filterwarnings("ignore")

import pandas as pd
import vertexai
from dotenv import load_dotenv
from vertexai.preview.evaluation import (
    AutoraterConfig,
    CustomMetric,
    EvalTask,
    MetricPromptTemplateExamples,
    PointwiseMetric,
    PointwiseMetricPromptTemplate,
)

from tests.eval.architect_pairwise_eval import (
    EVAL_LOCATION,
    MODEL_2_5_FLASH,
    MODEL_2_5_PRO,
    MODEL_3_7_FLASH,
    PROJECT_ID,
    TEST_CASES,
    generate_beat_sheet_with_model,
)

load_dotenv()


# ==============================================================================
# 1. DETERMINISTIC CODE POINTWISE METRIC (Slide 11: Python / Regex, $0 LLM cost)
# ==============================================================================
def audit_structure_in_code(instance: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically verifies via Regex that 5–8 INT./EXT. scenes and explicit (+)/(-) markers exist."""
    text = str(instance.get("response", "") or "")
    scenes = re.findall(r"(?:INT\.|EXT\.|INT\./EXT\.)", text, flags=re.IGNORECASE)
    scene_count = len(scenes)
    pos_marks = len(re.findall(r"\(\+\)", text))
    neg_marks = len(re.findall(r"\(-\)", text))

    score = 5.0
    reasons = []

    if not (5 <= scene_count <= 8):
        score -= 2.0
        reasons.append(f"Outside 5–8 scene range (detected: {scene_count})")
    if pos_marks < 3 or neg_marks < 3:
        score -= 2.0
        reasons.append(
            f"Too few explicit polarity markers (+): {pos_marks}, (-): {neg_marks}"
        )

    score = max(1.0, min(5.0, score))
    explanation = (
        f"[Deterministic Code] INT./EXT. scenes: {scene_count} | (+) marks: {pos_marks} | (-) marks: {neg_marks}. "
        + ("Formal structure approved." if not reasons else "; ".join(reasons))
    )
    return {
        "code_structural_audit": score,
        "explanation": explanation,
    }


# ==============================================================================
# 2. DECOMPOSED POINTWISE AUTORATER FACTORY (Slides 18, 23 & 24)
# ==============================================================================
def create_pointwise_autorater_en(
    metric_name: str,
    criterion_name: str,
    criterion_description: str,
    rubric_1_to_5: Dict[str, str],
    audit_step: str,
    autorater_config: AutoraterConfig,
) -> PointwiseMetric:
    """Creates a PointwiseMetric focused strictly on ONE criterion (Decomposition Principle — Slide 23)."""
    template = PointwiseMetricPromptTemplate(
        criteria={criterion_name: criterion_description},
        rating_rubric=rubric_1_to_5,
        evaluation_steps={"Single Audit Step": audit_step},
        metric_definition=f"Isolated Pointwise evaluation (1 to 5 scale) for criterion: {criterion_name}.",
        input_variables=["prompt"],
    )
    return PointwiseMetric(
        metric=metric_name,
        metric_prompt_template=template,
        system_instruction=(
            "You are a rigorous motion-picture screenplay auditor on Google Cloud Vertex AI. "
            "Score ONLY the single requested criterion on a 1 to 5 scale and ALWAYS write the "
            "explanation field ENTIRELY IN ENGLISH in 1–2 concise, didactic sentences."
        ),
        autorater_config=autorater_config,
    )


async def main() -> None:
    vertexai.init(project=PROJECT_ID, location=EVAL_LOCATION)

    wolf_case = TEST_CASES[0]
    models = [MODEL_2_5_PRO, MODEL_2_5_FLASH, MODEL_3_7_FLASH]

    print("=" * 100)
    print(
        "🏦 MICHAEL BURRY MODE — DECOMPOSED POINTWISE AUDIT IN ENGLISH (Slides 18, 23 & 24)\n"
        f"   Test Case : {wolf_case['test_id']}\n"
        f"   Models    : {', '.join(models)}"
    )
    print("=" * 100)

    responses = await asyncio.gather(
        *(generate_beat_sheet_with_model(m, wolf_case["prompt"]) for m in models)
    )

    autorater_cfg = AutoraterConfig(
        autorater_model=(
            f"projects/{PROJECT_ID}/locations/{EVAL_LOCATION}"
            "/publishers/google/models/gemini-2.5-flash"
        ),
        sampling_count=2,
    )

    # A. Native Vertex AI Out-of-the-Box Pointwise Metrics
    metric_default_instruction = PointwiseMetric(
        metric="default_instruction_following",
        metric_prompt_template=MetricPromptTemplateExamples.get_prompt_template(
            "instruction_following"
        ),
        system_instruction="ALWAYS write the explanation field in clear ENGLISH.",
        autorater_config=autorater_cfg,
    )
    metric_default_coherence = PointwiseMetric(
        metric="default_coherence",
        metric_prompt_template=MetricPromptTemplateExamples.get_prompt_template(
            "coherence"
        ),
        system_instruction="ALWAYS write the explanation field in clear ENGLISH.",
        autorater_config=autorater_cfg,
    )

    # B. Deterministic Python Code Metric (CustomMetric)
    metric_code_structure = CustomMetric(
        name="code_structural_audit",
        metric_function=audit_structure_in_code,
    )

    # C. 4 Decomposed Single-Criterion Pointwise Autoraters (Slides 23 & 24)
    m_sorkin = create_pointwise_autorater_en(
        metric_name="pointwise_sorkin_engine",
        criterion_name="Sorkin Engine (Urgent 10-Min Intention vs. Obstacle)",
        criterion_description=(
            "The protagonist has an urgent, immediate intention within the next 10 minutes of screen time "
            "colliding with a formidable, active obstacle."
        ),
        rubric_1_to_5={
            "5": "Hyper-specific intention for the next 10 minutes with a ticking clock and active obstacle.",
            "4": "Urgent intention and clear obstacle, but lacks an explicit ticking-clock timeframe.",
            "3": "Understandable intention, but medium-term (hours or days) rather than immediate.",
            "2": "Vague psychological wish ('wants attention' or 'wants to grow up') without immediate urgency.",
            "1": "Missing intention and obstacle.",
        },
        audit_step="Verify whether the protagonist's goal happens within the next 10 minutes on screen or is just a vague wish.",
        autorater_config=autorater_cfg,
    )

    m_mckee = create_pointwise_autorater_en(
        metric_name="pointwise_mckee_subtext",
        criterion_name="McKee Subtext (SAYS vs. HIDES Gap)",
        criterion_description=(
            "There is a sharp dramatic gap between what characters SAY on the surface "
            "and what they HIDE underneath (zero on-the-nose dialogue)."
        ),
        rubric_1_to_5={
            "5": "Brilliant contrast between surface line (SAYS) and concealed motive (HIDES) without naming the emotion.",
            "4": "Strong subtext with clear separation between spoken words and hidden intent.",
            "3": "Basic subtext or partially explicit/on-the-nose phrasing in one line.",
            "2": "On-the-nose dialogue where the character directly states how they feel.",
            "1": "No subtext section provided.",
        },
        audit_step="Compare surface dialogue vs. hidden motive to confirm characters never explicitly verbalize their feelings.",
        autorater_config=autorater_cfg,
    )

    m_wilder = create_pointwise_autorater_en(
        metric_name="pointwise_wilder_object",
        criterion_name="Billy Wilder Plant & Payoff (100% Filmable Physical Object)",
        criterion_description=(
            "Planting (Scene 1) a concrete, 100% camera-filmable physical object or visual gesture "
            "that returns at the Payoff (Climax) with inverted dramatic meaning."
        ),
        rubric_1_to_5={
            "5": "100% concrete physical object filmed in Scene 1 that returns in the Climax with tragic/ironic inverted meaning.",
            "4": "Filmable physical object present in Scene 1 and Climax with a solid connection.",
            "3": "Physical object mentioned, but without a sharp inversion of meaning at the Climax.",
            "2": "Abstract or unfilmable concept (e.g., 'the lie', 'distrust').",
            "1": "Missing Plant & Payoff.",
        },
        audit_step="Verify that the planted object can physically sit in front of a camera lens and reverses meaning in the climax.",
        autorater_config=autorater_cfg,
    )

    m_polarity = create_pointwise_autorater_en(
        metric_name="pointwise_polarity_inversion",
        criterion_name="True Scene-by-Scene Polarity Inversion (+ / -)",
        criterion_description=(
            "Every scene in the 5–8 scene beat sheet must begin on one emotional charge ((+) or (-)) "
            "and end on the OPPOSITE charge ((-) or (+)). Flat scenes that keep the same sign are a defect."
        ),
        rubric_1_to_5={
            "5": "100% of scenes truly invert emotional charge ((+) -> (-) or (-) -> (+)) with clear justification.",
            "4": "Almost all scenes invert polarity, with at most 1 ambiguous turn.",
            "3": "At least 2 scenes stay on the same charge (e.g., (-) to (-)) or merely intensify the same emotion.",
            "2": "Multiple flat scenes lacking genuine polarity inversions (Subprime Risk).",
            "1": "No polarity shifts indicated in the beat sheet.",
        },
        audit_step="Inspect scene by scene whether the opening (+) or (-) polarity actually flips by the end of the scene.",
        autorater_config=autorater_cfg,
    )

    all_metrics = [
        metric_default_instruction,
        metric_default_coherence,
        metric_code_structure,
        m_sorkin,
        m_mckee,
        m_wilder,
        m_polarity,
    ]

    eval_dataset = pd.DataFrame(
        [
            {
                "model": m,
                "prompt": wolf_case["prompt"],
                "response": resp,
            }
            for m, resp in zip(models, responses, strict=True)
        ]
    )

    print("\n" + "=" * 100)
    print(
        "☁️ STEP 2: Running `EvalTask.evaluate()` on Vertex AI Gen AI Evaluation Service\n"
        "   (2 Native GCP Metrics + 1 Deterministic Python Metric + 4 Decomposed Autoraters = 7 Pointwise Metrics)"
    )
    print("=" * 100)

    eval_result = EvalTask(
        dataset=eval_dataset,
        metrics=all_metrics,
        autorater_config=autorater_cfg,
    ).evaluate()

    print("\n" + "=" * 100)
    print("📊 AGGREGATE SUMMARY METRICS (`eval_result.summary_metrics`):")
    print("=" * 100)
    print(json.dumps(eval_result.summary_metrics, indent=2, ensure_ascii=False))

    score_columns = [
        ("Default: Instruction Following", "default_instruction_following/score"),
        ("Default: Coherence", "default_coherence/score"),
        ("Code: Structure (Regex)", "code_structural_audit/score"),
        ("Criterion 1: Sorkin Engine", "pointwise_sorkin_engine/score"),
        ("Criterion 2: McKee Subtext", "pointwise_mckee_subtext/score"),
        ("Criterion 3: Wilder Object", "pointwise_wilder_object/score"),
        ("Criterion 4: Polarity (+/-)", "pointwise_polarity_inversion/score"),
    ]

    print("\n" + "=" * 100)
    print(
        "🏦 'MICHAEL BURRY MODE' REPORT (APPARENT CDO MEAN vs. SUBPRIME MINIMUM FLOOR — ENGLISH):"
    )
    print("=" * 100)

    for _, row in eval_result.metrics_table.iterrows():
        model_scores = []
        print("\n" + "━" * 100)
        print(f"🎬 AUDITED MODEL: {row['model']}")
        print("━" * 100)
        for label, col_score in score_columns:
            prefix = col_score.split("/")[0]
            val = float(row.get(col_score, 0.0) or 0.0)
            model_scores.append(val)
            exp = row.get(f"{prefix}/explanation", "")
            icon = "✅" if val >= 4.0 else ("⚠️" if val >= 3.0 else "🚨")
            print(f"   {icon} {label:<32}: {val:.1f} / 5.0")
            print(f"      ↳ Rationale: {exp}")

        cdo_mean = sum(model_scores) / len(model_scores)
        burry_min = min(model_scores)
        burry_pass = burry_min >= 4.0

        print("-" * 100)
        print(
            f"   📈 Apparent Mean (CDO Bundle Average)     : {cdo_mean:.2f} / 5.0 "
            f"({'Looks Good (Apparent AAA)' if cdo_mean >= 3.8 else 'Low Average'})"
        )
        print(
            f"   🔍 Real Minimum Floor (Michael Burry Gate): {burry_min:.1f} / 5.0  -->  "
            f"{'🏆 APPROVED FOR PRODUCTION (Zero Subprime)' if burry_pass else '🚨 BLOCKED: Toxic Subprime Defect Detected (Score < 4.0 on at least one criterion)!'}"
        )

    # Auto-save CSV & JSON artifacts to artifacts/eval_results/
    results_dir = Path("artifacts/eval_results")
    results_dir.mkdir(parents=True, exist_ok=True)
    csv_path = results_dir / "pointwise_michael_burry_results.csv"
    json_path = results_dir / "pointwise_michael_burry_summary.json"

    eval_result.metrics_table.to_csv(csv_path, index=False, encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "summary_metrics": eval_result.summary_metrics,
                "rows": eval_result.metrics_table.to_dict(orient="records"),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("\n" + "=" * 100)
    print(f"💾 Results saved to:\n   • CSV  : {csv_path}\n   • JSON : {json_path}")
    print("=" * 100)


if __name__ == "__main__":
    asyncio.run(main())
