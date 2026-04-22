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
    PermanentConnectionError,
    ReadError,
    TransientConnectionError,
)
from core.logging import log_event


class SapHanaConnector(BaseConnector):
    connector_id = "sap_hana"
    auth_type = "credentials"
    category = "databases"

    READ_ONLY_PREFIXES = (
        "select",
        "with",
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
        " call ",
        " merge ",
        " upsert ",
        " import ",
        " export ",
        " backup ",
        " restore ",
        " commit ",
        " rollback ",
        " savepoint ",
        " lock ",
        " set schema ",
        " set transaction ",
        " into ",
    )
    FORBIDDEN_CLAUSE_PATTERNS = (
        r"\bfor\s+update\b",
        r"\bfor\s+share\s+lock\b",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bsleep\s*\(",
        r"\bexecute\s+immediate\b",
        r"\bcallproc\s*\(",
    )
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\$#@]*$")
    SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("hdbcli.dbapi")
            self._driver_name = "hdbcli"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "SAP HANA Python driver not installed. Install 'hdbcli' from SAP HANA Client.",
                details={"preferred_driver": "hdbcli", "tried": ["hdbcli.dbapi"]},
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

    def _normalize_string(self, value: Any, *, field: str) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        if ";" in normalized or "\n" in normalized or "\r" in normalized:
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_identifier(self, value: Any, *, field: str) -> str:
        normalized = self._normalize_string(value, field=field)
        if not normalized:
            return ""
        parts = normalized.split(".")
        if any(not self.SAFE_IDENTIFIER_RE.fullmatch(part) for part in parts):
            raise ConfigError(f"{field} contains unsupported characters")
        return normalized

    def _normalize_schema_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError("discover_schemas entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError("discover_schemas must be a comma-separated string or list of strings")
        return [self._normalize_identifier(item, field="discover_schemas entry") for item in items]

    def _hana_bool(self, value: Any) -> str:
        return "true" if bool(value) else "false"

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["host"] = self._normalize_string(normalized.get("host") or normalized.get("address"), field="host")
        normalized["user"] = self._normalize_string(normalized.get("user") or normalized.get("username"), field="user")
        normalized["password"] = normalized.get("password")
        normalized["port"] = int(normalized.get("port", 39015))
        normalized["connect_timeout"] = int(normalized.get("connect_timeout", self.timeout_seconds))
        normalized["communication_timeout"] = int(normalized.get("communication_timeout", max(30, self.timeout_seconds * 3)))
        normalized["autocommit"] = self._parse_bool(normalized.get("autocommit"), default=False)
        normalized["readonly"] = self._parse_bool(normalized.get("readonly"), default=True)
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["current_schema"] = self._normalize_identifier(normalized.get("current_schema") or normalized.get("currentSchema"), field="current_schema")
        normalized["discover_schemas"] = self._normalize_schema_list(normalized.get("discover_schemas"))
        normalized["encrypt"] = self._parse_bool(normalized.get("encrypt"), default=int(normalized["port"]) == 443)
        normalized["ssl_validate_certificate"] = self._parse_bool(normalized.get("ssl_validate_certificate"), default=normalized["encrypt"])
        normalized["ssl_trust_store"] = self._normalize_string(normalized.get("ssl_trust_store") or normalized.get("sslTrustStore"), field="ssl_trust_store")
        normalized["ssl_hostname_in_certificate"] = self._normalize_string(normalized.get("ssl_hostname_in_certificate") or normalized.get("sslHostNameInCertificate"), field="ssl_hostname_in_certificate")
        normalized["reconnect"] = self._parse_bool(normalized.get("reconnect"), default=True)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)

        self.require(normalized, ["host", "user", "password"])
        if not self.SAFE_HOST_RE.fullmatch(normalized["host"]):
            raise ConfigError("host contains unsupported characters")
        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["connect_timeout"] <= 0:
            raise ConfigError("connect_timeout must be > 0")
        if normalized["communication_timeout"] <= 0:
            raise ConfigError("communication_timeout must be > 0")
        if normalized["ssl_trust_store"] and not normalized["encrypt"]:
            raise ConfigError("ssl_trust_store requires encrypt=true")
        if normalized["ssl_validate_certificate"] and not normalized["encrypt"]:
            raise ConfigError("ssl_validate_certificate requires encrypt=true")
        if normalized["ssl_hostname_in_certificate"] and not normalized["encrypt"]:
            raise ConfigError("ssl_hostname_in_certificate requires encrypt=true")
        return normalized

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "address": config["host"],
            "port": config["port"],
            "user": config["user"],
            "password": config["password"],
            "connecttimeout": config["connect_timeout"],
            "communicationtimeout": config["communication_timeout"],
            "reconnect": self._hana_bool(config.get("reconnect", True)),
        }
        if config.get("current_schema"):
            kwargs["CURRENTSCHEMA"] = config["current_schema"]
        if config.get("encrypt"):
            kwargs["encrypt"] = self._hana_bool(config["encrypt"])
            kwargs["sslValidateCertificate"] = self._hana_bool(config.get("ssl_validate_certificate", True))
            if config.get("ssl_trust_store"):
                kwargs["sslTrustStore"] = config["ssl_trust_store"]
            if config.get("ssl_hostname_in_certificate"):
                kwargs["sslHostNameInCertificate"] = config["ssl_hostname_in_certificate"]
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in ["authentication failed", "invalid user", "invalid password", "user is locked", "authentication", "not authorized"]):
            return AuthError(str(exc))
        if any(marker in message for marker in ["timed out", "timeout", "connection refused", "connection reset", "temporarily unavailable", "communication link failure", "connection failed", "connection closed"]):
            return TransientConnectionError(str(exc))
        if any(marker in name for marker in ["operationalerror", "interfaceerror", "timeout"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _apply_session_settings(self, conn: Any, config: Dict[str, Any]) -> None:
        try:
            setautocommit = getattr(conn, "setautocommit", None)
            if callable(setautocommit):
                setautocommit(bool(config.get("autocommit", False)))
        except Exception:
            pass

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            self.source(
                host=config["host"],
                source_type="database",
                vendor="sap_hana",
                extra={
                    "port": config["port"],
                    "encrypt": config.get("encrypt", False),
                    "current_schema": config.get("current_schema") or None,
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
            log_event("info", "sap_hana.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self._apply_session_settings(conn, config)
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "sap_hana.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "sap_hana.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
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
                raise ConfigError("SQL uses restricted functions or imperative execution patterns")
        return stripped

    def _quote_identifier(self, value: str) -> str:
        if not value or not isinstance(value, str):
            raise ConfigError("Identifier must be a non-empty string")
        parts = value.split(".")
        if any(not part.strip() for part in parts):
            raise ConfigError("Identifier segments must be non-empty")
        for part in parts:
            stripped = part.strip()
            if stripped != "*" and not self.SAFE_IDENTIFIER_RE.fullmatch(stripped):
                raise ConfigError("Identifier contains unsupported characters")
        return ".".join('"' + part.strip().replace('"', '""') + '"' for part in parts)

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
                    clauses.append(f"{self._quote_identifier(str(key))} = ?")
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

        sql += " LIMIT ?"
        params.append(limit)
        metadata = {
            "mode": "structured_select",
            "table": table,
            "schema": schema or config_schema_default(query, self._connect_config),
            "limit": limit,
        }
        return sql, params, metadata

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any] | Dict[str, Any], Dict[str, Any]]:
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
        source = self._last_source or self.source(vendor="sap_hana", source_type="database")
        try:
            sql, params, metadata = self._prepare_query(query)
            if query.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "dry_run": True,
                        "sql_preview": sql,
                        "params_preview": list(params) if isinstance(params, (list, tuple)) else params,
                        "row_count": 0,
                    }],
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

            log_event("info", "sap_hana.read.start", connector=self.connector_id, source=source, metadata=metadata)
            records, retry_meta = self.with_retry(_execute_read)
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            log_event("info", "sap_hana.read.ok", connector=self.connector_id, source=source, metadata=result_metadata)
            return self.ok(source, "raw", records, result_metadata, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "sap_hana.read.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(
                source,
                str(wrapped),
                time.time() - start,
                code=getattr(wrapped, "code", "exception"),
                details=getattr(wrapped, "details", {}),
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="sap_hana", source_type="database")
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
                    cur.execute(
                        "SELECT CURRENT_USER AS CURRENT_USER, CURRENT_SCHEMA AS CURRENT_SCHEMA, CURRENT_UTCTIMESTAMP AS CURRENT_UTCTIMESTAMP FROM DUMMY"
                    )
                    description = getattr(cur, "description", None) or []
                    row = cur.fetchone() if description else None
                return row, description

            log_event("info", "sap_hana.test.start", connector=self.connector_id, source=source)
            result, retry_meta = self.with_retry(_run_test)
            row, description = result
            if not row:
                raise ReadError("Connection test did not return a row")
            columns = [d[0] for d in description]
            record = dict(zip(columns, row))
            log_event("info", "sap_hana.test.ok", connector=self.connector_id, source=source, metadata=retry_meta)
            return self.ok(source, "raw", [record], retry_meta, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "sap_hana.test.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"))

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate schemas, tables, views and columns from SYS.TABLES/SYS.TABLE_COLUMNS and SYS.VIEWS/SYS.VIEW_COLUMNS. Use discover_schemas to narrow scope when catalog permissions are limited.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        discover_schemas = list(self._connect_config.get("discover_schemas") or [])
        schema_filter = ""
        schema_params: List[Any] = []
        if discover_schemas:
            placeholders = ", ".join("?" for _ in discover_schemas)
            schema_filter = f" AND base_schema IN ({placeholders})"
            schema_params = discover_schemas

        sql = f"""
            SELECT * FROM (
                SELECT
                    t.SCHEMA_NAME AS base_schema,
                    t.TABLE_NAME AS OBJECT_NAME,
                    t.TABLE_TYPE AS OBJECT_TYPE,
                    c.COLUMN_NAME,
                    c.DATA_TYPE_NAME,
                    c.POSITION,
                    c.IS_NULLABLE
                FROM SYS.TABLES t
                LEFT JOIN SYS.TABLE_COLUMNS c
                  ON c.SCHEMA_NAME = t.SCHEMA_NAME
                 AND c.TABLE_NAME = t.TABLE_NAME
                WHERE t.SCHEMA_NAME NOT IN ('SYS', '_SYS_STATISTICS', '_SYS_REPO', '_SYS_BI', '_SYS_BIC', '_SYS_XS', 'PUBLIC')
                UNION ALL
                SELECT
                    v.SCHEMA_NAME AS base_schema,
                    v.VIEW_NAME AS OBJECT_NAME,
                    'VIEW' AS OBJECT_TYPE,
                    c.COLUMN_NAME,
                    c.DATA_TYPE_NAME,
                    c.POSITION,
                    c.IS_NULLABLE
                FROM SYS.VIEWS v
                LEFT JOIN SYS.VIEW_COLUMNS c
                  ON c.SCHEMA_NAME = v.SCHEMA_NAME
                 AND c.VIEW_NAME = v.VIEW_NAME
                WHERE v.SCHEMA_NAME NOT IN ('SYS', '_SYS_STATISTICS', '_SYS_REPO', '_SYS_BI', '_SYS_BIC', '_SYS_XS', 'PUBLIC')
            ) catalog
            WHERE 1 = 1{schema_filter}
            ORDER BY base_schema, OBJECT_NAME, POSITION
            LIMIT ?
        """
        try:
            with self.client.cursor() as cur:
                cur.execute(sql, tuple(schema_params + [limit]))
                rows = cur.fetchall()
            grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
            for schema_name, object_name, object_type, column_name, data_type_name, position, is_nullable in rows:
                key = (schema_name, object_name, object_type)
                entry = grouped.setdefault(
                    key,
                    {
                        "schema": schema_name,
                        "table": object_name,
                        "table_type": object_type,
                        "columns": [],
                    },
                )
                if column_name is not None:
                    entry["columns"].append(
                        {
                            "name": column_name,
                            "type": data_type_name,
                            "ordinal_position": position,
                            "nullable": str(is_nullable).upper() in {"TRUE", "YES"},
                        }
                    )
            log_event(
                "info",
                "sap_hana.discover.ok",
                connector=self.connector_id,
                source=self._last_source,
                metadata={"objects": len(grouped), "discover_limit": limit, "discover_schemas": discover_schemas or None},
            )
            return list(grouped.values())
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "sap_hana.discover.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify permissions on SYS.TABLES, SYS.TABLE_COLUMNS, SYS.VIEWS and SYS.VIEW_COLUMNS, or narrow scope with discover_schemas.",
                    "default_limit": limit,
                    "error": str(wrapped),
                }
            ]


def config_schema_default(query: Dict[str, Any], connect_config: Dict[str, Any]) -> str:
    if query.get("schema"):
        return str(query["schema"])
    if connect_config.get("current_schema"):
        return str(connect_config["current_schema"])
    return "current_schema"
