# Profile Types

## Purpose

Define the main reusable profile/template types the platform should support.

## 1. Technical Connection Profile

Used to store reusable connector-specific defaults.

### Typical contents
- transport defaults
- auth mode defaults
- retry/timeout defaults
- common read/discover parameters
- common source object paths/tags/entity sets

## 2. Vendor Template

Used to represent a reusable pattern for a known vendor/platform surface.

### Examples
- Ignition historian via Web Dev
- SQL Server read-only OEE source
- Zebra Link-OS SGD basic
- RabbitMQ queue metadata/read basic

## 3. Functional Template

Used to represent a reusable business/use-case-oriented source pattern.

### Examples
- OEE production count source
- historian current/history source
- energy metering source
- traceability source
- quality/lab source

## Important distinction

Technical profiles optimize connector execution defaults.
Functional templates optimize onboarding and mapping guidance.
