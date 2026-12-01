output "target_namespace" {
  description = "Target microservices namespace with Chaos Mesh injection enabled"
  value       = kubernetes_namespace.online_boutique.metadata[0].name
}

output "monitoring_namespace" {
  description = "Protected monitoring namespace"
  value       = kubernetes_namespace.monitoring.metadata[0].name
}

output "chaos_mesh_release_status" {
  description = "Helm release status for Chaos Mesh"
  value       = helm_release.chaos_mesh.status
}
