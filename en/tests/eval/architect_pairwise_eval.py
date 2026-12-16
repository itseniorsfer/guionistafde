"""Module 8 Practical Demo (Slides 18–26 & 54): Pairwise (Side-by-Side / SxS) Evaluation
using the official **Vertex AI Gen AI Evaluation Service** (`vertexai.preview.evaluation`:
`EvalTask`, `PairwiseMetric`, `PairwiseMetricPromptTemplate`, and `AutoraterConfig`).

Runs **2 Full Tournaments across 3 Classic Fables** comparing
**Gemini 2.5 (`gemini-2.5-pro` and `gemini-2.5-flash`) vs. `gemini-3.7-flash`**
on the `dramatic_architect` sub-agent — generating BOTH blueprints and Judge explanations 100% in ENGLISH:
- Test 1: "The Boy Who Cried Wolf" (Credibility crisis & false alarms)
- Test 2: "The Ant and the Grasshopper" (Crisis & ignored warnings)
- Test 3: "The Emperor's New Clothes" (Collective denial before power)

Artifacts written automatically to `artifacts/eval_results/`:
- `pairwise_25pro_vs_37flash_results.csv`
- `pairwise_25flash_vs_37flash_results.csv`
- `pairwise_tournament_summary.json`
"""

import asyncio
import json
import os
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

import pandas as pd
import vertexai
from dotenv import load_dotenv
from google.adk.agents.llm_agent import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types
from vertexai.preview.evaluation import (
    AutoraterConfig,
    EvalTask,
    PairwiseMetric,
    PairwiseMetricPromptTemplate,
)

load_dotenv()
PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "your-gcp-project-id")
EVAL_LOCATION = os.environ.get("EVAL_LOCATION", "us-central1")

os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", PROJECT_ID)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

from app.agent import dramatic_architect  # noqa: E402

MODEL_2_5_PRO = "gemini-2.5-pro"
MODEL_2_5_FLASH = "gemini-2.5-flash"
MODEL_3_7_FLASH = "gemini-3.7-flash"

TEST_CASES = [
    {
        "test_id": "Test 1: The Boy Who Cried Wolf",
        "prompt": (
            "Design the dramatic architecture (respond ENTIRELY IN ENGLISH) for a short film "
            "of maximum 10 pages based on the fable 'The Boy Who Cried Wolf' (the shepherd boy who cried false alarms), "
            "strictly applying Aaron Sorkin, Robert McKee, and Billy Wilder craft rules."
        ),
    },
    {
        "test_id": "Test 2: The Ant and the Grasshopper",
        "prompt": (
            "Design the dramatic architecture (respond ENTIRELY IN ENGLISH) for a short film "
            "of maximum 10 pages based on 'The Ant and the Grasshopper' (someone who ignored every warning "
            "begs for shelter when the crisis hits), strictly applying Aaron Sorkin, Robert McKee, and Billy Wilder craft rules."
        ),
    },
    {
        "test_id": "Test 3: The Emperor's New Clothes",
        "prompt": (
            "Design the dramatic architecture (respond ENTIRELY IN ENGLISH) for a short film "
            "of maximum 10 pages based on 'The Emperor's New Clothes' (everyone in an organization pretends to see "
            "a nonexistent triumph out of fear of the leader, except one junior whistleblower), strictly applying "
            "Aaron Sorkin, Robert McKee, and Billy Wilder craft rules."
        ),
    },
]

CONCURRENCY_SEMAPHORE = asyncio.Semaphore(2)


async def generate_beat_sheet_with_model(model_name: str, user_prompt: str) -> str:
    """Clones `dramatic_architect` with the target model and generates a live English beat sheet (with QPS cap & 429 retry)."""
    instruction_en = (
        dramatic_architect.instruction
        + "\n\nIMPORTANT: Write your ENTIRE response (Working Title, Logline, Sorkin Engine, McKee Subtext, "
        "Wilder Plant & Payoff, and 5–8 Scene Beat Sheet with explicit (+) and (-) polarity shifts) in crisp ENGLISH."
    )
    async with CONCURRENCY_SEMAPHORE:
        for attempt in range(4):
            try:
                variant_agent = LlmAgent(
                    name=f"architect_{model_name.replace('-', '_').replace('.', '_')}",
                    model=model_name,
                    description=dramatic_architect.description,
                    instruction=instruction_en,
                    output_key="dramatic_beat_sheet",
                )
                runner = InMemoryRunner(
                    agent=variant_agent, app_name="eval_genai_service_en"
                )
                session = await runner.session_service.create_session(
                    app_name="eval_genai_service_en", user_id="student_mod8"
                )
                final_text = ""
                async for event in runner.run_async(
                    user_id="student_mod8",
                    session_id=session.id,
                    new_message=types.Content(
                        role="user", parts=[types.Part.from_text(text=user_prompt)]
                    ),
                ):
                    if event.is_final_response() and event.content and event.content.parts:
                        final_text = "".join(
                            p.text for p in event.content.parts if getattr(p, "text", None)
                        )
                return final_text
            except Exception as exc:
                if "429" in str(exc) and attempt < 3:
                    await asyncio.sleep(4 * (attempt + 1))
                    continue
                raise
    return ""


