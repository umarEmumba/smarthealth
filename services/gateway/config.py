"""Gateway settings: the shared infra settings (which already carry every
upstream's internal base URL) plus the per-request upstream timeout.

The gateway owns no database and holds no secret: it does not verify JWTs
(every service verifies for itself — defence in depth), so there is no key
or signing configuration here either.
"""

from __future__ import annotations

from libs.config import SharedSettings


class GatewaySettings(SharedSettings):
    # Upper bound on one proxied upstream call. A slow or hung upstream yields
    # a 504 at the edge instead of tying the gateway worker up indefinitely.
    gateway_upstream_timeout_seconds: float = 10.0

    # Per-client-IP fixed-window budgets (requests per minute). Credential
    # endpoints (login/register/refresh) share the stricter "auth" budget.
    # Env: GATEWAY_RATE_LIMIT_DEFAULT_PER_MINUTE / GATEWAY_RATE_LIMIT_AUTH_PER_MINUTE.
    gateway_rate_limit_default_per_minute: int = 300
    gateway_rate_limit_auth_per_minute: int = 20

    # Assistant stream relay (OD-10-7). Idle bound: the longest the upstream may stay silent
    # before the gateway ends the stream with a fixed error frame. Maximum: the longest one
    # relayed stream may last. The assistant's own bounds sit below these (A-10-6).
    # Env: GATEWAY_STREAM_IDLE_TIMEOUT_SECONDS / GATEWAY_STREAM_MAX_SECONDS.
    gateway_stream_idle_timeout_seconds: float = 45.0
    gateway_stream_max_seconds: float = 120.0

    # Stricter per-IP budget for /api/assistant (each request can cost a paid provider call;
    # OD-10-7). Env: GATEWAY_RATE_LIMIT_ASSISTANT_PER_MINUTE.
    gateway_rate_limit_assistant_per_minute: int = 30

    # Port of the internal-only metrics listener (gunicorn binds it next to the
    # public :8000 listener; Compose never publishes it). /metrics answers only
    # on this port. Env: GATEWAY_METRICS_PORT.
    gateway_metrics_port: int = 9100


settings = GatewaySettings()
