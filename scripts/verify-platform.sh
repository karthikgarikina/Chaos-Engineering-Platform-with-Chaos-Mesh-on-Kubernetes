#!/usr/bin/env bash
set -euo pipefail

KUBECONFIG_ARG=""
if [[ -f /tmp/kubeconfig-internal ]]; then
  KUBECONFIG_ARG="--kubeconfig=/tmp/kubeconfig-internal"
fi

TARGET_NS="${TARGET_NAMESPACE:-online-boutique}"
MON_NS="${MONITORING_NAMESPACE:-monitoring}"
CHAOS_NS="${CHAOS_NAMESPACE:-chaos-mesh}"

echo "======================================================================"
echo " Chaos Engineering Platform — Full Verification Suite"
echo "======================================================================"

echo "[1/6] Checking Kubernetes cluster nodes..."
kubectl ${KUBECONFIG_ARG} get nodes -o wide

echo "[2/6] Checking Chaos Mesh CRDs and Dashboard..."
for crd in podchaos.chaos-mesh.org networkchaos.chaos-mesh.org iochaos.chaos-mesh.org stresschaos.chaos-mesh.org httpchaos.chaos-mesh.org workflows.chaos-mesh.org schedules.chaos-mesh.org statuschecks.chaos-mesh.org; do
  kubectl ${KUBECONFIG_ARG} get crd "${crd}" >/dev/null
  echo "  CRD present: ${crd}"
done

kubectl ${KUBECONFIG_ARG} exec -n "${TARGET_NS}" deploy/load-generator -- python3 -c "
import urllib.request
r = urllib.request.urlopen('http://chaos-dashboard.${CHAOS_NS}.svc.cluster.local:2333/api/common/config', timeout=5)
assert r.status == 200
print('  Chaos Mesh Dashboard API HTTP 200 OK')
"

echo "[3/6] Verifying Prometheus scrape targets (Application + Chaos Mesh)..."
kubectl ${KUBECONFIG_ARG} exec -n "${TARGET_NS}" deploy/load-generator -- python3 -c "
import urllib.request, json
r = urllib.request.urlopen('http://prometheus.${MON_NS}.svc.cluster.local:9090/api/v1/targets', timeout=5)
data = json.loads(r.read().decode())['data']['activeTargets']
jobs = {}
for t in data:
    j = t['labels'].get('job', 'unknown')
    jobs.setdefault(j, []).append(t['health'])
for required in ['online-boutique-pods', 'chaos-mesh-controller', 'chaos-mesh-daemon', 'chaos-mesh-dashboard', 'kube-state-metrics']:
    statuses = jobs.get(required, [])
    assert 'up' in statuses, f'Job {required} has no UP targets: {statuses}'
    print(f'  Prometheus target UP: {required} ({statuses.count(\"up\")}/{len(statuses)})')
"

echo "[4/6] Verifying Grafana health and provisioned SLI dashboard..."
kubectl ${KUBECONFIG_ARG} exec -n "${TARGET_NS}" deploy/load-generator -- python3 -c "
import urllib.request, json
r1 = urllib.request.urlopen('http://grafana.${MON_NS}.svc.cluster.local:3000/api/health', timeout=5)
assert r1.status == 200
r2 = urllib.request.urlopen('http://grafana.${MON_NS}.svc.cluster.local:3000/api/dashboards/uid/chaos-online-boutique', timeout=5)
dash = json.loads(r2.read().decode())
assert dash['dashboard']['uid'] == 'chaos-online-boutique'
print('  Grafana Dashboard provisioned:', dash['dashboard']['title'])
"

echo "[5/6] Verifying Blast Radius Safety Controls..."
INJECT_TARGET=$(kubectl ${KUBECONFIG_ARG} get ns "${TARGET_NS}" -o jsonpath='{.metadata.annotations.chaos-mesh\.org/inject}')
INJECT_MON=$(kubectl ${KUBECONFIG_ARG} get ns "${MON_NS}" -o jsonpath='{.metadata.annotations.chaos-mesh\.org/inject}')
INJECT_KUBE=$(kubectl ${KUBECONFIG_ARG} get ns kube-system -o jsonpath='{.metadata.annotations.chaos-mesh\.org/inject}')
[[ "${INJECT_TARGET}" == "enabled" ]]
[[ -z "${INJECT_MON}" ]]
[[ -z "${INJECT_KUBE}" ]]
echo "  OK: Only '${TARGET_NS}' has chaos-mesh.org/inject=enabled; '${MON_NS}' and 'kube-system' are protected."

PROM_POD_BEFORE=$(kubectl ${KUBECONFIG_ARG} get pods -n "${MON_NS}" -l app=prometheus -o jsonpath='{.items[0].metadata.name}')
kubectl ${KUBECONFIG_ARG} apply -f /workspace/chaos/safety/blast-radius-guard-test.yaml
sleep 6
PROM_POD_AFTER=$(kubectl ${KUBECONFIG_ARG} get pods -n "${MON_NS}" -l app=prometheus -o jsonpath='{.items[0].metadata.name}')
[[ "${PROM_POD_BEFORE}" == "${PROM_POD_AFTER}" ]]
echo "  OK: Negative blast-radius guard verified — Prometheus pod '${PROM_POD_AFTER}' remained unaffected."
kubectl ${KUBECONFIG_ARG} delete -f /workspace/chaos/safety/blast-radius-guard-test.yaml --ignore-not-found

echo "[6/6] Executing Pre-Flight Check & Full Chaos Mesh GameDay Workflow..."
bash /workspace/scripts/preflight-check.sh

kubectl ${KUBECONFIG_ARG} delete -f /workspace/chaos/workflows/resilience-gameday-workflow.yaml --ignore-not-found --wait=true >/dev/null 2>&1 || true
kubectl ${KUBECONFIG_ARG} apply -f /workspace/chaos/workflows/resilience-gameday-workflow.yaml

echo "  Waiting for Workflow 'resilience-gameday-workflow' to complete (up to 300s)..."
for i in $(seq 1 60); do
  STATUS=$(kubectl ${KUBECONFIG_ARG} get workflow resilience-gameday-workflow -n "${TARGET_NS}" -o jsonpath='{.status.conditions[?(@.type=="Accomplished")].status}' 2>/dev/null || true)
  NODES_SUMMARY=$(kubectl ${KUBECONFIG_ARG} get workflownode -n "${TARGET_NS}" --no-headers 2>/dev/null | wc -l | tr -d ' ')
  echo "    [${i}x5s] Workflow Accomplished=${STATUS:-Pending}, WorkflowNodes=${NODES_SUMMARY}"
  if [[ "${STATUS}" == "True" ]]; then
    echo "  SUCCESS: Chaos Mesh Workflow 'resilience-gameday-workflow' Accomplished!"
    break
  fi
  if [[ "${i}" -eq 60 ]]; then
    echo "ERROR: Workflow did not complete in 300s!"
    kubectl ${KUBECONFIG_ARG} describe workflow resilience-gameday-workflow -n "${TARGET_NS}"
    exit 1
  fi
  sleep 5
done

echo "  Workflow nodes summary:"
kubectl ${KUBECONFIG_ARG} get workflownode -n "${TARGET_NS}"

echo "  Running Post-Workflow Steady-State Check..."
bash /workspace/scripts/preflight-check.sh

echo "======================================================================"
echo " ALL VERIFICATION CHECKS PASSED (100%)"
echo "======================================================================"
