# Schema Reference

All connectors must return the common schema defined in `core/schema.py`.
Status must always be ok, partial, or error.
Errors must be JSON and never crash the caller.
