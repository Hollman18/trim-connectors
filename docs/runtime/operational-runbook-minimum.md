# Operational Runbook Minimum

## Start
- ensure runtime profile is selected
- verify post-install checks
- start runtime HTTP service
- verify `/health`
- verify `/ready`

## Stop
- stop runtime service cleanly
- preserve runtime_data if needed for evidence

## Verify
- check `/diagnostics`
- check `/operability/summary`
- check `/deployment/post-install-checks`
