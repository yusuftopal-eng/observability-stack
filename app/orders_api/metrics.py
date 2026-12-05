"""RED metrics (Rate, Errors, Duration) following Prometheus naming conventions."""

from prometheus_client import Counter, Gauge, Histogram, Info

REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests handled, by route template (not raw path, to keep label cardinality bounded).",
    ["method", "route", "status"],
)
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency.",
    ["method", "route"],
    # Buckets chosen around the 300 ms latency objective so p95 estimates are precise where it matters.
    buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 2.5, 5),
)
IN_PROGRESS = Gauge("http_requests_in_progress", "Requests currently being handled.")
ORDERS = Counter("orders_created_total", "Orders created.", ["channel"])
CHAOS_ERROR_RATE = Gauge("chaos_error_rate", "Injected error probability (0 when chaos is off).")
CHAOS_LATENCY = Gauge("chaos_latency_seconds", "Injected extra latency.")
APP_INFO = Info("app", "Build information.")
