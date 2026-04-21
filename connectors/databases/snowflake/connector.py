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


class SnowflakeConnector(BaseConnector):
    connector_id = "snowflake"
    auth_type = "credentials"
    category = "databases"
    timeout_seconds = 20

    READ_ONLY_PREFIXES = (
        "select",
        "with",
        "show",
        "describe",
        "desc",
        "explain",
    )
    FORBIDDEN_TOKENS = (
        " insert ",
        " update ",
        " delete ",
        " merge ",
        " copy ",
        " put ",
        " get ",
        " remove ",
        " drop ",
        " alter ",
        " truncate ",
        " create ",
        " grant ",
        " revoke ",
        " comment ",
        " call ",
        " use ",
        " unset ",
        " begin ",
        " commit ",
        " rollback ",
        " execute task ",
        " undrop ",
        " into ",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bsystem\$[a-z0-9_]+\s*\(",
        r"\bexecute\s+immediate\b",
    )
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_\$]+$")
    SAFE_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
    SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.-]+$")
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000
    AUTHENTICATOR_OPTIONS = {
        "snowflake",
        "externalbrowser",
        "oauth",
        "username_password_mfa",
        "OAUTH_AUTHORIZATION_CODE",
        "OAUTH_CLIENT_CREDENTIALS",
        "WORKLOAD_IDENTITY",
    }

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("snowflake.connector")
            self._driver_name = "snowflake-connector-python"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "Snowflake Python driver not installed. Install 'snowflake-connector-python'.",
                details={"preferred_driver": "snowflake-connector-python", "tried": ["snowflake.connector"]},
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

    def _normalize_identifier(self, value: Any, *, field: str) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        parts = normalized.split(".")
        if any(not self.SAFE_IDENTIFIER_RE.fullmatch(part) for part in parts):
            raise ConfigError(f"{field} contains unsupported characters")
        return normalized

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

    def _normalize_database_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError("discover_databases entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError("discover_databases must be a comma-separated string or list of strings")

        normalized: List[str] = []
        for item in items:
            normalized.append(self._normalize_identifier(item, field="discover_databases entry"))
        return normalized

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["account"] = self._normalize_string(normalized.get("account"), field="account")
        normalized["host"] = self._normalize_string(normalized.get("host"), field="host")
        normalized["user"] = normalized.get("user") or normalized.get("username")
        if isinstance(normalized.get("user"), str):
            normalized["user"] = normalized["user"].strip()
        normalized["password"] = normalized.get("password")
        normalized["database"] = self._normalize_identifier(normalized.get("database"), field="database")
        normalized["schema"] = self._normalize_identifier(normalized.get("schema"), field="schema")
        normalized["warehouse"] = self._normalize_identifier(normalized.get("warehouse"), field="warehouse")
        normalized["role"] = self._normalize_identifier(normalized.get("role"), field="role")
        normalized["application"] = self._normalize_string(normalized.get("application") or "trim-snowflake-connector", field="application")
        normalized["authenticator"] = self._normalize_string(normalized.get("authenticator") or "snowflake", field="authenticator")
        normalized["token"] = normalized.get("token")
        normalized["passcode"] = normalized.get("passcode")
        normalized["private_key_file"] = normalized.get("private_key_file") or normalized.get("private_key_path")
        normalized["private_key_file_pwd"] = normalized.get("private_key_file_pwd") or normalized.get("private_key_passphrase")
        normalized["port"] = int(normalized.get("port", 443))
        normalized["login_timeout"] = int(normalized.get("login_timeout", max(10, self.timeout_seconds)))
        normalized["network_timeout"] = int(normalized.get("network_timeout", max(30, self.timeout_seconds * 3)))
        normalized["socket_timeout"] = int(normalized.get("socket_timeout", max(30, self.timeout_seconds * 3)))
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["paramstyle"] = self._normalize_string(normalized.get("paramstyle") or "pyformat", field="paramstyle").lower()
        normalized["ocsp_response_cache_filename"] = normalized.get("ocsp_response_cache_filename")
        normalized["timezone"] = normalized.get("timezone")
        normalized["session_parameters"] = normalized.get("session_parameters") or {}
        normalized["validate_default_parameters"] = self._parse_bool(normalized.get("validate_default_parameters"), default=True)
        normalized["client_session_keep_alive"] = self._parse_bool(normalized.get("client_session_keep_alive"), default=False)
        normalized["client_prefetch_threads"] = int(normalized.get("client_prefetch_threads", 4))
        normalized["client_fetch_use_mp"] = self._parse_bool(normalized.get("client_fetch_use_mp"), default=False)
        normalized["arrow_number_to_decimal"] = self._parse_bool(normalized.get("arrow_number_to_decimal"), default=False)
        normalized["insecure_mode"] = self._parse_bool(normalized.get("insecure_mode"), default=False)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)
        normalized["discover_databases"] = self._normalize_database_list(normalized.get("discover_databases"))

        if not normalized.get("account") and not normalized.get("host"):
            raise ConfigError("Either account or host is required")
        if normalized.get("account") and not self.SAFE_ACCOUNT_RE.fullmatch(normalized["account"]):
            raise ConfigError("account contains unsupported characters")
        if normalized.get("host") and not self.SAFE_HOST_RE.fullmatch(normalized["host"]):
            raise ConfigError("host contains unsupported characters")
        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["login_timeout"] <= 0:
            raise ConfigError("login_timeout must be > 0")
        if normalized["network_timeout"] <= 0:
            raise ConfigError("network_timeout must be > 0")
        if normalized["socket_timeout"] <= 0:
            raise ConfigError("socket_timeout must be > 0")
        if normalized["client_prefetch_threads"] <= 0:
            raise ConfigError("client_prefetch_threads must be > 0")
        if normalized["paramstyle"] not in {"pyformat", "qmark", "numeric", "format"}:
            raise ConfigError("paramstyle must be one of pyformat, format, qmark, numeric")
        if normalized["authenticator"] not in self.AUTHENTICATOR_OPTIONS and not normalized["authenticator"].startswith("https://"):
            raise ConfigError("Unsupported authenticator")
        if normalized["schema"] and not normalized["database"]:
            raise ConfigError("database is required when schema is provided")
        if normalized["private_key_file_pwd"] and not normalized["private_key_file"]:
            raise ConfigError("private_key_file is required when private_key_file_pwd is provided")
        if normalized["authenticator"] == "oauth" and not normalized.get("token"):
            raise ConfigError("token is required when authenticator=oauth")
        if normalized["private_key_file"] and normalized.get("password"):
            raise ConfigError("Use either password or private_key_file authentication, not both")
        if not normalized["private_key_file"] and normalized["authenticator"] not in {"oauth", "externalbrowser", "OAUTH_AUTHORIZATION_CODE", "OAUTH_CLIENT_CREDENTIALS", "WORKLOAD_IDENTITY"}:
            self.require(normalized, ["user", "password"])
        elif normalized["private_key_file"]:
            self.require(normalized, ["user", "private_key_file"])
        elif normalized["authenticator"] == "oauth":
            self.require(normalized, ["user", "token"])
        elif normalized["authenticator"] == "externalbrowser":
            self.require(normalized, ["user"])

        if normalized.get("session_parameters") and not isinstance(normalized["session_parameters"], dict):
            raise ConfigError("session_parameters must be a dict")

        if normalized.get("warehouse"):
            normalized["session_parameters"] = {
                **normalized["session_parameters"],
                "QUERY_TAG": normalized["session_parameters"].get("QUERY_TAG") or "trim-snowflake-connector",
            }
        elif not normalized["session_parameters"].get("QUERY_TAG"):
            normalized["session_parameters"]["QUERY_TAG"] = "trim-snowflake-connector"
        return normalized

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        allowed = [
            "account",
            "user",
            "password",
            "host",
            "port",
            "database",
            "schema",
            "warehouse",
            "role",
            "application",
            "authenticator",
            "token",
            "passcode",
            "private_key_file",
            "private_key_file_pwd",
            "login_timeout",
            "network_timeout",
            "socket_timeout",
            "ocsp_response_cache_filename",
            "session_parameters",
            "validate_default_parameters",
            "paramstyle",
            "timezone",
            "client_session_keep_alive",
            "client_prefetch_threads",
            "client_fetch_use_mp",
            "arrow_number_to_decimal",
            "insecure_mode",
        ]
        return {k: config[k] for k in allowed if k in config and config[k] not in (None, "", {}, [])}

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in [
            "incorrect username or password",
            "authentication token has expired",
            "password is empty",
            "jwt token is invalid",
            "failed to connect to db: 250001",
            "mfa",
            "oauth",
            "not authorized",
            "insufficient privileges",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timed out",
            "timeout",
            "connection refused",
            "connection reset",
            "temporary failure",
            "service is unavailable",
            "http 5",
            "bad gateway",
            "gateway timeout",
            "dns",
            "eof occurred in violation of protocol",
            "failed to get the response",
        ]):
            return TransientConnectionError(str(exc))
        if any(marker in name for marker in ["operationalerror", "databaseerror", "interfaceerror", "timeout"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _quote_identifier(self, value: str) -> str:
        if not value or not isinstance(value, str):
            raise ConfigError("Identifier must be a non-empty string")
        parts = value.split(".")
        if any(not part.strip() for part in parts):
            raise ConfigError("Identifier segments must be non-empty")
        for part in parts:
            stripped = part.strip()
            if stripped != '*' and not self.SAFE_IDENTIFIER_RE.fullmatch(stripped):
                raise ConfigError("Identifier contains unsupported characters")
        return ".".join('"' + part.strip().replace('"', '""') + '"' for part in parts)

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            source_host = config.get("host") or f"{config['account']}.snowflakecomputing.com"
            self.source(
                host=source_host,
                source_type="database",
                vendor="snowflake",
                extra={
                    "account": config.get("account") or None,
                    "database": config.get("database") or None,
                    "schema": config.get("schema") or None,
                    "warehouse": config.get("warehouse") or None,
                    "role": config.get("role") or None,
                    "authenticator": config.get("authenticator"),
                    "insecure_mode": config.get("insecure_mode", False),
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
            log_event("info", "snowflake.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "snowflake.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "snowflake.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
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
        for pattern in self.DANGEROUS_FUNCTION_PATTERNS:
            if re.search(pattern, stripped, flags=re.IGNORECASE):
                raise ConfigError("SQL uses restricted Snowflake system/procedural patterns")
        return stripped

    def _build_select_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        table = query.get("table")
        if not table:
            raise ConfigError("table is required when sql is not provided")
        columns = query.get("columns") or ["*"]
        if not isinstance(columns, list) or not columns:
            raise ConfigError("columns must be a non-empty list")
        limit = max(1, min(int(query.get("limit", 1000)), self.MAX_LIMIT))
        database = query.get("database") or self._connect_config.get("database")
        schema = query.get("schema") or self._connect_config.get("schema")

        if database and schema:
            table_ref = self._quote_identifier(f"{database}.{schema}.{table}")
        elif schema:
            table_ref = self._quote_identifier(f"{schema}.{table}")
        else:
            table_ref = self._quote_identifier(str(table))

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
            "database": database or "current_database",
            "schema": schema or "current_schema",
            "table": table,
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
        source = self._last_source or self.source(vendor="snowflake", source_type="database")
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
                    return self._rows_to_records(cur)

            log_event("info", "snowflake.read.start", connector=self.connector_id, source=source, metadata=metadata)
            records, retry_meta = self.with_retry(_execute_read)
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            log_event("info", "snowflake.read.ok", connector=self.connector_id, source=source, metadata=result_metadata)
            return self.ok(source, "raw", records, result_metadata, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "snowflake.read.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(
                source,
                str(wrapped),
                time.time() - start,
                code=getattr(wrapped, "code", "exception"),
                details=getattr(wrapped, "details", {}),
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="snowflake", source_type="database")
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
                        "SELECT CURRENT_ACCOUNT() AS account, CURRENT_USER() AS current_user, CURRENT_ROLE() AS current_role, CURRENT_WAREHOUSE() AS current_warehouse, CURRENT_DATABASE() AS current_database, CURRENT_SCHEMA() AS current_schema"
                    )
                    description = getattr(cur, "description", None) or []
                    row = cur.fetchone() if description else None
                return row, description

            log_event("info", "snowflake.test.start", connector=self.connector_id, source=source)
            result, retry_meta = self.with_retry(_run_test)
            row, description = result
            if not row:
                raise ReadError("Connection test did not return a row")
            columns = [d[0] for d in description]
            record = dict(zip(columns, row))
            log_event("info", "snowflake.test.ok", connector=self.connector_id, source=source, metadata=retry_meta)
            return self.ok(source, "raw", [record], retry_meta, time.time() - start)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "snowflake.test.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"))

    def _discover_target_databases(self) -> List[str]:
        explicit = list(self._connect_config.get("discover_databases") or [])
        if explicit:
            return explicit
        if self._connect_config.get("database"):
            return [self._connect_config["database"]]
        return []

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate schemas, tables, views and columns from <database>.INFORMATION_SCHEMA.TABLES/COLUMNS. Scope discovery with database or discover_databases for predictable permissions.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                }
            ]

        target_databases = self._discover_target_databases()
        if not target_databases:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Set database or discover_databases in connector config to scope INFORMATION_SCHEMA discovery. This connector intentionally avoids claiming account-wide metadata discovery without explicit database scope.",
                    "default_limit": int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)),
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        grouped: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
        try:
            for database_name in target_databases:
                sql = f'''
                    SELECT
                        t.TABLE_CATALOG,
                        t.TABLE_SCHEMA,
                        t.TABLE_NAME,
                        t.TABLE_TYPE,
                        c.COLUMN_NAME,
                        c.DATA_TYPE,
                        c.ORDINAL_POSITION,
                        c.IS_NULLABLE
                    FROM {self._quote_identifier(database_name)}.INFORMATION_SCHEMA.TABLES t
                    LEFT JOIN {self._quote_identifier(database_name)}.INFORMATION_SCHEMA.COLUMNS c
                      ON c.TABLE_CATALOG = t.TABLE_CATALOG
                     AND c.TABLE_SCHEMA = t.TABLE_SCHEMA
                     AND c.TABLE_NAME = t.TABLE_NAME
                    WHERE t.TABLE_SCHEMA <> 'INFORMATION_SCHEMA'
                    ORDER BY t.TABLE_SCHEMA, t.TABLE_NAME, c.ORDINAL_POSITION
                    LIMIT %s
                '''
                with self.client.cursor() as cur:
                    cur.execute(sql, (limit,))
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
            log_event("info", "snowflake.discover.ok", connector=self.connector_id, source=self._last_source, metadata={"database_count": len(target_databases), "objects": len(grouped), "discover_limit": limit})
            return list(grouped.values())
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "snowflake.discover.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify database scope, active warehouse, and permissions on <database>.INFORMATION_SCHEMA.TABLES/COLUMNS.",
                    "default_limit": limit,
                    "error": str(wrapped),
                }
            ]
