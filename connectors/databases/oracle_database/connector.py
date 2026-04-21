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


class OracleDatabaseConnector(BaseConnector):
    connector_id = "oracle_database"
    auth_type = "credentials"
    category = "databases"
    timeout_seconds = 20

    READ_ONLY_PREFIXES = (
        "select",
        "with",
        "explain",
    )
    FORBIDDEN_TOKENS = (
        " insert ",
        " update ",
        " delete ",
        " merge ",
        " upsert ",
        " drop ",
        " alter ",
        " truncate ",
        " create ",
        " grant ",
        " revoke ",
        " comment ",
        " commit ",
        " rollback ",
        " savepoint ",
        " lock table ",
        " begin ",
        " declare ",
        " execute immediate ",
        " call ",
        " dbms_scheduler ",
        " dbms_job ",
        " utl_file ",
        " utl_http ",
        " utl_tcp ",
        " utl_smtp ",
        " into ",
    )
    FORBIDDEN_CLAUSE_PATTERNS = (
        r"\bfor\s+update\b",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bdbms_lock\.sleep\s*\(",
        r"\bdbms_session\.sleep\s*\(",
        r"\bdbms_utility\.exec_ddl_statement\s*\(",
        r"\bdbms_sql\.parse\s*\(",
        r"\bdbms_xmlgen\.getxml\s*\(",
        r"\bdbms_cloud\.",
        r"\butl_inaddr\.",
        r"\bctxsys\.",
    )
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_$#]+$")
    SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000
    _THICK_MODE_INITIALIZED = False

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("oracledb")
            self._driver_name = "oracledb"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "Oracle driver not installed. Install 'oracledb' (python-oracledb).",
                details={"preferred_driver": "oracledb", "tried": ["oracledb"]},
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
        if "\n" in normalized or "\r" in normalized:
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
        return [self._normalize_identifier(item, field="discover_schemas entry").upper() for item in items]

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["username"] = normalized.get("username") or normalized.get("user")
        if isinstance(normalized.get("username"), str):
            normalized["username"] = normalized["username"].strip()
        normalized["password"] = normalized.get("password")
        normalized["host"] = self._normalize_string(normalized.get("host"), field="host")
        normalized["dsn"] = self._normalize_string(normalized.get("dsn"), field="dsn")
        normalized["service_name"] = self._normalize_identifier(normalized.get("service_name"), field="service_name")
        normalized["sid"] = self._normalize_identifier(normalized.get("sid"), field="sid")
        normalized["port"] = int(normalized.get("port", 1521))
        normalized["protocol"] = self._normalize_string(normalized.get("protocol") or "tcp", field="protocol").lower()
        normalized["connect_timeout"] = int(normalized.get("connect_timeout", self.timeout_seconds))
        normalized["transport_connect_timeout"] = int(normalized.get("transport_connect_timeout", normalized["connect_timeout"]))
        normalized["retry_count"] = int(normalized.get("retry_count", 0))
        normalized["retry_delay"] = int(normalized.get("retry_delay", 1))
        normalized["expire_time"] = int(normalized.get("expire_time", 0))
        normalized["stmtcachesize"] = int(normalized.get("stmtcachesize", 20))
        normalized["arraysize"] = int(normalized.get("arraysize", 100))
        normalized["prefetchrows"] = int(normalized.get("prefetchrows", 100))
        normalized["fetch_lobs_as_strings"] = self._parse_bool(normalized.get("fetch_lobs_as_strings"), default=True)
        normalized["ssl_server_dn_match"] = self._parse_bool(normalized.get("ssl_server_dn_match"), default=True)
        normalized["wallet_location"] = normalized.get("wallet_location") or normalized.get("wallet_path")
        normalized["wallet_password"] = normalized.get("wallet_password")
        normalized["config_dir"] = normalized.get("config_dir")
        normalized["ssl_server_cert_dn"] = self._normalize_string(normalized.get("ssl_server_cert_dn"), field="ssl_server_cert_dn")
        normalized["current_schema"] = self._normalize_identifier(normalized.get("current_schema"), field="current_schema").upper()
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["discover_schemas"] = self._normalize_schema_list(normalized.get("discover_schemas"))
        normalized["thin_mode"] = self._parse_bool(normalized.get("thin_mode"), default=True)
        normalized["thick_mode"] = self._parse_bool(normalized.get("thick_mode"), default=False)
        normalized["thick_lib_dir"] = normalized.get("thick_lib_dir") or normalized.get("lib_dir")
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)

        if not normalized.get("dsn"):
            self.require(normalized, ["host"])
            if not normalized.get("service_name") and not normalized.get("sid"):
                raise ConfigError("Either dsn or host + service_name/sid is required")
        if normalized.get("service_name") and normalized.get("sid"):
            raise ConfigError("Use either service_name or sid, not both")
        self.require(normalized, ["username", "password"])

        if normalized["protocol"] not in {"tcp", "tcps"}:
            raise ConfigError("protocol must be tcp or tcps")
        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["connect_timeout"] <= 0:
            raise ConfigError("connect_timeout must be > 0")
        if normalized["transport_connect_timeout"] <= 0:
            raise ConfigError("transport_connect_timeout must be > 0")
        if normalized["retry_count"] < 0:
            raise ConfigError("retry_count must be >= 0")
        if normalized["retry_delay"] < 0:
            raise ConfigError("retry_delay must be >= 0")
        if normalized["expire_time"] < 0:
            raise ConfigError("expire_time must be >= 0")
        if normalized["stmtcachesize"] < 0:
            raise ConfigError("stmtcachesize must be >= 0")
        if normalized["arraysize"] <= 0:
            raise ConfigError("arraysize must be > 0")
        if normalized["prefetchrows"] < 0:
            raise ConfigError("prefetchrows must be >= 0")
        if normalized["wallet_password"] and not normalized.get("wallet_location"):
            raise ConfigError("wallet_location is required when wallet_password is provided")
        if normalized["ssl_server_cert_dn"] and normalized["protocol"] != "tcps":
            raise ConfigError("ssl_server_cert_dn is only valid when protocol=tcps")
        if normalized["protocol"] == "tcps" and not normalized.get("wallet_location") and normalized.get("config_dir"):
            # Allowed, e.g. tnsnames/sqlnet in config_dir. Keep as-is.
            pass
        if normalized["thin_mode"] and normalized["thick_mode"]:
            raise ConfigError("Choose either thin_mode or thick_mode, not both")

        if normalized["host"] and not self.SAFE_HOST_RE.fullmatch(normalized["host"]):
            raise ConfigError("host contains unsupported characters")

        return normalized

    def _escape_descriptor_value(self, value: str) -> str:
        return value.replace("\\", "\\\\").replace(")", "\\)").replace("(", "\\(")

    def _build_dsn(self, config: Dict[str, Any]) -> str:
        if config.get("dsn"):
            return config["dsn"]
        protocol = config.get("protocol", "tcp").upper()
        host = self._escape_descriptor_value(config["host"])
        port = int(config.get("port", 1521))
        connect_target = ""
        if config.get("service_name"):
            connect_target = f"(SERVICE_NAME={self._escape_descriptor_value(config['service_name'])})"
        elif config.get("sid"):
            connect_target = f"(SID={self._escape_descriptor_value(config['sid'])})"
        security = ""
        if protocol == "TCPS":
            security_parts = [f"(SSL_SERVER_DN_MATCH={'ON' if config.get('ssl_server_dn_match', True) else 'OFF'})"]
            if config.get("ssl_server_cert_dn"):
                security_parts.append(f"(SSL_SERVER_CERT_DN={self._escape_descriptor_value(config['ssl_server_cert_dn'])})")
            security = "(SECURITY=" + "".join(security_parts) + ")"
        return (
            "(DESCRIPTION="
            f"(CONNECT_TIMEOUT={int(config.get('connect_timeout', self.timeout_seconds))})"
            f"(TRANSPORT_CONNECT_TIMEOUT={int(config.get('transport_connect_timeout', config.get('connect_timeout', self.timeout_seconds)))})"
            f"(ADDRESS=(PROTOCOL={protocol})(HOST={host})(PORT={port}))"
            f"(CONNECT_DATA={connect_target})"
            f"{security}"
            ")"
        )

    def _init_thick_mode_if_needed(self, driver: Any, config: Dict[str, Any]) -> None:
        if not config.get("thick_mode"):
            return
        if self.__class__._THICK_MODE_INITIALIZED:
            return
        init = getattr(driver, "init_oracle_client", None)
        if init is None:
            raise ConfigError("Installed oracledb driver does not expose init_oracle_client for thick mode")
        kwargs = {}
        if config.get("thick_lib_dir"):
            kwargs["lib_dir"] = config["thick_lib_dir"]
        if config.get("config_dir"):
            kwargs["config_dir"] = config["config_dir"]
        init(**kwargs)
        self.__class__._THICK_MODE_INITIALIZED = True

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "user": config["username"],
            "password": config["password"],
            "dsn": self._build_dsn(config),
        }
        optional = [
            "config_dir",
            "wallet_location",
            "wallet_password",
            "retry_count",
            "retry_delay",
            "expire_time",
            "stmtcachesize",
            "events",
            "disable_oob",
        ]
        for key in optional:
            if key in config and config[key] not in (None, ""):
                kwargs[key] = config[key]
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc

        message = str(exc).lower()
        code = None
        error_obj = None
        try:
            if getattr(exc, "args", None):
                error_obj = exc.args[0]
                code = getattr(error_obj, "code", None)
        except Exception:
            code = None

        auth_codes = {1017, 28000, 28001, 28002, 28218}
        transient_codes = {12170, 12541, 12537, 12535, 12152, 12609}
        permanent_codes = {12154, 12514, 12505, 12545, 1012, 1041}

        if code in auth_codes or any(marker in message for marker in ["ora-01017", "invalid username/password", "ora-28000", "account is locked"]):
            return AuthError(str(exc))
        if code in transient_codes or any(marker in message for marker in ["timed out", "timeout", "no listener", "connection reset", "temporarily", "network adapter could not establish the connection"]):
            return TransientConnectionError(str(exc), details={"oracle_code": code} if code else None)
        if code in permanent_codes:
            return PermanentConnectionError(str(exc), details={"oracle_code": code})
        if any(marker in message for marker in ["ora-12154", "tns:could not resolve", "ora-12514", "listener does not currently know of service requested"]):
            return PermanentConnectionError(str(exc), details={"oracle_code": code} if code else None)
        return PermanentConnectionError(str(exc), details={"oracle_code": code} if code else None)

    def _apply_connection_settings(self, conn: Any, config: Dict[str, Any]) -> None:
        for attr, value in (("stmtcachesize", config.get("stmtcachesize")),):
            if value is None:
                continue
            try:
                setattr(conn, attr, value)
            except Exception:
                pass
        if config.get("current_schema"):
            with conn.cursor() as cur:
                cur.execute(f'ALTER SESSION SET CURRENT_SCHEMA = "{config["current_schema"].replace("\"", "\"\"")}"')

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
                vendor="oracle",
                extra={
                    "port": config.get("port", 1521),
                    "service_name": config.get("service_name") or None,
                    "sid": config.get("sid") or None,
                    "protocol": config.get("protocol"),
                },
            )
            if config.get("dry_run", False):
                self.connected = True
                self._connect_config = config
                self._driver_name = None
                self._driver_module = None
                return True

            driver = self._load_driver()
            self._init_thick_mode_if_needed(driver, config)
            self._last_source["driver"] = self._driver_name
            kwargs = self._connection_kwargs(config)
            log_event("info", "oracle_database.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self._apply_connection_settings(conn, config)
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "oracle_database.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "oracle_database.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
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
                raise ConfigError("SQL uses restricted Oracle packages/functions in hardened mode")
        return stripped

    def _quote_identifier(self, value: str) -> str:
        if not value or not isinstance(value, str):
            raise ConfigError("Identifier must be a non-empty string")
        parts = value.split(".")
        if any(not part.strip() for part in parts):
            raise ConfigError("Identifier segments must be non-empty")
        for part in parts:
            if not self.SAFE_IDENTIFIER_RE.fullmatch(part):
                raise ConfigError("Identifier contains unsupported characters")
        return ".".join('"' + part.replace('"', '""') + '"' for part in parts)

    def _build_select_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        table = query.get("table")
        if not table:
            raise ConfigError("table is required when sql is not provided")
        columns = query.get("columns") or ["*"]
        if not isinstance(columns, list) or not columns:
            raise ConfigError("columns must be a non-empty list")
        limit = max(1, min(int(query.get("limit", 1000)), self.MAX_LIMIT))
        schema = query.get("schema") or self._connect_config.get("current_schema")
        table_ref = self._quote_identifier(f"{schema}.{table}" if schema else table)

        rendered_columns = []
        for col in columns:
            if col == "*":
                rendered_columns.append("*")
            else:
                rendered_columns.append(self._quote_identifier(str(col)))

        base_sql = f"SELECT {', '.join(rendered_columns)} FROM {table_ref}"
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
                    bind_name = f":b{len(params) + 1}"
                    clauses.append(f"{self._quote_identifier(str(key))} = {bind_name}")
                    params.append(value)
            base_sql += " WHERE " + " AND ".join(clauses)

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
            base_sql += " ORDER BY " + ", ".join(ordering)

        limit_bind = f":b{len(params) + 1}"
        sql = f"SELECT * FROM ({base_sql}) WHERE ROWNUM <= {limit_bind}"
        params.append(limit)
        metadata = {
            "mode": "structured_select",
            "table": table,
            "schema": schema or None,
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
            payload = named_params if named_params is not None else list(params)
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

    def _prepare_cursor(self, cursor: Any, config: Dict[str, Any]) -> None:
        for attr in ("arraysize", "prefetchrows"):
            value = config.get(attr)
            if value is None:
                continue
            try:
                setattr(cursor, attr, value)
            except Exception:
                pass
        if config.get("fetch_lobs_as_strings"):
            try:
                cursor.outputtypehandler = getattr(self, "_lob_as_str_output_type_handler")
            except Exception:
                pass

    def _lob_as_str_output_type_handler(self, cursor, metadata):  # pragma: no cover - only used with real driver
        try:
            driver = self._driver_module
            db_type = getattr(metadata, "type_code", None)
            if db_type in {getattr(driver, "DB_TYPE_CLOB", object()), getattr(driver, "DB_TYPE_NCLOB", object())}:
                return cursor.var(driver.DB_TYPE_LONG, arraysize=cursor.arraysize)
        except Exception:
            return None
        return None

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="oracle", source_type="database")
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
                    self._prepare_cursor(cur, self._connect_config)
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
        source = self._last_source or self.source(vendor="oracle", source_type="database")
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
                    self._prepare_cursor(cur, self._connect_config)
                    cur.execute(
                        """
                        SELECT
                            SYS_CONTEXT('USERENV', 'DB_NAME') AS db_name,
                            SYS_CONTEXT('USERENV', 'SERVICE_NAME') AS service_name,
                            SYS_CONTEXT('USERENV', 'SESSION_USER') AS session_user,
                            SYS_CONTEXT('USERENV', 'CURRENT_SCHEMA') AS current_schema,
                            1 AS ok
                        FROM dual
                        """
                    )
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
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"), details=getattr(wrapped, "details", {}))

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate accessible Oracle schemas, tables, views and columns from ALL_TAB_COLUMNS / ALL_OBJECTS.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        discover_schemas = self._connect_config.get("discover_schemas") or []
        params: List[Any] = []
        schema_filter = ""
        if discover_schemas:
            placeholders = []
            for idx, schema_name in enumerate(discover_schemas, start=1):
                placeholders.append(f":schema_{idx}")
                params.append(schema_name.upper())
            schema_filter = f" AND c.owner IN ({', '.join(placeholders)})"

        sql = f"""
            SELECT * FROM (
                SELECT
                    c.owner,
                    c.table_name,
                    o.object_type,
                    c.column_name,
                    c.data_type,
                    c.column_id,
                    c.nullable
                FROM all_tab_columns c
                JOIN all_objects o
                  ON o.owner = c.owner
                 AND o.object_name = c.table_name
                 AND o.object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW')
                WHERE o.temporary = 'N'
                  {schema_filter}
                ORDER BY c.owner, c.table_name, c.column_id
            )
            WHERE ROWNUM <= :trim_limit
        """
        try:
            bind_params: Dict[str, Any] = {f"schema_{idx}": val for idx, val in enumerate(params, start=1)}
            bind_params["trim_limit"] = limit
            with self.client.cursor() as cur:
                self._prepare_cursor(cur, self._connect_config)
                cur.execute(sql, bind_params)
                rows = cur.fetchall()
            grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
            for owner, table_name, object_type, column_name, data_type, column_id, nullable in rows:
                key = (owner, table_name, object_type)
                entry = grouped.setdefault(
                    key,
                    {
                        "schema": owner,
                        "table": table_name,
                        "table_type": object_type,
                        "columns": [],
                    },
                )
                entry["columns"].append(
                    {
                        "name": column_name,
                        "type": data_type,
                        "ordinal_position": column_id,
                        "nullable": nullable == "Y",
                    }
                )
            return list(grouped.values())
        except Exception:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify permissions on ALL_TAB_COLUMNS / ALL_OBJECTS or scope discover_schemas to accessible owners.",
                    "default_limit": limit,
                }
            ]
