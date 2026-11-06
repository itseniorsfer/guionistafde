terraform {
  required_version = ">= 1.3.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.0.0"
    }
    null = {
      source  = "hashicorp/null"
      version = ">= 3.0.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.0.0"
    }
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  zone                  = var.zone
  user_project_override = true
  billing_project       = var.project_id
}

# Sufixo aleatório para garantir nome globalmente único para o bucket GCS
resource "random_id" "bucket_suffix" {
  byte_length = 4
}

# 1. Bucket GCS para armazenar os roteiros (Datastore MCP)
resource "google_storage_bucket" "mcp_bucket" {
  name                        = "${var.project_id}-mcp-datastore-${random_id.bucket_suffix.hex}"
  location                    = var.region
  force_destroy               = true
  uniform_bucket_level_access = true

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 30
    }
  }
}

# 2. Service Account dedicada para o serviço Cloud Run
resource "google_service_account" "mcp_sa" {
  account_id   = "mcp-server-sa"
  display_name = "Service Account for Custom GCS MCP Server"
}

# 3. Permissão IAM de menor privilégio: Object Admin apenas sobre o bucket do MCP
resource "google_storage_bucket_iam_member" "mcp_sa_storage_admin" {
  bucket = google_storage_bucket.mcp_bucket.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.mcp_sa.email}"
}

# 4. Repositório Docker no Artifact Registry
resource "google_artifact_registry_repository" "mcp_repo" {
  location      = var.region
  repository_id = "mcp-server-repo"
  description   = "Repositório Docker para a imagem do servidor MCP de GCS"
  format        = "DOCKER"
}

# 5. Compilação da imagem via Cloud Build
resource "null_resource" "docker_build" {
  triggers = {
    main_sha = filesha1("${path.module}/src/main.py")
    req_sha  = filesha1("${path.module}/src/requirements.txt")
    dock_sha = filesha1("${path.module}/src/Dockerfile")
  }

  provisioner "local-exec" {
    command = "gcloud builds submit --project=${var.project_id} --tag=${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.mcp_repo.repository_id}/gcs-mcp-server:latest ${path.module}/src"
  }

  depends_on = [google_artifact_registry_repository.mcp_repo]
}

# 6. Serviço Cloud Run v2 Serverless (Scale-to-Zero: min_instance_count = 0)
resource "google_cloud_run_v2_service" "mcp_service" {
  name     = "gcs-mcp-server"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.mcp_sa.email
    containers {
      image = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.mcp_repo.repository_id}/gcs-mcp-server:latest"

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      env {
        name  = "GCS_BUCKET_NAME"
        value = google_storage_bucket.mcp_bucket.name
      }

      env {
        name  = "API_KEY"
        value = var.api_key
      }

      env {
        name  = "CODE_VERSION"
        value = null_resource.docker_build.id
      }

      ports {
        container_port = 8080
      }
    }

    scaling {
      max_instance_count = 3
      min_instance_count = 0
    }
  }

  depends_on = [null_resource.docker_build, google_storage_bucket_iam_member.mcp_sa_storage_admin]
}

# 7. Acesso HTTP ao Cloud Run (protegido no nível da aplicação pelo APIKeyMiddleware)
resource "google_cloud_run_v2_service_iam_member" "mcp_service_public" {
  name     = google_cloud_run_v2_service.mcp_service.name
  location = google_cloud_run_v2_service.mcp_service.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# 8. Registro do Servidor MCP no Google Cloud Agent Registry
resource "google_agent_registry_service" "gcs_mcp_registry" {
  project      = var.project_id
  location     = var.region
  service_id   = "gcs-mcp-server"
  display_name = "GCS Data Store MCP Server"
  description  = "Servidor MCP serverless no Cloud Run para listar, ler e gravar arquivos no bucket GCS"

  interfaces {
    url              = "${google_cloud_run_v2_service.mcp_service.uri}/sse"
    protocol_binding = "JSONRPC"
  }

  mcp_server_spec {
    type = "TOOL_SPEC"
    content = jsonencode({
      tools = [
        {
          name        = "list_files"
          description = "List all files in the Google Cloud Storage bucket datastore."
          inputSchema = {
            type       = "object"
            properties = {}
          }
        },
        {
          name        = "read_file"
          description = "Read and return the text content of a specific file in the Google Cloud Storage bucket datastore."
          inputSchema = {
            type = "object"
            properties = {
              filename = {
                type        = "string"
                description = "The name of the file to read."
              }
            }
            required = ["filename"]
          }
        },
        {
          name        = "write_file"
          description = "Write or update the text content of a file in the Google Cloud Storage bucket datastore."
          inputSchema = {
            type = "object"
            properties = {
              filename = {
                type        = "string"
                description = "The name of the file to save/update."
              }
              content = {
                type        = "string"
                description = "The text content of the file."
              }
            }
            required = ["filename", "content"]
          }
        }
      ]
    })
  }

  depends_on = [google_cloud_run_v2_service.mcp_service]
}

