# 🎬 Multi-Agent Writers' Room (`screenwriter_agent_students`) — Google ADK Lab & Forensic Case Study

Welcome to the English hands-on **Agent Engineering** lab built on the **Google Agent Development Kit (ADK)**.  
This project implements a full **Hollywood Writers' Room (`SequentialAgent`)**, a **Google Cloud Storage MCP Server (`mcp_server_gcs/`)**, an **11-metric automated evaluation suite** (including Pointwise *"Michael Burry Anti-Subprime Gate"* and Pairwise SxS autoraters on Vertex AI), and the **Forensic Optimization Case Study** demonstrating how deterministic callbacks, `include_contents="none"`, and `ContextCacheConfig` eliminated production timeouts and slashed token costs by **67%**.

---

## 🏛️ 1. Multi-Agent Architecture (`app/agent.py`)

```mermaid
flowchart LR
    U["User Premise"] --> A1["1. dramatic_architect\n(Sorkin / McKee / Wilder)"]
    A1 -- "session.state['dramatic_beat_sheet']" --> A2["2. lead_screenwriter\n(GCPSkillRegistry + Fountain)"]
    A2 -- "session.state['script_draft']" --> CB1["before_agent_callback\n(CPU Audit <1ms + MCP Folio)"]
    CB1 --> A3["3. script_doctor\n(Single-Turn Polish)"]
    A3 --> CB2["after_agent_callback\n(Auto MCP write_file)"]
```

1. **`dramatic_architect`** (`output_key="dramatic_beat_sheet"`): Builds the Logline, **Sorkin Engine** (Intention vs. Obstacle), **McKee Subtext** (zero on-the-nose dialogue), **Wilder Plant & Payoff**, and a 5–8 scene beat sheet with explicit `(+) / (-)` polarity shifts.
2. **`lead_screenwriter`** (`output_key="script_draft"`, `include_contents="none"`): Connects to the GCP remote skill registry (`GCPSkillRegistry` / `SkillToolset`) to load `private-screenwriter` ([`skills/screenplay-writer/`](skills/screenplay-writer/SKILL.md)) via parallel tool calls and writes the full **Fountain** screenplay (strict 10-page cap).
3. **`script_doctor`** (`output_key="final_script_delivery"`, `include_contents="none"`):
   - **`before_agent_callback` (`prepare_audit_and_mcp_folio`)**: Runs deterministic Python CPU audits (`estimate_pages`, `audit_dramatic_quality` — detecting English unfilmable mental verbs like *thinks, feels, remembers, realizes*) in `<1 ms` (`$0` LLM tokens) and reserves the next sequential MCP folio (`scripts/script_NNN_<slug>.md`).
   - **Single LLM Turn**: Polishes any flagged lines and delivers the complete Technical Brief + MCP Audit Seal + unabridged Fountain screenplay.
   - **`after_agent_callback` (`archive_delivery_in_mcp`)**: Automatically persists `final_script_delivery` to the MCP Datastore (`write_file`) with zero duplicate token generation.
   - **Least-Privilege MCP Security**: `McpToolset(..., tool_filter=["list_files", "write_file"])` explicitly blocks `read_file`.

---

## 📊 2. Forensic Optimization Impact (Baseline vs. Optimized)

| Metric | Phase 1: Unoptimized Baseline (7 `script_doctor` turns) | Phase 2: Callbacks + `include_contents="default"` | Phase 3: `include_contents="none"` + `ContextCacheConfig` | Total Savings |
| :--- | ---: | ---: | ---: | :--- |
| **Total LLM Turns** | `14` | `5` | **`5`** | **-64.3%** |
| **`script_doctor` LLM Turns** | `7` | `1` | **`1`** | **-85.7%** |
| **Tool Time in `script_doctor`** | `121.7 s` | `2.9 s` | **`2.9 s`** | **-97.6%** |
| **Total Session Tokens** | `261,316` | `45,711` | **`42,253`** | **-83.8%** |
| **Est. Cost per 1,000 Scripts** | **\$108.21** | **\$38.75** | **\$35.62** | **-67.1%** |

---

## 🧪 3. How to Run in Class (macOS, Windows PowerShell & Linux)

> **Quick Navigation (from repository root):**
> - **🍎 macOS / 🐧 Linux:** `cd en`
> - **🪟 Windows (PowerShell):** `cd en`

### Step 1 — Set Up Environment
- **🍎 macOS / 🐧 Linux:**
  ```bash
  cp .env.example .env
  uv sync
  ```
- **🪟 Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env -Force
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" sync
  ```

### Step 2 — Run Deterministic Unit Tests (`$0`, Offline)
Validates the 3-agent `SequentialAgent`, `GCPSkillRegistry`, least-privilege MCP `tool_filter` (blocking `read_file`), English unfilmable-verb auditing, callbacks, and custom autorater parsers:
- **🍎 macOS / 🐧 Linux:**
  ```bash
  uv run pytest tests/unit -v
  ```
- **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run pytest tests/unit -v
  ```

### Step 3 — Launch Interactive ADK Playground
- **🍎 macOS / 🐧 Linux:**
  ```bash
  agents-cli playground
  # or: uv run --env-file .env adk web .
  ```
- **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env adk web .
  ```

### Step 4 — Run the 11-Metric Evaluation Suite (`agents-cli eval`)
- **🍎 macOS / 🐧 Linux:**
  ```bash
  agents-cli eval run \
    --dataset tests/eval/datasets/screenplay-eval-dataset.json \
    --config tests/eval/eval_config.yaml
  ```
- **🪟 Windows (PowerShell):**
  ```powershell
  agents-cli eval run --dataset tests\eval\datasets\screenplay-eval-dataset.json --config tests\eval\eval_config.yaml
  ```

### Step 5 — Run Module 8 Vertex AI Autorater & Statistical Calibration Demos
- **🍎 macOS / 🐧 Linux:**
  ```bash
  # 1. Instant Offline IRR Simulator ($0, <1s): Krippendorff's Alpha, QWK, Human/Agent Swap & Agreement^k
  uv run tests/eval/demo_irr_krippendorff_qwk.py

  # 2. Pairwise SxS Tournaments (gemini-2.5-pro & gemini-2.5-flash vs gemini-3.7-flash, flip_enabled=True)
  uv run --env-file .env python -m tests.eval.architect_pairwise_eval

  # 3. Pointwise Decomposed + Deterministic Regex + Michael Burry Anti-Subprime Gate (CSV + JSON)
  uv run --env-file .env python -m tests.eval.architect_pointwise_eval

  # 4. Local FinOps Legacy vs. Optimized Token & Cache Benchmark
  uv run --env-file .env python benchmark_students.py --mode both

  # 5. Deployed Cloud Telemetry Benchmark (Vertex AI Agent Engine)
  uv run --env-file .env python benchmark_gcp_cloud.py --phase optimized
  ```
- **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run tests\eval\demo_irr_krippendorff_qwk.py
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python -m tests.eval.architect_pairwise_eval
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python -m tests.eval.architect_pointwise_eval
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python benchmark_students.py --mode both
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python benchmark_gcp_cloud.py --phase optimized
  ```
