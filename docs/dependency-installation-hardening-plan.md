# Dependency and Installation Hardening Plan

## Purpose

Improve deployment repeatability and reduce surprises caused by runtime libraries, SDKs, drivers, ODBC layers, and optional native/system dependencies.

## Problem statement

A connector may be locally implemented correctly but still fail in real environments because:
- required drivers are absent
- native SDKs are missing
- Python package support differs by OS/version
- TLS/system packages are incomplete
- installation expectations are under-documented

## Goals

- document dependency reality by family
- distinguish pure-Python vs driver/native-backed connectors
- define preflight checks that can be run before real validation
- harden grouped installation guidance

## Dependency classes

### A. Pure or mostly pure Python
Usually easier to package and validate.
Examples: `requests`-based REST/SaaS connectors, `pika`, `paramiko`, `PyMySQL`.

### B. Python package + external runtime/driver
Examples: `pyodbc`, `snowflake-connector-python`, `python-snap7`, `hdbcli`.

### C. Vendor SDK / system dependency sensitive
Examples: SAP RFC SDK, ODBC driver families, proprietary/native OT bindings.

## Required hardening tasks

### 1. Family requirement notes
For each family, document:
- Python version expectations
- OS assumptions
- external packages/drivers/SDKs required
- TLS/cert prerequisites
- known architecture caveats

### 2. Preflight checks
Create a standard checklist for:
- import availability
- driver availability
- OS package presence
- optional CLI/system tool presence
- environment variables / library paths

### 3. Packaging guidance
Clarify what is reasonable for:
- local/integrated deployments
- edge/remote deployments
- lab validation hosts

## Expected outputs
- family dependency matrices
- preflight/install checklists
- stronger deployment predictability
- deployment profiles by family
- requirements-readiness guidance by family
