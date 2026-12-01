# Chaos Engineering Platform with Chaos Mesh on Kubernetes

## Overview

This repository provides a declarative, end-to-end **Chaos Engineering Platform** built on **Kubernetes (Kind)** and **Chaos Mesh**, integrated with **Prometheus**, **Grafana**, and an instrumented **Online Boutique** microservices target application. It demonstrates proactive failure discovery through hypothesis-driven experimentation, strict blast radius isolation, automated pre-flight steady-state checks, multi-stage chaos workflows, scheduled chaos runs, and real-time Golden Signal SLI observability.

### Architecture

```text
+-----------------------------------------------------------------------------+
|  Docker Compose Entrypoint (chaos-platform-runner)                          |
|  - Provisions 3-node Kind K8s cluster (1 control-plane + 2 workers)         |
|  - Builds & loads Online Boutique microservices images                      |
|  - Installs Chaos Mesh v2.8.9 + Dashboard via Helm                          |
|  - Deploys Prometheus, kube-state-metrics & Grafana (pre-provisioned)       |
+-----------------------------------------------------------------------------+
        |
        v
+-----------------------------------------------------------------------------+
|  Kubernetes Cluster (Kind)                                                  |
|                                                                             |
|  [Namespace: online-boutique]  <-- annotation: chaos-mesh.org/inject=enabled|
|    frontend (2x) ---> product-catalog (2x)  [HTTP/1.1 + /metrics]           |
|                  ---> cart-service (1x) ---> redis-cart (1x)                |
|                  ---> order-service (1x) [/var/lib/order-data disk I/O]     |
|    load-generator (1x) [annotation: chaos-mesh.org/pause=true]              |
|                                                                             |
|  [Namespace: chaos-mesh]       <-- Blast-radius protected (no inject label) |
|    chaos-controller-manager (:10080/metrics)                                |
|    chaos-daemon (containerd, :31766/metrics)                                |
|    chaos-dashboard (:2333 UI, :2334/metrics) -> http://localhost:2333       |
|                                                                             |
|  [Namespace: monitoring]       <-- Blast-radius protected (no inject label) |
|    prometheus (:9090) -> scrapes online-boutique + chaos-mesh + cAdvisor    |
|    kube-state-metrics (:8080)                                               |
|    grafana (:3000) -> http://localhost:3030 (4 Golden Signals + Chaos UI)   |
+-----------------------------------------------------------------------------+
```

### Key Capabilities Satisfied

- **Kubernetes + IaC**: 3-node Kind cluster (`infrastructure/kind/cluster-config.yaml`), Chaos Mesh Helm configuration (`infrastructure/helm/chaos-mesh-values.yaml`), Terraform module (`infrastructure/terraform/`), and declarative Kubernetes manifests (`k8s/`).
- **7 Declarative Chaos Experiments across all 5 Categories** (`chaos/experiments/`):
  1. **Pod Chaos**: `pod-kill` (`product-catalog`) and `pod-failure` (`frontend`)
  2. **Network Chaos**: `200ms` latency delay (`frontend -> product-catalog`) and `25%` packet loss (`cart-service -> redis-cart`)
  3. **I/O Chaos**: `250ms` filesystem I/O latency on `order-service` (`/var/lib/order-data/*`)
  4. **Stress Chaos**: CPU saturation (`2` workers, `80%` load) on `product-catalog`
  5. **HTTP Chaos**: HTTP `503` response replacement on `product-catalog` (`GET /products*`)
- **Automation & Safety Controls**:
  - **Chaos Workflow** (`chaos/workflows/resilience-gameday-workflow.yaml`): Chains pre-flight `StatusCheck` -> Pod (`pod-kill`) -> Network (`delay` & `loss`) -> I/O (`latency`) -> Stress (`CPU`) -> post-flight recovery `StatusCheck`.
  - **Scheduled Chaos** (`chaos/schedules/nightly-chaos-schedule.yaml`): Runs nightly at `0 2 * * *` (`Schedule` CRD).
  - **Blast Radius Isolation**: `controllerManager.enableFilterNamespace=true` ensures only `online-boutique` (`chaos-mesh.org/inject: enabled`) can be injected; `kube-system`, `monitoring`, and `chaos-mesh` are protected. `load-generator` uses `chaos-mesh.org/pause: "true"`.
  - **Pre-Flight Steady-State Checks**: `scripts/preflight-check.sh` and `chaos/checks/preflight-statuscheck.yaml`.
