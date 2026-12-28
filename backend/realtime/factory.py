import os

from realtime.publisher import HttpEventPublisher, IEventPublisher, NullPublisher, ResilientPublisher
from retry_fallback.caller import ResilientCaller
from retry_fallback.policy import RetryPolicy


def build_publisher(event_logger) -> IEventPublisher:
    base_url = (os.getenv("WS_SERVER_URL") or "").strip()
    api_key = (os.getenv("INTERNAL_API_KEY") or "").strip()
    if not base_url or not api_key:
        return NullPublisher()
    if "://" not in base_url:
        base_url = f"https://{base_url}"
    timeout = float(os.getenv("WS_PUBLISH_TIMEOUT", "3.0"))
    caller = ResilientCaller("realtime_publisher", event_logger,
                             RetryPolicy(max_retries=2, base_delay=0.1))
    return ResilientPublisher(HttpEventPublisher(base_url, api_key, timeout=timeout), caller)