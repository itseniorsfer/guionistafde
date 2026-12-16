# 🎬 Multi-Agent Writers' Room (Google ADK) — English & Português

**English (`en/`)** | **Português (`pt/`)**

Hands-on **Agent Engineering** lab built on the **Google Agent Development Kit (ADK)**, featuring a 3-agent Hollywood Writers' Room (`SequentialAgent`), a **Google Cloud Storage MCP Server** (Cloud Run + Terraform), **11 automated evaluation metrics** (including Vertex AI **Pointwise** *"Michael Burry Anti-Subprime Gate"* & **Pairwise SxS** autoraters + offline IRR/Krippendorff/QWK simulator), and a complete **FinOps Forensic Optimization Case Study** (`include_contents="none"`, deterministic callbacks, and `ContextCacheConfig`).

---

## 📂 Choose Your Language / Escolha seu Idioma

| Language / Idioma | Directory | Full Guide | Highlights |
| :--- | :--- | :--- | :--- |
| 🇺🇸 **English** | [`en/`](en/) | [`en/README.md`](en/README.md) | 100% English agents (`dramatic_architect` → `lead_screenwriter` → `script_doctor`), English `screenplay-writer` skill, Vertex AI Pointwise & Pairwise SxS evals, offline IRR demo (`demo_irr_krippendorff_qwk.py`), FinOps local & cloud benchmarks, 8 unit tests. |
| 🇧🇷 **Português** | [`pt/`](pt/) | [`pt/README.md`](pt/README.md) | Versão completa em Português (`arquitecto_dramatico` → `guionista_principal` → `script_doctor`), estudo de caso forense com `app/.adk/session.db` sanitizado (`545efdc4` vs `2a1b8014`), infográficos do Módulo 8, avaliações Pointwise & Pairwise SxS no Vertex AI, benchmarks local e nuvem. |

---

## 🏛️ Shared Multi-Agent Architecture

```mermaid
flowchart LR
    U["User Premise / Premissa"] --> A1["1. Dramatic Architect\n(Sorkin / McKee / Wilder)"]
    A1 -- "session.state" --> A2["2. Lead Screenwriter\n(GCPSkillRegistry + Fountain)"]
    A2 -- "session.state" --> CB1["before_agent_callback\n(CPU Audit <1ms + MCP Folio)"]
    CB1 --> A3["3. Script Doctor\n(Single-Turn Polish)"]
    A3 --> CB2["after_agent_callback\n(Auto MCP write_file)"]
```

- **Least-Privilege MCP Security:** `McpToolset(..., tool_filter=["list_files", "write_file"])` explicitly blocks `read_file`.
- **Forensic FinOps Impact:** **-64.3%** total LLM turns (`14 → 5`), **-83.8%** total tokens (`261,316 → 42,253`), **-67.1%** estimated cost per 1,000 scripts.

---

## 🚀 Quick Start

### 1. Clone the repository
```bash
git clone https://github.com/itseniorsfer/guionistafde.git
cd guionistafde
```

### 2. Enter your preferred language folder (`en/` or `pt/`)

#### 🍎 macOS / 🐧 Linux
```bash
cd en   # or: cd pt
cp .env.example .env
uv sync
uv run pytest tests/unit -v
```

#### 🪟 Windows (PowerShell)
```powershell
cd en   # or: cd pt
Copy-Item .env.example .env -Force
& "$env:APPDATA\Python\Python313\Scripts\uv.exe" sync
& "$env:APPDATA\Python\Python313\Scripts\uv.exe" run pytest tests/unit -v
```

### 3. Run Module 8 Vertex AI Autoraters (Example: English)
```bash
cd en
# Offline ($0) IRR / Krippendorff's Alpha / QWK simulator:
uv run python tests/eval/demo_irr_krippendorff_qwk.py

# Pointwise (7 metrics + Michael Burry Anti-Subprime Gate):
uv run python tests/eval/architect_pointwise_eval.py

# Pairwise Side-by-Side (2 tournaments across 3 classic fables):
uv run python tests/eval/architect_pairwise_eval.py
```

For full instructions (Playground, MCP Server deployment on Cloud Run, FinOps benchmarks, and 11-metric `agents-cli eval`), see [`en/README.md`](en/README.md) or [`pt/README.md`](pt/README.md).
