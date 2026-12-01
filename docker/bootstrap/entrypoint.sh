#!/usr/bin/env bash
set -euo pipefail

rm -f /tmp/platform.ready

CLUSTER_NAME="${CLUSTER_NAME:-chaos-platform}"
K8S_NODE_IMAGE="${K8S_NODE_IMAGE:-kindest/node:v1.31.0}"
CHAOS_MESH_VERSION="${CHAOS_MESH_VERSION:-2.8.9}"
TARGET_NAMESPACE="${TARGET_NAMESPACE:-online-boutique}"
MONITORING_NAMESPACE="${MONITORING_NAMESPACE:-monitoring}"
CHAOS_NAMESPACE="${CHAOS_NAMESPACE:-chaos-mesh}"

APP_PORT="${APP_PORT:-8088}"
GRAFANA_PORT="${GRAFANA_PORT:-3030}"
PROMETHEUS_PORT="${PROMETHEUS_PORT:-9090}"
CHAOS_DASHBOARD_PORT="${CHAOS_DASHBOARD_PORT:-2333}"

echo "======================================================================"
echo " Chaos Engineering Platform (Kubernetes + Chaos Mesh + Observability)"
echo "======================================================================"

# 1. Create Kind cluster if it does not already exist
if ! kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  echo "[1/7] Creating Kind cluster '${CLUSTER_NAME}' (1 control-plane + 2 workers)..."
  cat > /tmp/kind-config.yaml <<EOF
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: ${CLUSTER_NAME}
nodes:
  - role: control-plane
    extraPortMappings:
      - containerPort: 30080
        hostPort: ${APP_PORT}
        protocol: TCP
      - containerPort: 30090
        hostPort: ${PROMETHEUS_PORT}
        protocol: TCP
      - containerPort: 30300
        hostPort: ${GRAFANA_PORT}
        protocol: TCP
      - containerPort: 30233
        hostPort: ${CHAOS_DASHBOARD_PORT}
        protocol: TCP
  - role: worker
  - role: worker
EOF
  kind create cluster --name "${CLUSTER_NAME}" --image "${K8S_NODE_IMAGE}" --config /tmp/kind-config.yaml
else
  echo "[1/7] Kind cluster '${CLUSTER_NAME}' already exists."
fi

# Ensure this container is attached to the 'kind' bridge network for internal kubeconfig access
docker network connect kind "$(hostname)" 2>/dev/null || true
export KUBECONFIG="/tmp/kubeconfig-internal"
kind get kubeconfig --internal --name "${CLUSTER_NAME}" > "${KUBECONFIG}"

echo "[2/7] Waiting for Kubernetes nodes to be Ready..."
kubectl wait --for=condition=Ready nodes --all --timeout=180s

# 2. Build and load Online Boutique microservice images into Kind
echo "[3/7] Building and loading Online Boutique images into Kind..."
SERVICES=("frontend" "product-catalog" "cart-service" "order-service" "load-generator")
for svc in "${SERVICES[@]}"; do
  docker build -t "online-boutique/${svc}:v1" \
    --build-arg "SERVICE_DIR=${svc}" \
    -f /workspace/apps/online-boutique/Dockerfile \
    /workspace/apps/online-boutique
  kind load docker-image "online-boutique/${svc}:v1" --name "${CLUSTER_NAME}"
done

# 3. Apply namespaces (blast-radius isolation via chaos-mesh.org/inject=enabled)
echo "[4/7] Applying namespaces and blast-radius policies..."
kubectl apply -f /workspace/k8s/namespaces/namespaces.yaml

# 4. Install or upgrade Chaos Mesh via Helm
echo "[5/7] Installing Chaos Mesh v${CHAOS_MESH_VERSION} + Dashboard..."
helm repo add chaos-mesh https://charts.chaos-mesh.org >/dev/null 2>&1 || true
helm repo update >/dev/null
helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh \
  --namespace "${CHAOS_NAMESPACE}" \
  --version "${CHAOS_MESH_VERSION}" \
  -f /workspace/infrastructure/helm/chaos-mesh-values.yaml \
  --wait --timeout 5m

kubectl rollout status deployment/chaos-controller-manager -n "${CHAOS_NAMESPACE}" --timeout=180s
kubectl rollout status deployment/chaos-dashboard -n "${CHAOS_NAMESPACE}" --timeout=180s
kubectl rollout status daemonset/chaos-daemon -n "${CHAOS_NAMESPACE}" --timeout=180s

# 5. Deploy Monitoring Stack (Prometheus + kube-state-metrics + Grafana)
echo "[6/7] Deploying Monitoring Stack (Prometheus, kube-state-metrics, Grafana)..."
kubectl apply -f /workspace/k8s/monitoring/kube-state-metrics.yaml
kubectl apply -f /workspace/k8s/monitoring/prometheus.yaml
kubectl apply -f /workspace/k8s/monitoring/grafana-dashboard-configmap.yaml
kubectl apply -f /workspace/k8s/monitoring/grafana.yaml

kubectl rollout status deployment/kube-state-metrics -n "${MONITORING_NAMESPACE}" --timeout=180s
kubectl rollout status deployment/prometheus -n "${MONITORING_NAMESPACE}" --timeout=180s
kubectl rollout status deployment/grafana -n "${MONITORING_NAMESPACE}" --timeout=180s

# 6. Deploy Sample Microservices Application + StatusCheck + Schedule
echo "[7/7] Deploying Online Boutique application and Chaos automation..."
kubectl apply -f /workspace/k8s/app/online-boutique.yaml
for dep in redis-cart product-catalog cart-service order-service frontend load-generator; do
  kubectl rollout status "deployment/${dep}" -n "${TARGET_NAMESPACE}" --timeout=180s
done

kubectl apply -f /workspace/chaos/checks/preflight-statuscheck.yaml
kubectl apply -f /workspace/chaos/schedules/nightly-chaos-schedule.yaml

# Run pre-flight steady-state verification
echo "Running Pre-Flight Steady-State Check..."
bash /workspace/scripts/preflight-check.sh

touch /tmp/platform.ready
echo "======================================================================"
echo " PLATFORM READY!"
echo "   Online Boutique App : http://localhost:${APP_PORT}"
echo "   Grafana Dashboard   : http://localhost:${GRAFANA_PORT} (admin / ${GRAFANA_ADMIN_PASSWORD:-chaosadmin})"
echo "   Prometheus UI       : http://localhost:${PROMETHEUS_PORT}"
echo "   Chaos Mesh Dashboard: http://localhost:${CHAOS_DASHBOARD_PORT}"
echo "======================================================================"

# Keep container running for health checks & exec commands
exec tail -f /dev/null
