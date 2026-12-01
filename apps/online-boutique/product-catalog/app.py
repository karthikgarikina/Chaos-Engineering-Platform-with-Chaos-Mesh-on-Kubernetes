import json
import os
import time
from flask import Flask, jsonify, request, Response
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

app = Flask(__name__)

DATA_DIR = os.environ.get("CATALOG_DATA_DIR", "/var/lib/catalog-data")
CATALOG_FILE = os.path.join(DATA_DIR, "catalog.json")

DEFAULT_PRODUCTS = [
    {"id": "OLJCESPC7Z", "name": "Sunglasses", "category": "accessories", "price_usd": 19.99, "stock": 140},
    {"id": "66VCHSJNUP", "name": "Tank Top", "category": "clothing", "price_usd": 18.00, "stock": 85},
    {"id": "1YMWWN1N4O", "name": "Watch", "category": "accessories", "price_usd": 109.99, "stock": 32},
    {"id": "L9ECAV7KIM", "name": "Loafers", "category": "footwear", "price_usd": 89.99, "stock": 54},
    {"id": "2ZYFJ3GM2N", "name": "Hairdryer", "category": "hair", "price_usd": 24.99, "stock": 67},
    {"id": "0PUK6V6EV0", "name": "Candle Holder", "category": "decor", "price_usd": 18.99, "stock": 95},
    {"id": "LS4PSXUNUM", "name": "Salt & Pepper Shakers", "category": "kitchen", "price_usd": 18.49, "stock": 110},
    {"id": "9SIQT8TOJO", "name": "Bamboo Glass Jar", "category": "kitchen", "price_usd": 5.49, "stock": 200},
]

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
CATALOG_IO_DURATION = Histogram(
    "catalog_io_duration_seconds",
    "Catalog file I/O duration in seconds",
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0),
)
CATALOG_IO_ERRORS = Counter(
    "catalog_io_errors_total",
    "Total catalog file I/O errors",
)


def ensure_catalog_seeded():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(CATALOG_FILE):
        with open(CATALOG_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_PRODUCTS, f)


def load_products():
    ensure_catalog_seeded()
    start = time.perf_counter()
    try:
        with open(CATALOG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        CATALOG_IO_DURATION.observe(time.perf_counter() - start)
        return data
    except Exception:
        CATALOG_IO_ERRORS.inc()
        raise


@app.before_request
def before_req():
    request._start_time = time.perf_counter()
    IN_FLIGHT.labels(service="product-catalog").inc()


@app.after_request
def after_req(response):
    elapsed = time.perf_counter() - getattr(request, "_start_time", time.perf_counter())
    IN_FLIGHT.labels(service="product-catalog").dec()
    if request.path not in ("/metrics", "/healthz"):
        endpoint = request.url_rule.rule if request.url_rule else request.path
        REQUEST_COUNT.labels(
            service="product-catalog",
            method=request.method,
            endpoint=endpoint,
            status=str(response.status_code),
        ).inc()
        REQUEST_LATENCY.labels(
            service="product-catalog",
            method=request.method,
            endpoint=endpoint,
        ).observe(elapsed)
    return response


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "product-catalog"}), 200


@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)


@app.route("/products", methods=["GET"])
def get_products():
    try:
        products = load_products()
        return jsonify({"products": products, "count": len(products)}), 200
    except Exception as exc:
        return jsonify({"error": f"Catalog read failed: {exc}"}), 500


@app.route("/products/<product_id>", methods=["GET"])
def get_product(product_id):
    try:
        products = load_products()
        for item in products:
            if item["id"] == product_id:
                return jsonify(item), 200
        return jsonify({"error": "Product not found"}), 404
    except Exception as exc:
        return jsonify({"error": f"Catalog read failed: {exc}"}), 500


if __name__ == "__main__":
    ensure_catalog_seeded()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8081")))
