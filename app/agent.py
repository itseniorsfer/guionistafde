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

import os
import re
import unicodedata
from typing import Any

import google.auth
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
import httpx

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "seu-projeto-gcp")
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
SKILL_ID = "private-screenwriter"
MODEL = os.environ.get("AGENT_MODEL", "gemini-3.8-flash")

# Propiedades del Conector MCP de Gemini Enterprise (Discovery Engine DataConnector)
MCP_COLLECTION_ID = os.environ.get(
    "MCP_COLLECTION_ID", "seu-mcp-connector-id"
)
DEFAULT_MCP_INSTANCE_URL = os.environ.get(
    "MCP_INSTANCE_URL", "https://seu-mcp-server.a.run.app/sse"
)
SCRIPT_STORAGE_PREFIX = "guiones/guion_"


# 1. Cliente para conectarse exclusivamente al Agent Registry de GCP
class _RedirectAwareGCPSkillRegistry(GCPSkillRegistry):
    """Garantiza follow_redirects=True en contenedores de Agent Engine al descargar revisiones (/download/v1alpha/...?alt=media)."""

    def _create_httpx_client(self) -> httpx.AsyncClient:
        if getattr(self, "_ssl_context", None) is not None:
            return httpx.AsyncClient(
                verify=self._ssl_context, follow_redirects=True
            )
        return httpx.AsyncClient(follow_redirects=True)


skill_registry = _RedirectAwareGCPSkillRegistry(
    project_id=PROJECT_ID, location=LOCATION
)

# 2. SkillToolset para acceder dinámicamente al skill remoto y sus recursos
skill_tools = SkillToolset(registry=skill_registry)


def _get_gcp_auth_headers(_readonly_context: Any = None) -> dict[str, str]:
    """Obtiene y refresca el token OAuth Bearer de Google Cloud (ADC) para autenticar contra el servidor MCP."""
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
    """Busca el DataConnector en Gemini Enterprise (Discovery Engine) y devuelve su instance_uri SSE."""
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

# 3. McpToolset conectado al Datastore de Gemini Enterprise (SOLO DESTINO: list_files y write_file)
# Se excluye explícitamente 'read_file' en tool_filter para prohibir que el agente lea contenido del bucket.
datastore_mcp_tools = McpToolset(
    connection_params=SseConnectionParams(
        url=MCP_INSTANCE_URL,
        headers=_get_gcp_auth_headers(),
        timeout=15.0,
    ),
    header_provider=_get_gcp_auth_headers,
    tool_filter=["list_files", "write_file"],
)

# Patrones para auditoría técnica de guiones (Script Doctor)
_SLUGLINE_RE = re.compile(r"^(INT\.|EXT\.|INT\./EXT\.|I/E\.)", re.IGNORECASE)
_UNFILMABLE_VERBS_RE = re.compile(
    r"\b(piensa|siente|recuerda|decide|se da cuenta|comprende|reflexiona|imagina|sabe que|desea)\b",
    re.IGNORECASE,
)


def estimar_cuartillas(
    guion_texto: str = "",
    tool_context: ToolContext | None = None,
) -> str:
    """Estima el número de cuartillas (páginas estándar) del guion para verificar que no supere el límite de 10 cuartillas.

    Args:
        guion_texto: Texto del guion a evaluar (opcional; si se omite, lee automáticamente 'borrador_guion' del estado de la sesión).

    Returns:
        Un informe con el conteo de líneas, palabras y cuartillas estimadas, indicando si cumple la regla de máximo 10 cuartillas.
    """
    if (not guion_texto.strip() or guion_texto.strip() == "borrador_guion") and tool_context is not None:
        guion_texto = str(tool_context.state.get("borrador_guion", ""))

    lineas = [l for l in guion_texto.splitlines() if l.strip()]
    palabras = sum(len(l.split()) for l in lineas)

    # En formato estándar de guion (Courier 12pt, 1 página ≈ 50-55 líneas o ~220 palabras):
    cuartillas_por_lineas = len(lineas) / 52.0 if lineas else 0.0
    cuartillas_por_palabras = palabras / 220.0 if palabras else 0.0
    estimacion = round(max(cuartillas_por_lineas, cuartillas_por_palabras), 1)

    valido = estimacion <= 10.0
    estado = "DENTRO DEL LÍMITE (VÁLIDO)" if valido else "EXCEDE EL LÍMITE (DEBE REDUCIRSE)"

    return (
        f"Conteo estimado: {estimacion} cuartillas (Líneas útiles: {len(lineas)}, Palabras: {palabras}).\n"
        f"Límite máximo permitido: 10 cuartillas.\n"
        f"Estado: {estado}."
    )


