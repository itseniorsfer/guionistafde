variable "project_id" {
  type        = string
  description = "O ID do seu Projeto GCP onde o servidor MCP e o bucket serão criados"
  default     = "seu-projeto-gcp"
}

variable "region" {
  type        = string
  description = "A região do GCP para o Cloud Run e o Bucket GCS"
  default     = "us-central1"
}

variable "zone" {
  type        = string
  description = "A zona do GCP para os recursos"
  default     = "us-central1-a"
}

variable "api_key" {
  type        = string
  description = "Token de autenticação para proteger o servidor MCP (enviado em X-API-Key ou Authorization)"
  default     = "seu-token-secreto-mcp"
}

