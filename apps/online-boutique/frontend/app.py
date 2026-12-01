import os
import threading
import time
import requests
from flask import Flask, jsonify, request, Response, render_template_string
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

app = Flask(__name__)

CATALOG_URL = os.environ.get("PRODUCT_CATALOG_URL", "http://product-catalog:8081")
CART_URL = os.environ.get("CART_SERVICE_URL", "http://cart-service:8082")
ORDER_URL = os.environ.get("ORDER_SERVICE_URL", "http://order-service:8083")
CATALOG_TIMEOUT = float(os.environ.get("CATALOG_TIMEOUT_SECONDS", "1.5"))
ORDER_TIMEOUT = float(os.environ.get("ORDER_TIMEOUT_SECONDS", "2.5"))
CACHE_TTL = int(os.environ.get("CATALOG_CACHE_TTL_SECONDS", "60"))

_cache_lock = threading.Lock()
_catalog_cache = {
    "products": [
        {"id": "OLJCESPC7Z", "name": "Sunglasses", "category": "accessories", "price_usd": 19.99, "stock": 140},
        {"id": "66VCHSJNUP", "name": "Tank Top", "category": "clothing", "price_usd": 18.00, "stock": 85},
        {"id": "1YMWWN1N4O", "name": "Watch", "category": "accessories", "price_usd": 109.99, "stock": 32},
    ],
    "updated_at": 0.0,
}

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
DEPENDENCY_ERRORS = Counter(
    "frontend_dependency_errors_total",
    "Total upstream dependency errors",
    ["dependency"],
)
DEGRADED_RESPONSES = Counter(
    "frontend_degraded_responses_total",
    "Total degraded-but-functional fallback responses",
    ["dependency"],
)

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Online Boutique — Chaos Engineering Target</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }
    .container { max-width: 980px; margin: 0 auto; }
    header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #334155; padding-bottom: 16px; margin-bottom: 24px; }
    h1 { margin: 0; font-size: 1.6rem; color: #38bdf8; }
    .badge { padding: 6px 12px; border-radius: 999px; font-size: 0.85rem; font-weight: 600; }
    .ok { background: #064e3b; color: #6ee7b7; }
    .degraded { background: #78350f; color: #fcd34d; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 16px; }
    .price { color: #38bdf8; font-weight: 700; font-size: 1.1rem; }
    .meta { color: #94a3b8; font-size: 0.85rem; }
    footer { margin-top: 32px; color: #94a3b8; font-size: 0.85rem; }
    code { background: #1e293b; padding: 2px 6px; border-radius: 4px; color: #7dd3fc; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Online Boutique</h1>
        <div class="meta">Chaos Mesh Resilience Target Microservices</div>
      </div>
      <span class="badge {{ 'degraded' if degraded else 'ok' }}">
        {{ 'DEGRADED MODE (Fallback Cache)' if degraded else 'STEADY STATE (Live Catalog)' }}
      </span>
    </header>
    <div class="grid">
      {% for p in products %}
      <div class="card">
        <h3>{{ p.name }}</h3>
        <div class="price">${{ "%.2f"|format(p.price_usd) }}</div>
        <div class="meta">Category: {{ p.category }} &bull; ID: {{ p.id }}</div>
      </div>
      {% endfor %}
    </div>
    <footer>
      Endpoints: <code>/api/products</code> &bull; <code>/api/cart/demo</code> &bull; <code>/api/checkout</code> &bull; <code>/api/orders</code> &bull; <code>/metrics</code> &bull; <code>/healthz</code>
    </footer>
  </div>
</body>
</html>"""


@app.before_request
def before_req():
    request._start_time = time.perf_counter()
    IN_FLIGHT.labels(service="frontend").inc()


@app.after_request
def after_req(response):
    elapsed = time.perf_counter() - getattr(request, "_start_time", time.perf_counter())
    IN_FLIGHT.labels(service="frontend").dec()
    if request.path not in ("/metrics", "/healthz"):
        endpoint = request.url_rule.rule if request.url_rule else request.path
        REQUEST_COUNT.labels(
            service="frontend",
            method=request.method,
            endpoint=endpoint,
            status=str(response.status_code),
        ).inc()
        REQUEST_LATENCY.labels(
            service="frontend",
            method=request.method,
            endpoint=endpoint,
        ).observe(elapsed)
    return response


def fetch_products_with_resilience():
    last_err = None
    for _ in range(2):
        try:
            resp = requests.get(f"{CATALOG_URL}/products", timeout=CATALOG_TIMEOUT)
            if resp.status_code == 200:
                products = resp.json().get("products", [])
                with _cache_lock:
                    _catalog_cache["products"] = products
                    _catalog_cache["updated_at"] = time.time()
                return products, False
            DEPENDENCY_ERRORS.labels(dependency="product-catalog").inc()
            last_err = f"status={resp.status_code}"
        except Exception as exc:
            DEPENDENCY_ERRORS.labels(dependency="product-catalog").inc()
            last_err = str(exc)

    DEGRADED_RESPONSES.labels(dependency="product-catalog").inc()
    with _cache_lock:
        products = list(_catalog_cache["products"])
    return products, True


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "frontend"}), 200


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.route("/", methods=["GET"])
def home():
    products, degraded = fetch_products_with_resilience()
    return render_template_string(HTML_TEMPLATE, products=products, degraded=degraded), 200


@app.route("/api/products", methods=["GET"])
def api_products():
    products, degraded = fetch_products_with_resilience()
    return jsonify({
        "products": products,
        "count": len(products),
        "degraded": degraded,
        "source": "fallback-cache" if degraded else "product-catalog",
    }), 200


@app.route("/api/cart/<user_id>", methods=["GET", "POST", "DELETE"])
def api_cart(user_id):
    try:
        if request.method == "GET":
            resp = requests.get(f"{CART_URL}/cart/{user_id}", timeout=CATALOG_TIMEOUT)
        elif request.method == "POST":
            resp = requests.post(
                f"{CART_URL}/cart/{user_id}",
                json=request.get_json(silent=True) or {},
                timeout=CATALOG_TIMEOUT,
            )
        else:
            resp = requests.delete(f"{CART_URL}/cart/{user_id}", timeout=CATALOG_TIMEOUT)
        return jsonify(resp.json()), resp.status_code
    except Exception as exc:
        DEPENDENCY_ERRORS.labels(dependency="cart-service").inc()
        return jsonify({"error": f"Cart service unavailable: {exc}"}), 503


@app.route("/api/checkout", methods=["POST"])
def api_checkout():
    payload = request.get_json(silent=True) or {}
    user_id = payload.get("user_id", "demo-user")
    items = payload.get("items", [{"product_id": "OLJCESPC7Z", "quantity": 1}])
    try:
        cart_resp = requests.get(f"{CART_URL}/cart/{user_id}", timeout=CATALOG_TIMEOUT)
        if cart_resp.status_code == 200 and cart_resp.json().get("items"):
            items = cart_resp.json()["items"]
    except Exception:
        DEPENDENCY_ERRORS.labels(dependency="cart-service").inc()

    try:
        order_resp = requests.post(
            f"{ORDER_URL}/orders",
            json={"user_id": user_id, "items": items, "total_usd": 39.98},
            timeout=ORDER_TIMEOUT,
        )
        return jsonify(order_resp.json()), order_resp.status_code
    except Exception as exc:
        DEPENDENCY_ERRORS.labels(dependency="order-service").inc()
        return jsonify({"error": f"Order service unavailable: {exc}"}), 503


@app.route("/api/orders", methods=["GET"])
def api_orders():
    try:
        resp = requests.get(f"{ORDER_URL}/orders", timeout=ORDER_TIMEOUT)
        return jsonify(resp.json()), resp.status_code
    except Exception as exc:
        DEPENDENCY_ERRORS.labels(dependency="order-service").inc()
        return jsonify({"error": f"Order service unavailable: {exc}"}), 503


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
