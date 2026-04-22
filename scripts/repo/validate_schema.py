#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.registry import REGISTRY
from core.schema import validate_payload


CONNECT_DEFAULTS = {
    "modbus_tcp": {"host": "127.0.0.1", "port": 502},
    "opcua": {"endpoint": "opc.tcp://127.0.0.1:4840"},
    "mqtt": {"host": "127.0.0.1", "port": 1883},
    "siemens_s7": {"host": "127.0.0.1"},
    "ethernet_ip": {"host": "127.0.0.1"},
    "iec104": {"host": "127.0.0.1", "port": 2404, "common_address": 1},
    "dlms_cosem": {"host": "127.0.0.1", "port": 4059, "auth_mode": "none"},
    "sap_s4hana": {"ashost": "sap.local", "sysnr": "00", "client": "100", "user": "demo", "passwd": "demo"},
    "sap_business_one": {"base_url": "https://sapb1.local:50000", "auth_mode": "session", "session_id": "demo-session"},
    "salesforce": {"username": "demo", "password": "demo", "security_token": "demo"},
    "microsoft_dynamics_365_crm": {"tenant_id": "tenant", "client_id": "client", "client_secret": "secret", "resource_url": "https://example.crm.dynamics.com"},
    "postgresql": {"host": "127.0.0.1", "port": 5432, "dbname": "postgres", "user": "postgres", "password": "postgres"},
    "mysql_mariadb": {"host": "127.0.0.1", "port": 3306, "database": "mysql", "user": "root", "password": "root"},
    "mssql": {"host": "127.0.0.1", "port": 1433, "database": "master", "user": "sa", "password": "Password!123"},
    "oracle_database": {"host": "127.0.0.1", "port": 1521, "service_name": "XEPDB1", "username": "system", "password": "oracle"},
    "sap_hana": {"host": "127.0.0.1", "port": 39015, "user": "SYSTEM", "password": "manager"},
    "snowflake": {"account": "trim-demo-account", "user": "trim_reader", "password": "demo-password", "database": "ANALYTICS", "schema": "PUBLIC", "warehouse": "COMPUTE_WH"},
    "redis": {"host": "127.0.0.1", "port": 6379},
    "influxdb": {"url": "https://influxdb.example.com", "org": "trim", "token": "demo-token", "bucket": "plant_telemetry"},
    "rest_api": {"base_url": "https://example.com"},
    "ibm_maximo": {"base_url": "https://maximo.example.com", "auth_mode": "maxauth", "username": "demo", "password": "demo", "default_object_structure": "mxapiasset"},
    "sftp": {"host": "127.0.0.1", "port": 22, "username": "demo", "password": "demo"},
    "siemens_wincc": {"endpoint": "opc.tcp://127.0.0.1:4840"},
}

READ_DEFAULTS = {
    "postgresql": {"dry_run": True, "schema": "public", "table": "assets", "columns": ["asset_id", "status"], "limit": 5},
    "mysql_mariadb": {"dry_run": True, "schema": "plant", "table": "assets", "columns": ["asset_id", "status"], "limit": 5},
    "mssql": {"dry_run": True, "schema": "dbo", "table": "Assets", "columns": ["AssetId", "Status"], "limit": 5},
    "oracle_database": {"dry_run": True, "schema": "TRIM_READ", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "sap_hana": {"dry_run": True, "schema": "PLANT", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "snowflake": {"dry_run": True, "database": "ANALYTICS", "schema": "PUBLIC", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "redis": {"dry_run": True, "mode": "xinfo_stream", "stream": "trim:demo"},
    "influxdb": {"dry_run": True, "bucket": "plant_telemetry", "measurement": "line_metrics", "fields": ["temperature"], "start": "-1h", "limit": 5},
}


def load_connector(connector_id: str):
    target = REGISTRY[connector_id]
    mod_name, cls_name = target.split(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, cls_name)()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--connector", required=True)
    args = p.parse_args()
    c = load_connector(args.connector)
    c.connect({"dry_run": True, **CONNECT_DEFAULTS.get(args.connector, {})})
    payload = c.read(dict(READ_DEFAULTS.get(args.connector, {"dry_run": True})))
    validate_payload(payload)
    print("SCHEMA_OK")


if __name__ == "__main__":
    main()
