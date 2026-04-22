# Runtime Request Flow

## Purpose

Document the minimum request flow of the platform runtime.

## Flow

### 1. Receive northbound request
Contains at least:
- tenant id
- connection id
- actor
- mode
- operation

### 2. Resolve connection context
- load `ConnectionInstance`
- verify tenant ownership
- attach profile/policy/secret ref context

### 3. Apply profile/default resolution
- merge profile defaults
- apply request overrides if allowed

### 4. Evaluate policy
- actor allowed?
- mode allowed?
- capability allowed?
- risk within ceiling?
- approval required?

### 5. Resolve connector runtime config
- build connector-ready config payload
- resolve secrets into runtime inputs

### 6. Execute through ConnectorRunnerAdapter
- invoke `test` / `discover` / `read` / future `action`

### 7. Normalize result
- success envelope
- error envelope
- meta fields

### 8. Emit operational side effects
- audit event
- health update
- discovery snapshot (if applicable)
- sync job update (if applicable)
- runtime state boundary output (if applicable)

### 9. Return northbound response

## Special note for sync

`sync` should normally create or update a `SyncJob` resource boundary rather than behaving like a direct large data-return path.

## Important rule

No northbound request should bypass:
- tenant resolution
- policy gate
- structured response mapping
