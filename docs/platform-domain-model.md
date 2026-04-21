# Platform Domain Model

## Purpose

Define the core platform entities that turn `trim-connectors` from a connector catalog into an operational connectivity platform.

## Modeling principle

The runtime must be **connection-centric**, not just connector-centric.

A connector definition describes *what kind of integration exists*.
A connection instance describes *a tenant-owned configured use of that connector in a real environment*.

## Core entities

## 1. ConnectorDefinition

Represents the catalog definition of a connector.

### Typical fields
- `connector_id`
- `category`
- `runtime`
- `entrypoint`
- `status`
- `auth_type`
- `recommended_library`
- `compatibility_status`
- `supports`
- `domains`
- `notes`

### Source of truth
- manifest JSON
- registry entry
- connector docs

### Lifecycle
Catalog-governed, not tenant-owned.

---

## 2. ConnectionInstance

Represents a configured connector instance owned by a tenant/environment.

### Typical fields
- `connection_id`
- `tenant_id`
- `connector_id`
- `name`
- `description`
- `mode_support` (declared allowed modes)
- `profile_id` (optional default profile)
- `config_payload`
- `secret_ref_id` (optional)
- `policy_id` (optional)
- `runtime_mode` (`local`, `edge`, future variants)
- `status`
- `last_test_at`
- `last_discover_at`
- `last_sync_at`
- `created_at`
- `updated_at`

### Key principle
This is the primary runtime object consumed by Trim and agents.
A `ConnectionInstance` should never execute outside a tenant context.

---

## 3. ConnectionSecretRef

Represents how a connection resolves sensitive auth material.

### Typical fields
- `secret_ref_id`
- `tenant_id`
- `provider_type` (`inline-dev`, `vault`, `env`, `secret-manager`, etc.)
- `reference`
- `status`
- `rotation_policy` (optional)
- `created_at`
- `updated_at`

### Principle
Secrets should not be duplicated into every operation payload.

---

## 4. ConnectionProfile

Represents a reusable technical profile/template applied to a connection.

### Typical fields
- `profile_id`
- `tenant_id` (nullable if global)
- `connector_id`
- `name`
- `kind` (`technical`, `functional-template`, `vendor-template`)
- `defaults_payload`
- `notes`
- `created_at`
- `updated_at`

### Use
- default read settings
- transport defaults
- auth defaults
- common object/tag paths
- reusable source-specific presets

---

## 5. ConnectionPolicy

Represents permissions and operational restrictions for a connection.

### Typical fields
- `policy_id`
- `tenant_id`
- `connection_id`
- `allowed_modes`
- `allowed_capabilities`
- `risk_ceiling`
- `approval_mode`
- `agent_access_enabled`
- `human_only_operations`
- `rate_limits`
- `time_window_rules`
- `created_at`
- `updated_at`

### Principle
A connector may support a capability, but policy decides whether a tenant/agent may actually use it.
If a connection has no explicit policy attached, the platform should default to the safest allowed behavior rather than permissive behavior.

---

## 6. ConnectionHealth

Represents current operational health/last-known status.

### Typical fields
- `connection_id`
- `status` (`unknown`, `healthy`, `degraded`, `failing`, `disabled`)
- `last_success_at`
- `last_failure_at`
- `last_error_code`
- `last_error_summary`
- `recent_latency_ms`
- `recent_runtime_mode`
- `updated_at`

### Principle
This is operational state, not connector catalog metadata.
Health should be derived from execution evidence and may coexist with lifecycle state (for example, an `active` connection can still be `degraded`).

---

## 7. DiscoverySnapshot

Represents a saved result of a discovery operation.

### Typical fields
- `snapshot_id`
- `tenant_id`
- `connection_id`
- `captured_at`
- `mode` (`interactive-query`, `ingestion`)
- `summary_payload`
- `raw_payload_ref` (optional)
- `expires_at` (optional)

### Use
- source preview in Trim UI
- mapping workflows
- audit/debugging
- onboarding assistance

### Ownership note
A snapshot is derived from a connection instance and should be scoped to the same tenant.

---

## 8. SyncJob

Represents an ingestion-oriented execution job.

### Typical fields
- `sync_job_id`
- `tenant_id`
- `connection_id`
- `job_type` (`poll`, `backfill`, `metadata-sync`, `manual-run`)
- `requested_at`
- `started_at`
- `finished_at`
- `status`
- `request_payload`
- `result_summary`
- `error_summary`
- `runtime_mode`

### Scope
Primarily for `ingestion` mode.
A `SyncJob` is operational history and should remain auditable even after the connection is later disabled or archived.

---

## 9. ConnectorAuditEvent

Represents a durable audit record of an operation.

### Typical fields
- `audit_event_id`
- `tenant_id`
- `connection_id`
- `connector_id`
- `actor_type` (`trim-user`, `trim-backend`, `agent`, `worker`, `system`)
- `actor_id`
- `operation_mode`
- `operation_name`
- `risk_level`
- `approval_state`
- `result`
- `error_code`
- `error_summary`
- `started_at`
- `finished_at`
- `runtime_mode`

### Principle
Every meaningful live operation should eventually be auditable through this model.

---

## 10. AgentConnectorPermission

Represents an explicit permission relationship between an agent context and a connection.

### Typical fields
- `permission_id`
- `tenant_id`
- `agent_scope`
- `connection_id`
- `allowed_modes`
- `allowed_capabilities`
- `risk_ceiling`
- `approval_required`
- `status`

### Principle
Agents should not inherit uncontrolled connector access.

---

## Relationship summary

- `ConnectorDefinition` 1 -> many `ConnectionInstance`
- `ConnectionInstance` -> optional `ConnectionSecretRef`
- `ConnectionInstance` -> optional `ConnectionProfile`
- `ConnectionInstance` -> optional `ConnectionPolicy`
- `ConnectionInstance` 1 -> 1 current `ConnectionHealth`
- `ConnectionInstance` 1 -> many `DiscoverySnapshot`
- `ConnectionInstance` 1 -> many `SyncJob`
- `ConnectionInstance` 1 -> many `ConnectorAuditEvent`
- `ConnectionInstance` 1 -> many `AgentConnectorPermission`

## ConnectionInstance status suggestion

Suggested lifecycle:
- `draft`
- `configured`
- `validated`
- `active`
- `degraded`
- `disabled`
- `archived`

## Design rule

The platform should always prefer operating on:
- a `ConnectionInstance`
- within a `tenant_id`
- under a `ConnectionPolicy`
- through an explicit `operation_mode`

rather than invoking a connector directly in an unscoped way.
