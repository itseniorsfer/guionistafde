# Copyright 2026 Google LLC
"""Unit tests for the Screenwriter agent and GCPSkillRegistry remote skill integration."""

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
    archivar_entrega_en_mcp,
    arquitecto_dramatico,
    auditar_calidad_dramatica,
    datastore_mcp_tools,
    estimar_cuartillas,
    guionista_principal,
    preparar_auditoria_y_folio_mcp,
    root_agent,
    script_doctor,
    skill_registry,
    skill_tools,
)


def test_agent_configuration() -> None:
    """Verifica que el root_agent sea la Sala de Guionistas (SequentialAgent) con sus 3 especialistas y MCP de almacenamiento."""
    assert root_agent.name == "root_agent"
    assert isinstance(root_agent, SequentialAgent)
    assert root_agent.sub_agents == [
        arquitecto_dramatico,
        guionista_principal,
        script_doctor,
    ]

    # 1. Arquitecto Dramático guarda su salida en 'escaleta_dramatica' y NO tiene acceso a MCP
    assert arquitecto_dramatico.output_key == "escaleta_dramatica"
    assert not any(isinstance(t, McpToolset) for t in arquitecto_dramatico.tools)

    # 2. Guionista Principal está conectado al registro remoto de GCP via SkillToolset y NO tiene acceso a MCP
    assert guionista_principal.output_key == "borrador_guion"
    assert any(isinstance(t, SkillToolset) for t in guionista_principal.tools)
    assert not any(isinstance(t, McpToolset) for t in guionista_principal.tools)
    assert isinstance(skill_registry, GCPSkillRegistry)
    assert skill_tools._registry == skill_registry

    # 3. Script Doctor cuenta con estimar_cuartillas, auditar_calidad_dramatica y el McpToolset de almacenamiento
    doctor_tools = [t for t in script_doctor.tools if callable(t)]
    assert estimar_cuartillas in doctor_tools
    assert auditar_calidad_dramatica in doctor_tools
    assert datastore_mcp_tools in script_doctor.tools
    assert isinstance(datastore_mcp_tools, McpToolset)

    # 4. Verificar que el conector MCP solo permite almacenar (list_files, write_file) y bloquea read_file
    assert MCP_COLLECTION_ID == "seu-mcp-connector-id"
    assert SCRIPT_STORAGE_PREFIX == "guiones/guion_"
    assert datastore_mcp_tools.connection_params.url == DEFAULT_MCP_INSTANCE_URL
    assert datastore_mcp_tools.tool_filter == ["list_files", "write_file"]
    assert "read_file" not in datastore_mcp_tools.tool_filter


def test_estimar_cuartillas() -> None:
    """Verifica la estimación de cuartillas y control del límite de 10."""
    script_sample = "INT. SALA - DÍA\n\nCarlos mira el reloj.\n\nCARLOS\nEs hora.\n"
    res = estimar_cuartillas(script_sample)
    assert "DENTRO DEL LÍMITE" in res
    assert "10 cuartillas" in res


def test_auditar_calidad_dramatica() -> None:
    """Verifica que el Script Doctor detecte verbos mentales no filmables y valide escenas limpias."""
    clean_script = (
        "INT. SALA - NOCHE\n\n"
        "Carlos cierra el cajón de golpe.\n\n"
        "EXT. CALLE - NOCHE\n\n"
        "Elena corre bajo la lluvia.\n\n"
        "INT. AUTO - NOCHE\n\n"
        "Carlos enciende el motor.\n"
    )
    res_clean = auditar_calidad_dramatica(clean_script)
    assert "APROBADO" in res_clean
    assert "Verbos mentales no filmables: 0" in res_clean

    unfilmable_script = (
        "INT. SALA - NOCHE\n\n"
        "Carlos piensa en su pasado y recuerda cuando era feliz.\n"
    )
    res_unfilmable = auditar_calidad_dramatica(unfilmable_script)
    assert "REQUIERE PULIDO DRAMÁTICO" in res_unfilmable
    assert "FILTROS MENTALES NO FILMABLES" in res_unfilmable


@pytest.mark.asyncio
async def test_script_doctor_callbacks_and_state_fallback() -> None:
    """Verifica que los callbacks pre-calculen la auditoría, reserven folio MCP y archiven automáticamente sin regenerar el guion."""
    sample_draft = (
        "Title: El Último Tren\n\n"
        "INT. ESTACIÓN - NOCHE\n\n"
        "Lucía corre por el andén.\n\n"
        "EXT. VÍAS - NOCHE\n\n"
        "El tren se aleja entre la niebla.\n\n"
        "INT. CABINA - NOCHE\n\n"
        "El maquinista frena de golpe.\n"
    )
    ctx = MagicMock()
    ctx.state = {
        "borrador_guion": sample_draft,
        "escaleta_dramatica": "1. TÍTULO: El Último Tren",
    }

    # Verificar fallback automático desde tool_context.state cuando no se pasa guion_texto
    assert "DENTRO DEL LÍMITE" in estimar_cuartillas("", ctx)
    assert "APROBADO" in auditar_calidad_dramatica("", ctx)

    # Simular respuesta de list_files del servidor MCP con folios hasta 006
    mock_list_result = MagicMock()
    item = MagicMock()
    item.text = "guiones/guion_001_prueba.md\nguiones/guion_006_la_boca_del_lobo.md"
    mock_list_result.content = [item]

    with patch.object(
        datastore_mcp_tools,
        "_execute_with_session",
        new=AsyncMock(return_value=mock_list_result),
    ) as mock_exec:
        await preparar_auditoria_y_folio_mcp(ctx)
        assert "APROBADO" in ctx.state["reporte_auditoria_previa"]
        assert ctx.state["archivo_mcp_destino"] == "guiones/guion_007_el_ultimo_tren.md"
        assert ctx.state["mcp_archivo_guardado"] is False
        assert mock_exec.await_count == 1

    # Simular que script_doctor termina en 1 turno y escribe entrega_final_guion
    ctx.state["entrega_final_guion"] = sample_draft
    with patch.object(
        datastore_mcp_tools,
        "_execute_with_session",
        new=AsyncMock(return_value=MagicMock()),
    ) as mock_write_exec:
        await archivar_entrega_en_mcp(ctx)
        assert ctx.state["mcp_archivo_guardado"] is True
        assert mock_write_exec.await_count == 1