- **Observability & Resilience Report**:
  - Prometheus scrapes both application `/metrics` and Chaos Mesh (`controller-manager`, `daemon`, `dashboard`).
  - Pre-provisioned Grafana dashboard (`Chaos Engineering — Online Boutique SLIs & Chaos Impact`) tracks the 4 Golden Signals (Latency, Traffic, Errors, Saturation) plus active Chaos Mesh experiments.
  - Resilience findings documented in [docs/RESILIENCE_REPORT.md](docs/RESILIENCE_REPORT.md).

---

## Repository Structure

```text
.
├── .env                                # Active environment configuration
├── .env.example                        # Environment configuration template
├── docker-compose.yml                  # One-command platform bootstrap & runner
├── submission.yml                      # Submission pipeline & verification spec
├── README.md
├── apps/online-boutique/               # Instrumented sample microservices app
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── frontend/app.py                 # Web storefront + fallback cache resilience
│   ├── product-catalog/app.py          # Product catalog service + /metrics
│   ├── cart-service/app.py             # Cart service + Redis fallback + /metrics
│   ├── order-service/app.py            # Stateful disk-backed order persistence
│   └── load-generator/runner.py        # Continuous synthetic traffic + /metrics
├── chaos/
│   ├── checks/preflight-statuscheck.yaml
│   ├── experiments/                    # 7 declarative Chaos Mesh CRDs (5 categories)
│   ├── safety/blast-radius-guard-test.yaml
│   ├── schedules/nightly-chaos-schedule.yaml
│   └── workflows/resilience-gameday-workflow.yaml
├── docker/bootstrap/                   # Bootstrap container (kind, kubectl, helm)
├── docs/RESILIENCE_REPORT.md           # Hypotheses, observations, & learnings
├── infrastructure/
│   ├── helm/chaos-mesh-values.yaml
│   ├── kind/cluster-config.yaml
│   └── terraform/                      # Terraform IaC for namespaces & Chaos Mesh
├── k8s/
│   ├── app/online-boutique.yaml
│   ├── monitoring/                     # Prometheus, kube-state-metrics, Grafana
│   └── namespaces/namespaces.yaml
└── scripts/
    ├── preflight-check.sh              # Steady-state verification gate
    ├── verify-platform.sh              # Full end-to-end verification suite
    ├── run-submission.sh               # Bash runner for submission.yml flow
    └── run-submission.ps1              # PowerShell runner for submission.yml flow
```

---

## Setup and Run

### Prerequisites

- **Docker Engine / Docker Desktop** running with at least 4 CPUs and 6+ GB RAM allocated (Linux containers mode).
- **Docker Compose** v2 (`docker compose`).
- *(Optional for Terraform mode)* Terraform `>= 1.5.0` and `kubectl`.

### 1. Configure Environment Variables

Both `.env` and `.env.example` are provided. Review or customize `.env` if you need different host ports:

```bash
cp .env.example .env   # Already pre-populated in the repository
```

Default ports configured in `.env`:
- `APP_PORT=8088` (Online Boutique Storefront)
- `GRAFANA_PORT=3030` (Grafana Dashboards — user `admin` / password `chaosadmin`)
- `PROMETHEUS_PORT=9090` (Prometheus UI & Query API)
- `CHAOS_DASHBOARD_PORT=2333` (Chaos Mesh Dashboard)

### 2. Start the Platform with Docker Compose

Start the entire Kubernetes cluster, Chaos Mesh, Monitoring Stack, and Sample Microservices Application with a single command:

```bash
docker compose up -d --build
```

Follow the bootstrap progress until you see `PLATFORM READY!`:

```bash
docker compose logs -f chaos-platform
```

Check container health (turns `healthy` once all pods and pre-flight checks pass):

```bash
docker ps --filter name=chaos-platform-runner
```

### 3. Access the Dashboards

| Component | URL | Notes |
|---|---|---|
| **Online Boutique App** | http://localhost:8088 | Storefront UI, `/api/products`, `/metrics`, `/healthz` |
| **Chaos Mesh Dashboard** | http://localhost:2333 | Live view of Experiments, Workflows, Schedules, Events |
| **Grafana Dashboard** | http://localhost:3030 | Login: `admin` / `chaosadmin` (anonymous viewer enabled) |
| **Prometheus UI** | http://localhost:9090 | Targets, PromQL queries, Chaos Mesh & app metrics |

### Alternative: Run the Full Submission Pipeline

You can also deploy and run the full automated verification & workflow pipeline defined in `submission.yml`:

- **PowerShell (Windows):**
  ```powershell
  .\scripts\run-submission.ps1
  ```
- **Bash (Linux/macOS/WSL):**
  ```bash
  ./scripts/run-submission.sh
  ```

### Alternative: Terraform IaC (Optional)

If you want to manage the Kubernetes namespaces and Chaos Mesh Helm release with Terraform after creating the Kind cluster:

