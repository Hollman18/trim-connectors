from __future__ import annotations

import os
from typing import Any, Dict

from core.errors import AuthError, ConfigError


class AuthManager:
    SENSITIVE = {'password', 'token', 'api_key', 'client_secret', 'access_token', 'refresh_token', 'aws_secret_access_key', 'aws_session_token'}
    VALID_AUTH_TYPES = {'ip_port', 'credentials', 'apikey', 'oauth2', 'cert', 'token', 'linked'}

    @staticmethod
    def resolve_env(value: Any) -> Any:
        if isinstance(value, str) and value.startswith('env:'):
            env_name = value.split(':', 1)[1]
            return os.getenv(env_name)
        return value

    @classmethod
    def resolve_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        return {k: cls.resolve_env(v) for k, v in config.items()}

    @classmethod
    def redact(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        redacted = {}
        for k, v in config.items():
            redacted[k] = '***' if k in cls.SENSITIVE and v else v
        return redacted

    @classmethod
    def validate_auth_type(cls, auth_type: str) -> None:
        if auth_type not in cls.VALID_AUTH_TYPES:
            raise ConfigError(f'Invalid auth_type: {auth_type}')

    @classmethod
    def validate_minimum_fields(cls, auth_type: str, config: Dict[str, Any]) -> None:
        cls.validate_auth_type(auth_type)
        rules = {
            'ip_port': ['host'],
            'credentials': ['host'],
            'apikey': [],
            'oauth2': [],
            'cert': [],
            'token': [],
            'linked': [],
        }
        missing = [k for k in rules.get(auth_type, []) if config.get(k) in (None, '')]
        if missing:
            raise AuthError(f'Missing minimum auth/config fields: {", ".join(missing)}')
