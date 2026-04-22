#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.registry import REGISTRY


CONNECT_DEFAULTS = {
    "modbus_tcp": {"host": "127.0.0.1", "port": 502},
    "opcua": {"endpoint": "opc.tcp://127.0.0.1:4840"},
    "opcua_ha": {"endpoints": [{"name": "primary", "endpoint": "opc.tcp://127.0.0.1:4840", "priority": 1}, {"name": "secondary", "endpoint": "opc.tcp://127.0.0.2:4840", "priority": 2}]},
    "mqtt": {"host": "127.0.0.1", "port": 1883},
    "mqtt_sparkplug_b": {"host": "127.0.0.1", "port": 1883},
    "siemens_s7": {"host": "127.0.0.1", "rack": 0, "slot": 1},
    "ethernet_ip": {"host": "127.0.0.1"},
    "iec104": {"host": "127.0.0.1", "port": 2404, "common_address": 1},
    "canbus_canopen": {"interface": "virtual", "channel": "trim-can-test", "canopen_enabled": False},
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
    "lims_rest": {"base_url": "https://example.com", "service_root": "/odata/v4/LIMS", "api_style": "odata"},
    "unified_namespace": {"host": "127.0.0.1", "port": 1883, "namespace_roots": ["uns"]},
    "canary_historian": {"base_url": "https://example.com:55236", "auth_mode": "none"},
    "ge_proficy_historian": {"base_url": "https://example.com", "auth_mode": "none"},
    "ignition": {"base_url": "https://example.com:8043", "project": "trim_api"},
    "ignition_tag_historian": {"base_url": "https://example.com:8043", "project": "trim_api"},
    "rockwell_factorytalk": {"host": "factorytalk.local", "auth_mode": "none"},
    "factorytalk_linx": {"host": "factorytalk-linx.local", "port": 4840},
    "siemens_wincc": {"endpoint": "opc.tcp://127.0.0.1:4840"},
    "kepware_opc_server": {"host": "127.0.0.1", "port": 49320},
    "cognex_vision": {"base_url": "https://cognex.local", "results_path": "/api/results/latest", "health_path": "/api/status", "jobs_path": "/api/jobs"},
    "aws_iot_core": {"region": "us-east-1", "thing_name": "demo-thing", "shadow_name": "telemetry"},
    "zebra_api": {"host": "127.0.0.1", "port": 9100},
    "oracle_ebs": {"base_url": "https://ebs.example.com", "auth_mode": "basic", "username": "demo", "password": "demo", "test_path": "/"},
    "servicenow": {"base_url": "https://instance.service-now.com", "auth_mode": "access_token", "access_token": "demo-token"},
    "ibm_maximo": {"base_url": "https://maximo.example.com", "auth_mode": "maxauth", "username": "demo", "password": "demo", "default_object_structure": "mxapiasset"},
    "profibus_gateway": {"host": "127.0.0.1", "gateway_protocol": "opcua", "port": 4840},
    "google_pubsub": {"project_id": "demo-project", "subscription": "demo-subscription", "topic": "demo-topic"},
    "sftp": {"host": "127.0.0.1", "port": 22, "username": "demo", "password": "demo"},
    "siemens_opcenter": {"base_url": "https://opcenter.local", "auth_mode": "none", "service_root": "Execution"},
    "sepasoft_mes": {"base_url": "https://ignition.local:8043", "project": "trim_api", "auth_mode": "none"},
}

READ_DEFAULTS = {
    "postgresql": {"schema": "public", "table": "assets", "columns": ["asset_id", "status"], "limit": 5},
    "mysql_mariadb": {"schema": "plant", "table": "assets", "columns": ["asset_id", "status"], "limit": 5},
    "mssql": {"schema": "dbo", "table": "Assets", "columns": ["AssetId", "Status"], "limit": 5},
    "oracle_database": {"schema": "TRIM_READ", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "sap_hana": {"schema": "PLANT", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "snowflake": {"database": "ANALYTICS", "schema": "PUBLIC", "table": "ASSETS", "columns": ["ASSET_ID", "STATUS"], "limit": 5},
    "redis": {"mode": "xinfo_stream", "stream": "trim:demo"},
    "influxdb": {"bucket": "plant_telemetry", "measurement": "line_metrics", "fields": ["temperature"], "start": "-1h", "limit": 5},
    "canary_historian": {"operation": "history", "tags": ["{Diagnostics}.Sys.Memory Physical"], "range_hours": 1},
    "ge_proficy_historian": {"operation": "history", "tags": ["Utilities.Boiler01.SteamFlow"], "range_hours": 1},
    "ignition_tag_historian": {"operation": "history", "paths": ["[default]Plant/Line1/Speed"], "range_hours": 1},
}


def load_connector(connector_id: str):
    target = REGISTRY[connector_id]
    mod_name, cls_name = target.split(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, cls_name)()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--connector", required=True)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--read", action="store_true", help="run connector.read() instead of connector.test()")
    p.add_argument("--query-json", help="JSON object passed to connector.read()")
    args = p.parse_args()
    c = load_connector(args.connector)
    config = {"dry_run": args.dry_run}
    config.update(CONNECT_DEFAULTS.get(args.connector, {}))
    connected = c.connect(config)
    if not connected:
        payload = c.fail(message="connect_failed")
    elif args.read:
        query = json.loads(args.query_json) if args.query_json else dict(READ_DEFAULTS.get(args.connector, {}))
        if args.dry_run:
            query.setdefault("dry_run", True)
        payload = c.read(query)
    else:
        payload = c.test()
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
