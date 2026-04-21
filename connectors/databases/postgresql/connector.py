from __future__ import annotations

import importlib
import re
import time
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


class PostgreSQLConnector(BaseConnector):
    connector_id = "postgresql"
    auth_type = "credentials"
    category = "databases"

    READ_ONLY_PREFIXES = (
        "select",
        "with",
        "show",
        "values",
        "explain",
    )
    FORBIDDEN_TOKENS = (
        " insert ",
        " update ",
        " delete ",
        " drop ",
        " alter ",
        " truncate ",
        " create ",
        " grant ",
        " revoke ",
        " comment ",
        " copy ",
        " call ",
        " do ",
        " merge ",
        " refresh materialized view ",
        " vacuum ",
        " reindex ",
        " cluster ",
        " analyze ",
        " lock ",
        " begin ",
        " commit ",
        " rollback ",
        " set ",
        " reset ",
        " listen ",
        " unlisten ",
        " notify ",
        " into ",
    )
    FORBIDDEN_CLAUSE_PATTERNS = (
        r"\bfor\s+update\b",
        r"\bfor\s+share\b",
        r"\bfor\s+no\s+key\s+update\b",
        r"\bfor\s+key\s+share\b",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bpg_read_file\s*\(",
        r"\bpg_read_binary_file\s*\(",
        r"\bpg_stat_file\s*\(",
        r"\bpg_ls_dir\s*\(",
        r"\bpg_ls_logdir\s*\(",
        r"\bpg_ls_waldir\s*\(",
        r"\bpg_show_all_file_settings\s*\(",
        r"\bpg_config\s*\(",
        r"\bpg_sleep\s*\(",
        r"\bpg_cancel_backend\s*\(",
        r"\bpg_terminate_backend\s*\(",
        r"\bpg_reload_conf\s*\(",
        r"\blo_import\s*\(",
        r"\blo_export\s*\(",
        r"\bdblink_connect\s*\(",
        r"\bdblink_connect_u\s*\(",
        r"\bset_config\s*\(",
        r"\bpostgres_fdw\b",
    )
    SAFE_SEARCH_PATH_RE = re.compile(r"^[A-Za-z0-9_\-\$,\.\" ]+$")
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        last_exc: Optional[Exception] = None
        for mod_name in ("psycopg", "psycopg2"):
            try:
                module = importlib.import_module(mod_name)
                self._driver_name = mod_name
                self._driver_module = module
                return module
            except Exception as exc:  # pragma: no cover - exercised via fallback test
                last_exc = exc
        raise ConfigError(
            "PostgreSQL driver not installed. Install 'psycopg' (preferred) or provide psycopg2 compatibility.",
            details={"preferred_driver": "psycopg", "tried": ["psycopg", "psycopg2"]},
        ) from last_exc

    def _normalize_search_path(self, value: Any) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError("search_path must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError("search_path must not be empty")
        if ";" in normalized or "\n" in normalized or "\r" in normalized:
            raise ConfigError("search_path contains forbidden characters")
        if not self.SAFE_SEARCH_PATH_RE.fullmatch(normalized):
            raise ConfigError("search_path contains unsupported characters")
        return normalized

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        if resolved.get("dsn"):
            self.require(resolved, ["dsn"])
        else:
            AuthManager.validate_minimum_fields(self.auth_type, resolved)
            self.require(resolved, ["host", "dbname", "user", "password"])

        normalized = dict(resolved)
        normalized["port"] = int(normalized.get("port", 5432))
        normalized["connect_timeout"] = int(normalized.get("connect_timeout", self.timeout_seconds))
        normalized["statement_timeout_ms"] = int(normalized.get("statement_timeout_ms", 30000))
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["application_name"] = normalized.get("application_name") or "trim-postgresql-connector"
        normalized["sslmode"] = normalized.get("sslmode", "prefer")
        normalized["readonly"] = bool(normalized.get("readonly", True))
        normalized["autocommit"] = bool(normalized.get("autocommit", True))
        normalized["prepare_threshold"] = normalized.get("prepare_threshold", None)
        normalized["search_path"] = self._normalize_search_path(normalized.get("search_path"))
        normalized["options"] = normalized.get("options") or self._build_options(normalized)

        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["connect_timeout"] <= 0:
            raise ConfigError("connect_timeout must be > 0")
        if normalized["statement_timeout_ms"] <= 0:
            raise ConfigError("statement_timeout_ms must be > 0")
        if normalized["sslmode"] not in {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}:
            raise ConfigError("sslmode must be one of disable, allow, prefer, require, verify-ca, verify-full")
        if normalized["sslmode"] in {"verify-ca", "verify-full"} and not normalized.get("sslrootcert"):
            raise ConfigError("sslrootcert is required when sslmode is verify-ca or verify-full")
        if normalized.get("sslcert") and not normalized.get("sslkey"):
            raise ConfigError("sslkey is required when sslcert is provided")
        if normalized.get("sslkey") and not normalized.get("sslcert"):
            raise ConfigError("sslcert is required when sslkey is provided")

        return normalized

    def _build_options(self, config: Dict[str, Any]) -> str:
        options: List[str] = []
        statement_timeout_ms = int(config.get("statement_timeout_ms", 30000))
        options.append(f"-c statement_timeout={statement_timeout_ms}")
        if config.get("readonly", True):
            options.append("-c default_transaction_read_only=on")
        search_path = config.get("search_path")
        if search_path:
            options.append(f"-c search_path={search_path}")
        return " ".join(options)

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        allowed = [
            "host",
            "port",
            "dbname",
            "user",
            "password",
            "connect_timeout",
            "sslmode",
            "sslrootcert",
            "sslcert",
            "sslkey",
            "sslcrl",
            "application_name",
            "options",
            "keepalives",
            "keepalives_idle",
            "keepalives_interval",
            "keepalives_count",
            "target_session_attrs",
            "channel_binding",
        ]
        if config.get("dsn"):
            kwargs = {"conninfo": config["dsn"]} if self._driver_name == "psycopg" else {"dsn": config["dsn"]}
        else:
            kwargs = {k: config[k] for k in allowed if k in config and config[k] not in (None, "")}
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in ["password authentication failed", "authentication failed", "role does not exist", "no password supplied"]):
            return AuthError(str(exc))
        if any(marker in message for marker in ["timeout", "timed out", "could not connect", "connection refused", "connection reset", "too many connections", "the database system is starting up"]):
            return TransientConnectionError(str(exc))
        if "operationalerror" in name:
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _apply_session_settings(self, conn: Any, config: Dict[str, Any]) -> None:
        try:
            conn.autocommit = bool(config.get("autocommit", True))
        except Exception:
            pass
        if self._driver_name == "psycopg":
            try:
                conn.prepare_threshold = config.get("prepare_threshold", None)
            except Exception:
                pass

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            source_host = config.get("host") or "dsn:redacted"
            self.source(
                host=source_host,
                source_type="database",
                vendor="postgresql",
                extra={
                    "port": config.get("port", 5432),
                    "dbname": config.get("dbname", "unknown"),
                    "sslmode": config.get("sslmode"),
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
            log_event("info", "postgresql.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self._apply_session_settings(conn, config)
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "postgresql.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "postgresql.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
            self.connected = False
            self.client = None
            return False

    def _clean_sql(self, sql: str) -> str:
        sql = (sql or "").strip()
        if not sql:
            raise ConfigError("sql must not be empty")
        stripped = sql.rstrip()
        if "--" in stripped or "/*" in stripped or "*/" in stripped:
            raise ConfigError("SQL comments are not allowed in raw SQL mode")
        if ";" in stripped.rstrip(";"):
            raise ConfigError("Multiple SQL statements are not allowed")
        if stripped.endswith(";"):
            stripped = stripped[:-1].rstrip()
        lowered = f" {stripped.lower()} "
        if not stripped.lower().startswith(self.READ_ONLY_PREFIXES):
            raise ConfigError("Only read-only SQL statements are allowed")
        if any(token in lowered for token in self.FORBIDDEN_TOKENS):
            raise ConfigError("Potentially mutating SQL detected; only read-only queries are allowed")
        for pattern in self.FORBIDDEN_CLAUSE_PATTERNS:
            if re.search(pattern, stripped, flags=re.IGNORECASE):
                raise ConfigError("Locking clauses are not allowed in read-only SQL")
        for pattern in self.DANGEROUS_FUNCTION_PATTERNS:
            if re.search(pattern, stripped, flags=re.IGNORECASE):
                raise ConfigError("SQL uses restricted PostgreSQL file/system/network/control functions")
        return stripped

    def _quote_identifier(self, value: str) -> str:
        if not value or not isinstance(value, str):
            raise ConfigError("Identifier must be a non-empty string")
        parts = value.split(".")
        if any(not part.strip() for part in parts):
            raise ConfigError("Identifier segments must be non-empty")
        return ".".join('"' + part.replace('"', '""') + '"' for part in parts)

    def _build_select_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        table = query.get("table")
        if not table:
            raise ConfigError("table is required when sql is not provided")
        columns = query.get("columns") or ["*"]
        if not isinstance(columns, list) or not columns:
            raise ConfigError("columns must be a non-empty list")
        limit = max(1, min(int(query.get("limit", 1000)), self.MAX_LIMIT))
        schema = query.get("schema")
        table_ref = self._quote_identifier(f"{schema}.{table}" if schema else table)

        rendered_columns = []
        for col in columns:
            if col == "*":
                rendered_columns.append("*")
            else:
                rendered_columns.append(self._quote_identifier(str(col)))

        sql = f"SELECT {', '.join(rendered_columns)} FROM {table_ref}"
        params: List[Any] = []
        where = query.get("where") or {}
        if where:
            if not isinstance(where, dict):
                raise ConfigError("where must be a dict of column -> value")
            clauses = []
            for key, value in where.items():
                if value is None:
                    clauses.append(f"{self._quote_identifier(str(key))} IS NULL")
                else:
                    clauses.append(f"{self._quote_identifier(str(key))} = %s")
                    params.append(value)
            sql += " WHERE " + " AND ".join(clauses)

        order_by = query.get("order_by") or []
        if order_by:
            if not isinstance(order_by, list):
                raise ConfigError("order_by must be a list")
            ordering = []
            for item in order_by:
                if isinstance(item, str):
                    ordering.append(self._quote_identifier(item))
                elif isinstance(item, dict) and item.get("column"):
                    direction = str(item.get("direction", "ASC")).upper()
                    if direction not in {"ASC", "DESC"}:
                        raise ConfigError("order_by.direction must be ASC or DESC")
                    ordering.append(f"{self._quote_identifier(str(item['column']))} {direction}")
                else:
                    raise ConfigError("order_by entries must be strings or {column, direction}")
            sql += " ORDER BY " + ", ".join(ordering)

        sql += " LIMIT %s"
        params.append(limit)
        metadata = {
            "mode": "structured_select",
            "table": table,
            "schema": schema or "public",
            "limit": limit,
        }
        return sql, params, metadata

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        if query.get("sql"):
            sql = self._clean_sql(str(query["sql"]))
            params = query.get("params") or []
            named_params = query.get("named_params")
            if params and named_params:
                raise ConfigError("Use either params or named_params, not both")
            if params not in (None, []) and not isinstance(params, (list, tuple)):
                raise ConfigError("params must be a list or tuple")
            if named_params is not None and not isinstance(named_params, dict):
                raise ConfigError("named_params must be a dict")
            payload = named_params if named_params is not None else params
            metadata = {
                "mode": "sql",
                "readonly_guard": True,
                "parameterized": payload not in (None, [], {}),
            }
            return sql, payload, metadata
        return self._build_select_query(query)

    def _rows_to_records(self, cursor: Any) -> List[dict]:
        description = getattr(cursor, "description", None) or []
        rows = cursor.fetchall() if description else []
        cols = [d[0] for d in description]
        return [dict(zip(cols, row)) for row in rows]

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="postgresql", source_type="database")
        try:
            sql, params, metadata = self._prepare_query(query)
            if query.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"dry_run": True, "sql_preview": sql, "row_count": 0}],
                    {**metadata, "mode": f"{metadata.get('mode', 'sql')}_dry_run"},
                    time.time() - start,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            def _execute_read():
                with self.client.cursor() as cur:
                    if params in (None, [], {}):
                        cur.execute(sql)
                    else:
                        cur.execute(sql, params)
                    records = self._rows_to_records(cur)
                return records

            records, retry_meta = self.with_retry(_execute_read)
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            return self.ok(source, "raw", records, result_metadata, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            return self.fail(
                source,
                str(wrapped),
                time.time() - start,
                code=getattr(wrapped, "code", "exception"),
                details=getattr(wrapped, "details", {}),
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="postgresql", source_type="database")
        try:
            if self.connected and not self.client and self._connect_config.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"test": "configured", "mode": "dry_run", "driver": self._driver_name or "dry_run"}],
                    {"mode": "dry_run"},
                    time.time() - start,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")

            def _run_test():
                with self.client.cursor() as cur:
                    cur.execute("SELECT current_database() AS db, current_user AS current_user, version() AS server_version, 1 AS ok")
                    description = getattr(cur, "description", None) or []
                    row = cur.fetchone() if description else None
                return row, description

            result, retry_meta = self.with_retry(_run_test)
            row, description = result
            if not row:
                raise ReadError("Connection test did not return a row")
            columns = [d[0] for d in description]
            record = dict(zip(columns, row))
            return self.ok(source, "raw", [record], retry_meta, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"))

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate schemas, tables, views and columns from information_schema / pg_catalog.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        sql = """
            SELECT
                c.table_schema,
                c.table_name,
                t.table_type,
                c.column_name,
                c.data_type,
                c.ordinal_position,
                c.is_nullable
            FROM information_schema.columns c
            JOIN information_schema.tables t
              ON t.table_schema = c.table_schema
             AND t.table_name = c.table_name
            WHERE c.table_schema NOT IN ('pg_catalog', 'information_schema')
            ORDER BY c.table_schema, c.table_name, c.ordinal_position
            LIMIT %s
        """
        try:
            with self.client.cursor() as cur:
                cur.execute(sql, (limit,))
                rows = cur.fetchall()
            grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
            for schema_name, table_name, table_type, column_name, data_type, ordinal_position, is_nullable in rows:
                key = (schema_name, table_name, table_type)
                entry = grouped.setdefault(
                    key,
                    {
                        "schema": schema_name,
                        "table": table_name,
                        "table_type": table_type,
                        "columns": [],
                    },
                )
                entry["columns"].append(
                    {
                        "name": column_name,
                        "type": data_type,
                        "ordinal_position": ordinal_position,
                        "nullable": is_nullable == "YES",
                    }
                )
            return list(grouped.values())
        except Exception:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify permissions to information_schema.columns and information_schema.tables.",
                    "default_limit": limit,
                }
            ]