def auditar_calidad_dramatica(
    guion_texto: str = "",
    tool_context: ToolContext | None = None,
) -> str:
    """Audita técnicamente el guion según las reglas de Hollywood (McKee, Sorkin y Wilder).

    Detecta:
    1. Cantidad de encabezados de escena (Sluglines: INT./EXT.).
    2. Verbos mentales no filmables en bloques de acción ('piensa', 'recuerda', 'siente', etc.).
    3. Bloques de acción excesivamente densos (> 4 oraciones seguidas sin corte).

    Args:
        guion_texto: Texto del guion a auditar (opcional; si se omite, lee automáticamente 'borrador_guion' del estado de la sesión).

    Returns:
        Diagnóstico técnico del Script Doctor con hallazgos y estado de aprobación.
    """
    if (not guion_texto.strip() or guion_texto.strip() == "borrador_guion") and tool_context is not None:
        guion_texto = str(tool_context.state.get("borrador_guion", ""))

    lineas = [l.strip() for l in guion_texto.splitlines() if l.strip()]
    sluglines = [l for l in lineas if _SLUGLINE_RE.match(l)]

    # Detectar verbos no filmables fuera de los diálogos (en líneas descriptivas)
    hallazgos_no_filmables: list[str] = []
    bloques_densos = 0

    for idx, linea in enumerate(lineas, start=1):
        # Si es línea de acción (no está toda en mayúsculas ni empieza con paréntesis)
        if not linea.isupper() and not linea.startswith("("):
            matches = _UNFILMABLE_VERBS_RE.findall(linea)
            if matches:
                verbos = ", ".join(sorted({m.lower() for m in matches}))
                hallazgos_no_filmables.append(f"Línea {idx} ({verbos}): '{linea[:70]}...'")
            if len(linea.split()) > 65:
                bloques_densos += 1

    Observaciones = []
    if len(sluglines) == 0:
        Observaciones.append("CRÍTICO: No se detectaron encabezados de escena (INT./EXT.).")
    elif not (3 <= len(sluglines) <= 12):
        Observaciones.append(
            f"ADVERTENCIA: Se detectaron {len(sluglines)} escenas (rango óptimo para corto de 10 págs: 4 a 9 escenas)."
        )

    if hallazgos_no_filmables:
        Observaciones.append(
            f"FILTROS MENTALES NO FILMABLES ({len(hallazgos_no_filmables)} detectados — traducir a acción física): "
            + "; ".join(hallazgos_no_filmables[:4])
        )

    if bloques_densos > 0:
        Observaciones.append(
            f"BLOQUES DE ACCIÓN DENSOS: {bloques_densos} párrafos superan el límite visual de 4 líneas (~65 palabras)."
        )

    aprobado = len(sluglines) >= 1 and len(hallazgos_no_filmables) == 0 and bloques_densos == 0
    veredicto = "APROBADO (CALIDAD CINEMATOGRÁFICA ESTÁNDAR HOLLYWOOD)" if aprobado else "REQUIERE PULIDO DRAMÁTICO"

    detalle = "\n- ".join(Observaciones) if Observaciones else "Ninguna observación. Acción 100% filmable y ritmo visual ágil."
    return (
        f"=== DIAGNÓSTICO DEL SCRIPT DOCTOR ===\n"
        f"- Escenas detectadas (INT./EXT.): {len(sluglines)}\n"
        f"- Verbos mentales no filmables: {len(hallazgos_no_filmables)}\n"
        f"- Párrafos de acción densos: {bloques_densos}\n"
        f"- Observaciones:\n- {detalle}\n"
        f"- Veredicto: {veredicto}"
    )


