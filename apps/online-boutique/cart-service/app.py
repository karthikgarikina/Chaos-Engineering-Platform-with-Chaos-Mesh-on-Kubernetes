import json
import os
import threading
import time
import redis
from flask import Flask, jsonify, request, Response
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

app = Flask(__name__)

REDIS_HOST = os.environ.get("REDIS_HOST", "redis-cart")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))
REDIS_TIMEOUT = float(os.environ.get("REDIS_TIMEOUT", "1.2"))

redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    socket_connect_timeout=REDIS_TIMEOUT,
    socket_timeout=REDIS_TIMEOUT,
    decode_responses=True,
)

_fallback_lock = threading.Lock()
_fallback_carts = {}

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
CART_FALLBACK_TOTAL = Counter(
    "cart_fallback_total",
    "Number of cart operations that fell back to in-memory store",
)
REDIS_ERRORS_TOTAL = Counter(
    "cart_redis_errors_total",
    "Number of Redis errors in cart-service",
)


@app.before_request
def before_req():
    request._start_time = time.perf_counter()
    IN_FLIGHT.labels(service="cart-service").inc()


@app.after_request
def after_req(response):
    elapsed = time.perf_counter() - getattr(request, "_start_time", time.perf_counter())
    IN_FLIGHT.labels(service="cart-service").dec()
    if request.path not in ("/metrics", "/healthz"):
        endpoint = request.url_rule.rule if request.url_rule else request.path
        REQUEST_COUNT.labels(
            service="cart-service",
            method=request.method,
            endpoint=endpoint,
            status=str(response.status_code),
        ).inc()
        REQUEST_LATENCY.labels(
            service="cart-service",
            method=request.method,
            endpoint=endpoint,
        ).observe(elapsed)
    return response


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "cart-service"}), 200


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.route("/cart/<user_id>", methods=["GET"])
def get_cart(user_id):
    key = f"cart:{user_id}"
    try:
        raw = redis_client.get(key)
        items = json.loads(raw) if raw else []
        return jsonify({"user_id": user_id, "items": items, "store": "redis"}), 200
    except Exception:
        REDIS_ERRORS_TOTAL.inc()
        CART_FALLBACK_TOTAL.inc()
        with _fallback_lock:
            items = list(_fallback_carts.get(user_id, []))
        return jsonify({"user_id": user_id, "items": items, "store": "fallback-memory", "degraded": True}), 200


@app.route("/cart/<user_id>", methods=["POST"])
def add_to_cart(user_id):
    payload = request.get_json(silent=True) or {}
    product_id = payload.get("product_id", "OLJCESPC7Z")
    quantity = int(payload.get("quantity", 1))
    key = f"cart:{user_id}"
    try:
        raw = redis_client.get(key)
        items = json.loads(raw) if raw else []
        items.append({"product_id": product_id, "quantity": quantity})
        items = items[-20:]
        redis_client.setex(key, 3600, json.dumps(items))
        with _fallback_lock:
            _fallback_carts[user_id] = items
        return jsonify({"user_id": user_id, "items": items, "store": "redis"}), 200
    except Exception:
        REDIS_ERRORS_TOTAL.inc()
        CART_FALLBACK_TOTAL.inc()
        with _fallback_lock:
            items = _fallback_carts.get(user_id, [])
            items.append({"product_id": product_id, "quantity": quantity})
            _fallback_carts[user_id] = items[-20:]
            snapshot = list(_fallback_carts[user_id])
        return jsonify({"user_id": user_id, "items": snapshot, "store": "fallback-memory", "degraded": True}), 200


@app.route("/cart/<user_id>", methods=["DELETE"])
def clear_cart(user_id):
    key = f"cart:{user_id}"
    try:
        redis_client.delete(key)
    except Exception:
        REDIS_ERRORS_TOTAL.inc()
        CART_FALLBACK_TOTAL.inc()
    with _fallback_lock:
        _fallback_carts.pop(user_id, None)
    return jsonify({"user_id": user_id, "cleared": True}), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8082")))
