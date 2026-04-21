# Tenant Isolation

## Purpose

Define the isolation model required so that connector execution remains safe across multiple tenants/instances.

## Core rule

No `ConnectionInstance` should be usable without an explicit tenant context.

## Isolation dimensions

### 1. Connection ownership
Each `ConnectionInstance` belongs to exactly one tenant.

### 2. Secret ownership
Secrets or secret references must be scoped so that one tenant cannot resolve another tenant's credentials.

### 3. Policy ownership
Policies must be tenant-scoped and must not accidentally leak broad permissions across tenants.

### 4. Audit ownership
Audit events, discovery snapshots, sync jobs, and health records must remain attributable to the owning tenant.

### 5. Agent isolation
An agent runtime for one tenant must not inherit uncontrolled access to another tenant's connections.

## Recommended rule set

- all northbound operations carry `tenant_id`
- connection lookup is tenant-scoped
- secret resolution is tenant-scoped
- audit writes are tenant-scoped
- policy checks are tenant-scoped
- cross-tenant lookup should fail closed rather than falling back to global/default resolution

## Local mode note

Even in local/integrated mode, tenant isolation should remain explicit in contracts and persistence.

## Edge mode note

In edge/remote mode, tenant isolation must remain intact even if the runtime executes outside the main Trim backend environment.