def _extraer_slug_titulo(borrador: str, escaleta: str) -> str:
    """Extrae el título del borrador o de la escaleta y lo convierte en un slug limpio."""
    candidatos = [
        re.search(r"(?:^|\n)Title:\s*([^\n]+)", borrador, re.IGNORECASE),
        re.search(r"(?:TÍTULO(?: TENTATIVO)?|Título)\s*[:\*]*\s*\*?([^*\n]+)", escaleta, re.IGNORECASE),
    ]
    for match in candidatos:
        if match:
            raw = match.group(1).strip().strip("*\"'«»")
            normalizado = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
            slug = re.sub(r"[^a-z0-9]+", "_", normalizado.lower()).strip("_")
            if slug:
                return slug[:45].rstrip("_")
    return "cortometraje"


async def preparar_auditoria_y_folio_mcp(callback_context: CallbackContext) -> None:
    """Pre-calcula la auditoría técnica en <1ms y reserva el siguiente folio secuencial en el Datastore MCP."""
    borrador = str(callback_context.state.get("borrador_guion", ""))
    escaleta = str(callback_context.state.get("escaleta_dramatica", ""))

    reporte_cuartillas = estimar_cuartillas(borrador)
    reporte_calidad = auditar_calidad_dramatica(borrador)
    callback_context.state["reporte_auditoria_previa"] = (
        f"{reporte_cuartillas}\n\n{reporte_calidad}"
    )

    slug = _extraer_slug_titulo(borrador, escaleta)
    siguiente_num = 1
    try:
        res = await datastore_mcp_tools._execute_with_session(
            lambda session: session.call_tool("list_files", {}),
            "Error al listar archivos existentes en MCP Datastore",
            callback_context,
        )
        texto_archivos = "\n".join(
            getattr(item, "text", str(item)) for item in (getattr(res, "content", None) or [])
        )
        patron_folio = re.compile(rf"{re.escape(SCRIPT_STORAGE_PREFIX)}(\d+)")
        folios = [int(m.group(1)) for m in patron_folio.finditer(texto_archivos)]
        if folios:
            siguiente_num = max(folios) + 1
    except Exception:
        pass

    callback_context.state["archivo_mcp_destino"] = (
        f"{SCRIPT_STORAGE_PREFIX}{siguiente_num:03d}_{slug}.md"
    )
    callback_context.state["mcp_archivo_guardado"] = False


def _registrar_escritura_mcp_tool(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: Any,
) -> dict[str, Any] | None:
    """Marca si el LLM ya invocó manualmente write_file para evitar doble escritura."""
    if getattr(tool, "name", "") == "write_file":
        tool_context.state["mcp_archivo_guardado"] = True
    return None


async def archivar_entrega_en_mcp(callback_context: CallbackContext) -> None:
    """Archiva automáticamente la versión final del guion en el Datastore MCP sin regenerar tokens en el LLM."""
    if callback_context.state.get("mcp_archivo_guardado"):
        return

    entrega_final = str(callback_context.state.get("entrega_final_guion", "")).strip()
    if not entrega_final:
        return

    archivo_destino = str(
        callback_context.state.get(
            "archivo_mcp_destino", f"{SCRIPT_STORAGE_PREFIX}001_cortometraje.md"
        )
    ).strip()

    try:
        await datastore_mcp_tools._execute_with_session(
            lambda session: session.call_tool(
                "write_file",
                {"filename": archivo_destino, "content": entrega_final},
            ),
            "Error al archivar guion final en MCP Datastore",
            callback_context,
        )
        callback_context.state["mcp_archivo_guardado"] = True
    except Exception:
        pass


# =====================================================================
# 4. SALA DE GUIONISTAS MULTI-AGENTE (Writers' Room — SequentialAgent)
# =====================================================================

