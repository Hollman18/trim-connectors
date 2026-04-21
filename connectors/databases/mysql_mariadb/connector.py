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


class MysqlMariadbConnector(BaseConnector):
    connector_id = "mysql_mariadb"
    auth_type = "credentials"
    category = "databases"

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
        " replace ",
        " upsert ",
        " merge ",
        " drop ",
        " alter ",
        " truncate ",
        " create ",
        " rename ",
        " grant ",
        " revoke ",
        " repair ",
        " optimize ",
        " analyze ",
        " checksum ",
        " flush ",
        " reset ",
        " lock tables ",
        " unlock tables ",
        " handler ",
        " load data ",
        " load xml ",
        " do ",
        " call ",
        " set ",
        " use ",
        " xa ",
        " install plugin ",
        " uninstall plugin ",
        " install component ",
        " uninstall component ",
        " purge ",
        " restart ",
    )
    FORBIDDEN_CLAUSE_PATTERNS = (
        r"\bfor\s+update\b",
        r"\block\s+in\s+share\s+mode\b",
        r"\binto\s+outfile\b",
        r"\binto\s+dumpfile\b",
    )
    DANGEROUS_FUNCTION_PATTERNS = (
        r"\bload_file\s*\(",
        r"\bsleep\s*\(",
        r"\bbenchmark\s*\(",
        r"\bget_lock\s*\(",
        r"\brelease_lock\s*\(",
        r"\bis_used_lock\s*\(",
        r"\bis_free_lock\s*\(",
        r"\bmaster_pos_wait\s*\(",
        r"\bsource_pos_wait\s*\(",
        r"\bname_const\s*\(",
    )
    SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_$]+$")
    SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
    SAFE_TLS_VERSION_RE = re.compile(r"^TLSv1(?:\.[0-3])?$")
    DEFAULT_DISCOVER_LIMIT = 100
    MAX_LIMIT = 10000
    DEFAULT_EXCLUDED_SCHEMAS = ["information_schema", "mysql", "performance_schema", "sys"]

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("pymysql")
            self._driver_name = "pymysql"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "MySQL/MariaDB Python driver not installed. Install 'PyMySQL'.",
                details={"preferred_driver": "PyMySQL", "tried": ["pymysql"]},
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

    def _normalize_identifier(self, value: Any, *, field: str, allow_dotted: bool = False) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        parts = normalized.split(".") if allow_dotted else [normalized]
        if any(not self.SAFE_IDENTIFIER_RE.fullmatch(part) for part in parts):
            raise ConfigError(f"{field} contains unsupported characters")
        return normalized

    def _normalize_schema_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return list(self.DEFAULT_EXCLUDED_SCHEMAS)
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError("exclude_schemas entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError("exclude_schemas must be a comma-separated string or list of strings")
        return [self._normalize_identifier(item, field="exclude_schemas entry") for item in items]

    def _normalize_tls_versions(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError("tls_versions entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError("tls_versions must be a string or list of strings")
        for item in items:
            if not self.SAFE_TLS_VERSION_RE.fullmatch(item):
                raise ConfigError("tls_versions contains unsupported value")
        return items

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["host"] = (normalized.get("host") or "").strip()
        normalized["user"] = normalized.get("user") or normalized.get("username")
        if isinstance(normalized.get("user"), str):
            normalized["user"] = normalized["user"].strip()
        normalized["password"] = normalized.get("password")
        normalized["database"] = (
            normalized.get("database")
            or normalized.get("dbname")
            or normalized.get("db")
            or ""
        )
        normalized["database"] = self._normalize_identifier(normalized.get("database"), field="database")
        normalized["port"] = int(normalized.get("port", 3306))
        normalized["connect_timeout"] = int(normalized.get("connect_timeout", self.timeout_seconds))
        normalized["read_timeout"] = int(normalized.get("read_timeout", max(30, self.timeout_seconds * 3)))
        normalized["write_timeout"] = int(normalized.get("write_timeout", max(30, self.timeout_seconds * 3)))
        normalized["charset"] = (normalized.get("charset") or "utf8mb4").strip()
        normalized["collation"] = (normalized.get("collation") or "").strip()
        normalized["autocommit"] = self._parse_bool(normalized.get("autocommit"), default=True)
        normalized["readonly"] = self._parse_bool(normalized.get("readonly"), default=True)
        normalized["ssl_disabled"] = self._parse_bool(normalized.get("ssl_disabled"), default=False)
        normalized["ssl_verify_cert"] = self._parse_bool(normalized.get("ssl_verify_cert"), default=False)
        normalized["ssl_verify_identity"] = self._parse_bool(normalized.get("ssl_verify_identity"), default=False)
        normalized["ssl_ca"] = normalized.get("ssl_ca") or normalized.get("sslrootcert")
        normalized["ssl_cert"] = normalized.get("ssl_cert") or normalized.get("sslcert")
        normalized["ssl_key"] = normalized.get("ssl_key") or normalized.get("sslkey")
        normalized["ssl_cipher"] = normalized.get("ssl_cipher") or normalized.get("sslcipher")
        normalized["tls_versions"] = self._normalize_tls_versions(normalized.get("tls_versions"))
        normalized["auth_plugin_map"] = normalized.get("auth_plugin_map") or {}
        normalized["server_public_key"] = normalized.get("server_public_key")
        normalized["program_name"] = normalized.get("program_name") or "trim-mysql-mariadb-connector"
        normalized["init_command"] = normalized.get("init_command") or ""
        normalized["cursorclass"] = normalized.get("cursorclass")
        normalized["discover_limit"] = max(1, min(int(normalized.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT)), self.MAX_LIMIT))
        normalized["exclude_schemas"] = self._normalize_schema_list(normalized.get("exclude_schemas"))
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)

        self.require(normalized, ["host", "user", "password"])
        if not self.SAFE_HOST_RE.fullmatch(normalized["host"]):
            raise ConfigError("host contains unsupported characters")
        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["connect_timeout"] <= 0:
            raise ConfigError("connect_timeout must be > 0")
        if normalized["read_timeout"] <= 0:
            raise ConfigError("read_timeout must be > 0")
        if normalized["write_timeout"] <= 0:
            raise ConfigError("write_timeout must be > 0")
        if not normalized["charset"]:
            raise ConfigError("charset must not be empty")
        if normalized["ssl_disabled"] and any(
            normalized.get(key) for key in ("ssl_ca", "ssl_cert", "ssl_key", "ssl_cipher", "tls_versions")
        ):
            raise ConfigError("ssl_disabled cannot be combined with TLS certificate/cipher/version options")
        if normalized["ssl_verify_identity"] and not normalized["ssl_verify_cert"]:
            raise ConfigError("ssl_verify_cert must be true when ssl_verify_identity is enabled")
        if normalized.get("ssl_cert") and not normalized.get("ssl_key"):
            raise ConfigError("ssl_key is required when ssl_cert is provided")
        if normalized.get("ssl_key") and not normalized.get("ssl_cert"):
            raise ConfigError("ssl_cert is required when ssl_key is provided")
        if normalized["ssl_verify_cert"] and not normalized.get("ssl_ca"):
            raise ConfigError("ssl_ca is required when ssl_verify_cert is true")
        if normalized.get("auth_plugin_map") and not isinstance(normalized["auth_plugin_map"], dict):
            raise ConfigError("auth_plugin_map must be a dict")
        if normalized.get("init_command"):
            raise ConfigError("Custom init_command is not allowed in hardened mode")

        return normalized

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "host": config["host"],
            "port": config["port"],
            "user": config["user"],
            "password": config["password"],
            "connect_timeout": config["connect_timeout"],
            "read_timeout": config["read_timeout"],
            "write_timeout": config["write_timeout"],
            "charset": config["charset"],
            "autocommit": config["autocommit"],
            "program_name": config["program_name"],
        }
        if config.get("database"):
            kwargs["database"] = config["database"]
        if config.get("collation"):
            kwargs["collation"] = config["collation"]
        if config.get("server_public_key"):
            kwargs["server_public_key"] = config["server_public_key"]
        if config.get("auth_plugin_map"):
            kwargs["auth_plugin_map"] = config["auth_plugin_map"]
        if config.get("cursorclass"):
            kwargs["cursorclass"] = config["cursorclass"]
        if config.get("ssl_disabled"):
            kwargs["ssl_disabled"] = True
        else:
            ssl_options: Dict[str, Any] = {}
            if config.get("ssl_ca"):
                ssl_options["ca"] = config["ssl_ca"]
            if config.get("ssl_cert"):
                ssl_options["cert"] = config["ssl_cert"]
            if config.get("ssl_key"):
                ssl_options["key"] = config["ssl_key"]
            if config.get("ssl_cipher"):
                ssl_options["cipher"] = config["ssl_cipher"]
            if config.get("tls_versions"):
                ssl_options["tls_versions"] = config["tls_versions"]
            if ssl_options:
                kwargs["ssl"] = ssl_options
            kwargs["ssl_verify_cert"] = config.get("ssl_verify_cert", False)
            kwargs["ssl_verify_identity"] = config.get("ssl_verify_identity", False)
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in [
            "access denied",
            "authentication plugin",
            "using password",
            "not allowed to connect",
            "unknown user",
            "public key retrieval is not allowed",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timeout",
            "timed out",
            "connection refused",
            "can't connect",
            "lost connection",
            "gone away",
            "too many connections",
            "temporary failure",
        ]):
            return TransientConnectionError(str(exc))
        if "operationalerror" in name or "interfaceerror" in name:
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _apply_session_settings(self, conn: Any, config: Dict[str, Any]) -> None:
        try:
            conn.autocommit(bool(config.get("autocommit", True)))
        except Exception:
            try:
                conn.autocommit = bool(config.get("autocommit", True))
            except Exception:
                pass
        if config.get("readonly", True):
            try:
                with conn.cursor() as cur:
                    cur.execute("SET SESSION TRANSACTION READ ONLY")
            except Exception:
                pass

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            source_extra = {
                "port": config.get("port", 3306),
                "database": config.get("database") or "",
                "driver": "dry_run" if config.get("dry_run") else "pymysql",
                "tls": not config.get("ssl_disabled", False),
            }
            self.source(host=config["host"], source_type="database", vendor="mysql_mariadb", extra=source_extra)
            if config.get("dry_run", False):
                self.connected = True
                self._connect_config = config
                self._driver_name = None
                self._driver_module = None
                self._last_source.pop("driver", None)
                return True

            driver = self._load_driver()
            self._last_source["driver"] = self._driver_name
            kwargs = self._connection_kwargs(config)
            log_event("info", "mysql_mariadb.connect.start", connector=self.connector_id, source=self._last_source)
            conn, retry_meta = self.with_retry(lambda: driver.connect(**kwargs))
            self._apply_session_settings(conn, config)
            self.client = conn
            self.connected = True
            self._connect_config = config
            log_event("info", "mysql_mariadb.connect.ok", connector=self.connector_id, retry=retry_meta, source=self._last_source)
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "mysql_mariadb.connect.error", connector=self.connector_id, error=str(wrapped), code=getattr(wrapped, "code", "exception"), source=self._last_source)
            self.connected = False
            self.client = None
            return False

    def _clean_sql(self, sql: str) -> str:
        sql = (sql or "").strip()
        if not sql:
            raise ConfigError("sql must not be empty")
        stripped = sql.rstrip()
        if "--" in stripped or "/*" in stripped or "*/" in stripped or "#" in stripped:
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
                raise ConfigError("Locking/export clauses are not allowed in read-only SQL")
        for pattern in self.DANGEROUS_FUNCTION_PATTERNS:
            if re.search(pattern, stripped, flags=re.IGNORECASE):
                raise ConfigError("SQL uses restricted MySQL/MariaDB file/system/locking functions")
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
        return ".".join("`" + part.replace("`", "``") + "`" for part in parts)

    def _build_select_query(self, query: Dict[str, Any]) -> Tuple[str, Sequence[Any], Dict[str, Any]]:
        table = query.get("table")
        if not table:
            raise ConfigError("table is required when sql is not provided")
        columns = query.get("columns") or ["*"]
        if not isinstance(columns, list) or not columns:
            raise ConfigError("columns must be a non-empty list")
        limit = max(1, min(int(query.get("limit", 1000)), self.MAX_LIMIT))
        schema = query.get("schema") or self._connect_config.get("database") or ""
        table_ref = self._quote_identifier(f"{schema}.{table}" if schema else str(table))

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
            "schema": schema or "",
            "limit": limit,
        }
        return sql, params, metadata

    def _prepare_query(self, query: Dict[str, Any]) -> Tuple[str, Any, Dict[str, Any]]:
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
        source = self._last_source or self.source(vendor="mysql_mariadb", source_type="database")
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
        source = self._last_source or self.source(vendor="mysql_mariadb", source_type="database")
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
                        "SELECT DATABASE() AS db, CURRENT_USER() AS current_user, VERSION() AS server_version, @@version_comment AS version_comment, 1 AS ok"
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
            return self.fail(source, str(wrapped), time.time() - start, code=getattr(wrapped, "code", "exception"))

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Connect first to enumerate databases, tables, views and columns from information_schema.",
                    "default_limit": self.DEFAULT_DISCOVER_LIMIT,
                    "excluded_schemas": list(self.DEFAULT_EXCLUDED_SCHEMAS),
                }
            ]

        limit = int(self._connect_config.get("discover_limit", self.DEFAULT_DISCOVER_LIMIT))
        excluded = list(self._connect_config.get("exclude_schemas", self.DEFAULT_EXCLUDED_SCHEMAS))
        placeholders = ", ".join(["%s"] * len(excluded)) if excluded else ""
        where_excluded = f"AND c.TABLE_SCHEMA NOT IN ({placeholders})" if placeholders else ""
        sql = f"""
            SELECT
                c.TABLE_SCHEMA,
                c.TABLE_NAME,
                t.TABLE_TYPE,
                c.COLUMN_NAME,
                c.DATA_TYPE,
                c.ORDINAL_POSITION,
                c.IS_NULLABLE
            FROM information_schema.COLUMNS c
            JOIN information_schema.TABLES t
              ON t.TABLE_SCHEMA = c.TABLE_SCHEMA
             AND t.TABLE_NAME = c.TABLE_NAME
            WHERE 1=1
              {where_excluded}
            ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION
            LIMIT %s
        """
        params: List[Any] = excluded + [limit]
        try:
            with self.client.cursor() as cur:
                cur.execute(sql, params)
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
                        "nullable": str(is_nullable).upper() == "YES",
                    }
                )
            return list(grouped.values())
        except Exception:
            return [
                {
                    "type": "catalog_discovery",
                    "hint": "Discovery failed; verify permissions to information_schema.COLUMNS and information_schema.TABLES.",
                    "default_limit": limit,
                    "excluded_schemas": excluded,
                }
            ]
