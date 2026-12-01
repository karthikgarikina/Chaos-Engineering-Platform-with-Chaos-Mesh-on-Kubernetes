import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://frontend:8080")
TARGET_RPS = float(os.environ.get("LOAD_GENERATOR_RPS", "4"))

LOAD_REQUESTS = Counter(
    "loadgen_requests_total",
    "Total synthetic user requests issued by load-generator",
    ["endpoint", "status"],
)
LOAD_LATENCY = Histogram(
    "loadgen_request_duration_seconds",
    "End-to-end synthetic user request latency",
    ["endpoint"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 1.0, 2.5, 5.0),
)


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/metrics":
            payload = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.end_headers()
            self.wfile.write(payload)
        elif self.path == "/healthz":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        return


def run_metrics_server():
    server = HTTPServer(("0.0.0.0", 8084), MetricsHandler)
    server.serve_forever()


def issue_request():
    user_id = f"user-{random.randint(1, 20)}"
    choice = random.random()
    start = time.perf_counter()
    if choice < 0.45:
        endpoint = "/api/products"
        action = lambda: requests.get(f"{FRONTEND_URL}/api/products", timeout=3.0)
    elif choice < 0.70:
        endpoint = "/api/cart"
        action = lambda: requests.post(
            f"{FRONTEND_URL}/api/cart/{user_id}",
            json={"product_id": "OLJCESPC7Z", "quantity": 1},
            timeout=3.0,
        )
    elif choice < 0.90:
        endpoint = "/api/checkout"
        action = lambda: requests.post(
            f"{FRONTEND_URL}/api/checkout",
            json={"user_id": user_id},
            timeout=4.0,
        )
    else:
        endpoint = "/"
        action = lambda: requests.get(f"{FRONTEND_URL}/", timeout=3.0)

    try:
        resp = action()
        status = str(resp.status_code)
    except Exception:
        status = "error"

    elapsed = time.perf_counter() - start
    LOAD_REQUESTS.labels(endpoint=endpoint, status=status).inc()
    LOAD_LATENCY.labels(endpoint=endpoint).observe(elapsed)


def main():
    t = threading.Thread(target=run_metrics_server, daemon=True)
    t.start()
    interval = 1.0 / max(TARGET_RPS, 0.5)
    while True:
        loop_start = time.perf_counter()
        issue_request()
        sleep_for = interval - (time.perf_counter() - loop_start)
        if sleep_for > 0:
            time.sleep(sleep_for)


if __name__ == "__main__":
    main()
