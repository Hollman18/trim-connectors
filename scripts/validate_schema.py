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
    c.connect({"dry_run": True, **{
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
        "redis": {"host": "127.0.0.1", "port": 6379},
        "rest_api": {"base_url": "https://example.com"},
        "ibm_maximo": {"base_url": "https://maximo.example.com", "auth_mode": "maxauth", "username": "demo", "password": "demo", "default_object_structure": "mxapiasset"},
        "sftp": {"host": "127.0.0.1", "port": 22, "username": "demo", "password": "demo"},
        "siemens_wincc": {"endpoint": "opc.tcp://127.0.0.1:4840"},
    }.get(args.connector, {})})
    payload = c.read({"dry_run": True})
    validate_payload(payload)
    print("SCHEMA_OK")


if __name__ == "__main__":
    main()
