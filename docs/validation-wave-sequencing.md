# Validation Wave Sequencing

## Purpose

Define the realistic order in which validation work should proceed.

## Sequencing principle

Prefer waves that maximize leverage and reduce ambiguity before moving into more field-sensitive families.

## Recommended order

### Wave 1
- REST / SaaS / enterprise APIs
- messaging / middleware
- open relational DBs

### Wave 2
- driver/client-backed DBs
- OPC-style industrial
- historian web/API families

### Wave 3
- PLC direct TCP families
- serial / gateway / field OT
- utility / protection / specialist OT

## Rule

If business urgency forces deviation, the evidence/promotion discipline and blocking-condition logic must still hold.
