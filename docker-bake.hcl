variable "APP_VERSION" {
  default = "dev"
}

variable "GIT_SHA" {
  default = "unknown"
}

variable "IMAGE_REGISTRY" {
  default = "conesharedev"
}

variable "IMAGE_TAG" {
  default = "latest"
}

group "default" {
  targets = ["coneshare", "mcp"]
}

group "publish" {
  targets = ["coneshare", "mcp"]
}

target "core" {
  context    = "./core"
  dockerfile = "Dockerfile"
  tags       = ["coneshare-core:latest"]
}

target "frontend" {
  context    = "./frontend"
  dockerfile = "Dockerfile"
  args = {
    VITE_APP_VERSION = APP_VERSION
    VITE_GIT_SHA     = GIT_SHA
  }
  tags = ["coneshare-frontend:latest"]
}

target "coneshare" {
  context    = "./backend"
  dockerfile = "Dockerfile"
  contexts = {
    "coneshare-core:latest"     = "target:core"
    "coneshare-frontend:latest" = "target:frontend"
  }
  tags      = ["${IMAGE_REGISTRY}/coneshare:${IMAGE_TAG}"]
  platforms = ["linux/amd64", "linux/arm64"]
  attest = [
    "type=provenance,disabled=true",
    "type=sbom,disabled=true",
  ]
}

target "mcp" {
  context    = "./mcp-server"
  dockerfile = "Dockerfile"
  tags       = ["${IMAGE_REGISTRY}/coneshare-mcp:${IMAGE_TAG}"]
  platforms  = ["linux/amd64", "linux/arm64"]
  attest = [
    "type=provenance,disabled=true",
    "type=sbom,disabled=true",
  ]
}
