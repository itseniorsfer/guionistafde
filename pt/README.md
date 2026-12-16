# 🎬 Sala de Roteiristas Multi-Agente (Writers' Room) — Guia Completo e Estudo de Caso Forense no Google ADK

Bem-vindos ao laboratório prático de Engenharia de Agentes com o **Google Agent Development Kit (ADK)**.  
Este repositório reúne a arquitetura completa da **Sala de Roteiristas Cinematográficos (`SequentialAgent`)**, o **Servidor MCP de Google Cloud Storage (`mcp_server_gcs/`)**, a suíte de **avaliação automatizada com 11 rubricas** e o **Estudo de Caso Forense completo de otimização de latência, paralelização de ferramentas, isolamento de contexto (`include_contents="none"`) e economia de tokens (`ContextCacheConfig`)**.

---

## 🏛️ 1. Arquitetura do Sistema Multi-Agente

O sistema simula uma *Writers' Room* profissional de Hollywood utilizando um [`SequentialAgent`](app/agent.py) composto por três especialistas em cadeia:

```mermaid
flowchart LR
    U["Prompt do Usuário"] --> A1["1. Arquiteto Dramático\n(Sorkin / McKee / Wilder)"]
    A1 -- "session.state['escaleta_dramatica']" --> A2["2. Roteirista Principal\n(GCPSkillRegistry + Formato Fountain)"]
    A2 -- "session.state['borrador_guion']" --> CB1["before_agent_callback\n(Auditoria + Fólio MCP)"]
    CB1 --> A3["3. Script Doctor\n(Polimento em 1 Turno)"]
    A3 --> CB2["after_agent_callback\n(Arquivamento MCP Automático)"]
```

1. **`arquitecto_dramatico`** (`output_key="escaleta_dramatica"`): Projeta o *Logline*, o Motor Dramático (Intenção vs. Obstáculo de Aaron Sorkin), o Subtexto (Robert McKee), o *Plant & Payoff* visual (Billy Wilder) e a escaleta de 5 a 8 cenas com mudança de polaridade.
2. **`guionista_principal`** (`output_key="borrador_guion"`): Conecta-se ao registro remoto de habilidades no GCP (`GCPSkillRegistry` / `SkillToolset`) para carregar o skill `private-screenwriter` ([`skills/screenplay-writer/`](skills/screenplay-writer)) e consultar seus manuais em paralelo, redigindo o roteiro completo no padrão **Fountain** (máximo de 10 laudas/páginas).
3. **`script_doctor`** (`output_key="entrega_final_guion"`): Audita o limite de laudas e a qualidade dramática (eliminando verbos mentais não filmáveis como *"pensa"*, *"sente"*, *"lembra"*), entrega a versão final polida e arquiva o roteiro sequencialmente (`guiones/guion_XXX_titulo.md`) no servidor **MCP (Model Context Protocol)** hospedado no Cloud Run ([`mcp_server_gcs/`](mcp_server_gcs/README.md)).

---

## 🔎 2. Diagnóstico Forense: Por Que o Agente Original Dava Timeout?

### 2.1 Sintoma em Produção
Na primeira versão implantada da Sala de Roteiristas, o último agente da cadeia (`script_doctor`) era executado **de 6 a 7 vezes consecutivas** em cada requisição, elevando o tempo total para **233 a 260 segundos (~4,3 minutos)**, consumindo **261.316 tokens** em uma única sessão e causando **timeouts** em clientes HTTP.

### 2.2 Metodologia Forense no Banco de Eventos do ADK (`.adk/session.db`)
Quando um agente no ADK apresenta alta latência ou entra em loops, **inspecionar apenas o prompt não é suficiente**. A fonte da verdade é a tabela `events` dentro de `app/.adk/session.db` (ou o stream de objetos `Event` do `Runner.run_async()`), que registra cada chamada de ferramenta, tamanho de argumentos e metadados de uso de tokens (`usage_metadata` e `cache_metadata`).

