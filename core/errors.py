from __future__ import annotations


class ConnectorError(Exception):
    code = 'connector_error'
    transient = False

    def __init__(self, message: str = '', *, details: dict | None = None):
        super().__init__(message or self.code)
        self.details = details or {}


class ConfigError(ConnectorError):
    code = 'config_error'
    transient = False


class AuthError(ConnectorError):
    code = 'auth_error'
    transient = False


class TransientConnectionError(ConnectorError):
    code = 'transient_connection_error'
    transient = True


class PermanentConnectionError(ConnectorError):
    code = 'permanent_connection_error'
    transient = False


class ReadError(ConnectorError):
    code = 'read_error'
    transient = False


class DiscoverError(ConnectorError):
    code = 'discover_error'
    transient = False


class RateLimitError(ConnectorError):
    code = 'rate_limit'
    transient = True
