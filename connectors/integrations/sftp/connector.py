from __future__ import annotations

import base64
import importlib
import os
import posixpath
import socket
import stat
import time
from typing import Any, Dict, List, Optional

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


class SFTPConnector(BaseConnector):
    connector_id = "sftp"
    auth_type = "credentials"
    category = "integrations"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_PORT = 22
    VALID_AUTH_MODES = {"auto", "password", "private_key", "agent", "none"}
    VALID_HOST_KEY_POLICIES = {"reject", "auto_add", "warning"}
    VALID_OPERATIONS = {"file", "text", "binary", "directory", "stat"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.paramiko: Any = None

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]
            self.config = normalized
            source = self.source(
                host=f"{normalized['host']}:{normalized['port']}",
                source_type="file_transfer",
                vendor="sftp",
                extra={
                    "root_path": normalized["root_path"],
                    "auth_mode": normalized["auth_mode"],
                    "host_key_policy": normalized["host_key_policy"],
                },
            )
            log_event(
                "info",
                "sftp.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )

            if normalized.get("dry_run"):
                self.client = {
                    "ssh": None,
                    "sftp": None,
                    "connected": False,
                }
                self.connected = True
                return True

            self.paramiko = self._load_paramiko()
            ssh = self.paramiko.SSHClient()
            if normalized.get("load_system_host_keys", True):
                try:
                    ssh.load_system_host_keys()
                except Exception:
                    pass
            if normalized.get("known_hosts_path"):
                try:
                    ssh.load_host_keys(normalized["known_hosts_path"])
                except FileNotFoundError:
                    if normalized["host_key_policy"] == "reject":
                        raise ConfigError(f"known_hosts_path not found: {normalized['known_hosts_path']}")
                except Exception as exc:
                    raise ConfigError(f"failed to load known_hosts_path: {normalized['known_hosts_path']}") from exc
            ssh.set_missing_host_key_policy(self._build_host_key_policy(normalized["host_key_policy"]))

            def do_connect():
                try:
                    ssh.connect(**self._connect_kwargs(normalized))
                    return ssh.open_sftp()
                except Exception as exc:
                    self._raise_connection_error(exc, normalized)
                    raise

            sftp_client, retry_info = self.with_retry(do_connect)
            self.client = {
                "ssh": ssh,
                "sftp": sftp_client,
                "connected": True,
            }
            self.connected = True
            log_event(
                "info",
                "sftp.connect.connected",
                connector=self.connector_id,
                host=normalized["host"],
                port=normalized["port"],
                retry=retry_info,
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "sftp.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.disconnect()
            self.config = {}
            return False

    def disconnect(self) -> None:
        if isinstance(self.client, dict):
            sftp_client = self.client.get("sftp")
            ssh = self.client.get("ssh")
            if sftp_client is not None:
                try:
                    sftp_client.close()
                except Exception:
                    pass
            if ssh is not None:
                try:
                    ssh.close()
                except Exception:
                    pass
        self.paramiko = None
        self.config = {}
        super().disconnect()

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="file_transfer", vendor="sftp")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "port": self.config.get("port"),
                        "root_path": self.config.get("root_path"),
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )
            sftp_client = self._get_sftp_client()
            test_path = self.config.get("test_path") or self.config.get("root_path")
            stat_result = self._stat_path(test_path)
            normalized_test_path = self._normalize_remote_path(test_path)
            current_dir = self._safe_normalize(sftp_client, ".")
            record = {
                "test": "connected",
                "host": self.config.get("host"),
                "port": self.config.get("port"),
                "path": normalized_test_path,
                "cwd": current_dir,
                "type": self._file_type_from_mode(stat_result.st_mode),
            }
            return self.ok(
                source,
                "raw",
                [record],
                {"path_exists": True, "path": normalized_test_path},
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="file_transfer", vendor="sftp")
        try:
            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "operation": effective["operation"],
                        "path": effective["path"],
                        "offset": effective.get("offset", 0),
                        "max_bytes": effective.get("max_bytes"),
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            if effective["operation"] == "directory":
                records, metadata = self._read_directory(effective)
            elif effective["operation"] == "stat":
                records, metadata = self._read_stat(effective)
            else:
                records, metadata = self._read_file(effective)
            if metadata.get("truncated"):
                return self.partial(
                    source,
                    "raw",
                    records,
                    metadata,
                    time.time() - start,
                    error={
                        "code": "read_truncated",
                        "message": "SFTP read result was truncated by configured limits",
                        "details": metadata,
                    },
                )
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "sftp.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="file_transfer", vendor="sftp")
        items: List[dict] = [{
            "type": "configuration",
            "source": source,
            "host": self.config.get("host") if self.config else None,
            "port": self.config.get("port") if self.config else None,
            "root_path": self.config.get("root_path") if self.config else None,
            "discover_paths": list(self.config.get("discover_paths", [])) if self.config else [],
            "supported_operations": sorted(self.VALID_OPERATIONS),
            "notes": [
                "This connector covers SSH/SFTP session establishment, stat/listing, file reads and bounded discovery.",
                "It does not implement file upload, delete, rename or write operations.",
                "Real validation still requires a reachable SFTP server, valid credentials, remote paths and host-key material.",
            ],
        }]
        if not self.connected or not self.config:
            return items
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "source": source,
                "hint": "Disable dry_run to inspect the remote filesystem over SFTP.",
            })
            return items
        try:
            sftp_client = self._get_sftp_client()
            current_dir = self._safe_normalize(sftp_client, ".")
            items.append({
                "type": "session",
                "source": source,
                "cwd": current_dir,
                "host_key_policy": self.config.get("host_key_policy"),
                "auth_mode": self.config.get("auth_mode"),
            })
            for path in self.config.get("discover_paths", [self.config.get("root_path", "/")]):
                items.append(self._discover_tree(path))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        host = self._optional_string(normalized.get("host"))
        if not host:
            raise ConfigError("host is required")
        normalized["host"] = host
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        normalized["username"] = self._optional_string(normalized.get("username"))
        normalized["password"] = normalized.get("password")
        normalized["private_key_path"] = self._optional_string(normalized.get("private_key_path") or normalized.get("key_filename"))
        normalized["private_key"] = self._optional_string(normalized.get("private_key"))
        normalized["passphrase"] = normalized.get("passphrase") or normalized.get("private_key_passphrase")
        normalized["auth_mode"] = self._resolve_auth_mode(normalized)
        normalized["known_hosts_path"] = self._optional_string(normalized.get("known_hosts_path"))
        normalized["load_system_host_keys"] = self._coerce_bool(normalized.get("load_system_host_keys", True), field="load_system_host_keys")
        normalized["host_key_policy"] = str(normalized.get("host_key_policy", "reject")).lower()
        if normalized["host_key_policy"] not in self.VALID_HOST_KEY_POLICIES:
            raise ConfigError("host_key_policy must be one of reject, auto_add, warning")
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["banner_timeout_seconds"] = self._coerce_float(normalized.get("banner_timeout_seconds", normalized["timeout_seconds"]), field="banner_timeout_seconds", minimum=0.1)
        normalized["auth_timeout_seconds"] = self._coerce_float(normalized.get("auth_timeout_seconds", normalized["timeout_seconds"]), field="auth_timeout_seconds", minimum=0.1)
        normalized["channel_timeout_seconds"] = self._coerce_float(normalized.get("channel_timeout_seconds", normalized["timeout_seconds"]), field="channel_timeout_seconds", minimum=0.1)
        normalized["verify_host_key"] = self._coerce_bool(normalized.get("verify_host_key", normalized["host_key_policy"] == "reject"), field="verify_host_key")
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["root_path"] = self._normalize_remote_path(normalized.get("root_path") or "/")
        normalized["test_path"] = self._normalize_remote_path(normalized.get("test_path") or normalized["root_path"])
        normalized["default_path"] = self._normalize_remote_path(normalized.get("default_path") or normalized["root_path"])
        normalized["discover_paths"] = self._normalize_path_list(normalized.get("discover_paths") or [normalized["root_path"]])
        normalized["discover_max_depth"] = self._coerce_int(normalized.get("discover_max_depth", 2), field="discover_max_depth", minimum=0)
        normalized["discover_max_entries"] = self._coerce_int(normalized.get("discover_max_entries", 200), field="discover_max_entries", minimum=1)
        normalized["discover_per_directory_limit"] = self._coerce_int(normalized.get("discover_per_directory_limit", 50), field="discover_per_directory_limit", minimum=1)
        normalized["directory_preview_limit"] = self._coerce_int(normalized.get("directory_preview_limit", 100), field="directory_preview_limit", minimum=1)
        normalized["max_read_bytes"] = self._coerce_int(normalized.get("max_read_bytes", 1024 * 1024), field="max_read_bytes", minimum=1)
        normalized["text_encoding"] = str(normalized.get("text_encoding", "utf-8"))
        normalized["text_errors"] = str(normalized.get("text_errors", "replace"))
        normalized["include_hidden"] = self._coerce_bool(normalized.get("include_hidden", True), field="include_hidden")
        normalized["follow_symlinks"] = self._coerce_bool(normalized.get("follow_symlinks", False), field="follow_symlinks")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 5.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        effective["operation"] = str(effective.get("operation") or effective.get("mode") or "file").lower()
        if effective["operation"] not in self.VALID_OPERATIONS:
            raise ConfigError(f"operation must be one of {', '.join(sorted(self.VALID_OPERATIONS))}")
        effective["path"] = self._normalize_remote_path(effective.get("path") or effective.get("remote_path") or self.config.get("default_path") or self.config.get("root_path") or "/")
        effective["offset"] = self._coerce_int(effective.get("offset", 0), field="offset", minimum=0)
        max_default = int(self.config.get("max_read_bytes", 1024 * 1024)) if self.config else 1024 * 1024
        effective["max_bytes"] = self._coerce_int(effective.get("max_bytes", max_default), field="max_bytes", minimum=1)
        effective["encoding"] = str(effective.get("encoding", self.config.get("text_encoding", "utf-8") if self.config else "utf-8"))
        effective["errors"] = str(effective.get("errors", self.config.get("text_errors", "replace") if self.config else "replace"))
        effective["include_content"] = self._coerce_bool(effective.get("include_content", True), field="include_content")
        effective["limit"] = self._coerce_int(effective.get("limit", self.config.get("directory_preview_limit", 100) if self.config else 100), field="limit", minimum=1)
        return effective

    def _read_directory(self, query: Dict[str, Any]):
        entries = self._list_directory(query["path"])
        limit = min(query["limit"], len(entries))
        records = [self._entry_record(query["path"], entry) for entry in entries[:limit]]
        metadata = {
            "path": query["path"],
            "entry_count": len(entries),
            "returned_count": len(records),
            "truncated": len(entries) > limit,
        }
        return records, metadata

    def _read_stat(self, query: Dict[str, Any]):
        stat_result = self._stat_path(query["path"])
        return [self._stat_record(query["path"], stat_result)], {"path": query["path"]}

    def _read_file(self, query: Dict[str, Any]):
        sftp_client = self._get_sftp_client()
        stat_result = self._stat_path(query["path"])
        if stat.S_ISDIR(stat_result.st_mode):
            raise ReadError(f"path is a directory: {query['path']}", details={"path": query["path"]})
        with sftp_client.file(query["path"], "rb") as handle:
            if query["offset"]:
                handle.seek(query["offset"])
            raw = handle.read(query["max_bytes"])
        record = self._stat_record(query["path"], stat_result)
        metadata = {
            "path": query["path"],
            "offset": query["offset"],
            "bytes_read": len(raw),
            "truncated": len(raw) >= query["max_bytes"],
        }
        if query["include_content"]:
            if query["operation"] == "binary":
                record["content_base64"] = base64.b64encode(raw).decode("ascii")
                metadata["content_encoding"] = "base64"
            else:
                text = raw.decode(query["encoding"], errors=query["errors"])
                record["content"] = text
                metadata["content_encoding"] = query["encoding"]
                metadata["text_errors"] = query["errors"]
        return [record], metadata

    def _discover_tree(self, root_path: str) -> Dict[str, Any]:
        root_path = self._normalize_remote_path(root_path)
        max_depth = int(self.config.get("discover_max_depth", 2))
        max_entries = int(self.config.get("discover_max_entries", 200))
        per_dir_limit = int(self.config.get("discover_per_directory_limit", 50))
        include_hidden = bool(self.config.get("include_hidden", True))
        queue = [(root_path, 0)]
        preview: List[dict] = []
        directories_scanned = 0
        truncated = False
        while queue and len(preview) < max_entries:
            current_path, depth = queue.pop(0)
            directories_scanned += 1
            try:
                entries = self._list_directory(current_path)
            except Exception as exc:
                preview.append({
                    "path": current_path,
                    "type": "error",
                    "error": str(exc),
                })
                continue
            visible_entries = []
            for entry in entries:
                if not include_hidden and str(getattr(entry, "filename", "")).startswith("."):
                    continue
                visible_entries.append(entry)
            for entry in visible_entries[:per_dir_limit]:
                child_path = self._join_remote(current_path, entry.filename)
                record = self._entry_record(current_path, entry)
                record["path"] = child_path
                record["depth"] = depth + 1
                preview.append(record)
                if len(preview) >= max_entries:
                    truncated = True
                    break
                if record["type"] == "directory" and depth < max_depth:
                    queue.append((child_path, depth + 1))
            if len(visible_entries) > per_dir_limit:
                preview.append({
                    "path": current_path,
                    "type": "directory_notice",
                    "message": f"directory limited to first {per_dir_limit} entries",
                })
        if queue:
            truncated = True
        return {
            "type": "tree",
            "source": self._last_source,
            "root_path": root_path,
            "directories_scanned": directories_scanned,
            "entry_count": len(preview),
            "truncated": truncated,
            "preview": preview,
        }

    def _list_directory(self, path: str):
        sftp_client = self._get_sftp_client()

        def do_list():
            try:
                return sorted(sftp_client.listdir_attr(path), key=lambda item: str(getattr(item, "filename", "")))
            except Exception as exc:
                self._raise_runtime_error(exc, path=path, operation="listdir")
                raise

        entries, retry_info = self.with_retry(do_list)
        log_event("info", "sftp.listdir", connector=self.connector_id, path=path, count=len(entries), retry=retry_info)
        return entries

    def _stat_path(self, path: str):
        sftp_client = self._get_sftp_client()

        def do_stat():
            try:
                if self.config.get("follow_symlinks"):
                    return sftp_client.stat(path)
                return sftp_client.lstat(path)
            except Exception as exc:
                self._raise_runtime_error(exc, path=path, operation="stat")
                raise

        result, retry_info = self.with_retry(do_stat)
        log_event("info", "sftp.stat", connector=self.connector_id, path=path, retry=retry_info)
        return result

    def _get_sftp_client(self):
        if not self.connected or not isinstance(self.client, dict):
            raise ConfigError("Connector is not connected")
        sftp_client = self.client.get("sftp")
        if sftp_client is None and not self.config.get("dry_run"):
            raise ConfigError("SFTP session is not available")
        return sftp_client

    def _load_paramiko(self):
        try:
            return importlib.import_module("paramiko")
        except ImportError as exc:
            raise ConfigError("paramiko dependency is required for live SFTP connections") from exc

    def _build_host_key_policy(self, name: str):
        if name == "auto_add":
            return self.paramiko.AutoAddPolicy()
        if name == "warning":
            return self.paramiko.WarningPolicy()
        return self.paramiko.RejectPolicy()

    def _connect_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "hostname": config["host"],
            "port": config["port"],
            "username": config.get("username"),
            "timeout": float(config["connect_timeout_seconds"]),
            "banner_timeout": float(config["banner_timeout_seconds"]),
            "auth_timeout": float(config["auth_timeout_seconds"]),
            "channel_timeout": float(config["channel_timeout_seconds"]),
            "look_for_keys": False,
            "allow_agent": config["auth_mode"] == "agent",
            "compress": self._coerce_bool(config.get("compress", False), field="compress"),
        }
        if config["auth_mode"] == "password":
            kwargs["password"] = config.get("password")
        elif config["auth_mode"] == "private_key":
            if config.get("private_key_path"):
                kwargs["key_filename"] = config["private_key_path"]
                if config.get("passphrase") not in (None, ""):
                    kwargs["passphrase"] = config["passphrase"]
            else:
                kwargs["pkey"] = self._load_private_key(config)
        elif config["auth_mode"] == "none":
            kwargs["allow_agent"] = False
            kwargs["look_for_keys"] = False
        return {k: v for k, v in kwargs.items() if v is not None}

    def _load_private_key(self, config: Dict[str, Any]):
        private_key = self._optional_string(config.get("private_key"))
        if not private_key:
            raise ConfigError("private_key or private_key_path is required when auth_mode=private_key")
        last_error: Optional[Exception] = None
        for key_cls_name in ("RSAKey", "Ed25519Key", "ECDSAKey", "DSSKey"):
            key_cls = getattr(self.paramiko, key_cls_name, None)
            if key_cls is None:
                continue
            try:
                from io import StringIO
                return key_cls.from_private_key(StringIO(private_key), password=config.get("passphrase"))
            except Exception as exc:
                last_error = exc
                continue
        raise ConfigError("failed to parse private_key content") from last_error

    def _resolve_auth_mode(self, config: Dict[str, Any]) -> str:
        auth_mode = str(config.get("auth_mode", "auto")).lower()
        if auth_mode not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of auto, password, private_key, agent, none")
        if auth_mode != "auto":
            if auth_mode == "password" and not self._optional_string(config.get("username")):
                raise ConfigError("username is required when auth_mode=password")
            if auth_mode == "password" and config.get("password") in (None, ""):
                raise ConfigError("password is required when auth_mode=password")
            if auth_mode == "private_key" and not self._optional_string(config.get("username")):
                raise ConfigError("username is required when auth_mode=private_key")
            if auth_mode == "private_key" and not (self._optional_string(config.get("private_key_path")) or self._optional_string(config.get("key_filename")) or self._optional_string(config.get("private_key"))):
                raise ConfigError("private_key_path, key_filename or private_key is required when auth_mode=private_key")
            return auth_mode
        if config.get("password") not in (None, ""):
            if not self._optional_string(config.get("username")):
                raise ConfigError("username is required when password is provided")
            return "password"
        if self._optional_string(config.get("private_key_path")) or self._optional_string(config.get("key_filename")) or self._optional_string(config.get("private_key")):
            if not self._optional_string(config.get("username")):
                raise ConfigError("username is required when private key auth is configured")
            return "private_key"
        if self._optional_string(config.get("username")):
            return "agent"
        return "none"

    def _raise_connection_error(self, exc: Exception, config: Dict[str, Any]) -> None:
        if isinstance(exc, socket.timeout):
            raise TransientConnectionError("SFTP connection timed out", details={"host": config.get("host"), "port": config.get("port")}) from exc
        name = exc.__class__.__name__.lower()
        details = {"host": config.get("host"), "port": config.get("port"), "error": str(exc)}
        if "authentication" in name or "passwordrequired" in name or "badhostkey" in name:
            raise AuthError("SFTP authentication or host-key validation failed", details=details) from exc
        if "sshexception" in name or "noconnectionserror" in name:
            raise TransientConnectionError("SFTP SSH transport error", details=details) from exc
        if isinstance(exc, OSError):
            raise TransientConnectionError("SFTP socket/connectivity error", details=details) from exc
        raise PermanentConnectionError("SFTP connection failed", details=details) from exc

    def _raise_runtime_error(self, exc: Exception, *, path: str, operation: str) -> None:
        if isinstance(exc, FileNotFoundError):
            raise ReadError(f"remote path not found during {operation}", details={"path": path}) from exc
        if isinstance(exc, PermissionError):
            raise AuthError(f"permission denied during {operation}", details={"path": path}) from exc
        if isinstance(exc, socket.timeout):
            raise TransientConnectionError(f"SFTP timeout during {operation}", details={"path": path}) from exc
        name = exc.__class__.__name__.lower()
        if "ioerror" in name and getattr(exc, "errno", None) == 2:
            raise ReadError(f"remote path not found during {operation}", details={"path": path}) from exc
        if "permission" in str(exc).lower():
            raise AuthError(f"permission denied during {operation}", details={"path": path, "error": str(exc)}) from exc
        if "sshexception" in name or "sftperror" in name:
            raise TransientConnectionError(f"SFTP transport error during {operation}", details={"path": path, "error": str(exc)}) from exc
        if isinstance(exc, OSError):
            raise TransientConnectionError(f"SFTP OS error during {operation}", details={"path": path, "error": str(exc)}) from exc
        raise ReadError(f"SFTP operation failed during {operation}", details={"path": path, "error": str(exc)}) from exc

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, AuthError):
            return {"code": "auth_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else "config_error"
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": "discover_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": "read_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": "transient_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": "permanent_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc), "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}

    def _safe_normalize(self, sftp_client: Any, path: str) -> Optional[str]:
        try:
            return sftp_client.normalize(path)
        except Exception:
            return None

    def _entry_record(self, parent_path: str, entry: Any) -> Dict[str, Any]:
        child_path = self._join_remote(parent_path, entry.filename)
        record = self._stat_record(child_path, entry)
        record["name"] = entry.filename
        return record

    def _stat_record(self, path: str, stat_result: Any) -> Dict[str, Any]:
        mode = getattr(stat_result, "st_mode", 0)
        return {
            "path": path,
            "type": self._file_type_from_mode(mode),
            "size": getattr(stat_result, "st_size", None),
            "mtime": getattr(stat_result, "st_mtime", None),
            "atime": getattr(stat_result, "st_atime", None),
            "mode": mode,
            "uid": getattr(stat_result, "st_uid", None),
            "gid": getattr(stat_result, "st_gid", None),
        }

    def _file_type_from_mode(self, mode: int) -> str:
        if stat.S_ISDIR(mode):
            return "directory"
        if stat.S_ISLNK(mode):
            return "symlink"
        if stat.S_ISREG(mode):
            return "file"
        return "unknown"

    def _join_remote(self, parent: str, name: str) -> str:
        if parent == "/":
            return "/" + str(name).lstrip("/")
        return posixpath.normpath(parent.rstrip("/") + "/" + str(name).lstrip("/"))

    def _normalize_remote_path(self, value: Any) -> str:
        text = self._optional_string(value) or "/"
        if not text.startswith("/"):
            text = "/" + text
        normalized = posixpath.normpath(text)
        return normalized if normalized.startswith("/") else "/" + normalized

    def _normalize_path_list(self, value: Any) -> List[str]:
        if isinstance(value, list):
            items = value
        else:
            items = [value]
        out = []
        for item in items:
            path = self._optional_string(item)
            if path:
                out.append(self._normalize_remote_path(path))
        return out or ["/"]

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v, key_name=str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(v, key_name=key_name) for v in value]
        if any(marker in lowered for marker in ("password", "passphrase", "private_key", "token", "secret")):
            return "***" if value not in (None, "") else value
        return value

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y", "on"}:
                return True
            if lowered in {"false", "0", "no", "n", "off", ""}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        try:
            out = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and out > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return out

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None
