from __future__ import annotations

import importlib
import json
import re
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import (
    AuthError,
    ConfigError,
    DiscoverError,
    PermanentConnectionError,
    ReadError,
    TransientConnectionError,
)
from core.logging import log_event


class InfluxdbConnector(BaseConnector):
    connector_id = "influxdb"
    auth_type = "token"
    category = "databases"
    timeout_seconds = 20

    DEFAULT_RANGE_START = "-1h"
    DEFAULT_DISCOVER_START = "-30d"
    DEFAULT_LIMIT = 1000
    DEFAULT_DISCOVER_LIMIT = 50
    MAX_LIMIT = 10000
    MAX_DISCOVER_BUCKETS = 25
    MAX_DISCOVER_MEASUREMENTS = 200
    SAFE_AGGREGATE_FNS = {"mean", "sum", "min", "max", "count", "first", "last", "median"}
    SAFE_DURATION_RE = re.compile(r"^[0-9]+(?:ns|us|ms|s|m|h|d|w|mo|y)$")
    SAFE_RELATIVE_TIME_RE = re.compile(r"^-[0-9]+(?:ns|us|ms|s|m|h|d|w|mo|y)$")
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_\-.:/ ]+$")
    FORBIDDEN_FLUX_PATTERNS = (
        r"\|>\s*to\s*\(",
        r"\bexperimental\.to\s*\(",
        r"\bmonitor\.notify\s*\(",
        r"\bhttp\.post\s*\(",
        r"\bkafka\.to\s*\(",
    )

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("influxdb_client")
            self._driver_name = "influxdb-client"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "InfluxDB Python driver not installed. Install 'influxdb-client'.",
                details={"preferred_driver": "influxdb-client", "tried": ["influxdb_client"]},
            ) from exc

    def _parse_bool(self, value: Any, *, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "y", "on"}:
                return True
            if normalized in {"0", "false", "no", "n", "off"}:
                return False
        raise ConfigError(f"Invalid boolean value: {value!r}")

    def _parse_int(self, value: Any, *, field: str, default: int, minimum: int = 1, maximum: int = MAX_LIMIT) -> int:
        parsed = default if value in (None, "") else int(value)
        if parsed < minimum or parsed > maximum:
            raise ConfigError(f"{field} must be between {minimum} and {maximum}")
        return parsed

    def _normalize_string(self, value: Any, *, field: str, allow_empty: bool = False) -> str:
        if value in (None, ""):
            return "" if allow_empty else ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized and not allow_empty:
            raise ConfigError(f"{field} must not be empty")
        if any(ch in normalized for ch in ["\n", "\r"]):
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_list_of_strings(self, value: Any, *, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError(f"{field} entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError(f"{field} must be a comma-separated string or list of strings")
        return items

    def _normalize_duration(self, value: Any, *, field: str, default: str) -> str:
        if value in (None, ""):
            return default
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        if normalized.startswith("-"):
            if not self.SAFE_RELATIVE_TIME_RE.fullmatch(normalized):
                raise ConfigError(f"{field} must be a safe relative duration like -1h or -30d")
            return normalized
        if not self.SAFE_DURATION_RE.fullmatch(normalized):
            raise ConfigError(f"{field} must be a safe Flux duration like 5m or 1h")
        return normalized

    def _normalize_time_expr(self, value: Any, *, field: str, default: Optional[str] = None) -> Optional[str]:
        if value in (None, ""):
            return default
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        if any(ch in normalized for ch in ["\n", "\r", ";"]):
            raise ConfigError(f"{field} contains forbidden characters")
        if self.SAFE_RELATIVE_TIME_RE.fullmatch(normalized):
            return normalized
        try:
            datetime.fromisoformat(normalized.replace("Z", "+00:00"))
            return normalized
        except ValueError as exc:
            raise ConfigError(f"{field} must be an ISO-8601 timestamp or safe relative duration") from exc

    def _normalize_query_tag(self, value: Any) -> str:
        normalized = self._normalize_string(value or "trim-influxdb-connector", field="query_tag")
        if len(normalized) > 128:
            raise ConfigError("query_tag must be <= 128 characters")
        return normalized

    def _normalize_url(self, config: Dict[str, Any]) -> str:
        url = config.get("url") or config.get("host")
        if not url:
            raise ConfigError("url or host is required")
        if not isinstance(url, str):
            raise ConfigError("url/host must be a string")
        normalized = url.strip()
        if not normalized:
            raise ConfigError("url/host must not be empty")
        if normalized.startswith("http://") or normalized.startswith("https://"):
            return normalized.rstrip("/")
        use_tls = self._parse_bool(config.get("use_tls"), default=True)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{normalized.rstrip('/')}"

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)
        normalized["url"] = self._normalize_url(normalized)
        normalized["org"] = self._normalize_string(normalized.get("org"), field="org")
        normalized["token"] = normalized.get("token")
        normalized["bucket"] = self._normalize_string(normalized.get("bucket"), field="bucket", allow_empty=True)
        normalized["timeout"] = self._parse_int(normalized.get("timeout") or normalized.get("timeout_seconds"), field="timeout", default=self.timeout_seconds, minimum=1, maximum=300)
        normalized["verify_ssl"] = self._parse_bool(normalized.get("verify_ssl"), default=True)
        normalized["enable_gzip"] = self._parse_bool(normalized.get("enable_gzip"), default=True)
        normalized["debug"] = self._parse_bool(normalized.get("debug"), default=False)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)
        normalized["proxy"] = self._normalize_string(normalized.get("proxy"), field="proxy", allow_empty=True)
        normalized["ssl_ca_cert"] = normalized.get("ssl_ca_cert") or normalized.get("ca_cert")
        normalized["cert_file"] = normalized.get("cert_file") or normalized.get("client_cert")
        normalized["cert_key_file"] = normalized.get("cert_key_file") or normalized.get("client_key")
        normalized["bucket_required_for_read"] = self._parse_bool(normalized.get("bucket_required_for_read"), default=True)
        normalized["query_tag"] = self._normalize_query_tag(normalized.get("query_tag"))
        normalized["default_range_start"] = self._normalize_time_expr(normalized.get("default_range_start"), field="default_range_start", default=self.DEFAULT_RANGE_START)
        normalized["discover_start"] = self._normalize_time_expr(normalized.get("discover_start"), field="discover_start", default=self.DEFAULT_DISCOVER_START)
        normalized["discover_limit"] = self._parse_int(normalized.get("discover_limit"), field="discover_limit", default=self.DEFAULT_DISCOVER_LIMIT, minimum=1, maximum=self.MAX_DISCOVER_MEASUREMENTS)
        normalized["discover_buckets"] = self._normalize_list_of_strings(normalized.get("discover_buckets"), field="discover_buckets")

        self.require(normalized, ["org", "token"])
        if not normalized["verify_ssl"] and normalized["url"].startswith("https://"):
            # explicit insecure mode accepted but surfaced in source metadata
            pass
        if normalized["cert_file"] and not normalized["cert_key_file"]:
            raise ConfigError("cert_key_file is required when cert_file is provided")
        if normalized["cert_key_file"] and not normalized["cert_file"]:
            raise ConfigError("cert_file is required when cert_key_file is provided")
        return normalized

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "url": config["url"],
            "token": config["token"],
            "org": config["org"],
            "timeout": config["timeout"],
            "verify_ssl": config["verify_ssl"],
            "enable_gzip": config["enable_gzip"],
            "debug": config["debug"],
        }
        optional_keys = ["proxy", "ssl_ca_cert", "cert_file", "cert_key_file"]
        for key in optional_keys:
            if config.get(key):
                kwargs[key] = config[key]
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in [
            "unauthorized",
            "forbidden",
            "token",
            "auth",
            "permission",
            "insufficient scope",
            "expired",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timeout",
            "timed out",
            "temporarily unavailable",
            "service unavailable",
            "connection refused",
            "connection reset",
            "bad gateway",
            "gateway timeout",
            "dns",
            "name or service not known",
            "http 5",
        ]):
            return TransientConnectionError(str(exc))
        if any(marker in name for marker in ["timeout", "connectionerror", "httperror"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _serialize_value(self, value: Any) -> Any:
        if isinstance(value, datetime):
            if value.tzinfo:
                return value.isoformat().replace("+00:00", "Z")
            return value.isoformat() + "Z"
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, dict):
            return {str(k): self._serialize_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._serialize_value(v) for v in value]
        return value

    def _quote_flux_string(self, value: str) -> str:
        return json.dumps(value)

    def _safe_identifier(self, value: str, *, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{field} must be a non-empty string")
        normalized = value.strip()
        if not self.SAFE_IDENTIFIER_RE.fullmatch(normalized):
            raise ConfigError(f"{field} contains unsupported characters")
        return normalized

    def _prepare_read_filters(self, values: Sequence[str], *, column: str) -> str:
        safe_values = [self._safe_identifier(v, field=column) for v in values]
        if not safe_values:
            raise ConfigError(f"{column} filter list must not be empty")
        clauses = [f'r["{column}"] == {self._quote_flux_string(v)}' for v in safe_values]
        return " or ".join(clauses)

    def _build_flux_query(self, query: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        bucket = self._safe_identifier(query.get("bucket") or self._connect_config.get("bucket"), field="bucket") if (query.get("bucket") or self._connect_config.get("bucket")) else ""
        if not bucket and self._connect_config.get("bucket_required_for_read", True):
            raise ConfigError("bucket is required for read operations unless bucket_required_for_read=false")
        if not bucket:
            raise ConfigError("bucket is required for structured reads")

        start = self._normalize_time_expr(query.get("start"), field="start", default=self._connect_config.get("default_range_start", self.DEFAULT_RANGE_START))
        stop = self._normalize_time_expr(query.get("stop"), field="stop", default=None)
        limit = self._parse_int(query.get("limit"), field="limit", default=self.DEFAULT_LIMIT, minimum=1, maximum=self.MAX_LIMIT)
        pivot = self._parse_bool(query.get("pivot"), default=True)
        order_desc = self._parse_bool(query.get("order_desc"), default=False)
        measurement = query.get("measurement")
        fields = self._normalize_list_of_strings(query.get("fields"), field="fields")
        keep_columns = self._normalize_list_of_strings(query.get("keep_columns"), field="keep_columns")
        aggregate_window = query.get("aggregate_window")
        aggregate_fn = (query.get("aggregate_fn") or "mean").strip().lower() if query.get("aggregate_fn") else ""
        tags = query.get("tags") or {}
        if tags and not isinstance(tags, dict):
            raise ConfigError("tags must be a dict of tag_key -> tag_value")

        lines = [f"from(bucket: {self._quote_flux_string(bucket)})", f"  |> range(start: {start}{', stop: ' + stop if stop else ''})"]
        metadata: Dict[str, Any] = {
            "mode": "structured_flux",
            "bucket": bucket,
            "start": start,
            "stop": stop,
            "limit": limit,
            "pivot": pivot,
        }

        if measurement not in (None, ""):
            safe_measurement = self._safe_identifier(str(measurement), field="measurement")
            lines.append(f"  |> filter(fn: (r) => r._measurement == {self._quote_flux_string(safe_measurement)})")
            metadata["measurement"] = safe_measurement

        if fields:
            lines.append(f"  |> filter(fn: (r) => {self._prepare_read_filters(fields, column='_field')})")
            metadata["fields"] = list(fields)

        for key, value in tags.items():
            safe_key = self._safe_identifier(str(key), field="tag key")
            if value is None:
                continue
            if isinstance(value, list):
                safe_values = [self._safe_identifier(str(item), field=f"tag {safe_key}") for item in value]
                if not safe_values:
                    raise ConfigError(f"tag {safe_key} list must not be empty")
                clauses = " or ".join([f'r[{self._quote_flux_string(safe_key)}] == {self._quote_flux_string(item)}' for item in safe_values])
                lines.append(f"  |> filter(fn: (r) => {clauses})")
            else:
                safe_value = self._safe_identifier(str(value), field=f"tag {safe_key}")
                lines.append(f"  |> filter(fn: (r) => r[{self._quote_flux_string(safe_key)}] == {self._quote_flux_string(safe_value)})")
        if tags:
            metadata["tag_filters"] = {str(k): v for k, v in tags.items() if v is not None}

        if aggregate_window not in (None, ""):
            every = self._normalize_duration(aggregate_window, field="aggregate_window", default="1m")
            if aggregate_fn not in self.SAFE_AGGREGATE_FNS:
                raise ConfigError(f"aggregate_fn must be one of {sorted(self.SAFE_AGGREGATE_FNS)}")
            lines.append(f"  |> aggregateWindow(every: {every}, fn: {aggregate_fn}, createEmpty: false)")
            metadata["aggregate_window"] = every
            metadata["aggregate_fn"] = aggregate_fn

        if keep_columns:
            columns = ", ".join(self._quote_flux_string(self._safe_identifier(col, field="keep_columns item")) for col in keep_columns)
            lines.append(f"  |> keep(columns: [{columns}])")
            metadata["keep_columns"] = keep_columns

        if pivot:
            lines.append('  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")')

        lines.append(f'  |> sort(columns: ["_time"], desc: {str(order_desc).lower()})')
        lines.append(f"  |> limit(n: {limit})")
        return "\n".join(lines), metadata

    def _clean_flux(self, flux: str) -> str:
        normalized = (flux or "").strip()
        if not normalized:
            raise ConfigError("flux must not be empty")
        if any(ch in normalized for ch in ["\r", "\x00"]):
            raise ConfigError("flux contains forbidden characters")
        for pattern in self.FORBIDDEN_FLUX_PATTERNS:
            if re.search(pattern, normalized, flags=re.IGNORECASE):
                raise ConfigError("Flux query contains write/side-effect operations; only read-only queries are allowed")
        return normalized

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        if query.get("flux") or query.get("query"):
            flux = self._clean_flux(str(query.get("flux") or query.get("query")))
            return flux, {"mode": "raw_flux", "readonly_guard": True}
        return self._build_flux_query(query)

    def _extract_records(self, tables: Any) -> List[dict]:
        records: List[dict] = []
        for table in tables or []:
            for record in getattr(table, "records", []) or []:
                values = getattr(record, "values", None)
                if isinstance(values, dict):
                    payload = dict(values)
                else:
                    payload = {}
                    for attr in ["_time", "_measurement", "_field", "_value"]:
                        if hasattr(record, attr):
                            payload[attr] = getattr(record, attr)
                    if hasattr(record, "get_time"):
                        payload["_time"] = record.get_time()
                    if hasattr(record, "get_measurement"):
                        payload["_measurement"] = record.get_measurement()
                    if hasattr(record, "get_field"):
                        payload["_field"] = record.get_field()
                    if hasattr(record, "get_value"):
                        payload["_value"] = record.get_value()
                records.append(self._serialize_value(payload))
        return records

    def _list_buckets(self) -> List[dict]:
        if not self.client:
            return []
        buckets_api = self.client.buckets_api()
        container = buckets_api.find_buckets()
        bucket_items = getattr(container, "buckets", container) or []
        results = []
        for item in bucket_items:
            results.append(
                {
                    "name": getattr(item, "name", None),
                    "id": getattr(item, "id", None),
                    "org_id": getattr(item, "org_id", None),
                    "retention_rules": self._serialize_value(getattr(item, "retention_rules", [])),
                }
            )
        return results

    def _bucket_inventory_by_name(self) -> Dict[str, Dict[str, Any]]:
        inventory: Dict[str, Dict[str, Any]] = {}
        for item in self._list_buckets():
            name = item.get("name")
            if isinstance(name, str) and name:
                inventory[name] = item
        return inventory

    def _discover_target_buckets(self) -> List[str]:
        explicit = [self._safe_identifier(name, field="discover_buckets item") for name in (self._connect_config.get("discover_buckets") or [])]
        if explicit:
            return explicit[: self.MAX_DISCOVER_BUCKETS]
        if self._connect_config.get("bucket"):
            return [self._safe_identifier(self._connect_config["bucket"], field="bucket")]
        discovered = [item["name"] for item in self._list_buckets() if item.get("name")]
        return discovered[: self.MAX_DISCOVER_BUCKETS]

    def _query_flux(self, flux: str):
        query_api = self.client.query_api()
        org = self._connect_config.get("org")
        return query_api.query(org=org, query=flux)

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            self.source(
                host=config["url"],
                source_type="database",
                vendor="influxdb",
                extra={
                    "org": config.get("org"),
                    "bucket": config.get("bucket") or None,
                    "verify_ssl": config.get("verify_ssl", True),
                },
            )
            if config.get("dry_run", False):
                self.connected = True
                self._connect_config = config
                self._driver_name = None
                self._driver_module = None
                return True

            driver = self._load_driver()
            self._last_source["driver"] = self._driver_name
            kwargs = self._connection_kwargs(config)
            log_event("info", "influxdb.connect.start", connector=self.connector_id, source=self._last_source)
            client, retry_meta = self.with_retry(lambda: driver.InfluxDBClient(**kwargs))
            ping_ok, ping_retry_meta = self.with_retry(lambda: client.ping())
            if ping_ok is False:
                raise PermanentConnectionError("InfluxDB ping returned false")
            self.client = client
            self.connected = True
            self._connect_config = config
            log_event("info", "influxdb.connect.ok", connector=self.connector_id, source=self._last_source, retry={**retry_meta, "ping_attempts": ping_retry_meta.get("attempts", 1)})
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "influxdb.connect.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            self.connected = False
            self.client = None
            return False

    def read(self, query: dict) -> dict:
        start_ts = time.time()
        source = self._last_source or self.source(vendor="influxdb", source_type="database")
        try:
            flux, metadata = self._prepare_query(query)
            if query.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"dry_run": True, "flux_preview": flux, "row_count": 0}],
                    {**metadata, "mode": f"{metadata.get('mode', 'raw_flux')}_dry_run"},
                    time.time() - start_ts,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start_ts, code="not_connected")

            log_event("info", "influxdb.read.start", connector=self.connector_id, source=source, metadata=metadata)
            tables, retry_meta = self.with_retry(lambda: self._query_flux(flux))
            records = self._extract_records(tables)
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            log_event("info", "influxdb.read.ok", connector=self.connector_id, source=source, metadata=result_metadata)
            return self.ok(source, "raw", records, result_metadata, time.time() - start_ts)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "influxdb.read.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(
                source,
                str(wrapped),
                time.time() - start_ts,
                code=getattr(wrapped, "code", "exception"),
                details=getattr(wrapped, "details", {}),
            )

    def test(self) -> dict:
        start_ts = time.time()
        source = self._last_source or self.source(vendor="influxdb", source_type="database")
        try:
            if self.connected and not self.client and self._connect_config.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"test": "configured", "mode": "dry_run", "driver": self._driver_name or "dry_run"}],
                    {"mode": "dry_run"},
                    time.time() - start_ts,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start_ts, code="not_connected")

            def _run_test():
                ping = self.client.ping()
                health = self.client.health() if hasattr(self.client, "health") else None
                buckets = self._list_buckets()
                configured_bucket = self._connect_config.get("bucket")
                bucket_found = None
                if configured_bucket:
                    bucket_found = any(item.get("name") == configured_bucket for item in buckets)
                return ping, health, buckets, bucket_found

            log_event("info", "influxdb.test.start", connector=self.connector_id, source=source)
            result, retry_meta = self.with_retry(_run_test)
            ping, health, buckets, bucket_found = result
            if ping is False:
                raise ReadError("InfluxDB ping returned false during test")
            health_payload = {
                "status": getattr(health, "status", None) if health is not None else None,
                "message": getattr(health, "message", None) if health is not None else None,
                "name": getattr(health, "name", None) if health is not None else None,
                "version": getattr(health, "version", None) if health is not None else None,
            }
            record = {
                "ping": bool(ping),
                "org": self._connect_config.get("org"),
                "configured_bucket": self._connect_config.get("bucket") or None,
                "configured_bucket_visible": bucket_found,
                "bucket_count": len(buckets),
                "health": health_payload,
            }
            log_event("info", "influxdb.test.ok", connector=self.connector_id, source=source, metadata=retry_meta)
            return self.ok(source, "raw", [record], retry_meta, time.time() - start_ts)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "influxdb.test.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start_ts, code=getattr(wrapped, "code", "exception"))

    def _schema_value_list(self, flux: str, *, value_key: str = "_value") -> List[str]:
        tables = self._query_flux(flux)
        values: List[str] = []
        for row in self._extract_records(tables):
            value = row.get(value_key)
            if isinstance(value, str) and value not in values:
                values.append(value)
        return values

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "schema_discovery",
                    "hint": "Connect first to enumerate buckets and schema metadata using the official InfluxDB v2 client plus Flux schema.* helpers.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        try:
            target_buckets = self._discover_target_buckets()
            if not target_buckets:
                return [
                    {
                        "type": "schema_discovery",
                        "hint": "No buckets available for discovery. Configure bucket or discover_buckets, or ensure the token can list buckets in the target org.",
                        "default_limit": int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)),
                    }
                ]

            bucket_inventory = self._bucket_inventory_by_name()
            discover_start = self._connect_config.get("discover_start", self.DEFAULT_DISCOVER_START)
            limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
            items: List[dict] = []
            query_tag = self._connect_config.get("query_tag", "trim-influxdb-connector")
            for bucket in target_buckets:
                safe_bucket = self._safe_identifier(bucket, field="bucket")
                bucket_meta = bucket_inventory.get(safe_bucket, {})
                measurement_flux = (
                    'import "influxdata/influxdb/schema"\n'
                    f'schema.measurements(bucket: {self._quote_flux_string(safe_bucket)}, start: {discover_start})\n'
                    f'  |> limit(n: {limit})'
                )
                measurements = self._schema_value_list(measurement_flux)
                bucket_entry = {
                    "type": "bucket",
                    "bucket": safe_bucket,
                    "bucket_id": bucket_meta.get("id"),
                    "org_id": bucket_meta.get("org_id"),
                    "retention_rules": bucket_meta.get("retention_rules", []),
                    "bucket_visible": safe_bucket in bucket_inventory,
                    "discover_start": discover_start,
                    "discover_limit": limit,
                    "query_tag": query_tag,
                    "measurements": [],
                }
                for measurement in measurements:
                    safe_measurement = self._safe_identifier(measurement, field="measurement")
                    field_flux = (
                        'import "influxdata/influxdb/schema"\n'
                        f'schema.measurementFieldKeys(bucket: {self._quote_flux_string(safe_bucket)}, measurement: {self._quote_flux_string(safe_measurement)}, start: {discover_start})\n'
                        f'  |> limit(n: {limit})'
                    )
                    tag_flux = (
                        'import "influxdata/influxdb/schema"\n'
                        f'schema.measurementTagKeys(bucket: {self._quote_flux_string(safe_bucket)}, measurement: {self._quote_flux_string(safe_measurement)}, start: {discover_start})\n'
                        f'  |> limit(n: {limit})'
                    )
                    field_keys = self._schema_value_list(field_flux)
                    tag_keys = self._schema_value_list(tag_flux)
                    bucket_entry["measurements"].append(
                        {
                            "measurement": safe_measurement,
                            "field_keys": field_keys,
                            "tag_keys": tag_keys,
                        }
                    )
                items.append(bucket_entry)
            log_event("info", "influxdb.discover.ok", connector=self.connector_id, source=self._last_source, metadata={"bucket_count": len(target_buckets), "objects": len(items)})
            return items
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "influxdb.discover.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return [
                {
                    "type": "schema_discovery",
                    "hint": "Discovery failed; verify token scope, org, bucket visibility, and Flux schema permissions in InfluxDB v2.",
                    "default_limit": int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)),
                    "error": str(wrapped),
                }
            ]


InfluxDBConnector = InfluxdbConnector
