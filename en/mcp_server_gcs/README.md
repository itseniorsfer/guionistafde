# 🗄️ Google Cloud Storage MCP Server (`gcs-mcp-server`)

This directory contains the complete source code, `Dockerfile`, and Infrastructure as Code (**Terraform**) for the **Model Context Protocol (MCP)** server used by the `script_doctor` sub-agent to sequentially number and archive screenplays (`scripts/script_NNN_title.md`) in a **Google Cloud Storage (GCS)** bucket.

---

## 🔍 Technical Analysis of the Server (`src/main.py`)

Built in Python with **Starlette**, **Uvicorn**, the **`mcp` SDK**, and **`google-cloud-storage`**, implementing three production-ready Google Cloud features:

### 1. Hybrid HTTP Transport (`/sse` and `/messages`)
Supports both MCP HTTP transport standards simultaneously on port `8080`:
* **Classic SSE (`GET /sse` + `POST /messages`):** Used by Google ADK's `McpToolset` (`SseConnectionParams`) during interactive agent sessions.
* **Streamable HTTP / Direct JSON-RPC 2.0 (`POST /sse`):** Handles `initialize`, `notifications/initialized`, `tools/list`, and `tools/call` directly — required by the native **`REMOTE_MCP`** connector in **Gemini Enterprise (Discovery Engine DataConnector)**.

### 2. Three Exposed Server Tools vs. Least-Privilege Client Filtering
The server (`src/main.py`) exposes 3 tools on `GCS_BUCKET_NAME`:
1. **`list_files`**: Lists all bucket objects (`blobs`) with their byte sizes.
2. **`read_file`**: Reads text files (UTF-8 with Latin-1 fallback) and extracts text from `.pdf` files in memory via `pypdf.PdfReader`.
3. **`write_file`**: Creates or overwrites a text file in the bucket (`blob.upload_from_string`).

> **🔒 Security in Practice (Client-Side Tool Filtering):**  
> Even though the MCP server exposes `list_files`, `read_file`, and `write_file`, [`../app/agent.py`](../app/agent.py) restricts `script_doctor`'s `McpToolset` with `tool_filter=["list_files", "write_file"]`. This prevents the agent from reading other users' confidential scripts (`read_file` blocked) while allowing it to check the next folio number (`list_files`) and persist the final script (`write_file`).

### 3. Authentication via `APIKeyMiddleware`
All routes (except `/health` and `OPTIONS`) are protected by `APIKeyMiddleware`, accepting:
* `X-API-Key: <API_KEY>` header
* `Authorization: Bearer <token>` header (compatible with OAuth2 `ya29...` tokens generated via `google.auth` in `app/agent.py` or a static key in Gemini Enterprise).

---

## 🚀 Deploy to Your Own GCP Project

### Prerequisites
* Authenticated `gcloud` CLI (`gcloud auth login` and `gcloud auth application-default login`)
* `terraform` (>= 1.3.0) installed

### Option A: Automated Deployment (Terraform + Agent Registry + Discovery Engine)
* **🍎 macOS / 🐧 Linux (Bash / Zsh):**
  ```bash
  cd en/mcp_server_gcs
  export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
  export MCP_COLLECTION_ID="my-mcp-connector"
  python3 deploy.py
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  cd en\mcp_server_gcs
  $env:GOOGLE_CLOUD_PROJECT="your-gcp-project-id"; $env:MCP_COLLECTION_ID="my-mcp-connector"; python deploy.py
  ```
The script will:
1. Create the GCS bucket (`<your-gcp-project-id>-mcp-datastore-<hex>`) with a 30-day lifecycle policy.
2. Create the `mcp-server-sa` Service Account with `roles/storage.objectAdmin` scoped strictly to that bucket.
3. Build the Docker image in **Cloud Build** and push it to **Artifact Registry**.
4. Deploy `gcs-mcp-server` on **Cloud Run v2** with **Scale-to-Zero (`min_instance_count = 0`)** (\$0 when idle).
5. Register the server in **Google Cloud Agent Registry** and **Discovery Engine**.

### Option B: Base Infrastructure Only (Terraform)
```bash
cd en/mcp_server_gcs
terraform init
terraform apply -var="project_id=your-gcp-project-id" -var="api_key=your-secret-token"
```
Copy the `mcp_server_url` output into `.env` at the agent root:
```env
MCP_INSTANCE_URL=https://gcs-mcp-server-xxxxx-uc.a.run.app/sse
```

### Resource Cleanup (`cleanup.py`)
Destroy all created resources to avoid ongoing charges:
* **🍎 macOS / 🐧 Linux (Bash / Zsh):**
  ```bash
  GOOGLE_CLOUD_PROJECT="your-gcp-project-id" python3 cleanup.py
  ```
* **🪟 Windows (PowerShell):**
  ```powershell
  $env:GOOGLE_CLOUD_PROJECT="your-gcp-project-id"; python cleanup.py
  ```
