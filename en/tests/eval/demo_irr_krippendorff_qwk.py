# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy>=1.26.0",
#     "krippendorff>=0.8.0",
#     "scikit-learn>=1.5.0",
# ]
# ///
"""Interactive L400 Demo — Module 8 (Slides 30–36 & Slide 46):
Statistical Autorater Calibration: Krippendorff's Alpha vs. QWK, Human/Agent Swap, and Agreement^k.

Instant terminal run ($0 tokens, zero GCP credentials required):
    uv run tests/eval/demo_irr_krippendorff_qwk.py

What this live classroom simulation proves:
  1. [Slide 31] The 2 Deadly Traps: Why `% Agreement` (Prevalence Paradox) and
     `Pearson Correlation` (Complacent +2-point Bias) LIE when evaluating LLM judges.
  2. [Slide 32] Realistic 12-Screenplay Matrix (1..5 ordinal scale with missing `NaN` ratings & 3 SMEs):
     - Why unweighted `Cohen's Kappa` penalizes `4 vs 5` the same as `1 vs 5` (and crashes on `NaN` or >2 raters).
     - How `Quadratic Weighted Kappa (QWK)` weights distance squared for rater pairs (`1 vs 5` weighs 16x more).
     - How `Krippendorff's Alpha (ordinal)` natively handles >2 raters + `NaN`s + ordinal scales simultaneously.
  3. [Slides 33–34] `Human / Agent Swap` Protocol:
     - Compares the Human Ceiling `[SME_1, SME_2, SME_3]` by swapping 1 human expert with `Autorater v1 (Vague)`
       versus `Autorater v2 (Decomposed Rubric + Few-Shots)`.
  4. [Slide 46] `Agreement^k` (Intra-Autorater Self-Consistency at Temperature=1.0)
     and automatic detection of the *Homogeneity Trap*.
"""

from __future__ import annotations

import warnings

import krippendorff
import numpy as np
from sklearn.metrics import cohen_kappa_score

WIDTH = 106


def banner(title: str, subtitle: str = "") -> None:
    print("\n" + "═" * WIDTH)
    print(f"📊 {title}")
    if subtitle:
        print(f"   {subtitle}")
    print("═" * WIDTH)


def classify_alpha(value: float) -> str:
    """Official interpretation thresholds from Slide 33."""
    if value > 0.80:
        return "🟢 EXCELLENT (> 0.80 • Ready for Automation & CI/CD Gate)"
    if value > 0.60:
        return "🟡 GOOD AGREEMENT (0.60–0.80 • Solid for Continuous Evaluation)"
    if value > 0.50:
        return "🟠 ACCEPTABLE ONLY FOR HIGHLY SUBJECTIVE TASKS (0.50–0.60 • Refine Rubric)"
    return "🔴 INSUFFICIENT / NOISE (<= 0.50 • Block Autorater!)"


def format_score(val: float) -> str:
    return "  NaN " if np.isnan(val) else f"  {int(val)}   "


