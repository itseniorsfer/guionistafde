#!/bin/bash
set -e

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-seu-projeto-gcp}"
LOCATION="${GOOGLE_CLOUD_REGION:-us-central1}"
SERVICE_ID="gcs-mcp-server"
COLLECTION_ID="${MCP_COLLECTION_ID:-seu-mcp-connector-id}"
COLLECTION_DISPLAY_NAME="GCS Screenplay MCP Collection"
MCP_TOKEN="${MCP_API_KEY:-seu-token-secreto-mcp}"

if [ "$PROJECT_ID" = "seu-projeto-gcp" ]; then
  echo "Erro: Defina GOOGLE_CLOUD_PROJECT antes de executar."
  exit 1
fi

echo "Obtendo access token do gcloud..."
ACCESS_TOKEN=$(gcloud auth print-access-token)

echo "Habilitando API do Google Cloud Agent Registry..."
gcloud services enable agentregistry.googleapis.com --project="$PROJECT_ID"

MCP_URL=$(gcloud run services describe "$SERVICE_ID" --project="$PROJECT_ID" --region="$LOCATION" --format='value(status.url)')
MCP_SSE_URL="${MCP_URL}/sse"
echo "Endpoint Cloud Run MCP descoberto: $MCP_SSE_URL"

echo "1/2 Registrando o Servidor MCP no Google Cloud Agent Registry..."
curl -s -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "X-Goog-User-Project: $PROJECT_ID" \
  -H "Content-Type: application/json" \
  -d "{
    \"displayName\": \"GCS Data Store MCP Server\",
    \"description\": \"Servidor MCP serverless no Cloud Run para listar, ler e gravar arquivos no bucket GCS\",
    \"interfaces\": [
      {
        \"url\": \"$MCP_SSE_URL\",
        \"protocolBinding\": \"JSONRPC\"
      }
    ],
    \"mcpServerSpec\": {
      \"type\": \"TOOL_SPEC\",
      \"content\": {
        \"tools\": [
          {
            \"name\": \"list_files\",
            \"description\": \"List all files in the Google Cloud Storage bucket datastore.\",
            \"inputSchema\": {\"type\": \"object\", \"properties\": {}}
          },
          {
            \"name\": \"read_file\",
            \"description\": \"Read and return the text content of a specific file in the Google Cloud Storage bucket datastore.\",
            \"inputSchema\": {
              \"type\": \"object\",
              \"properties\": {\"filename\": {\"type\": \"string\", \"description\": \"The name of the file to read.\"}},
              \"required\": [\"filename\"]
            }
          },
          {
            \"name\": \"write_file\",
            \"description\": \"Write or update the text content of a file in the Google Cloud Storage bucket datastore.\",
            \"inputSchema\": {
              \"type\": \"object\",
              \"properties\": {
                \"filename\": {\"type\": \"string\", \"description\": \"The name of the file to save/update.\"},
                \"content\": {\"type\": \"string\", \"description\": \"The text content of the file.\"}
              },
              \"required\": [\"filename\", \"content\"]
            }
          }
        ]
      }
    }
  }" \
  "https://agentregistry.googleapis.com/v1alpha/projects/$PROJECT_ID/locations/$LOCATION/services?serviceId=$SERVICE_ID"
echo ""

echo "2/2 Registrando o Custom MCP Data Connector no Discovery Engine..."
curl -s -X POST \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "X-Goog-User-Project: $PROJECT_ID" \
  -H "Content-Type: application/json" \
  -d "{
    \"collectionId\": \"$COLLECTION_ID\",
    \"collectionDisplayName\": \"$COLLECTION_DISPLAY_NAME\",
    \"dataConnector\": {
      \"connectorType\": \"REMOTE_MCP\",
      \"refreshInterval\": \"86400s\",
      \"dataSource\": \"custom_mcp\",
      \"params\": {
        \"oauth_access_token\": \"$MCP_TOKEN\"
      }
    }
  }" \
  "https://discoveryengine.googleapis.com/v1alpha/projects/$PROJECT_ID/locations/global:setUpDataConnector"

echo -e "\n\nRegistro enviado com sucesso!"