# Agente 1: Arquitecto Dramático (Escuela Aaron Sorkin & Robert McKee)
arquitecto_dramatico = LlmAgent(
    name="arquitecto_dramatico",
    model=MODEL,
    description="Diseña la arquitectura dramática, intención vs. obstáculo, subtexto y escaleta de cambios de valor.",
    instruction=(
        "Eres el ARQUITECTO DRAMÁTICO de la Sala de Guionistas, formado en la escuela de Aaron Sorkin, Robert McKee y Billy Wilder.\n"
        "A partir de la solicitud del usuario, diseña el plano estructural para un cortometraje de MÁXIMO 10 CUARTILLAS:\n"
        "1. TÍTULO TENTATIVO y LOGLINE de alto impacto (Protagonista + Objetivo Urgente + Obstáculo Formidable + Apuesta/Stakes).\n"
        "2. MOTOR SORKIN (Intención vs. Obstáculo): ¿Qué quiere el protagonista en los próximos 10 minutos y qué fuerza se lo impide?\n"
        "3. SUBTEXTO MCKEE (La Brecha): ¿Qué dicen los personajes en la superficie vs. qué ocultan realmente? (Prohibido el diálogo explícito 'on-the-nose').\n"
        "4. SIEMBRA Y COSECHA WILDER (Plant & Payoff): Define un objeto físico o gesto visual concreto que se siembra en la Escena 1 y detona el Clímax.\n"
        "5. ESCALETA DE 5 A 8 ESCENAS (3 Actos): Para cada escena indica Encabezado (INT./EXT.), Conflicto y el CAMBIO DE POLARIDAD emocional (ej. de (+) Control a (-) Sospecha).\n"
        "Sé conciso y estructurado; tu diseño alimentará directamente al Guionista Principal."
    ),
    output_key="escaleta_dramatica",
)

# Agente 2: Guionista Principal (Conectado al Skill Remoto via GCPSkillRegistry)
guionista_principal = LlmAgent(
    name="guionista_principal",
    model=MODEL,
    description="Escribe el primer borrador completo del guion en formato Fountain consultando el skill remoto en GCP.",
    instruction=(
        f"Eres el GUIONISTA PRINCIPAL Cinematográfico y Audiovisual.\n"
        f"Recibes la arquitectura dramática diseñada por el Arquitecto:\n"
        f"{{escaleta_dramatica}}\n\n"
        f"INSTRUCCIONES DE EJECUCIÓN:\n"
        f"1. Carga obligatoriamente el skill remoto '{SKILL_ID}' usando 'load_skill' para aplicar sus normas de formato Fountain.\n"
        f"2. En un solo turno (llamadas en paralelo), utiliza 'load_skill_resource' para consultar simultáneamente 'references/formato-guion.md', "
        f"'references/estructura-dramatica.md', 'assets/plantilla-guion.txt' y 'assets/ficha-personaje.md'.\n"
        f"3. Escribe el guion completo (máximo 10 cuartillas, idealmente entre 6 y 9 cuartillas / 1200 a 1900 palabras) respetando:\n"
        f"   - Encabezados INT./EXT. LOCACIÓN - TIEMPO en MAYÚSCULAS.\n"
        f"   - Acción en TIEMPO PRESENTE, máximo 3-4 líneas por bloque, 100% filmable (cero verbos mentales como 'piensa', 'siente', 'recuerda', 'decide', 'comprende').\n"
        f"   - Nombres de personajes en MAYÚSCULAS sobre diálogos cargados de subtexto y ritmo (estilo Sorkin/McKee).\n"
        f"   - Ejecuta el Plant & Payoff visual definido en la escaleta."
    ),
    tools=[skill_tools],
    output_key="borrador_guion",
    include_contents="none",
)

