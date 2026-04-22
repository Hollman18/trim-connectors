#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import json
from core.registry import REGISTRY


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
    print(json.dumps(c.discover(), ensure_ascii=False))


if __name__ == "__main__":
    main()
