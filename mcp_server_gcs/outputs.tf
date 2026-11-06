output "mcp_server_url" {
  value       = "${google_cloud_run_v2_service.mcp_service.uri}/sse"
  description = "A URL SSE para registrar no Gemini Enterprise e configurar em MCP_INSTANCE_URL"
}

output "gcs_bucket_name" {
  value       = google_storage_bucket.mcp_bucket.name
  description = "O nome do bucket do Google Cloud Storage que atua como datastore de roteiros"
}

output "api_key" {
  value       = var.api_key
  description = "O token configurado no servidor MCP (X-API-Key)"
  sensitive   = true
}

output "agent_registry_mcp_resource" {
  value       = google_agent_registry_service.gcs_mcp_registry.registry_resource
  description = "O recurso do servidor MCP registrado no Google Cloud Agent Registry"
}

