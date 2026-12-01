resource "kubernetes_namespace" "online_boutique" {
  metadata {
    name = var.target_namespace
    labels = {
      name        = var.target_namespace
      environment = "chaos-target"
    }
    annotations = {
      # Required by Chaos Mesh controllerManager.enableFilterNamespace=true
      "chaos-mesh.org/inject" = "enabled"
    }
  }
}

resource "kubernetes_namespace" "monitoring" {
  metadata {
    name = var.monitoring_namespace
    labels = {
      name        = var.monitoring_namespace
      environment = "observability"
    }
  }
}

resource "kubernetes_namespace" "chaos_mesh" {
  metadata {
    name = var.chaos_namespace
    labels = {
      name        = var.chaos_namespace
      environment = "control-plane"
    }
  }
}

resource "helm_release" "chaos_mesh" {
  name       = "chaos-mesh"
  repository = "https://charts.chaos-mesh.org"
  chart      = "chaos-mesh"
  version    = var.chaos_mesh_version
  namespace  = kubernetes_namespace.chaos_mesh.metadata[0].name
  wait       = true
  timeout    = 300

  values = [
    file("${path.module}/../helm/chaos-mesh-values.yaml")
  ]
}
