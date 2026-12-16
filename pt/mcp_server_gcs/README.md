# 🗄️ Servidor MCP de Google Cloud Storage (`gcs-mcp-server`)

Este diretório contém o código-fonte completo, o `Dockerfile` e a infraestrutura como código (**Terraform**) do servidor **Model Context Protocol (MCP)** utilizado pelo sub-agente `script_doctor` para numerar e arquivar sequencialmente os roteiros cinematográficos (`guiones/guion_XXX_titulo.md`) em um bucket do **Google Cloud Storage (GCS)**.

---

## 🔍 Análise Técnica do Servidor (`src/main.py`)

O servidor é construído em Python com **Starlette**, **Uvicorn**, **`mcp` SDK** e **`google-cloud-storage`**, implementando três características essenciais para produção no Google Cloud:

### 1. Transporte Híbrido (`/sse` e `/messages`)
O servidor suporta simultaneamente os dois padrões de transporte HTTP do protocolo MCP na porta `8080`:
* **SSE Clássico (`GET /sse` + `POST /messages`):** Utilizado pelo `McpToolset` (`SseConnectionParams`) do Google ADK durante sessões interativas de agentes.
* **Streamable HTTP / JSON-RPC 2.0 Direto (`POST /sse`):** Responde diretamente aos métodos `initialize`, `notifications/initialized`, `tools/list` e `tools/call`. Esse modo é exigido pelo conector nativo **`REMOTE_MCP`** do **Gemini Enterprise (Discovery Engine DataConnector)**.

### 2. As 3 Ferramentas Expostas pelo Servidor vs. Princípio do Menor Privilégio no Agente
No servidor (`src/main.py`), estão definidas 3 ferramentas sobre o bucket `GCS_BUCKET_NAME`:
1. **`list_files`**: Lista todos os objetos (`blobs`) do bucket com seu tamanho em bytes.
2. **`read_file`**: Lê arquivos de texto (com decodificação UTF-8 e *fallback* para Latin-1) e extrai texto de arquivos `.pdf` em memória via `pypdf.PdfReader`.
3. **`write_file`**: Cria ou sobrescreve um arquivo de texto no bucket (`blob.upload_from_string`).

> **🔒 Segurança na Prática (Client-Side Tool Filtering):**  
> Embora o servidor MCP exponha `list_files`, `read_file` e `write_file`, observe que em [`../app/agent.py`](../app/agent.py) o `McpToolset` do `script_doctor` aplica `tool_filter=["list_files", "write_file"]`. Isso impede que o agente leia roteiros confidenciais de outros usuários (`read_file` bloqueado), permitindo apenas consultar o último número de fólio (`list_files`) e gravar o novo roteiro (`write_file`).

### 3. Autenticação via `APIKeyMiddleware`
Todas as rotas (exceto `/health` e `OPTIONS`) são protegidas pelo `APIKeyMiddleware`, que aceita:
* Cabeçalho `X-API-Key: <API_KEY>`
* Cabeçalho `Authorization: Bearer <token>` (compatível com o token OAuth2 `ya29...` gerado automaticamente pelo `google.auth` no `app/agent.py` ou com a chave estática configurada no conector do Gemini Enterprise).

---

## 🚀 Como Implantar no Seu Próprio Projeto GCP

### Pré-requisitos
* `gcloud` CLI autenticado (`gcloud auth login` e `gcloud auth application-default login`)
* `terraform` (>= 1.3.0) instalado

### Opção A: Deploy Automatizado (Terraform + Agent Registry + Discovery Engine)
* **🍎 macOS / 🐧 Linux (Bash / Zsh):**
  ```bash
  cd pt/mcp_server_gcs
  export GOOGLE_CLOUD_PROJECT="seu-projeto-gcp"
  export MCP_COLLECTION_ID="meu-conector-mcp"
  python3 deploy.py
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  cd pt\mcp_server_gcs
  $env:GOOGLE_CLOUD_PROJECT="seu-projeto-gcp"; $env:MCP_COLLECTION_ID="meu-conector-mcp"; python deploy.py
  ```
O script irá:
1. Criar o bucket GCS (`<seu-projeto-gcp>-mcp-datastore-<hex>`) com ciclo de vida de 30 dias.
2. Criar a *Service Account* `mcp-server-sa` com permissão `roles/storage.objectAdmin` restrita ao bucket.
3. Compilar a imagem Docker no **Cloud Build** e hospedá-la no **Artifact Registry**.
4. Implantar o serviço `gcs-mcp-server` no **Cloud Run v2** com **Scale-to-Zero (`min_instance_count = 0`)** (custo US$ 0 quando ocioso).
5. Registrar o servidor no **Google Cloud Agent Registry** e no **Discovery Engine**.

### Opção B: Apenas Infraestrutura Base (Terraform)
```bash
cd mcp_server_gcs
terraform init
terraform apply -var="project_id=seu-projeto-gcp" -var="api_key=seu-token-secreto"
```
Ao finalizar, copie o `mcp_server_url` retornado pelo Terraform e configure no arquivo `.env` na raiz do agente:
```env
MCP_INSTANCE_URL=https://gcs-mcp-server-xxxxx-uc.a.run.app/sse
```

### Limpeza de Recursos (`cleanup.py`)
Para destruir todos os recursos criados no laboratório e evitar qualquer cobrança:
* **🍎 macOS / 🐧 Linux (Bash / Zsh):**
  ```bash
  GOOGLE_CLOUD_PROJECT="seu-projeto-gcp" python3 cleanup.py
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  $env:GOOGLE_CLOUD_PROJECT="seu-projeto-gcp"; python cleanup.py
  ```

