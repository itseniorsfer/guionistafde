#!/usr/bin/env python3
"""Script para remover a infraestrutura do Servidor MCP (Terraform destroy + limpeza do Agent Registry e DataConnector)."""

import os
import subprocess
import urllib.error
import urllib.request

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "seu-projeto-gcp")
REGION = os.environ.get("GOOGLE_CLOUD_REGION", "us-central1")
COLLECTION_ID = os.environ.get("MCP_COLLECTION_ID", "seu-mcp-connector-id")


def run_command(command, shell=False, check=True):
    print(f"Running: {' '.join(command) if isinstance(command, list) else command}")
    result = subprocess.run(
        command,
        shell=shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0 and check:
        print(f"Warning/Error: {result.stderr}")
    return result.stdout.strip()


def main():
    print(f"=== INICIANDO LIMPEZA COMPLETA NO PROJETO: {PROJECT_ID} ===")
    access_token = run_command(["gcloud", "auth", "print-access-token"], check=False)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Goog-User-Project": PROJECT_ID,
    }

    for label, url in [
        (
            "Agent Registry Service",
            f"https://agentregistry.googleapis.com/v1alpha/projects/{PROJECT_ID}/locations/{REGION}/services/gcs-mcp-server",
        ),
        (
            "Discovery Engine DataConnector",
            f"https://discoveryengine.googleapis.com/v1alpha/projects/{PROJECT_ID}/locations/global/collections/{COLLECTION_ID}/dataConnector/mcp",
        ),
        (
            "Discovery Engine Collection",
            f"https://discoveryengine.googleapis.com/v1alpha/projects/{PROJECT_ID}/locations/global/collections/{COLLECTION_ID}",
        ),
    ]:
        try:
            req = urllib.request.Request(url, headers=headers, method="DELETE")
            with urllib.request.urlopen(req):
                print(f" -> {label} removido.")
        except urllib.error.HTTPError as e:
            print(f" -> Nota ao remover {label}: {e.code} {e.reason}")

    run_command(
        ["terraform", "destroy", f"-var=project_id={PROJECT_ID}", "-auto-approve"]
    )
    print("\n=== LIMPEZA CONCLUÍDA ===")


if __name__ == "__main__":
    main()

