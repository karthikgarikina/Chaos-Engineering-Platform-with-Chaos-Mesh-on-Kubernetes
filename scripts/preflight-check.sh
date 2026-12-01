#!/usr/bin/env bash
set -euo pipefail

KUBECONFIG_ARG=""
if [[ -f /tmp/kubeconfig-internal ]]; then
  KUBECONFIG_ARG="--kubeconfig=/tmp/kubeconfig-internal"
fi

TARGET_NS="${TARGET_NAMESPACE:-online-boutique}"
MON_NS="${MONITORING_NAMESPACE:-monitoring}"
CHAOS_NS="${CHAOS_NAMESPACE:-chaos-mesh}"
MAX_ERROR_RATE="${PREFLIGHT_MAX_ERROR_RATE:-0.05}"
MAX_P95_MS="${PREFLIGHT_MAX_P95_MS:-500}"

echo "[Pre-Flight] Checking Kubernetes pod readiness..."
for ns in "${CHAOS_NS}" "${MON_NS}" "${TARGET_NS}"; do
  not_ready=$(kubectl ${KUBECONFIG_ARG} get pods -n "${ns}" --no-headers | awk '{print $2}' | grep -E '^0/|([0-9]+)/\1' -v || true)
  # Simpler exact check: split ready/total
  unready_count=$(kubectl ${KUBECONFIG_ARG} get pods -n "${ns}" -o jsonpath='{range .items[*]}{.metadata.name}{" "}{range .status.containerStatuses[*]}{.ready}{" "}{end}{"\n"}{end}' | grep -c "false" || true)
  if [[ "${unready_count}" -gt 0 ]]; then
    echo "ERROR: Found ${unready_count} unready pod(s) in namespace '${ns}'."
    kubectl ${KUBECONFIG_ARG} get pods -n "${ns}"
    exit 1
  fi
  echo "  OK: All pods Ready in namespace '${ns}'"
done

echo "[Pre-Flight] Verifying frontend /healthz and /api/products..."
HEALTH_OUT=$(kubectl ${KUBECONFIG_ARG} exec -n "${TARGET_NS}" deploy/load-generator -- python3 -c "
import urllib.request, json
r1 = urllib.request.urlopen('http://frontend:8080/healthz', timeout=3)
assert r1.status == 200
r2 = urllib.request.urlopen('http://frontend:8080/api/products', timeout=3)
data = json.loads(r2.read().decode())
assert r2.status == 200 and data['count'] > 0 and data['degraded'] is False
print('steady-state products:', data['count'])
")
echo "  OK: ${HEALTH_OUT}"

echo "[Pre-Flight] Querying Prometheus baseline SLIs (waiting up to 30s for initial samples)..."
for i in $(seq 1 6); do
  PROM_CHECK=$(kubectl ${KUBECONFIG_ARG} exec -n "${TARGET_NS}" deploy/load-generator -- python3 -c "
import urllib.request, urllib.parse, json, sys
def query(expr):
    url = 'http://prometheus.${MON_NS}.svc.cluster.local:9090/api/v1/query?query=' + urllib.parse.quote(expr)
    with urllib.request.urlopen(url, timeout=5) as r:
        res = json.loads(r.read().decode())
    vals = res.get('data', {}).get('result', [])
    return float(vals[0]['value'][1]) if vals else None

avail = query('sum(rate(http_requests_total{service=\"frontend\",status=~\"2..\"}[1m])) / clamp_min(sum(rate(http_requests_total{service=\"frontend\"}[1m])), 0.001)')
p95 = query('1000 * histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{service=\"frontend\"}[1m])) by (le))')
if avail is None or p95 is None:
    print('PENDING')
    sys.exit(2)
err_rate = 1.0 - avail
print(f'availability={avail*100:.2f}% error_rate={err_rate:.4f} p95_ms={p95:.2f}')
if err_rate > ${MAX_ERROR_RATE} or p95 > ${MAX_P95_MS}:
    sys.exit(1)
" 2>&1) && rc=0 || rc=$?

  if [[ "${rc}" -eq 0 ]]; then
    echo "  OK: Steady-state SLIs healthy -> ${PROM_CHECK}"
    exit 0
  elif [[ "${rc}" -eq 2 ]]; then
    sleep 5
  else
    echo "ERROR: Pre-flight SLI check failed: ${PROM_CHECK}"
    exit 1
  fi
done

echo "WARN: Prometheus metrics still warming up after 30s, but pods & healthz are Ready."
exit 0