def scene_1_percentage_and_pearson_traps() -> None:
    banner(
        "SCENE 1 (Slide 31): WHY '% AGREEMENT' AND 'PEARSON r' LIE IN PRODUCTION",
        "Mathematical proof of the two forbidden metrics when calibrating an LLM Autorater",
    )

    # 1A. Prevalence Paradox (95% of cases are Pass = 1)
    sme_binary = np.array([1] * 19 + [0], dtype=float)  # 19 Pass, 1 critical Fail
    lazy_autorater = np.array([1] * 18 + [0, 1], dtype=float)  # Approves almost everything & misses the 1 bad case!

    pct_agreement = float(np.mean(sme_binary == lazy_autorater)) * 100.0
    kappa_prev = float(cohen_kappa_score(sme_binary, lazy_autorater))
    alpha_prev = float(
        krippendorff.alpha(
            reliability_data=np.vstack([sme_binary, lazy_autorater]),
            level_of_measurement="nominal",
        )
    )

    print("\n[1A] PREVALENCE PARADOX (Dataset where 95% of agent outputs are good):")
    print(f"   • Human SME (20 cases)           : {sme_binary.astype(int).tolist()}")
    print(f"   • 'Rubber-Stamp' Autorater       : {lazy_autorater.astype(int).tolist()}  (Missed the ONLY failure!)")
    print(f"   ❌ Percent Agreement             :  {pct_agreement:6.2f}%  <-- LOOKS GREAT, PURE CHANCE!")
    print(f"   ✅ Cohen's Kappa (chance-adj.)   : {kappa_prev:7.4f}  <-- Unmasked: worse than a coin flip")
    print(f"   ✅ Krippendorff's Alpha          : {alpha_prev:7.4f}")

    # 1B. Complacent Systematic Bias in Pearson r (+2 points to every script)
    strict_sme = np.array([1, 2, 3, 1, 2, 3, 2, 1], dtype=float)
    flattering_autorater = strict_sme + 2.0  # Scores [3, 4, 5, 3, 4, 5, 4, 3]

    pearson_r = float(np.corrcoef(strict_sme, flattering_autorater)[0, 1])
    exact_match = float(np.mean(strict_sme == flattering_autorater)) * 100.0
    qwk_flatter = float(
        cohen_kappa_score(strict_sme, flattering_autorater, weights="quadratic")
    )
    alpha_flatter = float(
        krippendorff.alpha(
            reliability_data=np.vstack([strict_sme, flattering_autorater]),
            level_of_measurement="ordinal",
        )
    )

    print("\n[1B] COMPLACENT AUTORATER TRAP (Adds +2 points to every weak screenplay):")
    print(f"   • Human SME (1..5 scale)         : {strict_sme.astype(int).tolist()}  (Mean = {strict_sme.mean():.2f})")
    print(f"   • Flattering Autorater (+2 pts)  : {flattering_autorater.astype(int).tolist()}  (Mean = {flattering_autorater.mean():.2f})")
    print(f"   ❌ Pearson Correlation (r)       : {pearson_r:7.4f}  <-- PERFECT 1.0000 WITH 0% REAL AGREEMENT!")
    print(f"   • Exact Agreement                :  {exact_match:6.2f}%")
    print(f"   ✅ Quadratic Weighted Kappa(QWK) : {qwk_flatter:7.4f}  <-- Penalizes systematic scale shift")
    print(f"   ✅ Krippendorff's Alpha (Ord.)   : {alpha_flatter:7.4f}  <-- Immediately rejects systematic bias")


def scene_2_sme_matrix_krippendorff_vs_qwk() -> dict[str, np.ndarray]:
    banner(
        "SCENE 2 (Slide 32): MULTI-RATER MATRIX WITH MISSING DATA (NaN) & ORDINAL SCALE (1..5)",
        "Domain: Auditing 'McKee Subtext (SAYS vs. HIDES)' across 12 Short-Film Screenplays",
    )

    scripts = [f"S{i:02d}" for i in range(1, 13)]

    # 3 Human Specialists (with incomplete shifts / PTO = np.nan)
    sme_1 = np.array([1, 2, np.nan, 4, 5, 2, 3, 5, np.nan, 1, 4, 3], dtype=float)
    sme_2 = np.array([1, 2, 3,      4, 5, 2, 3, 5, 4,      1, 4, 3], dtype=float)
    sme_3 = np.array([1, 3, 3,      4, 5, np.nan, 3, 4, 4, 1, np.nan, 3], dtype=float)

    # Autorater v1: Vague prompt ("Rate subtext 1 to 5") -> confuses on-the-nose exposition with subtext
    autorater_v1 = np.array([4, 4, 5, 2, 3, 4, 5, 3, 2, 4, 2, 4], dtype=float)

    # Autorater v2: Decomposed anchored rubric + few-shots -> calibrated to human SMEs
    autorater_v2 = np.array([1, 2, 3, 4, 5, 2, 3, 4, 4, 1, 4, 3], dtype=float)

    header = "Evaluator                | " + " | ".join(f" {s} " for s in scripts)
    print("\n" + header)
    print("-" * len(header))
    for name, vec in [
        ("SME 1 (Sr. Writer)      ", sme_1),
        ("SME 2 (Script Doctor)   ", sme_2),
        ("SME 3 (Drama Director)  ", sme_3),
        ("Autorater v1 (Vague)    ", autorater_v1),
        ("Autorater v2 (Anchored) ", autorater_v2),
    ]:
        row = f"{name} | " + " | ".join(format_score(v) for v in vec)
        print(row)

    # 2-rater comparison with zero NaNs (SME 2 vs Autorater)
    kappa_nominal_v2 = float(cohen_kappa_score(sme_2, autorater_v2))
    qwk_v2 = float(cohen_kappa_score(sme_2, autorater_v2, weights="quadratic"))
    qwk_v1 = float(cohen_kappa_score(sme_2, autorater_v1, weights="quadratic"))

    print("\n1️⃣  2-RATER COMPARISON WITHOUT NaNs (SME 2 vs. Autorater): Why use `weights='quadratic'`?")
    print(f"   • Unweighted Cohen's Kappa [SME 2 vs v2] : {kappa_nominal_v2:7.4f}  (Penalizes 4 vs 5 same as 1 vs 5)")
    print(f"   • Quadratic Weighted Kappa [SME 2 vs v2] : {qwk_v2:7.4f}  (Distance²: 1 vs 5 weighs 16x more than 4 vs 5)")
    print(f"   • Quadratic Weighted Kappa [SME 2 vs v1] : {qwk_v1:7.4f}  (Uncalibrated Autorater v1)")

    # Show that Cohen's Kappa crashes on NaNs (SME 1 vs Autorater v2)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            cohen_kappa_score(sme_1, autorater_v2, weights="quadratic")
    except ValueError as exc:
        short_msg = str(exc).splitlines()[0]
        print(f"   ⚠️  Trying QWK with SME 1 (contains NaN) : ValueError -> '{short_msg}'")

    # Krippendorff's Alpha across all 3 SMEs with native NaN handling
    sme_matrix = np.vstack([sme_1, sme_2, sme_3])
    alpha_smes_nominal = float(
        krippendorff.alpha(reliability_data=sme_matrix, level_of_measurement="nominal")
    )
    alpha_smes_ordinal = float(
        krippendorff.alpha(reliability_data=sme_matrix, level_of_measurement="ordinal")
    )

    print("\n2️⃣  KRIPPENDORFF'S ALPHA ACROSS ALL 3 HUMAN SMEs (Handles >2 raters + NaNs natively):")
    print(f"   • Nominal Alpha (Exact Match, 3 SMEs w/ NaN): {alpha_smes_nominal:7.4f}")
    print(f"   • Ordinal Alpha (1..5 Scale, 3 SMEs w/ NaN) : {alpha_smes_ordinal:7.4f}  --> {classify_alpha(alpha_smes_ordinal)}")

    return {
        "sme_1": sme_1,
        "sme_2": sme_2,
        "sme_3": sme_3,
        "v1": autorater_v1,
        "v2": autorater_v2,
    }


