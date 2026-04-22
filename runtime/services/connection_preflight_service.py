from __future__ import annotations


class ConnectionPreflightService:
    def evaluate(self, connection_record: dict | None):
        if not connection_record:
            return {'status': 'missing', 'checks': {'record_present': False}}
        config = connection_record.get('config', {})
        result = {
            'status': 'ok' if bool(config) else 'warning',
            'checks': {
                'record_present': True,
                'config_present': bool(config),
                'environment_present': bool(connection_record.get('environment')),
                'auth_mode_present': bool(connection_record.get('auth_mode')),
            },
        }
        return result