#### Anatomia do Trace Original Problemático (14 Turnos de LLM — Sessão `545efdc4`)

| Tempo Acumulado       | Delta ($\Delta t$) | Subagente                 | Ação Registrada no ADK                                                  | Payload Gerado pelo LLM       |
| :-------------------- | :----------------- | :------------------------ | :---------------------------------------------------------------------- | :---------------------------- |
| `+0.0s`               | `0.0s`             | `user`                    | Prompt inicial                                                          | `59 chars`                    |
| `+0.4s` → `+48.7s`    | `48.3s`            | `arquitecto_dramatico`    | Gera escaleta dramática (`output_key="escaleta_dramatica"`)             | `6.215 chars`                 |
| `+48.7s` → `+54.5s`   | `5.8s`             | `guionista_principal`     | `CALL: load_skill('private-screenwriter')`                              | `20 chars`                    |
| `+54.5s` → `+57.1s`   | `2.7s`             | `guionista_principal`     | `CALL: load_skill_resource('references/formato-guion.md')`              | `47 chars`                    |
| `+57.1s` → `+59.8s`   | `2.7s`             | `guionista_principal`     | `CALL: load_skill_resource('references/estructura-dramatica.md')`       | `54 chars`                    |
| `+59.8s` → `+62.7s`   | `2.9s`             | `guionista_principal`     | `CALL: load_skill_resource('assets/plantilla-guion.txt')`               | `46 chars`                    |
| `+62.8s` → `+65.3s`   | `2.5s`             | `guionista_principal`     | `CALL: load_skill_resource('assets/ficha-personaje.md')`                | `45 chars`                    |
| `+65.3s` → `+111.5s`  | `46.2s`            | `guionista_principal`     | Redige o rascunho completo (`output_key="borrador_guion"`)              | **`14.611 chars`**            |
| `+111.5s` → `+134.6s` | **`23.1s`**        | `script_doctor` (Turno 1) | `CALL: estimar_cuartillas(guion_texto=...)` → *11,1 páginas (EXCEDE)*   | **`14.611 chars` (Cópia #1)** |
| `+134.6s` → `+155.7s` | **`21.1s`**        | `script_doctor` (Turno 2) | `CALL: auditar_calidad_dramatica(guion_texto=...)` → *2 verbos mentais* | **`14.611 chars` (Cópia #2)** |
| `+155.7s` → `+162.0s` | **`6.3s`**         | `script_doctor` (Turno 3) | `CALL: list_files()` (Servidor MCP via SSE)                             | `0 chars`                     |
| `+162.0s` → `+185.3s` | **`23.3s`**        | `script_doctor` (Turno 4) | `CALL: estimar_cuartillas(guion_texto=...)` → *7,3 páginas (VÁLIDO)*    | **`9.695 chars` (Cópia #3)**  |
| `+185.3s` → `+212.2s` | **`26.9s`**        | `script_doctor` (Turno 5) | `CALL: auditar_calidad_dramatica(guion_texto=...)` → *APROVADO*         | **`9.695 chars` (Cópia #4)**  |
| `+212.2s` → `+233.2s` | **`21.0s`**        | `script_doctor` (Turno 6) | `CALL: write_file(filename=..., content=...)` (Servidor MCP)            | **`11.255 chars` (Cópia #5)** |
| `+233.2s` → Final     | **`~25.0s`**       | `script_doctor` (Turno 7) | Resposta final ao usuário com ficha + roteiro completo                  | **`12.984 chars` (Cópia #6)** |

---

## ⚠️ 3. Os 5 Antipadrões Detectados

```mermaid
flowchart TD
    subgraph Antes["❌ Arquitetura Original (7 turnos no script_doctor — ~168s | 261k tokens)"]
        A1["Turno 1: LLM copia 14,6k chars em estimar_cuartillas() — 23.1s"] --> A2["Turno 2: LLM copia 14,6k chars em auditar_calidad_dramatica() — 21.1s"]
        A2 --> A3["Turno 3: LLM chama list_files() no MCP — 6.3s"]
        A3 --> A4["Turno 4: Reauditoria — LLM escreve 9,7k chars em estimar_cuartillas() — 23.3s"]
        A4 --> A5["Turno 5: Reauditoria — LLM escreve 9,7k chars em auditar_calidad_dramatica() — 26.9s"]
        A5 --> A6["Turno 6: LLM escreve 11,2k chars em write_file() MCP — 21.0s"]
        A6 --> A7["Turno 7: LLM escreve 13,0k chars na resposta ao usuário — ~25.0s"]
    end

    subgraph Depois["✅ Arquitetura Otimizada (1 único turno no script_doctor — ~62s | 42k tokens)"]
        B1["before_agent_callback: Python audita rascunho (<1ms) + MCP list_files (1.5s)"] --> B2["Turno Único LLM (include_contents='none'): Redige entrega final corrigida"]
        B2 --> B3["after_agent_callback: Arquiva entrega_final_guion no MCP write_file (1.4s)"]
    end
```

1. **Antipadrão 1 — *Payload Echoing* (Passar textos longos do estado como argumentos de ferramentas):**
   - O `guionista_principal` já havia salvo o rascunho em `session.state["borrador_guion"]`, mas as funções `estimar_cuartillas(guion_texto: str)` e `auditar_calidad_dramatica(guion_texto: str)` obrigavam o LLM a copiar e colar o roteiro inteiro por parâmetro JSON. Para executar uma função Python que leva `0,2 ms` na CPU, o LLM gastava **23,1 segundos** gerando `3.600 tokens` de saída (**94,4 segundos perdidos** em 4 chamadas locais).
2. **Antipadrão 2 — Loop Implícito de Reauditoria:**
   - Quando a primeira auditoria retornava excesso de páginas, o LLM reescrevia o roteiro dentro de uma segunda rodada de chamadas para `estimar_cuartillas` e `auditar_calidad_dramatica`, dobrando o número de turnos.
3. **Antipadrão 3 — Dupla Escrita do Documento Final (`write_file` + Resposta ao Usuário):**
   - O LLM escrevia o roteiro completo dentro do JSON de `write_file(filename=..., content=...)` (**21,0 s**) e, no turno seguinte, gerava novamente o mesmo roteiro completo como resposta ao usuário (**~25,0 s**).
4. **Antipadrão 4 — Carregamento Sequencial de Recursos Remotos (`load_skill_resource` x4):**
   - O `guionista_principal` realizava 4 turnos separados para baixar 4 arquivos Markdown do `GCPSkillRegistry` em vez de solicitá-los simultaneamente via *Parallel Tool Calling*.
5. **Antipadrão 5 — Duplicação de Histórico (`include_contents="default"`) e Falta de Context Caching:**
   - Por padrão, o ADK envia todo o histórico da conversa anterior em `contents` **além** das variáveis injetadas no prompt (`{escaleta_dramatica}` e `{borrador_guion}`), fazendo com que o `script_doctor` pagasse duas vezes pelo mesmo texto de entrada.

---

## 🛠️ 4. Soluções de Engenharia Implementadas em [`app/agent.py`](app/agent.py)

### Padrão 1: Pré-processamento Determinístico em `before_agent_callback`
Antes que o `script_doctor` chame o LLM, o callback [`preparar_auditoria_y_folio_mcp`](app/agent.py) executa as validações em Python puro sobre `callback_context.state["borrador_guion"]` e consulta `list_files` no servidor MCP para reservar o próximo número sequencial (`guiones/guion_NNN_<slug>.md`):

```python
async def preparar_auditoria_y_folio_mcp(callback_context: CallbackContext) -> None:
    """Pré-calcula a auditoria técnica em <1ms e reserva o próximo número sequencial no Datastore MCP."""
    borrador = str(callback_context.state.get("borrador_guion", ""))
    escaleta = str(callback_context.state.get("escaleta_dramatica", ""))

    # 1. Auditoria instantânea em CPU (< 1 ms, 0 tokens de LLM)
    reporte_cuartillas = estimar_cuartillas(borrador)
    reporte_calidad = auditar_calidad_dramatica(borrador)
    callback_context.state["reporte_auditoria_previa"] = (
        f"{reporte_cuartillas}\n\n{reporte_calidad}"
    )

    # 2. Reserva de número sequencial no Datastore MCP
    slug = _extraer_slug_titulo(borrador, escaleta)
    res = await datastore_mcp_tools._execute_with_session(
        lambda session: session.call_tool("list_files", {}),
        "Error al listar archivos existentes en MCP Datastore",
        callback_context,
    )
    # ... cálculo do próximo número sequencial disponível ...
    callback_context.state["archivo_mcp_destino"] = (
        f"{SCRIPT_STORAGE_PREFIX}{siguiente_num:03d}_{slug}.md"
    )
```

### Padrão 2: Persistência Sem Dupla Geração em `after_agent_callback`
O `script_doctor` define `output_key="entrega_final_guion"`. Ao concluir seu único turno de geração, o ADK salva automaticamente sua resposta em `session.state["entrega_final_guion"]` e aciona [`archivar_entrega_en_mcp`](app/agent.py), enviando o texto ao servidor MCP em **1,4 segundos** sem gastar nenhum token adicional do LLM:

```python
async def archivar_entrega_en_mcp(callback_context: CallbackContext) -> None:
    """Arquiva automaticamente a versão final do roteiro no Datastore MCP sem regenerar tokens no LLM."""
    if callback_context.state.get("mcp_archivo_guardado"):
        return

    entrega_final = str(callback_context.state.get("entrega_final_guion", "")).strip()
    archivo_destino = str(callback_context.state.get("archivo_mcp_destino", "")).strip()

    await datastore_mcp_tools._execute_with_session(
        lambda session: session.call_tool(
            "write_file",
            {"filename": archivo_destino, "content": entrega_final},
        ),
        "Error al archivar guion final en MCP Datastore",
        callback_context,
    )
    callback_context.state["mcp_archivo_guardado"] = True
```

### Padrão 3: Fallback para `ToolContext.state` nas Ferramentas de Auditoria
As ferramentas [`estimar_cuartillas`](app/agent.py) e [`auditar_calidad_dramatica`](app/agent.py) aceitam `guion_texto: str = ""` opcional e leem automaticamente `tool_context.state.get("borrador_guion", "")` caso o texto não seja enviado.

### Padrão 4: Isolamento de Contexto (`include_contents="none"`) e `ContextCacheConfig`
* Configuramos `include_contents="none"` no `guionista_principal` e no `script_doctor` para que recebam exclusivamente as variáveis de estado (`{escaleta_dramatica}`, `{borrador_guion}`, `{reporte_auditoria_previa}`), eliminando a duplicação do histórico de conversa.
* Configuramos [`ContextCacheConfig(min_tokens=1024, ttl_seconds=1800, cache_intervals=10)`](app/agent.py) no objeto `App`, permitindo que o `GeminiContextCacheManager` reutilize os *system prompts*, declarações de ferramentas e manuais do skill com **90% de desconto** na tarifa de entrada.

---

## 📊 5. Resultados Reais Obtidos (Evolução Completa nas 3 Fases)

Todos os dados abaixo foram extraídos da telemetria real (`usage_metadata`) usando o script [`benchmark_alumnos.py`](benchmark_alumnos.py):

| Métrica                                     | Fase 1: Original (`545efdc4` Sem Otimização) | Fase 2: Versão Atual (Callbacks, `include_contents='default'`) | Fase 3: Versão Nova (`include_contents='none'` + Cache) | Economia Total (Fase 1 → Fase 3)     |
| :------------------------------------------ | -------------------------------------------: | -------------------------------------------------------------: | ------------------------------------------------------: | :----------------------------------- |
| **Chamadas ao LLM (Turnos Totais)**         |                                         `14` |                                                            `5` |                                                 **`5`** | **-64,3% turnos**                    |
| **Turnos de LLM no `script_doctor`**        |                                          `7` |                                                            `1` |                                                 **`1`** | **-85,7% turnos**                    |
| **Tempo em ferramentas do `script_doctor`** |                                    `121,7 s` |                                                        `2,9 s` |                                             **`2,9 s`** | **-97,6% latência de tools**         |
| **Input Tokens no `script_doctor`**         |                                    `186.432` |                                                       `14.731` |                                            **`11.065`** | **-94,1%** (*-24,9% vs Fase 2*)      |
| **Input Tokens Totais (Prompt)**            |                                    `228.901` |                                                       `33.850` |                                            **`30.617`** | **-86,6% tokens de entrada**         |
| **Tokens Servidos de Cache (-90% custo)**   |                       `141.968` *(por loop)* |                                                        `3.903` |                                             **`9.850`** | **+152,4% cache útil** *(vs Fase 2)* |
| **Input Tokens Cobrados a Preço Cheio**     |                                     `86.933` |                                                       `29.947` |                                            **`20.767`** | **-76,1%** (*-30,7% vs Fase 2*)      |
| **Total de Tokens da Sessão**               |                                    `261.316` |                                                       `45.711` |                                            **`42.253`** | **-83,8% tokens totais**             |
| **Custo Estimado por 1.000 Roteiros**       |                              **US\$ 108,21** |                                                 **US\$ 38,75** |                                          **US\$ 35,62** | **-67,1% no custo em USD**           |

---

## 🧪 6. Como Executar e Testar em Sala de Aula

> **Navegação Rápida (a partir da raiz do repositório):**
> * **🍎 macOS / 🐧 Linux:** `cd pt`
> * **🪟 Windows (PowerShell):** `cd pt`

### Passo 1: Configurar o Ambiente
* **🍎 macOS / 🐧 Linux:**
  ```bash
  cp .env.example .env
  uv sync
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env -Force
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" sync
  ```

### Passo 2: Executar os Testes Unitários
Valida a configuração da Sala de Roteiristas, o filtro de segurança do conector MCP (`tool_filter=["list_files", "write_file"]`) e o funcionamento determinístico dos callbacks sem gastar tokens:
* **🍎 macOS / 🐧 Linux:**
  ```bash
  uv run --env-file .env pytest tests/unit -v
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env pytest tests/unit -v
  ```

### Passo 3: Comparar Versão Atual vs. Versão Nova ao Vivo (`benchmark_alumnos.py`)
O script [`benchmark_alumnos.py`](benchmark_alumnos.py) demonstra as **duas formas oficiais** de capturar o histórico de eventos e tokens no ADK (em tempo real via `Runner.run_async()` lendo `event.usage_metadata` / `event.cache_metadata`, e via banco SQLite `app/.adk/session.db`):

* **🍎 macOS / 🐧 Linux:**
  ```bash
  uv run --env-file .env python benchmark_alumnos.py --comparar
  uv run --env-file .env python benchmark_alumnos.py --historial
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python -X utf8 benchmark_alumnos.py --comparar
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env python -X utf8 benchmark_alumnos.py --historial
  ```

### Passo 4: Alternar Modos no Playground Web (`http://127.0.0.1:8080`)
Você pode iniciar o Playground em qualquer um dos dois modos usando a variável `MODO_TOKENS` (gerenciada por [`configurar_modo_tokens()`](app/agent.py)):
* **🍎 macOS / 🐧 Linux:**
  ```bash
  MODO_TOKENS=actual uv run --env-file .env adk web
  MODO_TOKENS=optimizado uv run --env-file .env adk web
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  $env:MODO_TOKENS="actual"; & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env adk web
  $env:MODO_TOKENS="optimizado"; & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env adk web
  ```

### Passo 5: Executar a Suíte de Avaliação com 11 Rubricas (`eval_config.yaml`)
A configuração em [`tests/eval/eval_config.yaml`](tests/eval/eval_config.yaml) avalia 6 métricas oficiais do Vertex AI (`final_response_quality`, `instruction_following`, `multi_turn_trajectory_quality`, `tool_use_quality`, `text_quality`, `safety`) + 5 métricas customizadas de cinema (`script_page_limit`, `script_dialogues_presence`, `hollywood_dramatic_audit`, `agent_turn_count`, `custom_response_quality`):
* **🍎 macOS / 🐧 Linux:**
  ```bash
  uv run --env-file .env adk eval app app/eval_set_1.evalset.json --print_detailed_results
  agents-cli eval generate --dataset tests/eval/datasets/screenplay-eval-dataset.json --output artifacts/traces/traces_roteirista.json
  agents-cli eval grade --traces artifacts/traces/traces_roteirista.json --config tests/eval/eval_config.yaml
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  & "$env:APPDATA\Python\Python313\Scripts\uv.exe" run --env-file .env adk eval app app/eval_set_1.evalset.json --print_detailed_results
  agents-cli eval generate --dataset tests/eval/datasets/screenplay-eval-dataset.json --output artifacts/traces/traces_roteirista.json
  agents-cli eval grade --traces artifacts/traces/traces_roteirista.json --config tests/eval/eval_config.yaml
  ```

---

## ✅ 7. Checklist de Regras de Ouro para Agentes em Produção no Google ADK

- [ ] **Proibido o *Payload Echoing*:** Jamais projete uma ferramenta em que o LLM precise copiar e colar um texto longo que já existe em `session.state`. Utilize `tool_context.state` ou um callback.
- [ ] **Validações determinísticas em `before_agent_callback`:** Contagens de palavras, validações via regex, cálculos de métricas ou consultas de numeração sequencial devem ser executados antes do turno do LLM e injetados via `{state_key}`.
- [ ] **Salvamento de artefatos finais em `after_agent_callback`:** Se o produto final do agente precisar ser enviado tanto ao usuário quanto a um armazenamento externo (GCS, MCP, Banco de Dados), utilize `output_key` + `after_agent_callback` para que o LLM o escreva **apenas uma vez**.
- [ ] **Instruir explicitamente *Parallel Tool Calling*:** Quando um agente precisar consultar múltiplos recursos ou ferramentas independentes, instrua em sua `instruction` que ele as invoque simultaneamente no mesmo turno.
- [ ] **Isolar o contexto em pipelines (`include_contents="none"`):** Em agentes sequenciais que já recebem os insumos necessários via `{output_key}` no prompt, desative o histórico bruto para evitar pagar duas vezes pelos mesmos tokens de entrada.
- [ ] **Ativar `ContextCacheConfig` para instruções e skills extensos:** Quando os agentes compartilham manuais ou definições de ferramentas acima de `1.024` tokens, habilite o cache explícito no objeto `App` para obter até 90% de desconto nos tokens cacheados.

---

## 📚 Documentação Complementar e Infraestrutura no Repositório

* [`mcp_server_gcs/README.md`](mcp_server_gcs/README.md): **Código-fonte completo e Terraform do Servidor MCP de Google Cloud Storage** (`src/main.py` em Starlette/Uvicorn com suporte a SSE e Streamable HTTP JSON-RPC 2.0, `Dockerfile`, `main.tf` com Scale-to-Zero no Cloud Run e registro no Google Cloud Agent Registry).
* [`skills/screenplay-writer/`](skills/screenplay-writer): Pacote completo do skill de roteiro cinematográfico (referências de formato Fountain, estrutura dramática e templates).
* [`docs/MISSAO_ESPECIALISTA_ARQUITETO_DRAMATICO_POR.md`](docs/MISSAO_ESPECIALISTA_ARQUITETO_DRAMATICO_POR.md): Guia de engenharia de prompt e avaliação *pairwise* para o especialista dramático.
* [`docs/dynamic_scheduler_infographic.html`](docs/dynamic_scheduler_infographic.html): Infográfico interativo explicando o funcionamento interno do `DynamicNodeScheduler` e da execução de grafos no ADK.
