# Profiles and Templates

## Purpose

Define how `trim-connectors` should support reusable profiles and templates so that connecting to external systems becomes easier, more consistent, and less error-prone.

## Core principle

Profiles and templates should reduce setup effort without changing the core connector/platform model.

## Distinction

### ConnectionProfile
Technical reusable preset.
Examples:
- transport defaults
- auth defaults
- common object/tag paths
- bounded read defaults
- connector-specific operational presets

### Functional Template
Reusable business/use-case-oriented template that helps Trim drive onboarding and mapping.
Examples:
- OEE source template
- historian current+history template
- energy meter template
- traceability batch template

## Important rule

Templates should help users configure and map connections faster, but they should not hide the true connector scope or invent unsupported semantics.
They also do not replace tenant policy, connection ownership, or risk/approval controls.

## Suggested template layers

### 1. Vendor / technical template
Examples:
- `ignition_historian_webdev_default`
- `rabbitmq_queue_read_basic`
- `zebra_linkos_sgd_basic`
- `sqlserver_readonly_default`

### 2. Functional template
Examples:
- `oee_counter_source`
- `energy_meter_source`
- `traceability_material_source`
- `historian_analysis_source`

## Relationship to ConnectionInstance

A `ConnectionInstance` may optionally reference a `ConnectionProfile`.

A functional template may be used at configuration/onboarding time to propose:
- profile defaults
- recommended discover/read paths
- suggested mapping steps in Trim

## Goal of this phase

This phase defines the platform model and taxonomy for profiles/templates.
It does not yet require a finished UX wizard or a complete library of templates.
