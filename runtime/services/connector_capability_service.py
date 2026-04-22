from __future__ import annotations


class ConnectorCapabilityService:
    FAMILY_HINTS = {
        'opcua': {'supports_discover': True, 'supports_connection_test': True},
        'modbus_tcp': {'supports_discover': False, 'supports_connection_test': True},
        'rest_api': {'supports_discover': True, 'supports_connection_test': True},
        'mqtt': {'supports_discover': False, 'supports_connection_test': True},
    }

    def describe_connector(self, connector_id: str):
        return self.FAMILY_HINTS.get(connector_id, {'supports_discover': True, 'supports_connection_test': False, 'notes': 'generic-runtime-assumptions'})
