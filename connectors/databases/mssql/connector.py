from __future__ import annotations

import importlib
import re
import struct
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


class MssqlConnector(BaseConnector):
    connector_id = "mssql"
    auth_type = "credentials"
    category = "databases"
    timeout_seconds = 20

    ACCESS_TOKEN_ATTR = 1256  # SQL_COPT_SS_ACCESS_TOKEN
    DEFAULT_DRIVER = "ODBC Driver 18 for SQL Server"
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000
    READ_ONLY_PREFIXES = (
        "select",
        "with",
        "exec sp_help",
        "execute sp_help",
        "sp_help",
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
        " backup ",
        " restore ",
        " attach ",
        " detach ",
        " dbcc ",
        " reconfigure ",
        " shutdown ",
        " kill ",
        " use ",
        " begin tran",
        " begin transaction",
        " commit ",
        " rollback ",
        " save transaction ",
        " set identity_insert ",
        " setuser ",
        " bulk insert ",
        " bcp ",
        " into ",
    )
    FORBIDDEN_CLAUSE_PATTERNS = (
        r"\bfor\s+update\b",
        r"\bwith\s*\(\s*xlock\s*\)",
        r"\bwith\s*\(\s*tablockx\s*\)",
        r"\bwith\s*\(\s*holdlock\s*\)",
        r"\bwith\s*\(\s*updlock\s*\)",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bxp_cmdshell\b",
        r"\bsp_configure\b",
        r"\bopenrowset\s*\(",
        r"\bopendatasource\s*\(",
        r"\bopenquery\s*\(",
        r"\bwaitfor\b",
        r"\brestore\s+database\b",
        r"\bbackup\s+database\b",
        r"\bexec(?:ute)?\s+\w+\.\.xp_",
        r"\bsys\.xp_",
    )
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_@$#]*$")
    SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
    SAFE_APP_RE = re.compile(r"^[A-Za-z0-9._\- ]+$")
    SAFE_QUERY_TIMEOUT_RE = re.compile(r"^\d+$")

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("pyodbc")
            self._driver_name = "pyodbc"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "SQL Server Python driver not installed. Install 'pyodbc' and an ODBC SQL Server driver such as 'ODBC Driver 18 for SQL Server'.",
                details={"preferred_driver": "pyodbc", "tried": ["pyodbc"], "os_dependency": "microsoft msodbcsql18 or compatible ODBC SQL Server driver"},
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

    def _normalize_string(self, value: Any, *, field: str, allow_empty: bool = True) -> str:
        if value in (None, ""):
            if allow_empty:
                return ""
            raise ConfigError(f"{field} is required")
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            if allow_empty:
                return ""
            raise ConfigError(f"{field} must not be empty")
        if ";" in normalized or "\n" in normalized or "\r" in normalized:
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_identifier(self, value: Any, *, field: str, allow_empty: bool = True) -> str:
        if value in (None, ""):
            if allow_empty:
                return ""
            raise ConfigError(f"{field} is required")
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            if allow_empty:
                return ""
            raise ConfigError(f"{field} must not be empty")
        parts = normalized.split(".")
        if any(not self.SAFE_IDENTIFIER_RE.fullmatch(part) for part in parts):
            raise ConfigError(f"{field} contains unsupported characters")
        return normalized

    def _pack_access_token(self, token: str) -> bytes:
        if not isinstance(token, str) or not token.strip():
            raise ConfigError("access_token must be a non-empty string")
        token_bytes = token.encode("utf-16-le")
        return struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["dsn"] = self._normalize_string(normalized.get("dsn"), field="dsn")
        normalized["host"] = self._normalize_string(normalized.get("host") or normalized.get("server"), field="host")
        normalized["port"] = int(normalized.get("port", 1433))
        normalized["database"] = self._normalize_identifier(normalized.get("database") or normalized.get("dbname"), field="database")
        normalized["user"] = self._normalize_string(normalized.get("user") or normalized.get("username") or normalized.get("uid"), field="user")
        normalized["password"] = normalized.get("password") or normalized.get("pwd")
        normalized["driver"] = self._normalize_string(normalized.get("driver") or self.DEFAULT_DRIVER, field="driver", allow_empty=False)
        normalized["application_name"] = self._normalize_string(normalized.get("application_name") or normalized.get("app") or "trim-mssql-connector", field="application_name", allow_empty=False)
        normalized["workstation_id"] = self._normalize_string(normalized.get("workstation_id") or normalized.get("wsid"), field="workstation_id")
        normalized["encrypt"] = self._parse_bool(normalized.get("encrypt"), default=True)
        normalized["trust_server_certificate"] = self._parse_bool(normalized.get("trust_server_certificate"), default=False)
        normalized["readonly"] = self._parse_bool(normalized.get("readonly"), default=True)
        normalized["autocommit"] = self._parse_bool(normalized.get("autocommit"), default=False)
        normalized["mars"] = self._parse_bool(normalized.get("mars") or normalized.get("mars_connection"), default=False)
        normalized["trusted_connection"] = self._parse_bool(normalized.get("trusted_connection"), default=False)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)
        normalized["login_timeout"] = int(normalized.get("login_timeout", self.timeout_seconds))
        normalized["query_timeout"] = int(normalized.get("query_timeout", max(30, self.timeout_seconds * 3)))
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["authentication"] = self._normalize_string(normalized.get("authentication"), field="authentication")
        normalized["access_token"] = normalized.get("access_token") or normalized.get("token")

        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["login_timeout"] <= 0:
            raise ConfigError("login_timeout must be > 0")
        if normalized["query_timeout"] <= 0:
            raise ConfigError("query_timeout must be > 0")
        if not normalized["dsn"] and not normalized["host"]:
            raise ConfigError("Either dsn or host is required")
        if normalized["host"] and not self.SAFE_HOST_RE.fullmatch(normalized["host"]):
            raise ConfigError("host contains unsupported characters")
        if normalized["application_name"] and not self.SAFE_APP_RE.fullmatch(normalized["application_name"]):
            raise ConfigError("application_name contains unsupported characters")
        if normalized["workstation_id"] and not self.SAFE_APP_RE.fullmatch(normalized["workstation_id"]):
            raise ConfigError("workstation_id contains unsupported characters")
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
            normalized["access_token_bytes"] = self._pack_access_token(normalized["access_token"])
        return normalized

    def _build_connection_string(self, config: Dict[str, Any]) -> str:
        if config.get("dsn"):
            parts = [f"DSN={config['dsn']}"]
        else:
            server = config["host"]
            if config.get("port"):
                server = f"{server},{config['port']}"
            parts = [f"DRIVER={{{config['driver']}}}", f"SERVER={server}"]

        if config.get("database"):
            parts.append(f"DATABASE={config['database']}")
        if config.get("application_name"):
            parts.append(f"APP={config['application_name']}")
        if config.get("workstation_id"):
            parts.append(f"WSID={config['workstation_id']}")
        parts.append(f"Encrypt={'yes' if config.get('encrypt', True) else 'no'}")
        parts.append(f"TrustServerCertificate={'yes' if config.get('trust_server_certificate', False) else 'no'}")
        parts.append(f"MARS_Connection={'yes' if config.get('mars', False) else 'no'}")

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

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in [
            "login failed",
            "authentication failed",
            "invalid authorization specification",
            "password did not match",
            "token is expired",
            "token contains invalid signature",
            "cannot generate sspi context",
            "not associated with a trusted sql server connection",
            "aadsts",
            "access denied",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timeout",
            "timed out",
            "login timeout expired",
            "connection refused",
            "communication link failure",
            "transport-level error",
            "server is unavailable",
            "temporarily unavailable",
            "deadlock victim",
            "could not open a connection",
            "tcp provider",
            "network-related",
            "connection reset",
        ]):
            return TransientConnectionError(str(exc))
        if any(marker in name for marker in ["operationalerror", "interfaceerror", "timeout"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _apply_session_settings(self, conn: Any, config: Dict[str, Any]) -> None:
        try:
            conn.timeout = int(config.get("query_timeout", max(30, self.timeout_seconds * 3)))
        except Exception:
            pass

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            source_host = config.get("host") or f"dsn:{config.get('dsn', 'redacted')}"
            self.source(
                host=source_host,
                source_type="database",
                vendor="sql_server",
                extra={
                    "port": config.get("port", 1433),
                    "database": config.get("database") or None,
                    "driver_hint": config.get("driver"),
                    "encrypt": config.get("encrypt", True),
                    "trust_server_certificate": config.get("trust_server_certificate", False),
                    "authentication": config.get("authentication") or ("access_token" if config.get("access_token") else ("trusted_connection" if config.get("trusted_connection") else "sql_password")),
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
            kwargs = self._connect_kwargs(config)
            log_event("info", "mssql.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self._apply_session_settings(conn, config)
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "mssql.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "mssql.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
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
                raise ConfigError("SQL uses restricted SQL Server administrative or external-access patterns")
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
        return ".".join(f"[{part.strip().replace(']', ']]')}]" for part in parts)

    def _build_select_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        table = query.get("table")
        if not table:
            raise ConfigError("table is required when sql is not provided")
        columns = query.get("columns") or ["*"]
        if not isinstance(columns, list) or not columns:
            raise ConfigError("columns must be a non-empty list")
        limit = max(1, min(int(query.get("limit", 1000)), self.MAX_LIMIT))
        schema = query.get("schema") or "dbo"
        table_ref = self._quote_identifier(f"{schema}.{table}")

        rendered_columns = []
        for col in columns:
            if col == "*":
                rendered_columns.append("*")
            else:
                rendered_columns.append(self._quote_identifier(str(col)))

        sql = f"SELECT TOP {limit} {', '.join(rendered_columns)} FROM {table_ref}"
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

        metadata = {
            "mode": "structured_select",
            "database": self._connect_config.get("database") or "current_database",
            "schema": schema,
            "table": table,
            "limit": limit,
        }
        return sql, params, metadata

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        if query.get("sql"):
            sql = self._clean_sql(str(query["sql"]))
            params = query.get("params") or []
            if query.get("named_params") is not None:
                raise ConfigError("named_params is not supported for pyodbc/SQL Server; use positional params")
            if params not in (None, []) and not isinstance(params, (list, tuple)):
                raise ConfigError("params must be a list or tuple")
            metadata = {
                "mode": "sql",
                "readonly_guard": True,
                "parameterized": params not in (None, []),
            }
            return sql, list(params) if isinstance(params, tuple) else params, metadata
        return self._build_select_query(query)

    def _rows_to_records(self, cursor: Any) -> List[dict]:
        description = getattr(cursor, "description", None) or []
        rows = cursor.fetchall() if description else []
        cols = [d[0] for d in description]
        return [dict(zip(cols, row)) for row in rows]

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="sql_server", source_type="database")
        try:
            sql, params, metadata = self._prepare_query(query)
            if query.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"dry_run": True, "sql_preview": sql, "params_preview": list(params) if isinstance(params, (list, tuple)) else params, "row_count": 0}],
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
                    return self._rows_to_records(cur)

            log_event("info", "mssql.read.start", connector=self.connector_id, source=source, metadata=metadata)
            records, retry_meta = self.with_retry(_execute_read)
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            log_event("info", "mssql.read.ok", connector=self.connector_id, source=source, metadata=result_metadata)
            return self.ok(source, "raw", records, result_metadata, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "mssql.read.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(
                source,
                str(wrapped),
                time.time() - start,
                code=getattr(wrapped, "code", "exception"),
                details=getattr(wrapped, "details", {}),
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="sql_server", source_type="database")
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
                        "SELECT DB_NAME() AS database_name, SUSER_SNAME() AS login_name, @@SERVERNAME AS server_name, @@VERSION AS server_version"
                    )
                    description = getattr(cur, "description", None) or []
                    row = cur.fetchone() if description else None
                return row, description

            log_event("info", "mssql.test.start", connector=self.connector_id, source=source)
            result, retry_meta = self.with_retry(_run_test)
            row, description = result
            if not row:
                raise ReadError("Connection test did not return a row")
            columns = [d[0] for d in description]
            record = dict(zip(columns, row))
            log_event("info", "mssql.test.ok", connector=self.connector_id, source=source, metadata=retry_meta)
            return self.ok(source, "raw", [record], retry_meta, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "mssql.test.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"))

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate schemas, tables, views and columns from INFORMATION_SCHEMA.TABLES/COLUMNS and sys.schemas.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        sql = """
            SELECT TOP {limit}
                t.TABLE_CATALOG,
                t.TABLE_SCHEMA,
                t.TABLE_NAME,
                t.TABLE_TYPE,
                c.COLUMN_NAME,
                c.DATA_TYPE,
                c.ORDINAL_POSITION,
                c.IS_NULLABLE
            FROM INFORMATION_SCHEMA.TABLES t
            LEFT JOIN INFORMATION_SCHEMA.COLUMNS c
              ON c.TABLE_CATALOG = t.TABLE_CATALOG
             AND c.TABLE_SCHEMA = t.TABLE_SCHEMA
             AND c.TABLE_NAME = t.TABLE_NAME
            WHERE t.TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA', 'sys')
            ORDER BY t.TABLE_SCHEMA, t.TABLE_NAME, c.ORDINAL_POSITION
        """.strip().format(limit=limit)
        grouped: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
        try:
            with self.client.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()
            for catalog, schema_name, table_name, table_type, column_name, data_type, ordinal_position, is_nullable in rows:
                key = (catalog, schema_name, table_name, table_type)
                entry = grouped.setdefault(
                    key,
                    {
                        "database": catalog,
                        "schema": schema_name,
                        "table": table_name,
                        "table_type": table_type,
                        "columns": [],
                    },
                )
                if column_name is not None:
                    entry["columns"].append(
                        {
                            "name": column_name,
                            "type": data_type,
                            "ordinal_position": ordinal_position,
                            "nullable": str(is_nullable).upper() == "YES",
                        }
                    )
            log_event("info", "mssql.discover.ok", connector=self.connector_id, source=self._last_source, metadata={"objects": len(grouped), "discover_limit": limit})
            return list(grouped.values())
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "mssql.discover.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify permissions on INFORMATION_SCHEMA.TABLES and INFORMATION_SCHEMA.COLUMNS.",
                    "default_limit": limit,
                    "error": str(wrapped),
                }
            ]