def scene_3_human_agent_swap(data: dict[str, np.ndarray]) -> None:
    banner(
        "SCENE 3 (Slide 34): 'HUMAN / AGENT SWAP' PROTOCOL",
        "If swapping 1 human expert with the Autorater barely shifts Alpha, the Autorater reached human parity!",
    )

    s1, s2, s3 = data["sme_1"], data["sme_2"], data["sme_3"]
    v1, v2 = data["v1"], data["v2"]

    human_alpha = float(
        krippendorff.alpha(
            reliability_data=np.vstack([s1, s2, s3]),
            level_of_measurement="ordinal",
        )
    )
    print(f"\n🎯 HUMAN CEILING REFERENCE [SME 1 + SME 2 + SME 3]: Alpha = {human_alpha:.4f}  ({classify_alpha(human_alpha)})")

    for title, candidate in [
        ("❌ Candidate A: Autorater v1 (Vague Prompt, no anchors)", v1),
        ("✅ Candidate B: Autorater v2 (Decomposed Rubric + Few-Shots)", v2),
    ]:
        swaps = [
            ("Swap SME 1 -> Autorater", np.vstack([candidate, s2, s3])),
            ("Swap SME 2 -> Autorater", np.vstack([s1, candidate, s3])),
            ("Swap SME 3 -> Autorater", np.vstack([s1, s2, candidate])),
        ]
        swap_alphas = [
            (
                swap_name,
                float(krippendorff.alpha(reliability_data=mat, level_of_measurement="ordinal")),
            )
            for swap_name, mat in swaps
        ]
        mean_swap = float(np.mean([a for _, a in swap_alphas]))
        delta = mean_swap - human_alpha

        print(f"\n{title}:")
        for swap_name, val_a in swap_alphas:
            print(f"   • {swap_name:<26}: Alpha = {val_a:7.4f}  (Δ = {val_a - human_alpha:+.4f})")
        print(f"   ➔ Mean Swap Alpha: {mean_swap:.4f} (Mean Δ vs. Humans = {delta:+.4f}) | {classify_alpha(mean_swap)}")


