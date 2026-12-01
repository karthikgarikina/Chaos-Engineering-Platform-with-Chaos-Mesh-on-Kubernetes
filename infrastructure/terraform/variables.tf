variable "kubeconfig_path" {
  description = "Path to kubeconfig file"
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "Kubernetes context name for the target cluster"
  type        = string
  default     = "kind-chaos-platform"
}

variable "chaos_mesh_version" {
  description = "Chaos Mesh Helm chart version"
  type        = string
  default     = "2.8.9"
}

variable "target_namespace" {
  description = "Namespace for target microservices (blast-radius opt-in)"
  type        = string
  default     = "online-boutique"
}

variable "monitoring_namespace" {
  description = "Namespace for Prometheus and Grafana (blast-radius protected)"
  type        = string
  default     = "monitoring"
}

variable "chaos_namespace" {
  description = "Namespace for Chaos Mesh control plane"
  type        = string
  default     = "chaos-mesh"
}
