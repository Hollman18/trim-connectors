# Validation Priority Matrix

## Purpose

Define how to prioritize real validation work across the connector catalog.

## Prioritization dimensions

### 1. Business importance
How valuable the connector family is for customer adoption and product value.

### 2. Deployment frequency
How likely the connector is to appear in real deployments.

### 3. Technical risk
How much uncertainty remains after local implementation.
Examples:
- native libs
- protocol fragility
- network segmentation
- auth complexity
- vendor-specific deployment variability

### 4. Safety / operational sensitivity
How careful validation must be due to risk of disruption or sensitive system impact.

### 5. Validation leverage
Whether validating one connector/profile/template helps de-risk a wider family.

## Output of this matrix

The platform should eventually classify validation priorities into practical buckets such as:
- P1 immediate validation candidates
- P2 next-wave validation
- P3 opportunistic or customer-driven validation
