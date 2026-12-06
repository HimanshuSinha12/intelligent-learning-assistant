"""Operational LLM metrics; alert rules are managed outside Python."""
from functools import wraps
from threading import Lock
from time import perf_counter
from prometheus_client import Counter, Histogram, start_http_server

LLM_TOKENS = Counter('edusync_llm_tokens_total', 'Reported LLM tokens', ['model', 'token_type'])
LLM_COST = Counter('edusync_llm_estimated_cost_usd_total', 'Estimated LLM cost in USD', ['model'])
LLM_REQUESTS = Counter('edusync_llm_requests_total', 'Completed provider calls', ['model', 'status'])
LLM_LATENCY = Histogram('edusync_llm_latency_seconds', 'Provider call duration', ['model'], buckets=(.1,.5,1,2,5,10,30,60,120,300))
_lock = Lock()
_server = None

def start_metrics_server():
    global _server
    with _lock:
        if _server is None:
            _server = start_http_server(8001, addr='0.0.0.0')
        return _server

def monitor_llm(func):
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        start = perf_counter()
        status = 'error'
        try:
            result = func(self, *args, **kwargs)
            LLM_TOKENS.labels(self.model, 'input').inc(result.prompt_tokens)
            LLM_TOKENS.labels(self.model, 'output').inc(result.completion_tokens)
            LLM_COST.labels(self.model).inc(result.cost_usd)
            status = 'success'
            return result
        finally:
            LLM_REQUESTS.labels(self.model, status).inc()
            LLM_LATENCY.labels(self.model).observe(perf_counter() - start)
    return wrapper
