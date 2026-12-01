import json
import os
import threading
import time
import uuid
from flask import Flask, jsonify, request, Response
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

app = Flask(__name__)

DATA_DIR = os.environ.get("ORDER_DATA_DIR", "/var/lib/order-data")
ORDERS_FILE = os.path.join(DATA_DIR, "orders.jsonl")
_io_lock = threading.Lock()

REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["service", "method", "endpoint", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 1.0, 2.5, 5.0),
)
IN_FLIGHT = Gauge(
    "http_requests_in_flight",
    "In-flight HTTP requests",
    ["service"],
)
ORDER_IO_DURATION = Histogram(
    "order_io_duration_seconds",
    "Order disk I/O duration in seconds",
    ["operation"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0),
)
ORDER_IO_ERRORS = Counter(
    "order_io_errors_total",
    "Total order disk I/O errors",
    ["operation"],
)
ORDERS_CREATED = Counter(
    "orders_created_total",
    "Total orders persisted",
)


def ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(ORDERS_FILE):
        with open(ORDERS_FILE, "a", encoding="utf-8"):
            pass


@app.before_request
def before_req():
    request._start_time = time.perf_counter()
    IN_FLIGHT.labels(service="order-service").inc()


@app.after_request
def after_req(response):
    elapsed = time.perf_counter() - getattr(request, "_start_time", time.perf_counter())
    IN_FLIGHT.labels(service="order-service").dec()
    if request.path not in ("/metrics", "/healthz"):
        endpoint = request.url_rule.rule if request.url_rule else request.path
        REQUEST_COUNT.labels(
            service="order-service",
            method=request.method,
            endpoint=endpoint,
            status=str(response.status_code),
        ).inc()
        REQUEST_LATENCY.labels(
            service="order-service",
            method=request.method,
            endpoint=endpoint,
        ).observe(elapsed)
    return response


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "order-service"}), 200


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.route("/orders", methods=["GET"])
def list_orders():
    ensure_data_dir()
    start = time.perf_counter()
    try:
        with _io_lock:
            with open(ORDERS_FILE, "r", encoding="utf-8") as f:
                lines = f.readlines()[-20:]
        ORDER_IO_DURATION.labels(operation="read").observe(time.perf_counter() - start)
        orders = [json.loads(line) for line in lines if line.strip()]
        return jsonify({"orders": orders, "count": len(orders)}), 200
    except Exception as exc:
        ORDER_IO_ERRORS.labels(operation="read").inc()
        return jsonify({"error": f"Failed reading orders from disk: {exc}"}), 500


@app.route("/orders", methods=["POST"])
def create_order():
    ensure_data_dir()
    payload = request.get_json(silent=True) or {}
    order = {
        "order_id": str(uuid.uuid4())[:8],
        "user_id": payload.get("user_id", "guest"),
        "items": payload.get("items", []),
        "total_usd": payload.get("total_usd", 19.99),
        "created_at": time.time(),
    }
    start = time.perf_counter()
    try:
        with _io_lock:
            with open(ORDERS_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(order) + "\n")
                f.flush()
                os.fsync(f.fileno())
            # Keep bounded file size on disk
            if os.path.getsize(ORDERS_FILE) > 1_000_000:
                with open(ORDERS_FILE, "r", encoding="utf-8") as f:
                    tail = f.readlines()[-200:]
                with open(ORDERS_FILE, "w", encoding="utf-8") as f:
                    f.writelines(tail)
        ORDER_IO_DURATION.labels(operation="write").observe(time.perf_counter() - start)
        ORDERS_CREATED.inc()
        return jsonify({"status": "confirmed", "order": order}), 201
    except Exception as exc:
        ORDER_IO_ERRORS.labels(operation="write").inc()
        return jsonify({"error": f"Order disk write failed: {exc}"}), 500


if __name__ == "__main__":
    ensure_data_dir()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8083")))
