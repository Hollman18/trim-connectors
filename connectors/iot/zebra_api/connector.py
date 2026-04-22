from __future__ import annotations

import socket
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event


class ZebraApiConnector(BaseConnector):
    """Zebra Link-OS connector via SGD over raw TCP.

    Scope intentionally chosen for this repo:
    - Zebra network printers / print engines exposing the standard SGD channel over TCP,
      typically on port 9100 (raw printing / SGD passthrough).
    - Read-oriented inventory, identity, network and status inspection via `getvar`
      and a tightly-scoped safe subset of `do` commands.

    Explicitly out of scope for this connector:
    - Browser-hosted printer web pages / undocumented HTTP surfaces.
    - Cloud control planes such as Printer Profile Manager Enterprise.
    - Android scanner SDKs, DataWedge, RFID-specific APIs or mobile computer management.
    - Label/job submission beyond diagnostic raw command preview.
    - Configuration writes by default (`setvar`), unless a future connector is modeled
      specifically for controlled admin/change workflows.
    """

    connector_id = "zebra_api"
    auth_type = "ip_port"
    category = "iot"
    timeout_seconds = 10
    max_retries = 2

    DEFAULT_PORT = 9100
    DEFAULT_SOURCE_TYPE = "iot"
    DEFAULT_VENDOR = "zebra"
    MAX_RESPONSE_BYTES = 1024 * 1024
    SAFE_DO_COMMANDS = {"file.dir"}
    VALID_OPERATIONS = {"getvar", "getvars", "do", "raw_command"}
    VALID_PROFILE_FIELDS = {"operation", "setting", "settings", "value", "command", "dry_run"}
    DEFAULT_PREFLIGHT_VARS = ["device.unique_id", "apl.name", "ip.addr"]
    DEFAULT_DISCOVER_IDENTITY_VARS = [
        "device.unique_id",
        "apl.name",
        "device.friendly_name",
        "device.product_name",
        "device.serial_number",
        "device.languages",
    ]
    DEFAULT_DISCOVER_NETWORK_VARS = [
        "ip.addr",
        "ip.netmask",
        "ip.gateway",
        "internal_wired.ip.addr",
        "internal_wlan.ip.addr",
        "bluetooth.enable",
    ]
    DEFAULT_DISCOVER_STATUS_VARS = [
        "power.source",
        "head.resolution.in_dpi",
        "media.type",
        "print.mode",
        "print.tone",
        "zpl.label_length",
        "ezpl.print_width",
    ]
    DEFAULT_FILE_DIR_ARGS = ["E:", "R:"]

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.client: Dict[str, Any] | None = None
        self._preflight_summary: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.total_time_budget_seconds = normalized["retry_total_time_budget_seconds"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]

            self.config = normalized
            self._preflight_summary = {"mode": "dry_run" if normalized["dry_run"] else "configured", "status": "not_run" if normalized["dry_run"] else "pending", "preflight_vars": list(normalized["preflight_vars"])}
            self.client = {
                "host": normalized["host"],
                "port": normalized["port"],
                "transport": "tcp",
                "command_prefix": normalized["command_prefix"],
                "command_terminator": normalized["command_terminator"],
            }
            source = self.source(
                host=f"{normalized['host']}:{normalized['port']}",
                source_type=normalized["source_type"],
                vendor=normalized["vendor"],
                extra={
                    "transport": "sgd_tcp",
                    "safe_do_commands": sorted(normalized["safe_do_commands"]),
                },
            )
            log_event(
                "info",
                "zebra_api.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )
            self.connected = True

            if normalized["dry_run"]:
                return True

            preflight = self._probe_preflight()
            self._preflight_summary = dict(preflight)
            self._preflight_summary.update({"mode": "live", "status": "ok"})
            log_event(
                "info",
                "zebra_api.connect.preflight_ok",
                connector=self.connector_id,
                preflight=preflight,
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "zebra_api.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._preflight_summary = {}
            return False

    def disconnect(self) -> None:
        self.config = {}
        self._preflight_summary = {}
        super().disconnect()

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type=self.DEFAULT_SOURCE_TYPE, vendor=self.DEFAULT_VENDOR)
        try:
            self._ensure_configured()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config["host"],
                        "port": self.config["port"],
                        "transport": "sgd_tcp",
                    }],
                    {
                        "mode": "dry_run",
                        "preflight_vars": list(self.config["preflight_vars"]),
                        "preflight_summary": dict(self._preflight_summary or {}),
                    },
                    time.time() - start,
                )

            preflight = self._probe_preflight()
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config["host"],
                    "port": self.config["port"],
                    "transport": "sgd_tcp",
                    "preflight_setting": preflight["setting"],
                    "preflight_value": preflight["value"],
                }],
                {
                    "mode": "live",
                    "command_prefix": self.config["command_prefix"],
                    "round_trip_elapsed_seconds": preflight["elapsed_seconds"],
                    "preflight_summary": {**dict(preflight), "mode": "live", "status": "ok"},
                },
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type=self.DEFAULT_SOURCE_TYPE, vendor=self.DEFAULT_VENDOR)
        try:
            self._ensure_configured()
            effective = self._normalize_query(query)
            request = self._build_request_spec(effective)

            if effective["dry_run"] or self.config.get("dry_run"):
                preview_records = self._dry_run_records(effective, request)
                return self.ok(
                    source,
                    "raw",
                    preview_records,
                    {
                        "mode": "dry_run",
                        "request": request,
                        "query_trace": self._query_trace(effective, request),
                        "preflight_summary": dict(self._preflight_summary or {}),
                        **({"profile": effective["profile"]} if effective.get("profile") else {}),
                    },
                    time.time() - start,
                )

            if effective["operation"] == "getvar":
                response = self._send_command(request["command"], operation="getvar")
                record = self._record_for_getvar(effective["setting"], response)
                return self.ok(source, "raw", [record], {"operation": "getvar", "request": request, "query_trace": self._query_trace(effective, request), "preflight_summary": dict(self._preflight_summary or {}), **({"profile": effective["profile"]} if effective.get("profile") else {})}, time.time() - start)

            if effective["operation"] == "getvars":
                records = []
                errors = []
                for setting in effective["settings"]:
                    try:
                        response = self._send_command(self._format_getvar(setting), operation="getvar")
                        records.append(self._record_for_getvar(setting, response))
                    except Exception as exc:
                        errors.append({
                            "setting": setting,
                            "error": self._error_payload(exc),
                        })
                metadata = {
                    "operation": "getvars",
                    "request": request,
                    "requested": len(effective["settings"]),
                    "succeeded": len(records),
                    "failed": len(errors),
                    "query_trace": self._query_trace(effective, request),
                    "preflight_summary": dict(self._preflight_summary or {}),
                }
                if effective.get("profile"):
                    metadata["profile"] = effective["profile"]
                if records and errors:
                    return self.partial(
                        source,
                        "raw",
                        records,
                        metadata,
                        time.time() - start,
                        error={"code": "partial_read", "message": "Some SGD variables could not be read", "details": {"errors": errors}},
                    )
                if errors:
                    first = errors[0]["error"]
                    return self.fail(source, first["message"], time.time() - start, code=first["code"], details={"errors": errors})
                return self.ok(source, "raw", records, metadata, time.time() - start)

            if effective["operation"] == "do":
                response = self._send_command(request["command"], operation="do")
                record = self._record_for_do(effective["setting"], effective.get("value", ""), response)
                return self.ok(source, "raw", [record], {"operation": "do", "request": request, "query_trace": self._query_trace(effective, request), "preflight_summary": dict(self._preflight_summary or {}), **({"profile": effective["profile"]} if effective.get("profile") else {})}, time.time() - start)

            response = self._send_command(request["command"], operation="raw_command")
            return self.ok(
                source,
                "raw",
                [{
                    "operation": "raw_command",
                    "command": request["command"],
                    "response": response,
                    "response_lines": self._split_lines(response),
                }],
                {"operation": "raw_command", "request": request, "query_trace": self._query_trace(effective, request), "preflight_summary": dict(self._preflight_summary or {}), **({"profile": effective["profile"]} if effective.get("profile") else {})},
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            log_event(
                "error",
                "zebra_api.read.failed",
                connector=self.connector_id,
                source=source,
                error=error,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type=self.DEFAULT_SOURCE_TYPE, vendor=self.DEFAULT_VENDOR)
        self._ensure_configured()
        items: List[Dict[str, Any]] = [{
            "type": "scope",
            "source": source,
            "transport": "sgd_tcp",
            "supported_operations": sorted(self.VALID_OPERATIONS),
            "notes": [
                "This connector targets Zebra Link-OS style SGD command access over raw TCP, usually port 9100.",
                "It focuses on read-oriented diagnostics and inventory, not arbitrary printing workflows or Zebra cloud/device-management products.",
                "By default it allows getvar, batched getvars, raw command preview and a safe whitelisted subset of do commands (file.dir).",
            ],
        }]

        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "source": source,
                "preview": {
                    "identity_vars": self.config["discover_identity_vars"],
                    "network_vars": self.config["discover_network_vars"],
                    "status_vars": self.config["discover_status_vars"],
                    "file_dir_args": self.config["discover_file_dir_args"],
                },
                "preflight_summary": dict(self._preflight_summary or {}),
            })
            items.append({
                "type": "discover_summary",
                "source": source,
                "preflight_summary": dict(self._preflight_summary or {}),
                "identity_var_count": len(self.config["discover_identity_vars"]),
                "network_var_count": len(self.config["discover_network_vars"]),
                "status_var_count": len(self.config["discover_status_vars"]),
                "file_dir_probe_count": len(self.config["discover_file_dir_args"]) if self.config.get("discover_include_file_dir") else 0,
            })
            return items

        try:
            items.append({
                "type": "identity",
                "source": source,
                "records": self._collect_vars(self.config["discover_identity_vars"]),
            })
            items.append({
                "type": "network",
                "source": source,
                "records": self._collect_vars(self.config["discover_network_vars"]),
            })
            items.append({
                "type": "status",
                "source": source,
                "records": self._collect_vars(self.config["discover_status_vars"]),
            })
            if self.config.get("discover_include_file_dir"):
                file_dir_records = []
                for value in self.config["discover_file_dir_args"]:
                    try:
                        response = self._send_command(self._format_do("file.dir", value), operation="do")
                        file_dir_records.append(self._record_for_do("file.dir", value, response))
                    except Exception as exc:
                        file_dir_records.append({
                            "setting": "file.dir",
                            "value": value,
                            "error": self._error_payload(exc),
                        })
                items.append({
                    "type": "file_dir",
                    "source": source,
                    "records": file_dir_records,
                })
            items.append({
                "type": "discover_summary",
                "source": source,
                "preflight_summary": dict(self._preflight_summary or {}),
                "identity_var_count": len(self.config["discover_identity_vars"]),
                "network_var_count": len(self.config["discover_network_vars"]),
                "status_var_count": len(self.config["discover_status_vars"]),
                "file_dir_probe_count": len(self.config["discover_file_dir_args"]) if self.config.get("discover_include_file_dir") else 0,
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)

        endpoint = self._optional_string(normalized.get("endpoint"))
        if endpoint and not normalized.get("host"):
            host, port = self._parse_endpoint(endpoint)
            normalized["host"] = host
            normalized.setdefault("port", port)

        host = self._optional_string(normalized.get("host"))
        if not host:
            raise ConfigError("host or endpoint is required")
        normalized["host"] = host
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        normalized["source_type"] = self._optional_string(normalized.get("source_type")) or self.DEFAULT_SOURCE_TYPE
        normalized["vendor"] = self._optional_string(normalized.get("vendor")) or self.DEFAULT_VENDOR
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1, maximum=120)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["response_idle_timeout_seconds"] = self._coerce_float(normalized.get("response_idle_timeout_seconds", min(1.0, normalized["read_timeout_seconds"])), field="response_idle_timeout_seconds", minimum=0.05)
        normalized["max_response_bytes"] = self._coerce_int(normalized.get("max_response_bytes", self.MAX_RESPONSE_BYTES), field="max_response_bytes", minimum=64)
        normalized["recv_chunk_size"] = self._coerce_int(normalized.get("recv_chunk_size", 4096), field="recv_chunk_size", minimum=128)
        normalized["strip_wrapping_quotes"] = self._coerce_bool(normalized.get("strip_wrapping_quotes", True), field="strip_wrapping_quotes")
        normalized["command_prefix"] = self._optional_string(normalized.get("command_prefix")) or "! U1"
        normalized["command_terminator"] = self._decode_terminator(normalized.get("command_terminator", "\\r\\n"))
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", float(normalized["timeout_seconds"])), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["preflight_vars"] = self._normalize_string_list(normalized.get("preflight_vars", self.DEFAULT_PREFLIGHT_VARS), field="preflight_vars", minimum_items=1)
        normalized["discover_identity_vars"] = self._normalize_string_list(normalized.get("discover_identity_vars", self.DEFAULT_DISCOVER_IDENTITY_VARS), field="discover_identity_vars")
        normalized["discover_network_vars"] = self._normalize_string_list(normalized.get("discover_network_vars", self.DEFAULT_DISCOVER_NETWORK_VARS), field="discover_network_vars")
        normalized["discover_status_vars"] = self._normalize_string_list(normalized.get("discover_status_vars", self.DEFAULT_DISCOVER_STATUS_VARS), field="discover_status_vars")
        normalized["discover_include_file_dir"] = self._coerce_bool(normalized.get("discover_include_file_dir", True), field="discover_include_file_dir")
        normalized["discover_file_dir_args"] = self._normalize_string_list(normalized.get("discover_file_dir_args", self.DEFAULT_FILE_DIR_ARGS), field="discover_file_dir_args")
        normalized["safe_do_commands"] = set(self._normalize_string_list(normalized.get("safe_do_commands", sorted(self.SAFE_DO_COMMANDS)), field="safe_do_commands"))
        normalized["allow_raw_command"] = self._coerce_bool(normalized.get("allow_raw_command", True), field="allow_raw_command")
        normalized["allow_dangerous_do"] = self._coerce_bool(normalized.get("allow_dangerous_do", False), field="allow_dangerous_do")
        normalized["allow_multiline_commands"] = self._coerce_bool(normalized.get("allow_multiline_commands", False), field="allow_multiline_commands")
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = self._apply_profile(dict(query or {}))
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run") if "dry_run" in effective else False
        operation = self._optional_string(effective.get("operation") or effective.get("mode")) or "getvar"
        operation = operation.lower()
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError(f"operation must be one of {', '.join(sorted(self.VALID_OPERATIONS))}")
        effective["operation"] = operation

        if operation == "getvar":
            setting = self._optional_string(effective.get("setting") or effective.get("variable") or effective.get("name"))
            if not setting:
                raise ConfigError("setting is required for operation=getvar")
            effective["setting"] = setting
            return effective

        if operation == "getvars":
            settings = effective.get("settings") or effective.get("variables")
            effective["settings"] = self._normalize_string_list(settings, field="settings", minimum_items=1)
            return effective

        if operation == "do":
            setting = self._optional_string(effective.get("setting") or effective.get("name"))
            if not setting:
                raise ConfigError("setting is required for operation=do")
            effective["setting"] = setting
            effective["value"] = self._optional_string(effective.get("value")) or ""
            self._validate_do_command(setting)
            return effective

        if not self.config.get("allow_raw_command", True):
            raise ConfigError("raw_command is disabled by configuration")
        command = self._optional_string(effective.get("command"))
        if not command:
            raise ConfigError("command is required for operation=raw_command")
        lowered_command = command.lower()
        if any(marker in lowered_command for marker in [" setvar ", '\nsetvar ', '\rsetvar ', ' setvar"', ' setvar\'', 'do "device.reset', ' do "reset', '^xa', '^xz']):
            raise ConfigError("raw_command contains blocked write/reset content")
        if not self.config.get("allow_multiline_commands", False) and any(ch in command for ch in ('\n', '\r')):
            raise ConfigError("raw_command may not include newlines unless allow_multiline_commands=true")
        effective["command"] = command
        return effective

    def _build_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        operation = query["operation"]
        if operation == "getvar":
            return {"operation": operation, "command": self._format_getvar(query["setting"]), "setting": query["setting"]}
        if operation == "getvars":
            return {"operation": operation, "commands": [self._format_getvar(setting) for setting in query["settings"]], "settings": list(query["settings"])}
        if operation == "do":
            return {"operation": operation, "command": self._format_do(query["setting"], query.get("value", "")), "setting": query["setting"], "value": query.get("value", "")}
        return {"operation": operation, "command": query["command"]}

    def _probe_preflight(self) -> Dict[str, Any]:
        last_exc: Optional[Exception] = None
        for setting in self.config["preflight_vars"]:
            start = time.time()
            try:
                response = self._send_command(self._format_getvar(setting), operation="preflight")
                record = self._record_for_getvar(setting, response)
                return {"setting": setting, "value": record["value"], "elapsed_seconds": round(time.time() - start, 3)}
            except Exception as exc:
                last_exc = exc
        if last_exc:
            raise last_exc
        raise ReadError("No preflight variables configured")

    def _collect_vars(self, settings: Sequence[str]) -> List[Dict[str, Any]]:
        records = []
        for setting in settings:
            try:
                response = self._send_command(self._format_getvar(setting), operation="discover_getvar")
                records.append(self._record_for_getvar(setting, response))
            except Exception as exc:
                records.append({"setting": setting, "error": self._error_payload(exc)})
        return records

    def _send_command(self, command: str, *, operation: str) -> str:
        payload = command if command.endswith(self.config["command_terminator"]) else f"{command}{self.config['command_terminator']}"

        def do_request():
            return self._send_once(payload)

        response, retry_meta = self.with_retry(do_request)
        log_event(
            "info",
            "zebra_api.command.ok",
            connector=self.connector_id,
            operation=operation,
            host=self.config.get("host"),
            port=self.config.get("port"),
            command_preview=command[:200],
            retry=retry_meta,
        )
        return response

    def _send_once(self, payload: str) -> str:
        host = self.config["host"]
        port = self.config["port"]
        try:
            with socket.create_connection((host, port), timeout=float(self.config["connect_timeout_seconds"])) as sock:
                sock.settimeout(float(self.config["read_timeout_seconds"]))
                sock.sendall(payload.encode("utf-8"))
                response = self._recv_until_idle(sock)
        except socket.timeout as exc:
            raise TransientConnectionError("Zebra SGD request timed out", details={"host": host, "port": port}) from exc
        except (ConnectionRefusedError, TimeoutError) as exc:
            raise TransientConnectionError("Zebra connection failed", details={"host": host, "port": port, "error": str(exc)}) from exc
        except OSError as exc:
            raise TransientConnectionError("Zebra socket error", details={"host": host, "port": port, "error": str(exc)}) from exc

        normalized = response.decode("utf-8", errors="replace").strip("\x00\r\n \t")
        if not normalized:
            raise ReadError("Zebra returned an empty SGD response", details={"host": host, "port": port})
        lower = normalized.lower()
        if lower in {"?", "unknown", "error"} or "unknown command" in lower or "invalid parameter" in lower:
            raise PermanentConnectionError("Zebra rejected the SGD command", details={"host": host, "port": port, "response": normalized[:500]})
        return normalized

    def _recv_until_idle(self, sock: socket.socket) -> bytes:
        chunks: List[bytes] = []
        total = 0
        while True:
            try:
                chunk = sock.recv(int(self.config["recv_chunk_size"]))
            except socket.timeout:
                if chunks:
                    break
                raise
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > int(self.config["max_response_bytes"]):
                raise ReadError("Zebra response exceeded max_response_bytes", details={"max_response_bytes": self.config["max_response_bytes"]})
            if len(chunk) < int(self.config["recv_chunk_size"]):
                # Many printers deliver SGD responses in a short burst; allow a short idle wait for any remaining bytes.
                sock.settimeout(float(self.config["response_idle_timeout_seconds"]))
        return b"".join(chunks)

    def _record_for_getvar(self, setting: str, response: str) -> Dict[str, Any]:
        value = self._clean_scalar_response(response)
        return {
            "setting": setting,
            "value": value,
            "raw_response": response,
        }

    def _record_for_do(self, setting: str, value: str, response: str) -> Dict[str, Any]:
        lines = self._split_lines(response)
        record: Dict[str, Any] = {
            "setting": setting,
            "value": value,
            "raw_response": response,
            "response_lines": lines,
        }
        if setting == "file.dir":
            record["entries"] = self._parse_file_dir(lines)
            record["entry_count"] = len(record["entries"])
        return record

    def _dry_run_records(self, query: Dict[str, Any], request: Dict[str, Any]) -> List[Dict[str, Any]]:
        if query["operation"] == "getvar":
            return [{"operation": "getvar", "setting": query["setting"], "command": request["command"]}]
        if query["operation"] == "getvars":
            return [{"operation": "getvar", "setting": setting, "command": self._format_getvar(setting)} for setting in query["settings"]]
        if query["operation"] == "do":
            return [{"operation": "do", "setting": query["setting"], "value": query.get("value", ""), "command": request["command"]}]
        return [{"operation": "raw_command", "command": request["command"]}]

    def _format_getvar(self, setting: str) -> str:
        return f'{self.config["command_prefix"]} getvar "{self._escape_argument(setting)}"'

    def _format_do(self, setting: str, value: str) -> str:
        return f'{self.config["command_prefix"]} do "{self._escape_argument(setting)}" "{self._escape_argument(value)}"'

    def _validate_do_command(self, setting: str) -> None:
        lowered = setting.lower()
        if self.config.get("allow_dangerous_do"):
            return
        if lowered not in self.config["safe_do_commands"]:
            raise ConfigError(
                "operation=do is limited to whitelisted safe_do_commands unless allow_dangerous_do=true"
            )

    def _parse_file_dir(self, lines: Sequence[str]) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            parts = stripped.split()
            size = None
            name = stripped
            if len(parts) >= 2 and parts[0].isdigit():
                size = int(parts[0])
                name = " ".join(parts[1:])
            entries.append({"name": name, "size": size, "raw": stripped})
        return entries

    def _clean_scalar_response(self, response: str) -> str:
        value = response.strip()
        if self.config.get("strip_wrapping_quotes") and len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            return value[1:-1]
        return value

    def _split_lines(self, value: str) -> List[str]:
        return [line.strip() for line in value.replace("\r", "\n").split("\n") if line.strip()]

    def _escape_argument(self, value: str) -> str:
        return str(value).replace('"', '\\"')

    def _decode_terminator(self, value: Any) -> str:
        text = self._optional_string(value)
        if text is None:
            return "\r\n"
        return text.encode("utf-8").decode("unicode_escape")

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        profile_name = query.get("profile")
        if not profile_name:
            return dict(query or {})
        profiles = self.config.get("profiles") or {}
        if profile_name not in profiles:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profiles[profile_name])
        merged.update(dict(query or {}))
        merged["profile"] = str(profile_name)
        return merged

    def _query_trace(self, query: Dict[str, Any], request: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "operation": query.get("operation"),
            "profile": query.get("profile"),
            "setting": query.get("setting"),
            "settings_count": len(query.get("settings") or []),
            "value_present": query.get("value") not in (None, ""),
            "command_preview": (request.get("command") or "")[:200],
        }

    def _parse_endpoint(self, endpoint: str) -> Tuple[str, int]:
        text = endpoint.strip()
        if text.startswith("tcp://"):
            text = text[6:]
        if ":" in text and text.rsplit(":", 1)[1].isdigit():
            host, port_text = text.rsplit(":", 1)
            return host.strip("[]"), int(port_text)
        return text.strip("[]"), self.DEFAULT_PORT

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        out: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - self.VALID_PROFILE_FIELDS)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            out[str(name)] = dict(profile)
        return out

    def _ensure_configured(self) -> None:
        if not self.connected or not self.config:
            raise ConfigError("Connector is not connected")

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else exc.code
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, (PermanentConnectionError, TransientConnectionError, ReadError, DiscoverError)):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc), "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: self._sanitize_for_log(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        if isinstance(value, set):
            return sorted(self._sanitize_for_log(item) for item in value)
        return value

    def _normalize_string_list(self, value: Any, *, field: str, minimum_items: int = 0) -> List[str]:
        if value in (None, ""):
            items: List[str] = []
        elif isinstance(value, (list, tuple, set)):
            items = []
            for item in value:
                text = self._optional_string(item)
                if text:
                    items.append(text)
        else:
            text = self._optional_string(value)
            items = [text] if text else []
        if len(items) < minimum_items:
            qualifier = f"at least {minimum_items} item(s)" if minimum_items else "a list"
            raise ConfigError(f"{field} must contain {qualifier}")
        return items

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