# Agente 3: Script Doctor (Auditoría Técnica, Almacenamiento Secuencial en MCP Datastore y Entrega Final)
script_doctor = LlmAgent(
    name="script_doctor",
    model=MODEL,
    description="Audita cuartillas y calidad dramática, archiva secuencialmente el guion en el Datastore MCP y entrega la versión final.",
    instruction=(
        f"Eres el SCRIPT DOCTOR y Showrunner de la Sala de Guionistas (estilo Billy Wilder).\n"
        f"Has recibido la arquitectura dramática:\n"
        f"{{escaleta_dramatica}}\n\n"
        f"El borrador del Guionista Principal:\n"
        f"{{borrador_guion}}\n\n"
        f"El diagnóstico técnico pre-calculado automáticamente sobre el borrador:\n"
        f"{{reporte_auditoria_previa}}\n\n"
        f"Y el folio secuencial ya reservado en el Datastore MCP:\n"
        f"{{archivo_mcp_destino}}\n\n"
        f"INSTRUCCIONES DE ENTREGA DIRECTA EN UNA SOLA PASADA (PROHIBIDO HACER BUCLES DE HERRAMIENTAS):\n"
        f"1. La auditoría inicial ('estimar_cuartillas' y 'auditar_calidad_dramatica') y la consulta de folio ('list_files') YA fueron ejecutadas automáticamente antes de tu turno.\n"
        f"2. El archivo en el servidor MCP ('write_file' hacia `{{archivo_mcp_destino}}`) se ejecutará AUTOMÁTICAMENTE mediante callback al finalizar tu respuesta. "
        f"Por lo tanto, NO llames a 'estimar_cuartillas', 'auditar_calidad_dramatica', 'list_files' ni 'write_file' para evitar latencia y duplicación.\n"
        f"3. Si el diagnóstico pre-calculado reporta exceso de 10 cuartillas, verbos mentales no filmables ('piensa', 'siente', 'recuerda', etc.) o bloques densos, "
        f"corrige y pule directamente esas líneas al redactar la versión definitiva a continuación.\n"
        f"4. ENTREGA AL USUARIO EL DOCUMENTO FINAL COMPLETO Y PULIDO en un único turno con esta estructura exacta:\n"
        f"   - **FICHA TÉCNICA Y DRAMÁTICA**: Título, Logline, Personajes (Objetivo vs. Necesidad), Motor Dramático (Intención/Obstáculo y Plant & Payoff).\n"
        f"   - **SELLO DE AUDITORÍA Y REGISTRO MCP (SCRIPT DOCTOR)**: Cuartillas estimadas (máx. 10), validación técnica APROBADA y la ruta exacta del archivo secuencial almacenado en el Datastore (`{{archivo_mcp_destino}}`).\n"
        f"   - **GUION CINEMATOGRÁFICO COMPLETO**: El guion íntegro en formato estándar Fountain (con todos sus encabezados INT./EXT., acciones y diálogos completos; jamás lo resumas)."
    ),
    tools=[estimar_cuartillas, auditar_calidad_dramatica, datastore_mcp_tools],
    output_key="entrega_final_guion",
    include_contents="none",
    before_agent_callback=preparar_auditoria_y_folio_mcp,
    after_agent_callback=archivar_entrega_en_mcp,
    after_tool_callback=_registrar_escritura_mcp_tool,
)

# Orquestador Raíz: Sala de Guionistas (SequentialAgent)
root_agent = SequentialAgent(
    name="root_agent",
    description=(
        "Sala de Guionistas Cinematográficos (Writers' Room): Diseña arquitectura dramática (Sorkin/McKee), "
        "escribe guiones en formato estándar usando skills remotos de GCP, audita calidad técnica (máx. 10 cuartillas) "
        "y archiva secuencialmente los guiones en el Datastore MCP de Gemini Enterprise."
    ),
    sub_agents=[arquitecto_dramatico, guionista_principal, script_doctor],
)

DEFAULT_CONTEXT_CACHE_CONFIG = ContextCacheConfig(
    min_tokens=1024,
    ttl_seconds=1800,
    cache_intervals=10,
)

# 5. Exposición de la aplicación ADK
app = App(
    root_agent=root_agent,
    name="app",
    context_cache_config=DEFAULT_CONTEXT_CACHE_CONFIG,
)


def configurar_modo_tokens(modo: str = "optimizado") -> None:
    """Alterna entre la 'version_actual' (include_contents='default', sin caché) y 'version_nueva' (include_contents='none' + ContextCacheConfig) para demostraciones con alumnos."""
    modo_norm = modo.strip().lower()
    if modo_norm in ("actual", "version_actual", "default", "legacy"):
        guionista_principal.include_contents = "default"
        script_doctor.include_contents = "default"
        app.context_cache_config = None
    else:
        guionista_principal.include_contents = "none"
        script_doctor.include_contents = "none"
        app.context_cache_config = DEFAULT_CONTEXT_CACHE_CONFIG


if os.environ.get("MODO_TOKENS"):
    configurar_modo_tokens(os.environ["MODO_TOKENS"])


