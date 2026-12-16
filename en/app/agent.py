# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Multi-Agent Writers' Room (Google ADK — English Student Edition).

Pipeline (`SequentialAgent`):
  1. `dramatic_architect` (`output_key="dramatic_beat_sheet"`)
     - Sorkin Engine (Intention vs. Obstacle), McKee Subtext, Wilder Plant & Payoff,
       and a 5–8 scene beat sheet with explicit polarity shifts `(+) / (-)`.
  2. `lead_screenwriter` (`output_key="script_draft"`, `include_contents="none"`)
     - Loads the remote screenplay skill via `GCPSkillRegistry` / `SkillToolset` in parallel
       and writes a full Fountain screenplay (max 10 pages).
  3. `script_doctor` (`output_key="final_script_delivery"`, `include_contents="none"`)
     - Deterministic `before_agent_callback` runs CPU page/quality audits (<1ms, 0 LLM tokens)
       and reserves the next sequential folio in the MCP Datastore (`list_files`).
     - Single LLM turn polishes & delivers the final screenplay.
     - Deterministic `after_agent_callback` archives the delivered screenplay to MCP (`write_file`)
       without regenerating output tokens.
"""

import os
import re
import unicodedata
from typing import Any

import google.auth
import httpx
from google.adk.agents import SequentialAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.agents.llm_agent import LlmAgent
from google.adk.apps import App
from google.adk.integrations.skill_registry import GCPSkillRegistry
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import SseConnectionParams
from google.adk.tools.skill_toolset import SkillToolset
from google.adk.tools.tool_context import ToolContext
from google.auth.transport import requests as auth_requests

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "your-gcp-project-id")
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
SKILL_ID = os.environ.get("SKILL_ID", "private-screenwriter")
MODEL = os.environ.get("AGENT_MODEL", "gemini-3.8-flash")

# Gemini Enterprise MCP Connector properties (Discovery Engine DataConnector)
MCP_COLLECTION_ID = os.environ.get(
    "MCP_COLLECTION_ID", "your-mcp-connector-id"
)
DEFAULT_MCP_INSTANCE_URL = os.environ.get(
    "MCP_INSTANCE_URL", "https://your-mcp-server.a.run.app/sse"
)
SCRIPT_STORAGE_PREFIX = "scripts/script_"


# 1. Client to connect to the GCP Agent Registry for remote skills
class _RedirectAwareGCPSkillRegistry(GCPSkillRegistry):
    """Ensures follow_redirects=True inside Agent Engine containers when downloading skill revisions."""

    def _create_httpx_client(self) -> httpx.AsyncClient:
        if getattr(self, "_ssl_context", None) is not None:
            return httpx.AsyncClient(
                verify=self._ssl_context, follow_redirects=True
            )
        return httpx.AsyncClient(follow_redirects=True)


skill_registry = _RedirectAwareGCPSkillRegistry(
    project_id=PROJECT_ID, location=LOCATION
)

# 2. SkillToolset to dynamically access the remote skill and its resources
skill_tools = SkillToolset(registry=skill_registry)


def _get_gcp_auth_headers(_readonly_context: Any = None) -> dict[str, str]:
    """Fetches and refreshes a Google Cloud OAuth Bearer token (ADC) to authenticate against the MCP server."""
    try:
        credentials, _ = google.auth.default()
        if not credentials.valid or not credentials.token:
            credentials.refresh(auth_requests.Request())
        headers = {"Authorization": f"Bearer {credentials.token}"}
        quota_project = getattr(credentials, "quota_project_id", None) or PROJECT_ID
        if quota_project:
            headers["x-goog-user-project"] = quota_project
        return headers
    except Exception:
        return {}


def resolve_mcp_connector_url(
    project_id: str = PROJECT_ID,
    location: str = LOCATION,
    collection_id: str = MCP_COLLECTION_ID,
) -> str:
    """Looks up the DataConnector in Gemini Enterprise (Discovery Engine) and returns its SSE instance_uri."""
    if env_url := os.environ.get("MCP_INSTANCE_URL"):
        return env_url

    connector_url = (
        f"https://discoveryengine.googleapis.com/v1alpha/projects/{project_id}"
        f"/locations/{location}/collections/{collection_id}/dataConnector"
    )
    try:
        headers = _get_gcp_auth_headers()
        if headers:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(connector_url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    uri = (data.get("params") or {}).get("instance_uri") or (
                        (data.get("actionConfig") or {}).get("actionParams") or {}
                    ).get("instance_uri")
                    if uri:
                        return str(uri)
    except Exception:
        pass
    return DEFAULT_MCP_INSTANCE_URL


MCP_INSTANCE_URL = resolve_mcp_connector_url()

# 3. McpToolset connected to the Gemini Enterprise Datastore (WRITE-ONLY SINK: list_files & write_file)
# Explicitly excludes 'read_file' via tool_filter to enforce least-privilege access on the bucket.
datastore_mcp_tools = McpToolset(
    connection_params=SseConnectionParams(
        url=MCP_INSTANCE_URL,
        headers=_get_gcp_auth_headers(),
        timeout=15.0,
    ),
    header_provider=_get_gcp_auth_headers,
    tool_filter=["list_files", "write_file"],
)

# Regex patterns for deterministic Script Doctor technical auditing
_SLUGLINE_RE = re.compile(r"^(INT\.|EXT\.|INT\./EXT\.|I/E\.)", re.IGNORECASE)
_UNFILMABLE_VERBS_RE = re.compile(
    r"\b(thinks|feels|remembers|decides|realizes|understands|reflects|imagines|knows that|wishes|believes|wonders)\b",
    re.IGNORECASE,
)


def estimate_pages(
    script_text: str = "",
    tool_context: ToolContext | None = None,
) -> str:
    """Estimates the standard screenplay page count to verify compliance with the 10-page limit.

    Args:
        script_text: Screenplay text to evaluate (optional; if omitted, automatically reads
            'script_draft' from session state).

    Returns:
        A report with non-empty line count, word count, estimated pages, and pass/fail status
        against the strict 10-page short-film limit.
    """
    if (not script_text.strip() or script_text.strip() == "script_draft") and tool_context is not None:
        script_text = str(tool_context.state.get("script_draft", ""))

    lines = [line for line in script_text.splitlines() if line.strip()]
    words = sum(len(line.split()) for line in lines)

    # Industry standard screenplay format (Courier 12pt, 1 page ≈ 50–55 lines or ~220 words):
    pages_by_lines = len(lines) / 52.0 if lines else 0.0
    pages_by_words = words / 220.0 if words else 0.0
    estimate = round(max(pages_by_lines, pages_by_words), 1)

    valid = estimate <= 10.0
    status = "WITHIN LIMIT (VALID)" if valid else "EXCEEDS LIMIT (MUST BE TRIMMED)"

    return (
        f"Estimated length: {estimate} pages (Useful lines: {len(lines)}, Words: {words}).\n"
        f"Maximum allowed limit: 10 pages.\n"
        f"Status: {status}."
    )


def audit_dramatic_quality(
    script_text: str = "",
    tool_context: ToolContext | None = None,
) -> str:
    """Technically audits a screenplay against Hollywood standards (McKee, Sorkin, and Wilder).

    Detects:
    1. Scene heading count (Sluglines: INT./EXT.).
    2. Unfilmable mental verbs in action blocks ('thinks', 'remembers', 'feels', 'realizes', etc.).
    3. Overly dense action paragraphs (> 4 visual lines / ~65 words).

    Args:
        script_text: Screenplay text to audit (optional; if omitted, automatically reads
            'script_draft' from session state).

    Returns:
        Technical Script Doctor diagnostic with findings and approval verdict.
    """
    if (not script_text.strip() or script_text.strip() == "script_draft") and tool_context is not None:
        script_text = str(tool_context.state.get("script_draft", ""))

    lines = [line.strip() for line in script_text.splitlines() if line.strip()]
    sluglines = [line for line in lines if _SLUGLINE_RE.match(line)]

    # Detect unfilmable mental verbs outside dialogue/character cues
    unfilmable_findings: list[str] = []
    dense_blocks = 0

    for idx, line in enumerate(lines, start=1):
        if not line.isupper() and not line.startswith("("):
            matches = _UNFILMABLE_VERBS_RE.findall(line)
            if matches:
                verbs = ", ".join(sorted({m.lower() for m in matches}))
                unfilmable_findings.append(f"Line {idx} ({verbs}): '{line[:70]}...'")
            if len(line.split()) > 65:
                dense_blocks += 1

    observations: list[str] = []
    if len(sluglines) == 0:
        observations.append("CRITICAL: No scene headings (INT./EXT.) were detected.")
    elif not (3 <= len(sluglines) <= 12):
        observations.append(
            f"WARNING: {len(sluglines)} scenes detected (optimal range for a 10-page short: 4 to 9 scenes)."
        )

    if unfilmable_findings:
        observations.append(
            f"UNFILMABLE MENTAL FILTERS ({len(unfilmable_findings)} detected — translate into physical action): "
            + "; ".join(unfilmable_findings[:4])
        )

    if dense_blocks > 0:
        observations.append(
            f"DENSE ACTION BLOCKS: {dense_blocks} paragraphs exceed the 4-line visual limit (~65 words)."
        )

    approved = len(sluglines) >= 1 and len(unfilmable_findings) == 0 and dense_blocks == 0
    verdict = "APPROVED (HOLLYWOOD CINEMATIC STANDARD)" if approved else "REQUIRES DRAMATIC POLISH"

    detail = (
        "\n- ".join(observations)
        if observations
        else "No issues found. 100% filmable physical action and crisp visual pacing."
    )
    return (
        f"=== SCRIPT DOCTOR DIAGNOSTIC ===\n"
        f"- Scenes detected (INT./EXT.): {len(sluglines)}\n"
        f"- Unfilmable mental verbs: {len(unfilmable_findings)}\n"
        f"- Dense action paragraphs: {dense_blocks}\n"
        f"- Observations:\n- {detail}\n"
        f"- Verdict: {verdict}"
    )


def _extract_title_slug(draft: str, beat_sheet: str) -> str:
    """Extracts the title from the draft or beat sheet and converts it into a clean filename slug."""
    candidates = [
        re.search(r"(?:^|\n)Title:\s*([^\n]+)", draft, re.IGNORECASE),
        re.search(r"(?:WORKING TITLE|TITLE)\s*[:\*]*\s*\*?([^*\n]+)", beat_sheet, re.IGNORECASE),
    ]
    for match in candidates:
        if match:
            raw = match.group(1).strip().strip("*\"'«»")
            normalized = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
            slug = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
            if slug:
                return slug[:45].rstrip("_")
    return "short_film"


async def prepare_audit_and_mcp_folio(callback_context: CallbackContext) -> None:
    """Pre-computes the technical audit in <1ms (0 LLM tokens) and reserves the next sequential MCP folio."""
    draft = str(callback_context.state.get("script_draft", ""))
    beat_sheet = str(callback_context.state.get("dramatic_beat_sheet", ""))

    page_report = estimate_pages(draft)
    quality_report = audit_dramatic_quality(draft)
    callback_context.state["pre_audit_report"] = (
        f"{page_report}\n\n{quality_report}"
    )

    slug = _extract_title_slug(draft, beat_sheet)
    next_num = 1
    try:
        res = await datastore_mcp_tools._execute_with_session(
            lambda session: session.call_tool("list_files", {}),
            "Error listing existing files in MCP Datastore",
            callback_context,
        )
        files_text = "\n".join(
            getattr(item, "text", str(item)) for item in (getattr(res, "content", None) or [])
        )
        folio_pattern = re.compile(rf"{re.escape(SCRIPT_STORAGE_PREFIX)}(\d+)")
        folios = [int(m.group(1)) for m in folio_pattern.finditer(files_text)]
        if folios:
            next_num = max(folios) + 1
    except Exception:
        pass

    callback_context.state["mcp_target_file"] = (
        f"{SCRIPT_STORAGE_PREFIX}{next_num:03d}_{slug}.md"
    )
    callback_context.state["mcp_file_saved"] = False


def _record_mcp_write_tool(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: Any,
) -> dict[str, Any] | None:
    """Tracks whether the LLM already invoked write_file manually to prevent duplicate writes."""
    if getattr(tool, "name", "") == "write_file":
        tool_context.state["mcp_file_saved"] = True
    return None


async def archive_delivery_in_mcp(callback_context: CallbackContext) -> None:
    """Automatically archives the final screenplay to the MCP Datastore without regenerating LLM output tokens."""
    if callback_context.state.get("mcp_file_saved"):
        return

    final_delivery = str(callback_context.state.get("final_script_delivery", "")).strip()
    if not final_delivery:
        return

    target_file = str(
        callback_context.state.get(
            "mcp_target_file", f"{SCRIPT_STORAGE_PREFIX}001_short_film.md"
        )
    ).strip()

    try:
        await datastore_mcp_tools._execute_with_session(
            lambda session: session.call_tool(
                "write_file",
                {"filename": target_file, "content": final_delivery},
            ),
            "Error archiving final screenplay to MCP Datastore",
            callback_context,
        )
        callback_context.state["mcp_file_saved"] = True
    except Exception:
        pass


# =====================================================================
# 4. MULTI-AGENT WRITERS' ROOM (SequentialAgent)
# =====================================================================

# Agent 1: Dramatic Architect (Aaron Sorkin, Robert McKee & Billy Wilder School)
dramatic_architect = LlmAgent(
    name="dramatic_architect",
    model=MODEL,
    description="Designs the dramatic architecture: Intention vs. Obstacle, subtext, Plant & Payoff, and polarity-shift beat sheet.",
    instruction=(
        "You are the DRAMATIC ARCHITECT of the Writers' Room, trained in the craft of Aaron Sorkin, Robert McKee, and Billy Wilder.\n"
        "From the user's premise, design the structural blueprint for a short film of MAXIMUM 10 PAGES:\n"
        "1. WORKING TITLE and high-impact LOGLINE (Protagonist + Urgent Goal + Formidable Obstacle + Stakes).\n"
        "2. SORKIN ENGINE (Intention vs. Obstacle): What does the protagonist desperately want in the next 10 minutes, and what force blocks them?\n"
        "3. MCKEE SUBTEXT (The Gap): What do characters say on the surface vs. what are they truly hiding? (Zero 'on-the-nose' dialogue).\n"
        "4. WILDER PLANT & PAYOFF: Define one concrete physical object or visual gesture planted in Scene 1 that detonates the Climax.\n"
        "5. 5 TO 8 SCENE BEAT SHEET (3 Acts): For each scene specify the Slugline (INT./EXT.), Central Conflict, and explicit emotional POLARITY SHIFT (e.g., from (+) Control to (-) Suspicion).\n"
        "Write in English. Be concise and structured; your blueprint feeds directly into the Lead Screenwriter."
    ),
    output_key="dramatic_beat_sheet",
)

# Agent 2: Lead Screenwriter (Connected to Remote Skill via GCPSkillRegistry)
lead_screenwriter = LlmAgent(
    name="lead_screenwriter",
    model=MODEL,
    description="Writes the full first draft in standard Fountain screenplay format using the remote GCP skill.",
    instruction=(
        f"You are the LEAD SCREENWRITER for film and television.\n"
        f"You receive the dramatic architecture designed by the Dramatic Architect:\n"
        f"{{dramatic_beat_sheet}}\n\n"
        f"EXECUTION INSTRUCTIONS:\n"
        f"1. Load the remote skill '{SKILL_ID}' using 'load_skill' (if available in the registry) to apply Fountain formatting rules.\n"
        f"2. In a single turn (parallel tool calls), use 'load_skill_resource' to read the formatting, structure, template, and character-sheet references.\n"
        f"3. Write the complete screenplay in English (maximum 10 pages, ideally 6 to 9 pages / 1,200 to 1,900 words), strictly enforcing:\n"
        f"   - Scene headings INT./EXT. LOCATION - TIME in ALL CAPS.\n"
        f"   - Action lines in PRESENT TENSE, maximum 3–4 lines per paragraph, 100% filmable (zero mental verbs like 'thinks', 'feels', 'remembers', 'decides', 'realizes', 'understands').\n"
        f"   - Character names in ALL CAPS centered/above dialogue packed with Sorkin/McKee subtext and active verbal tactics.\n"
        f"   - Pay off the physical Wilder Plant & Payoff defined in the beat sheet."
    ),
    tools=[skill_tools],
    output_key="script_draft",
    include_contents="none",
)

# Agent 3: Script Doctor (Technical Audit, Sequential MCP Archiving & Single-Turn Final Delivery)
script_doctor = LlmAgent(
    name="script_doctor",
    model=MODEL,
    description="Audits page count and dramatic quality, sequentially archives the script to the MCP Datastore, and delivers the final version.",
    instruction=(
        f"You are the SCRIPT DOCTOR and Showrunner of the Writers' Room (Billy Wilder discipline).\n"
        f"You have received the dramatic architecture:\n"
        f"{{dramatic_beat_sheet}}\n\n"
        f"The Lead Screenwriter's draft:\n"
        f"{{script_draft}}\n\n"
        f"The pre-computed deterministic technical audit of the draft:\n"
        f"{{pre_audit_report}}\n\n"
        f"And the reserved sequential folio path in the MCP Datastore:\n"
        f"{{mcp_target_file}}\n\n"
        f"SINGLE-PASS DELIVERY RULES (NO TOOL LOOPS ALLOWED):\n"
        f"1. The initial audit ('estimate_pages' and 'audit_dramatic_quality') and folio lookup ('list_files') ALREADY ran automatically via callback before your turn.\n"
        f"2. Archiving to the MCP server ('write_file' to `{{mcp_target_file}}`) will execute AUTOMATICALLY via callback as soon as your response finishes. "
        f"Therefore, do NOT call 'estimate_pages', 'audit_dramatic_quality', 'list_files', or 'write_file'—this eliminates redundant latency and token echoing.\n"
        f"3. If the pre-computed audit reports > 10 pages, unfilmable mental verbs ('thinks', 'feels', 'remembers', 'realizes', etc.), or dense action blocks, "
        f"fix and polish those exact lines directly as you produce the final screenplay below.\n"
        f"4. DELIVER THE COMPLETE, POLISHED FINAL DOCUMENT IN ENGLISH in a single turn with this exact structure:\n"
        f"   - **TECHNICAL & DRAMATIC BRIEF**: Title, Logline, Characters (Want vs. Need), Dramatic Engine (Intention/Obstacle & Plant & Payoff).\n"
        f"   - **SCRIPT DOCTOR AUDIT & MCP ARCHIVE SEAL**: Estimated page count (max 10), APPROVED technical validation, and the exact sequential MCP archive path (`{{mcp_target_file}}`).\n"
        f"   - **COMPLETE SCREENPLAY (FOUNTAIN FORMAT)**: The full, unabridged screenplay with all INT./EXT. sluglines, action lines, and dialogue (never summarize or truncate it)."
    ),
    tools=[estimate_pages, audit_dramatic_quality, datastore_mcp_tools],
    output_key="final_script_delivery",
    include_contents="none",
    before_agent_callback=prepare_audit_and_mcp_folio,
    after_agent_callback=archive_delivery_in_mcp,
    after_tool_callback=_record_mcp_write_tool,
)

# Root Orchestrator: Writers' Room (SequentialAgent)
root_agent = SequentialAgent(
    name="root_agent",
    description=(
        "Hollywood Writers' Room (SequentialAgent): Designs dramatic architecture (Sorkin/McKee/Wilder), "
        "writes standard Fountain screenplays using remote GCP skills, deterministically audits technical quality "
        "(max 10 pages, zero unfilmable verbs), and sequentially archives scripts to the Gemini Enterprise MCP Datastore."
    ),
    sub_agents=[dramatic_architect, lead_screenwriter, script_doctor],
)

DEFAULT_CONTEXT_CACHE_CONFIG = ContextCacheConfig(
    min_tokens=1024,
    ttl_seconds=1800,
    cache_intervals=10,
)

# 5. ADK Application Definition
app = App(
    root_agent=root_agent,
    name="app",
    context_cache_config=DEFAULT_CONTEXT_CACHE_CONFIG,
)


def configure_token_mode(mode: str = "optimized") -> None:
    """Switches between 'legacy' (include_contents='default', no cache) and 'optimized' (include_contents='none' + ContextCacheConfig) for classroom FinOps demos."""
    mode_norm = mode.strip().lower()
    if mode_norm in ("legacy", "baseline", "default", "unoptimized"):
        lead_screenwriter.include_contents = "default"
        script_doctor.include_contents = "default"
        app.context_cache_config = None
    else:
        lead_screenwriter.include_contents = "none"
        script_doctor.include_contents = "none"
        app.context_cache_config = DEFAULT_CONTEXT_CACHE_CONFIG