def audit_agreement_k(
    matrix_k_by_n: np.ndarray, min_alpha: float = 0.80, min_item_std: float = 0.45
) -> dict[str, float | str]:
    """Slide 46 implementation: Intra-Autorater Self-Consistency (Agreement^k) + Homogeneity Trap."""
    item_means = np.nanmean(matrix_k_by_n, axis=0)
    std_between_items = float(np.std(item_means))
    valid_vals = matrix_k_by_n[~np.isnan(matrix_k_by_n)]
    _, counts = np.unique(valid_vals, return_counts=True)
    dominant_fraction = float(np.max(counts) / np.sum(counts))

    if len(counts) <= 1:
        alpha_k = 0.0
    else:
        alpha_k = float(
            krippendorff.alpha(
                reliability_data=matrix_k_by_n, level_of_measurement="ordinal"
            )
        )

    homogeneity_trap = (std_between_items < min_item_std) or (dominant_fraction > 0.88)
    if homogeneity_trap:
        verdict = "🚨 REJECTED: HOMOGENEITY TRAP (Scores almost identically on every script; zero discriminative power)"
    elif alpha_k >= min_alpha:
        verdict = "🟢 APPROVED: SELF-CONSISTENT & DISCRIMINATIVE CRITERION (Agreement^k >= 0.80)"
    else:
        verdict = "🔴 REJECTED: AMBIGUOUS CRITERION (High variance across Temperature=1.0 runs)"

    return {
        "alpha_k": alpha_k,
        "std_between_items": std_between_items,
        "dominant_fraction": dominant_fraction,
        "verdict": verdict,
    }


def scene_4_agreement_k_self_consistency() -> None:
    banner(
        "SCENE 4 (Slide 46): 'AGREEMENT^k' TEST (K=8 RUNS AT TEMPERATURE=1.0 ON N=12 SCRIPTS)",
        "Before spending expensive human SME hours, verify the Autorater agrees with ITSELF!",
    )

    rng = np.random.default_rng(seed=42)

    # Case 1: Homogeneity Trap (gives 4 to almost everything)
    complacent_criterion = np.full((8, 12), 4.0)
    complacent_criterion[0, 2] = 5.0
    complacent_criterion[3, 9] = 3.0

    # Case 2: Ambiguous Criterion ("Is the script creative and thrilling?" -> oscillates wildly at temp=1.0)
    ambiguous_base = np.array([2, 4, 3, 3, 4, 2, 3, 4, 3, 2, 4, 3], dtype=float)
    high_noise = rng.choice([-2, -1, 0, 1, 2], size=(8, 12), p=[0.15, 0.25, 0.20, 0.25, 0.15])
    ambiguous_criterion = np.clip(ambiguous_base + high_noise, 1.0, 5.0)

    # Case 3: Anchored Criterion ("Billy Wilder filmable physical object" -> rock-solid even at temp=1.0)
    anchored_base = np.array([1, 2, 3, 4, 5, 1, 3, 5, 4, 1, 5, 2], dtype=float)
    low_noise = rng.choice([-1, 0, 1], size=(8, 12), p=[0.06, 0.88, 0.06])
    anchored_criterion = np.clip(anchored_base + low_noise, 1.0, 5.0)

    for name, matrix in [
        ("1. Complacent Criterion ('Is the text written in readable English?')", complacent_criterion),
        ("2. Vague Subjective Criterion ('Does the script feel exciting?')", ambiguous_criterion),
        ("3. Anchored Criterion ('Filmable physical object in Scene 1 & Climax')", anchored_criterion),
    ]:
        res = audit_agreement_k(matrix)
        print(f"\n🔹 {name}")
        print(
            f"   • Agreement^k (Ordinal Alpha, K=8) : {res['alpha_k']:.4f} | "
            f"Std across scripts: {res['std_between_items']:.2f} | "
            f"Dominant score: {res['dominant_fraction'] * 100:.1f}%"
        )
        print(f"   ➔ {res['verdict']}")


def main() -> None:
    print("\n" + "█" * WIDTH)
    print("🎬 GOOGLE ADK MASTERCLASS (MODULE 8) — L400 AUTORATER RELIABILITY SIMULATOR (IRR)")
    print("   Krippendorff's Alpha • Quadratic Weighted Kappa (QWK) • Human/Agent Swap • Agreement^k")
    print("█" * WIDTH)

    scene_1_percentage_and_pearson_traps()
    matrix_data = scene_2_sme_matrix_krippendorff_vs_qwk()
    scene_3_human_agent_swap(matrix_data)
    scene_4_agreement_k_self_consistency()

    print("\n" + "═" * WIDTH)
    print("✅ POCKET RULE FOR CLASS:")
    print("   1. NEVER trust '% Agreement' or 'Pearson r' to approve an LLM-as-a-Judge.")
    print("   2. Exactly 2 raters, no NaNs, 1..5 scale? -> Quadratic Weighted Kappa (weights='quadratic').")
    print("   3. Multiple SMEs, missing NaNs, or Agreement^k? -> Krippendorff's Alpha (ordinal).")
    print("   4. Production Gate (Human/Agent Swap): Alpha > 0.80 (Excellent) | > 0.60 (Good) | <= 0.50 (Block).")
    print("═" * WIDTH + "\n")


if __name__ == "__main__":
    main()