```bash
kind export kubeconfig --name chaos-platform
cd infrastructure/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

---

## How to Test and Verify Every Component

### 1. Verify Cluster, Pods, and Pre-Flight Health Checks

```bash
docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get nodes -o wide
docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get pods -A
docker exec chaos-platform-runner bash /workspace/scripts/preflight-check.sh
```

Expected: All 3 Kind nodes (`control-plane`, `worker`, `worker2`) are `Ready`, all pods in `chaos-mesh`, `monitoring`, and `online-boutique` are `Running` and `1/1`, and pre-flight SLIs show ~100% availability and p95 latency well below `500ms`.

### 2. Verify Prometheus Scraping (Application + Chaos Mesh)

1. Open http://localhost:9090/targets and confirm these jobs show state **UP**:
   - `online-boutique-pods`
   - `chaos-mesh-controller`
   - `chaos-mesh-daemon`
   - `chaos-mesh-dashboard`
   - `kube-state-metrics`
   - `kubernetes-cadvisor`
2. Run sample PromQL queries at http://localhost:9090/graph:
   - App p95 latency: `1000 * histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{service="frontend"}[1m])) by (le))`
   - Chaos Mesh experiments: `chaos_mesh_experiments`

### 3. Verify Grafana Dashboard

1. Open http://localhost:3030 (or click **Dashboards -> Chaos Engineering -> Chaos Engineering — Online Boutique SLIs & Chaos Impact**).
2. Confirm panels populate with live data:
   - **Frontend Availability (%)**, **Frontend p95 Latency (ms)**, **Active Chaos Experiments**, **Ready Pods**
   - **Service Request Latency p95**, **Error Rate & Degraded Fallback**, **Traffic (RPS)**
   - **Order Service Disk I/O Latency**, **Pod CPU & Memory Saturation**

### 4. Test Each of the 5 Chaos Experiment Categories Individually

Run any experiment declaratively and watch its impact in Grafana and Chaos Mesh Dashboard (`http://localhost:2333`):

1. **Pod Chaos** (`pod-kill` & `pod-failure`):
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/01-pod-kill-product-catalog.yaml
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get podchaos -n online-boutique
   ```
   Verify a `product-catalog` pod is terminated and automatically recreated while `frontend` availability remains high.

2. **Network Chaos** (`200ms` delay & `25%` packet loss):
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/03-network-delay-catalog.yaml
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/04-network-loss-cart.yaml
   ```
   Observe `product-catalog` / `frontend` p95 latency rise by ~200ms in Grafana while remaining below the 500ms SLO, and `cart-service` fallback protecting checkout.

3. **I/O Chaos** (`250ms` filesystem latency):
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/05-io-latency-order-service.yaml
   ```
   Observe `order_io_duration_seconds` p95 spike in Grafana's **Order Service Disk I/O Latency** panel during the 45s window.

4. **Stress Chaos** (`80%` CPU stress):
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/06-stress-cpu-product-catalog.yaml
   ```
   Observe CPU usage climb on the targeted `product-catalog` pod in Grafana's **Pod CPU Usage** panel.

5. **HTTP Chaos** (`503` response replacement):
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/experiments/07-http-fault-product-catalog.yaml
   ```
   Hit `http://localhost:8088/api/products` and observe `"degraded": true, "source": "fallback-cache"` with HTTP `200`, plus `frontend_degraded_responses_total` climbing in Grafana!

### 5. Test Automated Chaos Workflow & Schedule

1. **Run the full 7-stage Chaos Mesh Workflow**:
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/workflows/resilience-gameday-workflow.yaml
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get workflow,workflownode -n online-boutique -w
   ```
   Or run the automated full verification suite (which runs pre-flight checks, blast-radius tests, and the entire Chaos Mesh Workflow end-to-end):
   ```bash
   docker exec chaos-platform-runner bash /workspace/scripts/verify-platform.sh
   ```

2. **Verify Nightly Schedule**:
   ```bash
   docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get schedule -n online-boutique
   ```

### 6. Verify Blast Radius Safety Controls

Confirm only `online-boutique` allows chaos injection (`chaos-mesh.org/inject=enabled`), while `monitoring` and `kube-system` reject chaos injection:

```bash
docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal apply -f /workspace/chaos/safety/blast-radius-guard-test.yaml
docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal get pods -n monitoring
docker exec chaos-platform-runner kubectl --kubeconfig=/tmp/kubeconfig-internal delete -f /workspace/chaos/safety/blast-radius-guard-test.yaml
```

Prometheus pods in `monitoring` remain completely untouched (`0` restarts).

### Cleanup

```bash
docker compose down
kind delete cluster --name chaos-platform
```
