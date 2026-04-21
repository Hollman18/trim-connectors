from __future__ import annotations

import importlib
import struct
import time
from datetime import datetime, timedelta, timezone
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


class AvevaHistorianConnector(BaseConnector):
    """AVEVA Historian connector over SQL Server / ODBC.

    Chosen path:
    - AVEVA/Wonderware Historian is most realistically consumed through the SQL-backed
      Runtime database and historian retrieval objects rather than a fictional universal REST API.
    - This connector therefore models a read-only, historian-aware SQL/ODBC integration.

    Covered scope:
    - Connectivity and test queries against SQL Server / Runtime.
    - Current value reads from a configurable current/live source.
    - Historical reads from a configurable history source.
    - Tag discovery from a configurable tag table/view.
    - Safe raw read-only SQL for deployment-specific retrieval surfaces.

    Explicitly out of scope:
    - writes/backfill
    - historian administration/collector configuration
    - Windows-only IDE/native APIs
    - unsupported proprietary tooling automation
    """

    connector_id = "aveva_historian"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    ACCESS_TOKEN_ATTR = 1256  # SQL_COPT_SS_ACCESS_TOKEN
    DEFAULT_DRIVER = "ODBC Driver 18 for SQL Server"
    DEFAULT_DATABASE = "Runtime"
    DEFAULT_DISCOVER_LIMIT = 100
    DEFAULT_READ_LIMIT = 1000
    MAX_LIMIT = 10000
    READ_ONLY_PREFIXES = ("select", "with", "exec sp_help", "execute sp_help", "sp_help", "explain")
    FORBIDDEN_TOKENS = (
        " insert ", " update ", " delete ", " merge ", " upsert ", " drop ", " alter ", " truncate ",
        " create ", " grant ", " revoke ", " backup ", " restore ", " attach ", " detach ", " dbcc ",
        " reconfigure ", " shutdown ", " kill ", " use ", " begin tran", " begin transaction", " commit ",
        " rollback ", " save transaction ", " set identity_insert ", " setuser ", " bulk insert ", " bcp ", " into "
    )
    FORBIDDEN_SQL_MARKERS = ("--", "/*", "*/", ";")
    SAFE_HOST_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:-")
    SAFE_APP_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._- ")
    SAFE_IDENTIFIER_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_@$#[]*.")
    VALID_OPERATIONS = {"current", "history", "sql"}

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._config = {}
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = int(normalized["login_timeout"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            source_host = normalized.get("host") or f"dsn:{normalized.get('dsn', 'redacted')}"
            self.source(
                host=source_host,
                source_type="scada",
                vendor="aveva",
                extra={
                    "product": "historian",
                    "transport": "sqlserver_odbc",
                    "database": normalized.get("database"),
                    "driver_hint": normalized.get("driver"),
                    "encrypt": normalized.get("encrypt", True),
                    "trust_server_certificate": normalized.get("trust_server_certificate", False),
                    "authentication": normalized.get("authentication") or ("access_token" if normalized.get("access_token") else ("trusted_connection" if normalized.get("trusted_connection") else "sql_password")),
                },
            )
            self._config = normalized

            if normalized.get("dry_run"):
                self.connected = True
                return True

            driver = self._load_driver()
            self._last_source["driver"] = self._driver_name
            connect_kwargs = self._connect_kwargs(normalized)
            log_event("info", "aveva_historian.connect.start", connector=self.connector_id, source=self._last_source)
            connection, retry_meta = self.with_retry(lambda: driver.connect(**connect_kwargs))
            self._apply_session_settings(connection, normalized)
            self.client = connection
            self.connected = True
            log_event("info", "aveva_historian.connect.ok", connector=self.connector_id, source=self._last_source, retry=retry_meta)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "aveva_historian.connect.error", connector=self.connector_id, source=self._last_source, code=getattr(wrapped, "code", "exception"), error=str(wrapped))
            self.connected = False
            self.client = None
            self._config = {}
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="aveva", extra={"product": "historian"})
        try:
            effective = self._normalize_query(query)
            sql, params, metadata = self._prepare_query(effective)
            if effective.get("dry_run") or self._config.get("dry_run"):
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{"dry_run": True, "sql_preview": sql, "params_preview": list(params) if isinstance(params, (list, tuple)) else params}],
                    {**metadata, "mode": f"{metadata.get('mode', 'sql')}_dry_run"},
                    time.time() - start,
                )
            self._ensure_connected()

            if effective["operation"] == "sql":
                records, retry_meta = self.with_retry(lambda: self._execute_query(sql, params))
                return self.ok(source, str(effective.get("domain", "raw")), records, {**metadata, **retry_meta, "row_count": len(records)}, time.time() - start)

            requested = self._resolve_tags(effective)
            records: List[dict] = []
            errors: List[dict] = []
            last_retry_meta: Dict[str, Any] = {}
            for tag_name in requested:
                try:
                    tag_sql, tag_params, tag_meta = self._build_tag_query(effective, tag_name)
                    tag_rows, retry_meta = self.with_retry(lambda s=tag_sql, p=tag_params: self._execute_query(s, p))
                    last_retry_meta = retry_meta
                    if effective["operation"] == "current":
                        if not tag_rows:
                            raise ReadError(f"No current value found for historian tag {tag_name}")
                        records.append(self._normalize_current_row(tag_rows[0], tag_name))
                    else:
                        records.extend(self._normalize_history_rows(tag_rows, tag_name))
                except Exception as exc:
                    wrapped = self._classify_exception(exc)
                    errors.append({"tag_name": tag_name, "code": getattr(wrapped, "code", "read_error"), "message": str(wrapped), "details": getattr(wrapped, "details", {})})

            metadata = {
                **metadata,
                **last_retry_meta,
                "requested_tags": len(requested),
                "succeeded": len(records),
                "failed": len(errors),
            }
            elapsed = time.time() - start
            if records and errors:
                return self.partial(source, str(effective.get("domain", "raw")), records, metadata, elapsed, error={"code": "partial_read", "message": "Some historian tags could not be read", "details": {"errors": errors}})
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "aveva_historian.read.error", connector=self.connector_id, source=source, code=getattr(wrapped, "code", "exception"), error=str(wrapped))
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"), details=getattr(wrapped, "details", {}))

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="aveva", extra={"product": "historian"})
        try:
            if self._config.get("dry_run") and self.connected and not self.client:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "database": self._config.get("database"),
                        "tag_table": self._config.get("tag_table"),
                        "current_source": self._config.get("current_source"),
                        "history_source": self._config.get("history_source"),
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )
            self._ensure_connected()

            server_info_sql = "SELECT DB_NAME() AS database_name, SUSER_SNAME() AS login_name, @@SERVERNAME AS server_name, @@VERSION AS server_version"
            source_checks = [
                ("tag_table", self._config["tag_table"]),
                ("current_source", self._config["current_source"]),
                ("history_source", self._config["history_source"]),
            ]
            server_rows, retry_meta = self.with_retry(lambda: self._execute_query(server_info_sql, []))
            source_rows = []
            for label, object_name in source_checks:
                check_sql = "SELECT OBJECT_ID(?) AS object_id"
                rows, _ = self.with_retry(lambda obj=object_name: self._execute_query(check_sql, [obj]))
                row = rows[0] if rows else {}
                source_rows.append({"name": label, "object": object_name, "present": bool(row.get("object_id"))})
            record = server_rows[0] if server_rows else {}
            record["sources"] = source_rows
            return self.ok(source, "raw", [record], retry_meta, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "aveva_historian.test.error", connector=self.connector_id, source=source, code=getattr(wrapped, "code", "exception"), error=str(wrapped))
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"), details=getattr(wrapped, "details", {}))

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="aveva", extra={"product": "historian"})
        items: List[dict] = [
            {
                "type": "notes",
                "source": source,
                "server": "AVEVA Historian",
                "transport": "SQL Server / ODBC",
                "relation": [
                    "This connector targets AVEVA/Wonderware Historian through a SQL Server-backed retrieval surface, typically the Runtime database.",
                    "Defaults assume common historian objects such as Tag, Live and History, but every source and column remains configurable because installations differ.",
                    "Writes, administration and Windows-only native tooling are intentionally out of scope.",
                ],
            },
            {
                "type": "configuration",
                "source": source,
                "database": self._config.get("database"),
                "tag_table": self._config.get("tag_table"),
                "current_source": self._config.get("current_source"),
                "history_source": self._config.get("history_source"),
                "tag_name_column": self._config.get("tag_name_column"),
                "current_columns": {
                    "tag": self._config.get("current_tag_column"),
                    "value": self._config.get("current_value_column"),
                    "time": self._config.get("current_time_column"),
                    "quality": self._config.get("current_quality_column"),
                },
                "history_columns": {
                    "tag": self._config.get("history_tag_column"),
                    "value": self._config.get("history_value_column"),
                    "time": self._config.get("history_time_column"),
                    "quality": self._config.get("history_quality_column"),
                },
            },
        ]
        if not self.connected or (self._config.get("dry_run") and not self.client):
            return items
        try:
            sql = self._discover_sql(limit=int(self._config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)))
            rows, _ = self.with_retry(lambda: self._execute_query(sql, []))
            items.append({"type": "tags", "source": source, "items": rows, "metadata": {"count": len(rows)}})
            return items
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            raise DiscoverError(str(wrapped), details=getattr(wrapped, "details", {}))

    def disconnect(self) -> None:
        client = self.client
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        self._config = {}
        super().disconnect()

    def _load_driver(self):
        try:
            module = importlib.import_module("pyodbc")
            self._driver_name = "pyodbc"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "AVEVA Historian SQL connectivity requires 'pyodbc' plus a compatible SQL Server ODBC driver.",
                details={"preferred_driver": "pyodbc", "odbc_driver": self.DEFAULT_DRIVER},
            ) from exc

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["dsn"] = self._normalize_string(normalized.get("dsn"), field="dsn")
        normalized["host"] = self._normalize_string(normalized.get("host") or normalized.get("server"), field="host")
        normalized["port"] = int(normalized.get("port", 1433))
        normalized["database"] = self._normalize_identifier(normalized.get("database") or self.DEFAULT_DATABASE, field="database", allow_empty=False)
        normalized["user"] = self._normalize_string(normalized.get("user") or normalized.get("username") or normalized.get("uid"), field="user")
        normalized["password"] = normalized.get("password") or normalized.get("pwd")
        normalized["driver"] = self._normalize_string(normalized.get("driver") or self.DEFAULT_DRIVER, field="driver", allow_empty=False)
        normalized["application_name"] = self._normalize_string(normalized.get("application_name") or "trim-aveva-historian", field="application_name", allow_empty=False)
        normalized["workstation_id"] = self._normalize_string(normalized.get("workstation_id"), field="workstation_id")
        normalized["encrypt"] = self._parse_bool(normalized.get("encrypt"), default=True)
        normalized["trust_server_certificate"] = self._parse_bool(normalized.get("trust_server_certificate"), default=False)
        normalized["readonly"] = self._parse_bool(normalized.get("readonly"), default=True)
        normalized["autocommit"] = self._parse_bool(normalized.get("autocommit"), default=False)
        normalized["trusted_connection"] = self._parse_bool(normalized.get("trusted_connection"), default=False)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)
        normalized["login_timeout"] = int(normalized.get("login_timeout", self.timeout_seconds))
        normalized["query_timeout"] = int(normalized.get("query_timeout", max(30, self.timeout_seconds * 3)))
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["read_limit"] = max(1, min(int(normalized.get("read_limit", self.DEFAULT_READ_LIMIT)), self.MAX_LIMIT))
        normalized["authentication"] = self._normalize_string(normalized.get("authentication"), field="authentication")
        normalized["access_token"] = normalized.get("access_token") or normalized.get("token")
        normalized["max_retries"] = int(normalized.get("max_retries", self.max_retries))
        normalized["retry_total_time_budget_seconds"] = float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["query_timeout"]), 5.0)))
        normalized["retry_base_delay_seconds"] = float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds))
        normalized["retry_backoff_multiplier"] = float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier))
        normalized["retry_max_delay_seconds"] = float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds))

        normalized["tag_table"] = self._normalize_identifier(normalized.get("tag_table") or "dbo.Tag", field="tag_table", allow_empty=False)
        normalized["tag_name_column"] = self._normalize_identifier(normalized.get("tag_name_column") or "TagName", field="tag_name_column", allow_empty=False)
        normalized["tag_description_column"] = self._normalize_identifier(normalized.get("tag_description_column") or "Description", field="tag_description_column")
        normalized["tag_eng_units_column"] = self._normalize_identifier(normalized.get("tag_eng_units_column") or "EngUnits", field="tag_eng_units_column")
        normalized["tag_retrieval_enabled_column"] = self._normalize_identifier(normalized.get("tag_retrieval_enabled_column") or "RetrievalEnabled", field="tag_retrieval_enabled_column")
        normalized["tag_min_column"] = self._normalize_identifier(normalized.get("tag_min_column") or "MinEU", field="tag_min_column")
        normalized["tag_max_column"] = self._normalize_identifier(normalized.get("tag_max_column") or "MaxEU", field="tag_max_column")
        normalized["tag_filter_sql"] = self._normalize_optional_readonly_expression(normalized.get("tag_filter_sql"))

        normalized["current_source"] = self._normalize_identifier(normalized.get("current_source") or "dbo.Live", field="current_source", allow_empty=False)
        normalized["current_tag_column"] = self._normalize_identifier(normalized.get("current_tag_column") or "TagName", field="current_tag_column", allow_empty=False)
        normalized["current_value_column"] = self._normalize_identifier(normalized.get("current_value_column") or "Value", field="current_value_column", allow_empty=False)
        normalized["current_time_column"] = self._normalize_identifier(normalized.get("current_time_column") or "DateTime", field="current_time_column", allow_empty=False)
        normalized["current_quality_column"] = self._normalize_identifier(normalized.get("current_quality_column") or "QualityDetail", field="current_quality_column")
        normalized["current_extra_columns"] = self._normalize_identifier_list(normalized.get("current_extra_columns"))

        normalized["history_source"] = self._normalize_identifier(normalized.get("history_source") or "dbo.History", field="history_source", allow_empty=False)
        normalized["history_tag_column"] = self._normalize_identifier(normalized.get("history_tag_column") or "TagName", field="history_tag_column", allow_empty=False)
        normalized["history_value_column"] = self._normalize_identifier(normalized.get("history_value_column") or "Value", field="history_value_column", allow_empty=False)
        normalized["history_time_column"] = self._normalize_identifier(normalized.get("history_time_column") or "DateTime", field="history_time_column", allow_empty=False)
        normalized["history_quality_column"] = self._normalize_identifier(normalized.get("history_quality_column") or "QualityDetail", field="history_quality_column")
        normalized["history_resolution_column"] = self._normalize_identifier(normalized.get("history_resolution_column") or "wwResolution", field="history_resolution_column")
        normalized["history_version_column"] = self._normalize_identifier(normalized.get("history_version_column") or "wwVersion", field="history_version_column")
        normalized["history_cycle_count_column"] = self._normalize_identifier(normalized.get("history_cycle_count_column") or "wwCycleCount", field="history_cycle_count_column")

        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["login_timeout"] <= 0:
            raise ConfigError("login_timeout must be > 0")
        if normalized["query_timeout"] <= 0:
            raise ConfigError("query_timeout must be > 0")
        if not normalized["dsn"] and not normalized["host"]:
            raise ConfigError("Either dsn or host is required")
        if normalized["host"] and not self._contains_only(normalized["host"], self.SAFE_HOST_CHARS):
            raise ConfigError("host contains unsupported characters")
        if normalized["application_name"] and not self._contains_only(normalized["application_name"], self.SAFE_APP_CHARS):
            raise ConfigError("application_name contains unsupported characters")
        if normalized["workstation_id"] and not self._contains_only(normalized["workstation_id"], self.SAFE_APP_CHARS):
            raise ConfigError("workstation_id contains unsupported characters")
        if not normalized["readonly"]:
            raise ConfigError("aveva_historian is read-only; readonly=false is not supported")
        if normalized["trust_server_certificate"] and not normalized["encrypt"]:
            raise ConfigError("trust_server_certificate requires encrypt=true")
        if normalized["authentication"] and normalized["trusted_connection"]:
            raise ConfigError("Use either authentication or trusted_connection, not both")
        if normalized["access_token"] and (normalized["password"] or normalized["trusted_connection"]):
            raise ConfigError("Use either access_token or password/trusted_connection authentication, not both")
        if normalized["trusted_connection"] and normalized["user"]:
            raise ConfigError("trusted_connection should not include user")
        if not normalized["trusted_connection"] and not normalized["access_token"] and not normalized["dsn"]:
            self.require(normalized, ["user", "password"])
        if normalized["access_token"]:
            normalized["access_token_bytes"] = self._pack_access_token(str(normalized["access_token"]))
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["operation"] = str(effective.get("operation") or "current").lower()
        if effective["operation"] not in self.VALID_OPERATIONS:
            raise ConfigError("operation must be one of current, history, sql")
        effective["dry_run"] = self._parse_bool(effective.get("dry_run"), default=False)
        if effective["operation"] == "sql":
            if not effective.get("sql"):
                raise ConfigError("sql is required when operation=sql")
            if effective.get("params") not in (None, []) and not isinstance(effective.get("params"), (list, tuple)):
                raise ConfigError("params must be a list or tuple")
            return effective

        tags = effective.get("tags") or effective.get("tag_names") or effective.get("tag")
        if isinstance(tags, str):
            tags = [tags]
        if tags is None:
            raise ConfigError("tags, tag_names or tag is required")
        if not isinstance(tags, list):
            raise ConfigError("tags/tag_names must be a list or string")
        normalized_tags = [str(tag).strip() for tag in tags if str(tag).strip()]
        if not normalized_tags:
            raise ConfigError("At least one historian tag is required")
        effective["tags"] = normalized_tags
        effective["limit"] = max(1, min(int(effective.get("limit", self._config.get("read_limit", self.DEFAULT_READ_LIMIT))), self.MAX_LIMIT))
        if effective["operation"] == "history":
            if not any(effective.get(key) not in (None, "") for key in ["start_time", "end_time", "range_hours", "range_minutes", "range_seconds"]):
                raise ConfigError("history reads require start_time/end_time or a relative range")
        return effective

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        if query["operation"] == "sql":
            sql = self._clean_sql(str(query["sql"]))
            params = list(query.get("params") or [])
            return sql, params, {"mode": "sql", "readonly_guard": True, "parameterized": bool(params)}
        sql, params, metadata = self._build_tag_query(query, query.get("tags", ["{tag}"])[0])
        return sql, params, metadata

    def _build_tag_query(self, query: Dict[str, Any], tag_name: str) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        if query["operation"] == "current":
            columns = [
                self._quote_identifier(self._config["current_tag_column"]),
                self._quote_identifier(self._config["current_time_column"]),
                self._quote_identifier(self._config["current_value_column"]),
            ]
            if self._config.get("current_quality_column"):
                columns.append(self._quote_identifier(self._config["current_quality_column"]))
            columns.extend(self._quote_identifier(column) for column in self._config.get("current_extra_columns", []))
            sql = (
                f"SELECT TOP 1 {', '.join(columns)} FROM {self._quote_identifier(self._config['current_source'])} "
                f"WHERE {self._quote_identifier(self._config['current_tag_column'])} = ? "
                f"ORDER BY {self._quote_identifier(self._config['current_time_column'])} DESC"
            )
            return sql, [tag_name], {"mode": "current", "source": self._config["current_source"]}

        start_time, end_time = self._resolve_time_window(query)
        columns = [
            self._quote_identifier(self._config["history_tag_column"]),
            self._quote_identifier(self._config["history_time_column"]),
            self._quote_identifier(self._config["history_value_column"]),
        ]
        if self._config.get("history_quality_column"):
            columns.append(self._quote_identifier(self._config["history_quality_column"]))
        sql = (
            f"SELECT TOP {int(query['limit'])} {', '.join(columns)} FROM {self._quote_identifier(self._config['history_source'])} "
            f"WHERE {self._quote_identifier(self._config['history_tag_column'])} = ? "
            f"AND {self._quote_identifier(self._config['history_time_column'])} >= ? "
            f"AND {self._quote_identifier(self._config['history_time_column'])} <= ? "
            f"ORDER BY {self._quote_identifier(self._config['history_time_column'])} ASC"
        )
        return sql, [tag_name, start_time, end_time], {"mode": "history", "source": self._config["history_source"], "start_time": start_time, "end_time": end_time, "limit": int(query["limit"])}

    def _resolve_time_window(self, query: Dict[str, Any]) -> Tuple[str, str]:
        end_time = query.get("end_time") or self.now_iso()
        if query.get("start_time"):
            return str(query["start_time"]), str(end_time)
        now = datetime.now(timezone.utc)
        if query.get("range_hours") not in (None, ""):
            start = now - timedelta(hours=float(query["range_hours"]))
        elif query.get("range_minutes") not in (None, ""):
            start = now - timedelta(minutes=float(query["range_minutes"]))
        elif query.get("range_seconds") not in (None, ""):
            start = now - timedelta(seconds=float(query["range_seconds"]))
        else:
            raise ConfigError("history reads require start_time/end_time or a relative range")
        return start.isoformat().replace("+00:00", "Z"), str(end_time)

    def _discover_sql(self, *, limit: int) -> str:
        columns = [
            f"{self._quote_identifier(self._config['tag_name_column'])} AS tag_name",
        ]
        optional_map = [
            (self._config.get("tag_description_column"), "description"),
            (self._config.get("tag_eng_units_column"), "eng_units"),
            (self._config.get("tag_retrieval_enabled_column"), "retrieval_enabled"),
            (self._config.get("tag_min_column"), "min_eu"),
            (self._config.get("tag_max_column"), "max_eu"),
        ]
        for column_name, alias in optional_map:
            if column_name:
                columns.append(f"{self._quote_identifier(column_name)} AS {alias}")
        sql = f"SELECT TOP {int(limit)} {', '.join(columns)} FROM {self._quote_identifier(self._config['tag_table'])}"
        if self._config.get("tag_filter_sql"):
            sql += f" WHERE {self._config['tag_filter_sql']}"
        sql += f" ORDER BY {self._quote_identifier(self._config['tag_name_column'])}"
        return sql

    def _execute_query(self, sql: str, params: Sequence[Any]) -> List[dict]:
        self._ensure_connected()
        with self.client.cursor() as cursor:
            if params:
                cursor.execute(sql, list(params))
            else:
                cursor.execute(sql)
            description = getattr(cursor, "description", None) or []
            rows = cursor.fetchall() if description else []
            columns = [item[0] for item in description]
            return [dict(zip(columns, row)) for row in rows]

    def _connect_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "connection_string": self._build_connection_string(config),
            "autocommit": config.get("autocommit", False),
            "timeout": config.get("login_timeout", self.timeout_seconds),
        }
        attrs_before = {}
        if config.get("access_token_bytes"):
            attrs_before[self.ACCESS_TOKEN_ATTR] = config["access_token_bytes"]
        if attrs_before:
            kwargs["attrs_before"] = attrs_before
        return kwargs

    def _build_connection_string(self, config: Dict[str, Any]) -> str:
        if config.get("dsn"):
            parts = [f"DSN={config['dsn']}"]
        else:
            parts = [f"DRIVER={{{config['driver']}}}", f"SERVER={config['host']},{config['port']}"]
        if config.get("database"):
            parts.append(f"DATABASE={config['database']}")
        if config.get("application_name"):
            parts.append(f"APP={config['application_name']}")
        if config.get("workstation_id"):
            parts.append(f"WSID={config['workstation_id']}")
        parts.append(f"Encrypt={'yes' if config.get('encrypt', True) else 'no'}")
        parts.append(f"TrustServerCertificate={'yes' if config.get('trust_server_certificate', False) else 'no'}")
        if config.get("authentication"):
            parts.append(f"Authentication={config['authentication']}")
        if config.get("trusted_connection"):
            parts.append("Trusted_Connection=yes")
        elif not config.get("access_token"):
            if config.get("user"):
                parts.append(f"UID={config['user']}")
            if config.get("password"):
                parts.append(f"PWD={config['password']}")
        return ";".join(parts)

    def _apply_session_settings(self, connection: Any, config: Dict[str, Any]) -> None:
        try:
            connection.timeout = int(config.get("query_timeout", max(30, self.timeout_seconds * 3)))
        except Exception:
            pass

    def _resolve_tags(self, query: Dict[str, Any]) -> List[str]:
        seen = set()
        tags = []
        for tag in query.get("tags", []):
            text = str(tag).strip()
            if text and text not in seen:
                tags.append(text)
                seen.add(text)
        return tags

    def _normalize_current_row(self, row: Dict[str, Any], tag_name: str) -> Dict[str, Any]:
        tag_col = self._config["current_tag_column"]
        time_col = self._config["current_time_column"]
        value_col = self._config["current_value_column"]
        quality_col = self._config.get("current_quality_column")
        payload = {
            "tag_name": row.get(tag_col) or tag_name,
            "timestamp": self._serialize_value(row.get(time_col)),
            "value": self._serialize_value(row.get(value_col)),
            "quality": self._serialize_value(row.get(quality_col)) if quality_col else None,
        }
        for extra in self._config.get("current_extra_columns", []):
            payload[extra] = self._serialize_value(row.get(extra))
        return payload

    def _normalize_history_rows(self, rows: List[Dict[str, Any]], tag_name: str) -> List[Dict[str, Any]]:
        out = []
        tag_col = self._config["history_tag_column"]
        time_col = self._config["history_time_column"]
        value_col = self._config["history_value_column"]
        quality_col = self._config.get("history_quality_column")
        for row in rows:
            out.append({
                "tag_name": row.get(tag_col) or tag_name,
                "timestamp": self._serialize_value(row.get(time_col)),
                "value": self._serialize_value(row.get(value_col)),
                "quality": self._serialize_value(row.get(quality_col)) if quality_col else None,
            })
        return out

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if any(marker in message for marker in [
            "login failed", "authentication failed", "invalid authorization specification", "password did not match",
            "token is expired", "token contains invalid signature", "cannot generate sspi context", "access denied", "aadsts",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timeout", "timed out", "login timeout expired", "connection refused", "communication link failure",
            "transport-level error", "server is unavailable", "temporarily unavailable", "deadlock victim",
            "could not open a connection", "tcp provider", "network-related", "connection reset",
        ]) or any(marker in name for marker in ["operationalerror", "interfaceerror", "timeout"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _clean_sql(self, sql: str) -> str:
        text = (sql or "").strip()
        if not text:
            raise ConfigError("sql must not be empty")
        lowered = f" {text.lower()} "
        if any(marker in text for marker in ["--", "/*", "*/"]):
            raise ConfigError("SQL comments are not allowed in raw SQL mode")
        if ";" in text.rstrip(";"):
            raise ConfigError("Multiple SQL statements are not allowed")
        if text.endswith(";"):
            text = text[:-1].rstrip()
            lowered = f" {text.lower()} "
        if not text.lower().startswith(self.READ_ONLY_PREFIXES):
            raise ConfigError("Only read-only SQL statements are allowed")
        if any(token in lowered for token in self.FORBIDDEN_TOKENS):
            raise ConfigError("Potentially mutating SQL detected; only read-only queries are allowed")
        return text

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

    def _parse_bool(self, value: Any, *, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "y", "on"}:
                return True
            if lowered in {"0", "false", "no", "n", "off", ""}:
                return False
        raise ConfigError(f"Invalid boolean value: {value!r}")

    def _normalize_string(self, value: Any, *, field: str, allow_empty: bool = True) -> str:
        if value in (None, ""):
            if allow_empty:
                return ""
            raise ConfigError(f"{field} is required")
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        text = value.strip()
        if not text:
            if allow_empty:
                return ""
            raise ConfigError(f"{field} must not be empty")
        if ";" in text or "\n" in text or "\r" in text:
            raise ConfigError(f"{field} contains forbidden characters")
        return text

    def _normalize_identifier(self, value: Any, *, field: str, allow_empty: bool = True) -> str:
        if value in (None, ""):
            if allow_empty:
                return ""
            raise ConfigError(f"{field} is required")
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        text = value.strip()
        if not text:
            if allow_empty:
                return ""
            raise ConfigError(f"{field} must not be empty")
        if not self._contains_only(text, self.SAFE_IDENTIFIER_CHARS):
            raise ConfigError(f"{field} contains unsupported characters")
        return text

    def _normalize_identifier_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if not isinstance(value, list):
            raise ConfigError("current_extra_columns must be a list or comma-separated string")
        return [self._normalize_identifier(item, field="current_extra_columns_item", allow_empty=False) for item in value]

    def _normalize_optional_readonly_expression(self, value: Any) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError("tag_filter_sql must be a string")
        text = value.strip()
        if not text:
            return ""
        lowered = text.lower()
        if any(marker in lowered for marker in [";", "--", "/*", "*/", " insert ", " update ", " delete ", " drop ", " alter ", " exec "]):
            raise ConfigError("tag_filter_sql contains forbidden SQL patterns")
        return text

    def _quote_identifier(self, value: str) -> str:
        parts = [part.strip() for part in str(value).split(".") if part.strip()]
        if not parts:
            raise ConfigError("Identifier must be a non-empty string")
        quoted = []
        for part in parts:
            if part == "*":
                quoted.append(part)
                continue
            stripped = part[1:-1] if part.startswith("[") and part.endswith("]") else part
            if not self._contains_only(stripped, set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_@$#")):
                raise ConfigError("Identifier contains unsupported characters")
            quoted.append(f"[{stripped}]")
        return ".".join(quoted)

    def _pack_access_token(self, token: str) -> bytes:
        encoded = token.encode("utf-16-le")
        return struct.pack(f"<I{len(encoded)}s", len(encoded), encoded)

    def _contains_only(self, value: str, allowed: set[str]) -> bool:
        return all(char in allowed for char in value)

    def _serialize_value(self, value: Any) -> Any:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.isoformat().replace("+00:00", "Z")
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, list):
            return [self._serialize_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._serialize_value(item) for item in value]
        if isinstance(value, dict):
            return {str(key): self._serialize_value(item) for key, item in value.items()}
        return str(value)