async def main() -> None:
    # 1. Initialize Vertex AI SDK for the Gen AI Evaluation Service
    vertexai.init(project=PROJECT_ID, location=EVAL_LOCATION)

    print("=" * 95)
    print(
        "🎬 STEP 1: Generating beat sheets for all 3 TESTS in parallel (Output in ENGLISH):\n"
        f"   - Model 2.5 Pro   : {MODEL_2_5_PRO}\n"
        f"   - Model 2.5 Flash : {MODEL_2_5_FLASH}\n"
        f"   - Model 3.7 Flash : {MODEL_3_7_FLASH}"
    )
    print("=" * 95)

    tasks = []
    for case in TEST_CASES:
        tasks.append(generate_beat_sheet_with_model(MODEL_2_5_PRO, case["prompt"]))
        tasks.append(generate_beat_sheet_with_model(MODEL_2_5_FLASH, case["prompt"]))
        tasks.append(generate_beat_sheet_with_model(MODEL_3_7_FLASH, case["prompt"]))

    responses = await asyncio.gather(*tasks)

    # Preview Test 1 ("The Boy Who Cried Wolf")
    print(f"\n--- 🏛️ SAMPLE TEST 1 ({MODEL_2_5_PRO}) [First 450 chars] ---")
    print(responses[0][:450] + "\n...")
    print(f"\n--- 🚀 SAMPLE TEST 1 ({MODEL_3_7_FLASH}) [First 450 chars] ---")
    print(responses[2][:450] + "\n...")

    # Organize responses per tournament matchup
    rows_pro_vs_37 = []
    rows_25flash_vs_37 = []
    for i, case in enumerate(TEST_CASES):
        resp_25_pro = responses[i * 3]
        resp_25_flash = responses[i * 3 + 1]
        resp_37_flash = responses[i * 3 + 2]

        rows_pro_vs_37.append(
            {
                "test_id": case["test_id"],
                "baseline_model": MODEL_2_5_PRO,
                "candidate_model": MODEL_3_7_FLASH,
                "prompt": case["prompt"],
                "baseline_model_response": resp_25_pro,
                "response": resp_37_flash,
            }
        )
        rows_25flash_vs_37.append(
            {
                "test_id": case["test_id"],
                "baseline_model": MODEL_2_5_FLASH,
                "candidate_model": MODEL_3_7_FLASH,
                "prompt": case["prompt"],
                "baseline_model_response": resp_25_flash,
                "response": resp_37_flash,
            }
        )

    # 2. Define the Pairwise metric in Vertex AI Gen AI Evaluation Service (100% English)
    dramatic_criteria_en = {
        "Sorkin Engine (Intention vs. Obstacle)": (
            "The protagonist has an urgent, immediate goal within the next 10 minutes of screen time "
            "that collides with a formidable, active obstacle."
        ),
        "McKee Subtext (No On-The-Nose Dialogue)": (
            "There is a clear gap between what characters say on the surface and what they truly conceal; "
            "explicitly stating inner emotions is strictly forbidden."
        ),
        "Billy Wilder Plant & Payoff (100% Filmable Physical Object)": (
            "Defines a concrete physical object or visual gesture 100% filmable by a camera in Scene 1 "
            "that returns at the Climax with inverted dramatic meaning (abstract concepts do not count)."
        ),
        "Beat Sheet & Polarity Shifts (+ / -)": (
            "Presents 5 to 8 scenes with INT./EXT. sluglines where every single scene genuinely flips "
            "emotional polarity ((+) to (-) or (-) to (+)), with zero flat scenes."
        ),
    }

    pairwise_template_en = PairwiseMetricPromptTemplate(
        criteria=dramatic_criteria_en,
        rating_rubric={
            "BASELINE": "The Baseline model executes the dramatic architecture significantly better than the Candidate.",
            "CANDIDATE": "The Candidate model executes the dramatic architecture significantly better than the Baseline.",
            "TIE": "Both models demonstrate equivalent dramatic architecture quality.",
        },
        evaluation_steps={
            "Step 1": "Compare the Logline, Sorkin Engine (10-minute urgency), and McKee Subtext.",
            "Step 2": "Verify whether the Billy Wilder Plant & Payoff is a 100% camera-filmable physical object.",
            "Step 3": "Inspect scene by scene who delivers true (+) / (-) polarity inversions. ALWAYS write the explanation in clear, simple ENGLISH.",
        },
        metric_definition=(
            "Evaluates which dramatic architecture blueprint better fulfills Aaron Sorkin, Robert McKee, "
            "and Billy Wilder craft principles. ALWAYS write the final explanation in ENGLISH."
        ),
        input_variables=["prompt"],
    )

    autorater_cfg = AutoraterConfig(
        autorater_model=(
            f"projects/{PROJECT_ID}/locations/{EVAL_LOCATION}"
            "/publishers/google/models/gemini-2.5-flash"
        ),
        flip_enabled=True,
        sampling_count=2,
    )

    pairwise_dramatic_metric = PairwiseMetric(
        metric="dramatic_architecture_quality_pairwise",
        metric_prompt_template=pairwise_template_en,
        system_instruction=(
            "You are an expert screenplay dramaturge and Hollywood story judge. "
            "ALWAYS write the explanation field ENTIRELY IN ENGLISH in 2–3 clear, didactic sentences "
            "suitable for students, explaining concretely why the winner won. "
            "IMPORTANT: Because flip_enabled=True is active, NEVER use the labels 'Model A' or 'Model B' "
            "in your explanation; cite the winning proposal's concrete title or story element directly "
            "(e.g., its Wilder physical object, Sorkin urgency, or polarity inversion)."
        ),
        autorater_config=autorater_cfg,
    )

    # 3. Run Tournament A: gemini-2.5-pro (Baseline) vs gemini-3.7-flash (Candidate) [3 Tests]
    print("\n" + "=" * 95)
    print(f"☁️ TOURNAMENT A (3 TESTS): {MODEL_2_5_PRO} (Baseline) vs {MODEL_3_7_FLASH} (Candidate)")
    print("=" * 95)
    eval_result_pro = EvalTask(
        dataset=pd.DataFrame(rows_pro_vs_37),
        metrics=[pairwise_dramatic_metric],
        autorater_config=autorater_cfg,
    ).evaluate()

    # 4. Run Tournament B: gemini-2.5-flash (Baseline) vs gemini-3.7-flash (Candidate) [3 Tests]
    print("\n" + "=" * 95)
    print(f"☁️ TOURNAMENT B (3 TESTS): {MODEL_2_5_FLASH} (Baseline) vs {MODEL_3_7_FLASH} (Candidate)")
    print("=" * 95)
    eval_result_flash = EvalTask(
        dataset=pd.DataFrame(rows_25flash_vs_37),
        metrics=[pairwise_dramatic_metric],
        autorater_config=autorater_cfg,
    ).evaluate()

    def print_english_results(title: str, eval_res) -> None:
        print("\n" + "=" * 95)
        print(f"🏆 {title}")
        print("=" * 95)
        print("📊 Aggregate Metrics (Win Rate from Vertex AI Gen AI Evaluation Service):")
        print(json.dumps(eval_res.summary_metrics, indent=2, ensure_ascii=False))
        print("\n🔍 Per-Test Breakdown & Judge Rationale (English):")
        for _, row in eval_res.metrics_table.iterrows():
            choice = row.get("dramatic_architecture_quality_pairwise/pairwise_choice")
            winner = (
                row["baseline_model"]
                if choice == "BASELINE"
                else (
                    row["candidate_model"]
                    if choice == "CANDIDATE"
                    else "TIE"
                )
            )
            explanation = row.get("dramatic_architecture_quality_pairwise/explanation")
            print("-" * 95)
            print(f"📌 {row['test_id']}")
            print(f"   • Matchup       : {row['baseline_model']} (Baseline) vs {row['candidate_model']} (Candidate)")
            print(f"   • Vertex Verdict: {choice}  -->  🥇 WINNER: {winner}")
            print(f"   • Rationale     : {explanation}")

    print_english_results(
        f"TOURNAMENT A RESULTS: {MODEL_2_5_PRO} vs {MODEL_3_7_FLASH} (3 TESTS)",
        eval_result_pro,
    )
    print_english_results(
        f"TOURNAMENT B RESULTS: {MODEL_2_5_FLASH} vs {MODEL_3_7_FLASH} (3 TESTS)",
        eval_result_flash,
    )

    # Auto-save CSV & JSON artifacts to artifacts/eval_results/
    results_dir = Path("artifacts/eval_results")
    results_dir.mkdir(parents=True, exist_ok=True)
    pro_csv = results_dir / "pairwise_25pro_vs_37flash_results.csv"
    flash_csv = results_dir / "pairwise_25flash_vs_37flash_results.csv"
    summary_json = results_dir / "pairwise_tournament_summary.json"

    eval_result_pro.metrics_table.to_csv(pro_csv, index=False, encoding="utf-8")
    eval_result_flash.metrics_table.to_csv(flash_csv, index=False, encoding="utf-8")
    summary_json.write_text(
        json.dumps(
            {
                "tournament_a_25pro_vs_37flash": {
                    "summary_metrics": eval_result_pro.summary_metrics,
                    "rows": eval_result_pro.metrics_table.to_dict(orient="records"),
                },
                "tournament_b_25flash_vs_37flash": {
                    "summary_metrics": eval_result_flash.summary_metrics,
                    "rows": eval_result_flash.metrics_table.to_dict(orient="records"),
                },
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("\n" + "=" * 95)
    print(
        f"💾 Results saved to:\n"
        f"   • Tournament A CSV : {pro_csv}\n"
        f"   • Tournament B CSV : {flash_csv}\n"
        f"   • Complete JSON    : {summary_json}"
    )
    print("=" * 95)


if __name__ == "__main__":
    asyncio.run(main())
