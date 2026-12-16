# Copyright 2026 Google LLC
"""Unit tests for the English Screenwriter multi-agent pipeline, callbacks, and MCP security filter."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.adk.agents import SequentialAgent
from google.adk.integrations.skill_registry import GCPSkillRegistry
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.skill_toolset import SkillToolset

from app.agent import (
    DEFAULT_MCP_INSTANCE_URL,
    MCP_COLLECTION_ID,
    SCRIPT_STORAGE_PREFIX,
    archive_delivery_in_mcp,
    audit_dramatic_quality,
    configure_token_mode,
    datastore_mcp_tools,
    dramatic_architect,
    estimate_pages,
    lead_screenwriter,
    prepare_audit_and_mcp_folio,
    root_agent,
    script_doctor,
    skill_registry,
    skill_tools,
)


def test_agent_configuration() -> None:
    """Verifies that root_agent is the Writers' Room SequentialAgent with 3 specialists and write-only MCP sink."""
    assert root_agent.name == "root_agent"
    assert isinstance(root_agent, SequentialAgent)
    assert root_agent.sub_agents == [
        dramatic_architect,
        lead_screenwriter,
        script_doctor,
    ]

    # 1. Dramatic Architect writes to 'dramatic_beat_sheet' and has NO MCP access
    assert dramatic_architect.output_key == "dramatic_beat_sheet"
    assert not any(isinstance(t, McpToolset) for t in dramatic_architect.tools)

    # 2. Lead Screenwriter connects to remote GCP Skill Registry via SkillToolset and has NO MCP access
    assert lead_screenwriter.output_key == "script_draft"
    assert any(isinstance(t, SkillToolset) for t in lead_screenwriter.tools)
    assert not any(isinstance(t, McpToolset) for t in lead_screenwriter.tools)
    assert isinstance(skill_registry, GCPSkillRegistry)
    assert skill_tools._registry == skill_registry

    # 3. Script Doctor owns estimate_pages, audit_dramatic_quality, and datastore_mcp_tools
    doctor_tools = [t for t in script_doctor.tools if callable(t)]
    assert estimate_pages in doctor_tools
    assert audit_dramatic_quality in doctor_tools
    assert datastore_mcp_tools in script_doctor.tools
    assert isinstance(datastore_mcp_tools, McpToolset)

    # 4. Verify least-privilege MCP filter allows only list_files & write_file (blocks read_file)
    assert MCP_COLLECTION_ID == "your-mcp-connector-id"
    assert SCRIPT_STORAGE_PREFIX == "scripts/script_"
    assert datastore_mcp_tools.connection_params.url == DEFAULT_MCP_INSTANCE_URL
    assert datastore_mcp_tools.tool_filter == ["list_files", "write_file"]
    assert "read_file" not in datastore_mcp_tools.tool_filter


def test_estimate_pages() -> None:
    """Verifies page-count estimation and enforcement of the 10-page limit."""
    script_sample = "INT. LIVING ROOM - DAY\n\nMARA checks her watch.\n\nMARA\nIt's time.\n"
    res = estimate_pages(script_sample)
    assert "WITHIN LIMIT" in res
    assert "10 pages" in res


def test_audit_dramatic_quality() -> None:
    """Verifies that Script Doctor detects English unfilmable mental verbs and approves clean physical scenes."""
    clean_script = (
        "INT. LIVING ROOM - NIGHT\n\n"
        "MARA slams the desk drawer shut.\n\n"
        "EXT. ALLEY - NIGHT\n\n"
        "DEVON sprints through the pouring rain.\n\n"
        "INT. SEDAN - NIGHT\n\n"
        "MARA turns the ignition key.\n"
    )
    res_clean = audit_dramatic_quality(clean_script)
    assert "APPROVED" in res_clean
    assert "Unfilmable mental verbs: 0" in res_clean

    unfilmable_script = (
        "INT. LIVING ROOM - NIGHT\n\n"
        "MARA thinks about her past and remembers when she felt safe.\n"
    )
    res_unfilmable = audit_dramatic_quality(unfilmable_script)
    assert "REQUIRES DRAMATIC POLISH" in res_unfilmable
    assert "UNFILMABLE MENTAL FILTERS" in res_unfilmable


def test_configure_token_mode() -> None:
    """Verifies toggling between legacy and optimized context-isolation / caching modes."""
    configure_token_mode("legacy")
    assert lead_screenwriter.include_contents == "default"
    assert script_doctor.include_contents == "default"

    configure_token_mode("optimized")
    assert lead_screenwriter.include_contents == "none"
    assert script_doctor.include_contents == "none"


@pytest.mark.asyncio
async def test_script_doctor_callbacks_and_state_fallback() -> None:
    """Verifies deterministic before/after callbacks pre-audit, reserve sequential MCP folio, and auto-archive."""
    sample_draft = (
        "Title: The Last Train\n\n"
        "INT. STATION - NIGHT\n\n"
        "CLARA races down the empty platform.\n\n"
        "EXT. TRACKS - NIGHT\n\n"
        "The express train vanishes into thick fog.\n\n"
        "INT. CABIN - NIGHT\n\n"
        "The conductor pulls the emergency brake.\n"
    )
    ctx = MagicMock()
    ctx.state = {
        "script_draft": sample_draft,
        "dramatic_beat_sheet": "1. WORKING TITLE: The Last Train",
    }

    # Verify automatic fallback to tool_context.state when script_text is omitted
    assert "WITHIN LIMIT" in estimate_pages("", ctx)
    assert "APPROVED" in audit_dramatic_quality("", ctx)

    # Simulate MCP list_files response containing folios up to 006
    mock_list_result = MagicMock()
    item = MagicMock()
    item.text = "scripts/script_001_test.md\nscripts/script_006_the_wolfs_mouth.md"
    mock_list_result.content = [item]

    with patch.object(
        datastore_mcp_tools,
        "_execute_with_session",
        new=AsyncMock(return_value=mock_list_result),
    ) as mock_exec:
        await prepare_audit_and_mcp_folio(ctx)
        assert "APPROVED" in ctx.state["pre_audit_report"]
        assert ctx.state["mcp_target_file"] == "scripts/script_007_the_last_train.md"
        assert ctx.state["mcp_file_saved"] is False
        assert mock_exec.await_count == 1

    # Simulate script_doctor finishing in 1 turn and writing final_script_delivery
    ctx.state["final_script_delivery"] = sample_draft
    with patch.object(
        datastore_mcp_tools,
        "_execute_with_session",
        new=AsyncMock(return_value=MagicMock()),
    ) as mock_write_exec:
        await archive_delivery_in_mcp(ctx)
        assert ctx.state["mcp_file_saved"] is True
        assert mock_write_exec.await_count == 1
