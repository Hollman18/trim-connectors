# Runtime Lot 8 Status

## Scope
OT specialized / building / fieldbus wave:
- `bacnet`
- `dnp3`
- `iec104`
- `iec61850`
- `dlms_cosem`
- `profibus_gateway`
- `profinet`
- `canbus_canopen`
- `cognex_vision`
- `zebra_api`
- `lims_rest`
- `abb_ac500`
- `acumatica`

## Goal
Push this lot toward the strongest honest local implementation possible so that only real validation remains where feasible, with explicit caveats for protocol/library/runtime constraints.

## Focus completed in this pass
Subgroup `building/fieldbus`:
- `bacnet`
- `profibus_gateway`
- `profinet`
- `canbus_canopen`

## What was strengthened
### BACnet
- added richer runtime-facing metadata on `read` / `test` / `discover`:
  - `preflight_summary`
  - `query_trace`
  - `addressing`
  - `record_count`
- preserved honest BACnet/IP-only scope and dependency-gated live adapter posture
- kept partial-read behavior and discovery enrichment semantics explicit

### PROFIBUS gateway
- hardened config validation and guardrails for protocol/mapping combinations
- improved runtime-facing metadata with:
  - `preflight_summary`
  - `query_trace`
  - `delegate_trace`
  - `topology`
  - `addressing`
  - `record_count`
- improved discover behavior so it still returns useful notes/config/preflight/profile information even before live connection
- made indirect access semantics clearer and harder to confuse with native PROFIBUS support

### PROFINET
- same class of hardening as `profibus_gateway`, adapted to PROFINET semantics
- added topology/addressing metadata (`profinet_network`, `station_name`, `controller_name`, `rack`, `slot`)
- added protocol/mapping guardrails and clearer preflight/delegate/query traces
- improved discover output for pre-connected and connected states

### CAN bus / CANopen
- added stronger runtime-facing metadata across raw CAN and CANopen reads:
  - `preflight_summary`
  - `query_trace`
  - `addressing`
  - `record_count`
- added discover preflight output
- preserved honest boundaries: raw CAN is not self-describing; CANopen support remains node scan + SDO read oriented

## Validation executed
Targeted unit coverage executed for this subgroup:
- `tests/unit/test_bacnet_connector.py`
- `tests/unit/test_profibus_gateway.py`
- `tests/unit/test_profinet_connector.py`
- `tests/unit/test_canbus_canopen.py`

Also ran manifest validation for the four touched manifests.

## Honest remaining debt
What still requires real validation and cannot be claimed from local-only work:
- **BACnet**: real BACnet/IP network behavior, BBMD/router/segmentation realities, actual device/object/property availability
- **PROFIBUS gateway**: real gateway hardware/software, exported northbound model/register map, real PROFIBUS-side process image mapping
- **PROFINET**: real gateway/PLC/exported model, station/process image mapping, actual runtime credentials/certificates/network reachability
- **CAN bus / CANopen**: live interface/backend combinations, real bitrate/wiring/termination, real traffic or nodes, real EDS/object dictionary and node behavior

## Maturity statement for this subgroup
### Honest local posture after this pass
- `bacnet`: **implemented-locally strong / real BACnet validation pending**
- `profibus_gateway`: **implemented-v2-hardened, gateway-only, real gateway validation pending**
- `profinet`: **implemented-v2-hardened, gateway-only, real gateway validation pending**
- `canbus_canopen`: **implemented-v2-hardened, runtime-facing strong, real bus/hardware validation pending**

This subgroup is much closer to **"only real validation pending"** now, without pretending native fieldbus validation that did not happen.
