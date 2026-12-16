#!/usr/bin/env python3
"""Script automatizado para implantar o Servidor MCP de Cloud Storage no Cloud Run e registrá-lo no Agent Registry / Gemini Enterprise."""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "seu-projeto-gcp")
REGION = os.environ.get("GOOGLE_CLOUD_REGION", "us-central1")
COLLECTION_ID = os.environ.get("MCP_COLLECTION_ID", "seu-mcp-connector-id")
COLLECTION_DISPLAY_NAME = os.environ.get(
    "MCP_COLLECTION_DISPLAY_NAME", "GCS Screenplay MCP Collection"
)


def run_command(command, shell=False):
    print(f"Running: {' '.join(command) if isinstance(command, list) else command}")
    result = subprocess.run(
        command,
        shell=shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        print(f"Error: {result.stderr}")
        sys.exit(result.returncode)
    return result.stdout.strip()


def main():
    if PROJECT_ID == "seu-projeto-gcp":
        print(
            "ERRO: Defina a variável GOOGLE_CLOUD_PROJECT com o ID do seu projeto GCP antes de executar."
        )
        print("Exemplo: GOOGLE_CLOUD_PROJECT=meu-projeto python3 deploy.py")
        sys.exit(1)

    print(f"=== INICIANDO DEPLOY DO SERVIDOR MCP NO PROJETO: {PROJECT_ID} ===")

    # 1. Initialize Terraform
    print("\n[1/6] Inicializando Terraform...")
    run_command(["terraform", "init"])

    # 2. Apply Terraform Configuration
    print("\n[2/6] Provisionando infraestrutura (Bucket GCS + Cloud Run) via Terraform...")
    run_command(
        ["terraform", "apply", f"-var=project_id={PROJECT_ID}", "-auto-approve"]
    )

    # 3. Get Terraform Outputs
    print("\n[3/6] Obtendo endpoints gerados...")
    outputs_raw = run_command(["terraform", "output", "-json"])
    outputs = json.loads(outputs_raw)

    mcp_url = outputs["mcp_server_url"]["value"]
    api_key = outputs["api_key"]["value"]
    bucket_name = outputs["gcs_bucket_name"]["value"]

    print(f" -> MCP SSE URL: {mcp_url}")
    print(f" -> Bucket GCS:  {bucket_name}")

    # 4. Enable Agent Registry & Org Policy APIs
    print("\n[4/6] Habilitando APIs do Agent Registry e Org Policy...")
    run_command(
        [
            "gcloud",
            "services",
            "enable",
            "agentregistry.googleapis.com",
            "orgpolicy.googleapis.com",
            f"--project={PROJECT_ID}",
        ]
    )

    project_number = run_command(
        [
            "gcloud",
            "projects",
            "describe",
            PROJECT_ID,
            "--format=value(projectNumber)",
        ]
    )

    policy_yaml = (
        f"name: projects/{project_number}/policies/discoveryengine.managed.disableCustomMcpServerConnector\n"
        "spec:\n"
        "  rules:\n"
        "  - enforce: false\n"
    )
    with open("policy_temp.yaml", "w", encoding="utf-8") as f:
        f.write(policy_yaml)

    run_command(["gcloud", "org-policies", "set-policy", "policy_temp.yaml"])
    run_command(["rm", "policy_temp.yaml"])

    print(" -> Org Policy atualizada para permitir conectores Custom MCP.")
    time.sleep(10)

    # 5. Register Custom MCP Server in Google Cloud Agent Registry
    print("\n[5/6] Registrando o Servidor MCP no Google Cloud Agent Registry...")
    access_token = run_command(["gcloud", "auth", "print-access-token"])
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Goog-User-Project": PROJECT_ID,
        "Content-Type": "application/json",
    }
    ar_url = f"https://agentregistry.googleapis.com/v1alpha/projects/{PROJECT_ID}/locations/{REGION}/services?serviceId=gcs-mcp-server"
    ar_payload = {
        "displayName": "GCS Data Store MCP Server",
        "description": "Servidor MCP serverless no Cloud Run para listar, ler e gravar arquivos no bucket GCS",
        "interfaces": [{"url": mcp_url, "protocolBinding": "JSONRPC"}],
        "mcpServerSpec": {
            "type": "TOOL_SPEC",
            "content": {
                "tools": [
                    {
                        "name": "list_files",
                        "description": "List all files in the Google Cloud Storage bucket datastore.",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                    {
                        "name": "read_file",
                        "description": "Read and return the text content of a specific file in the Google Cloud Storage bucket datastore.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "filename": {
                                    "type": "string",
                                    "description": "The name of the file to read.",
                                }
                            },
                            "required": ["filename"],
                        },
                    },
                    {
                        "name": "write_file",
                        "description": "Write or update the text content of a file in the Google Cloud Storage bucket datastore.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "filename": {
                                    "type": "string",
                                    "description": "The name of the file to save/update.",
                                },
                                "content": {
                                    "type": "string",
                                    "description": "The text content of the file.",
                                },
                            },
                            "required": ["filename", "content"],
                        },
                    },
                ]
            },
        },
    }
    try:
        req_ar = urllib.request.Request(
            ar_url,
            data=json.dumps(ar_payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req_ar) as resp_ar:
            print(
                " -> Registrado no Agent Registry:",
                json.loads(resp_ar.read().decode()).get("name"),
            )
    except urllib.error.HTTPError as e:
        print(f" -> Nota do Agent Registry ({e.code}): {e.read().decode()}")

    # 6. Register Custom MCP Server in Discovery Engine (Gemini Enterprise)
    print("\n[6/6] Registrando o Data Connector MCP no Discovery Engine...")
    url = f"https://discoveryengine.googleapis.com/v1alpha/projects/{PROJECT_ID}/locations/global:setUpDataConnector"
    payload = {
        "collectionId": COLLECTION_ID,
        "collectionDisplayName": COLLECTION_DISPLAY_NAME,
        "dataConnector": {
            "connectorType": "REMOTE_MCP",
            "refreshInterval": "86400s",
            "dataSource": "custom_mcp",
            "params": {"oauth_access_token": api_key},
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as response:
            res_data = json.loads(response.read().decode())
            print("\nResposta do registro:")
            print(json.dumps(res_data, indent=2))
    except urllib.error.HTTPError as e:
        print(f"\nAviso ao registrar Data Connector ({e.code}): {e.read().decode()}")

    print("\n=== DEPLOY CONCLUÍDO ===")
    print(f"Adicione no arquivo .env do seu agente:\nMCP_INSTANCE_URL={mcp_url}\nMCP_COLLECTION_ID={COLLECTION_ID}")


if __name__ == "__main__":
    main()

