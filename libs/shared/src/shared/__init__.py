"""Cross-cutting utilities for Shubhmanglam v1 microservices."""

from shared.alerts import (
    AlertPayload,
    AlertSink,
    CompositeAlertSink,
    StdoutJsonAlertSink,
    WebhookAlertSink,
    build_alert_sink,
)
from shared.auth import (
    verify_admin_api_key,
    verify_internal_api_key,
    verify_razorpay_signature,
    verify_whatsapp_signature,
)
from shared.config_store import (
    ConfigEntry,
    ConfigRepository,
    PostgresConfigRepository,
    RuntimeConfigStore,
)
from shared.envelope import (
    ApiResponse,
    ErrorDetail,
    Money,
    PaginationCursor,
    SignalEnvelope,
)
from shared.errors import DomainError, register_exception_handlers
from shared.http_client import SharedHttpClient
from shared.ids import ALLOWED_PREFIXES, generate_id
from shared.kv_store import (
    InMemoryKeyValueStore,
    InMemoryLockStore,
    KeyValueStore,
    LockStore,
    PostgresKeyValueStore,
    PostgresLockStore,
)
from shared.logging import (
    bind_log_context,
    configure_logging,
    get_logger,
    get_trace_id,
    get_turn_id,
)

__all__ = [
    "ALLOWED_PREFIXES",
    "AlertPayload",
    "AlertSink",
    "ApiResponse",
    "CompositeAlertSink",
    "ConfigEntry",
    "ConfigRepository",
    "DomainError",
    "ErrorDetail",
    "InMemoryKeyValueStore",
    "InMemoryLockStore",
    "KeyValueStore",
    "LockStore",
    "Money",
    "PaginationCursor",
    "PostgresConfigRepository",
    "PostgresKeyValueStore",
    "PostgresLockStore",
    "RuntimeConfigStore",
    "SharedHttpClient",
    "SignalEnvelope",
    "StdoutJsonAlertSink",
    "WebhookAlertSink",
    "bind_log_context",
    "build_alert_sink",
    "configure_logging",
    "generate_id",
    "get_logger",
    "get_trace_id",
    "get_turn_id",
    "register_exception_handlers",
    "verify_admin_api_key",
    "verify_internal_api_key",
    "verify_razorpay_signature",
    "verify_whatsapp_signature",
]
