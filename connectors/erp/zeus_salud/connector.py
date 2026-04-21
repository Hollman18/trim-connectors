from __future__ import annotations

import json
import os
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, ReadError


class ZeusSaludConnector(BaseConnector):
    connector_id = "zeus_salud"
    auth_type = "file"
    category = "erp"
    timeout_seconds = 10
    max_retries = 1

    SUPPORTED_EXTENSIONS = {".json", ".xml"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.config = normalized
            self.client = {
                "export_path": normalized["export_path"],
                "mode": normalized["mode"],
            }
            self.source(
                host=normalized["export_path"],
                source_type="file_export",
                vendor="siesa_zeus",
                extra={
                    "product": "zeus_salud",
                    "integration_surface": normalized["mode"],
                },
            )
            if normalized.get("dry_run"):
                self.connected = True
                return True

            export_path = normalized["export_path"]
            if not os.path.exists(export_path):
                raise ConfigError(f"export_path does not exist: {export_path}")
            if os.path.isfile(export_path):
                self._validate_supported_file(export_path)
            else:
                files = self._collect_candidate_files(export_path, normalized["recursive"], normalized["file_limit"])
                if not files:
                    raise ConfigError("export_path does not contain supported .json or .xml export files")
            self.connected = True
            return True
        except Exception:
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        self.config = {}
        super().disconnect()

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="file_export", vendor="siesa_zeus")
        try:
            if not self.connected:
                return self.fail(source, message="Not connected", code="not_connected", elapsed_seconds=time.time() - start)

            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "mode": self.config["mode"],
                        "export_path": self.config["export_path"],
                        "surface": "Zeus Salud export / RIPS-FEV support file",
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            files = self._resolve_files(self.config["export_path"], self.config["recursive"], self.config["file_limit"])
            first = files[0]
            parsed = self._parse_export_file(first)
            record = {
                "test": "connected",
                "file": first,
                "format": parsed["format"],
                "document_kind": parsed["document_kind"],
                "invoice_number": parsed["invoice_number"],
                "users_count": parsed["users_count"],
                "services_count": parsed["services_count"],
            }
            return self.ok(
                source,
                "raw",
                [record],
                {
                    "files_detected": len(files),
                    "surface": "file_export",
                    "scope": "Zeus Salud RIPS/FEV exports",
                },
                time.time() - start,
            )
        except Exception as exc:
            return self.fail(source, message=str(exc), code=self._error_code(exc), details=self._error_details(exc), elapsed_seconds=time.time() - start)

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="file_export", vendor="siesa_zeus")
        try:
            if not self.connected:
                return self.fail(source, message="Not connected", code="not_connected", elapsed_seconds=time.time() - start)

            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "mode": effective["mode"],
                        "path": effective["path"],
                        "include_raw": effective["include_raw"],
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            files = self._resolve_files(effective["path"], effective["recursive"], effective["file_limit"])
            records: List[dict] = []
            for file_path in files:
                parsed = self._parse_export_file(file_path, include_raw=effective["include_raw"])
                if effective["mode"] == "summary":
                    records.append({
                        "file": file_path,
                        "format": parsed["format"],
                        "document_kind": parsed["document_kind"],
                        "invoice_number": parsed["invoice_number"],
                        "transaction_id": parsed["transaction_id"],
                        "users_count": parsed["users_count"],
                        "services_count": parsed["services_count"],
                        "detected_keys": parsed["detected_keys"],
                    })
                else:
                    records.append(parsed)

            metadata = {
                "files_read": len(files),
                "mode": effective["mode"],
                "surface": "file_export",
                "product": "Zeus Salud",
                "integration_scope": "Read-only parsing of Zeus Salud export artifacts for RIPS/FEV workflows; no live API, DB writeback or transaction posting.",
            }
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            return self.fail(source, message=str(exc), code=self._error_code(exc), details=self._error_details(exc), elapsed_seconds=time.time() - start)

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="file_export", vendor="siesa_zeus")
        items = [{
            "type": "coverage",
            "source": source,
            "product": "Zeus Salud",
            "surface": "file_export",
            "status": "implemented-locally-hardened",
            "notes": [
                "This connector intentionally models the realistic common-denominator surface evidenced publicly for Zeus Salud: exported RIPS/FEV support artifacts.",
                "It does not invent a public Zeus REST API, direct database schema, or write-capable integration that was not validated.",
                "Real-environment validation is still pending against customer-produced Zeus Salud exports.",
            ],
        }]
        if not self.connected:
            return items
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "export_path": self.config.get("export_path"),
                "supported_extensions": sorted(self.SUPPORTED_EXTENSIONS),
            })
            return items
        try:
            files = self._resolve_files(self.config["export_path"], self.config["recursive"], self.config["file_limit"])
            preview = []
            for file_path in files[: min(5, len(files))]:
                parsed = self._parse_export_file(file_path)
                preview.append({
                    "file": file_path,
                    "format": parsed["format"],
                    "document_kind": parsed["document_kind"],
                    "invoice_number": parsed["invoice_number"],
                    "users_count": parsed["users_count"],
                })
            items.append({
                "type": "files",
                "count": len(files),
                "supported_extensions": sorted(self.SUPPORTED_EXTENSIONS),
                "preview": preview,
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_details(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config or {})
        export_path = str(normalized.get("export_path") or "").strip()
        if not export_path:
            raise ConfigError("export_path is required")
        mode = str(normalized.get("mode") or "auto").strip().lower()
        if mode not in {"auto", "json_bundle", "xml_bundle"}:
            raise ConfigError("mode must be one of: auto, json_bundle, xml_bundle")
        normalized["export_path"] = export_path
        normalized["mode"] = mode
        normalized["recursive"] = bool(normalized.get("recursive", True))
        normalized["file_limit"] = int(normalized.get("file_limit", 25))
        normalized["dry_run"] = bool(normalized.get("dry_run", False))
        return normalized

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["path"] = str(effective.get("path") or self.config.get("export_path") or "").strip()
        if not effective["path"]:
            raise ConfigError("path is required")
        effective["mode"] = str(effective.get("mode") or "summary").strip().lower()
        if effective["mode"] not in {"summary", "full"}:
            raise ConfigError("read mode must be one of: summary, full")
        effective["recursive"] = bool(effective.get("recursive", self.config.get("recursive", True)))
        effective["file_limit"] = int(effective.get("file_limit", self.config.get("file_limit", 25)))
        effective["include_raw"] = bool(effective.get("include_raw", False))
        effective["dry_run"] = bool(effective.get("dry_run", False))
        return effective

    def _resolve_files(self, path: str, recursive: bool, file_limit: int) -> List[str]:
        if not os.path.exists(path):
            raise ReadError(f"path does not exist: {path}")
        if os.path.isfile(path):
            self._validate_supported_file(path)
            return [path]
        return self._collect_candidate_files(path, recursive, file_limit)

    def _collect_candidate_files(self, path: str, recursive: bool, file_limit: int) -> List[str]:
        candidates: List[str] = []
        if recursive:
            for root, _, files in os.walk(path):
                for name in sorted(files):
                    file_path = os.path.join(root, name)
                    if self._is_supported_file(file_path):
                        candidates.append(file_path)
                        if len(candidates) >= file_limit:
                            return candidates
        else:
            for name in sorted(os.listdir(path)):
                file_path = os.path.join(path, name)
                if os.path.isfile(file_path) and self._is_supported_file(file_path):
                    candidates.append(file_path)
                    if len(candidates) >= file_limit:
                        return candidates
        if not candidates:
            raise ReadError("no supported .json or .xml export files found")
        return candidates

    def _is_supported_file(self, path: str) -> bool:
        return os.path.splitext(path)[1].lower() in self.SUPPORTED_EXTENSIONS

    def _validate_supported_file(self, path: str) -> None:
        if not self._is_supported_file(path):
            raise ConfigError(f"unsupported file extension for {path}; expected one of {sorted(self.SUPPORTED_EXTENSIONS)}")

    def _parse_export_file(self, path: str, include_raw: bool = False) -> Dict[str, Any]:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".json":
            return self._parse_json_export(path, include_raw=include_raw)
        if ext == ".xml":
            return self._parse_xml_export(path, include_raw=include_raw)
        raise ReadError(f"unsupported file extension: {ext}")

    def _parse_json_export(self, path: str, include_raw: bool = False) -> Dict[str, Any]:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            raise ReadError(f"JSON export must be an object: {path}")

        transaction = self._first_mapping(payload, ["transaccion", "transaction", "factura", "invoice"])
        users = self._as_list(self._first_value(payload, ["usuarios", "users", "pacientes", "patients"]))
        services = self._extract_services_from_json(payload, users)

        result = {
            "file": path,
            "format": "json",
            "document_kind": self._guess_json_document_kind(payload),
            "transaction_id": self._lookup_any(transaction or payload, ["id", "transactionId", "transaccionId", "uuid"]),
            "invoice_number": self._lookup_any(transaction or payload, ["numeroFactura", "invoiceNumber", "factura", "prefijoNumeroFactura"]),
            "users_count": len(users),
            "services_count": len(services),
            "detected_keys": sorted(payload.keys())[:25],
            "transaction": transaction,
            "users_preview": users[:3],
            "services_preview": services[:5],
        }
        if include_raw:
            result["raw"] = payload
        return result

    def _parse_xml_export(self, path: str, include_raw: bool = False) -> Dict[str, Any]:
        tree = ET.parse(path)
        root = tree.getroot()
        stripped_root = self._strip_ns(root.tag)
        nodes = [self._strip_ns(elem.tag) for elem in root.iter()]
        lowered = [node.lower() for node in nodes]

        invoice_number = self._find_text(root, ["NumeroFactura", "InvoiceNumber", "Factura", "NumFactura", "IdFactura"])
        transaction_id = self._find_text(root, ["UUID", "TransactionId", "TransaccionId", "IdTransaccion"])
        user_tags = {"Usuario", "Users", "User", "Paciente", "Patient"}
        service_tags = {"Servicio", "Servicios", "Consulta", "Consultas", "Procedimiento", "Procedimientos", "Medicamento", "Medicamentos", "Urgencia", "Hospitalizacion", "OtrosServicios", "OtherServices"}

        users = [self._xml_element_to_dict(elem) for elem in root.iter() if self._strip_ns(elem.tag) in user_tags]
        services = [self._xml_element_to_dict(elem) for elem in root.iter() if self._strip_ns(elem.tag) in service_tags]

        result = {
            "file": path,
            "format": "xml",
            "document_kind": self._guess_xml_document_kind(stripped_root, lowered),
            "transaction_id": transaction_id,
            "invoice_number": invoice_number,
            "users_count": len(users),
            "services_count": len(services),
            "detected_keys": sorted(set(nodes))[:25],
            "transaction": {
                "root": stripped_root,
                "invoice_number": invoice_number,
                "transaction_id": transaction_id,
            },
            "users_preview": users[:3],
            "services_preview": services[:5],
        }
        if include_raw:
            result["raw"] = self._xml_element_to_dict(root)
        return result

    def _guess_json_document_kind(self, payload: Dict[str, Any]) -> str:
        keys = {str(key).lower() for key in payload.keys()}
        if {"transaccion", "usuarios"}.issubset(keys) or {"transaction", "users"}.issubset(keys):
            return "rips_fev_bundle"
        if "invoice" in keys or "factura" in keys:
            return "invoice_export"
        return "generic_json_export"

    def _guess_xml_document_kind(self, root_tag: str, lowered_nodes: List[str]) -> str:
        root_lower = root_tag.lower()
        if "rips" in root_lower or "fev" in root_lower:
            return "rips_fev_bundle"
        if any(tag in lowered_nodes for tag in ["numerofactura", "idfactura", "factura"]):
            return "invoice_support_xml"
        return "generic_xml_export"

    def _extract_services_from_json(self, payload: Dict[str, Any], users: List[Any]) -> List[Any]:
        services: List[Any] = []
        top_level_services = self._first_mapping(payload, ["servicios", "services"])
        if top_level_services:
            for value in top_level_services.values():
                services.extend(self._as_list(value))
        for user in users:
            if isinstance(user, dict):
                nested = self._first_mapping(user, ["servicios", "services"])
                if nested:
                    for value in nested.values():
                        services.extend(self._as_list(value))
        return services

    def _first_value(self, payload: Dict[str, Any], keys: List[str]) -> Any:
        for key in keys:
            if key in payload:
                return payload[key]
        lowered = {str(k).lower(): v for k, v in payload.items()}
        for key in keys:
            if key.lower() in lowered:
                return lowered[key.lower()]
        return None

    def _first_mapping(self, payload: Dict[str, Any], keys: List[str]) -> Optional[Dict[str, Any]]:
        value = self._first_value(payload, keys)
        return value if isinstance(value, dict) else None

    def _lookup_any(self, payload: Dict[str, Any], keys: List[str]) -> Optional[Any]:
        if not isinstance(payload, dict):
            return None
        value = self._first_value(payload, keys)
        if isinstance(value, (dict, list)):
            return None
        return value

    def _as_list(self, value: Any) -> List[Any]:
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]

    def _strip_ns(self, tag: str) -> str:
        return tag.split("}", 1)[1] if "}" in tag else tag

    def _find_text(self, root: ET.Element, candidate_tags: List[str]) -> Optional[str]:
        lookup = {candidate.lower() for candidate in candidate_tags}
        for elem in root.iter():
            if self._strip_ns(elem.tag).lower() in lookup:
                text = (elem.text or "").strip()
                if text:
                    return text
        return None

    def _xml_element_to_dict(self, elem: ET.Element) -> Any:
        children = list(elem)
        if not children:
            text = (elem.text or "").strip()
            if elem.attrib:
                data = {f"@{k}": v for k, v in elem.attrib.items()}
                if text:
                    data["#text"] = text
                return data
            return text
        grouped: Dict[str, List[Any]] = {}
        for child in children:
            grouped.setdefault(self._strip_ns(child.tag), []).append(self._xml_element_to_dict(child))
        result: Dict[str, Any] = {}
        for key, values in grouped.items():
            result[key] = values[0] if len(values) == 1 else values
        if elem.attrib:
            for key, value in elem.attrib.items():
                result[f"@{key}"] = value
        text = (elem.text or "").strip()
        if text:
            result["#text"] = text
        return result

    def _error_code(self, exc: Exception) -> str:
        return getattr(exc, "code", "read_error")

    def _error_details(self, exc: Exception) -> Dict[str, Any]:
        details = getattr(exc, "details", None)
        if isinstance(details, dict):
            return details
        return {}
