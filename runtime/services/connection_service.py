from __future__ import annotations

from runtime.storage.connection_store import ConnectionStore


class ConnectionService:
    def __init__(self, connection_store: ConnectionStore):
        self.connection_store = connection_store

    def list_connections(self, tenant_id=None, connector_id=None, status=None):
        return self.connection_store.list_connections(tenant_id=tenant_id, connector_id=connector_id, status=status)

    def get_connection(self, tenant_id, name):
        return self.connection_store.get_by_name(tenant_id, name)

    def update_connection(self, tenant_id, name, patch):
        return self.connection_store.update(tenant_id, name, patch)

    def archive_connection(self, tenant_id, name):
        return self.connection_store.update(tenant_id, name, {'status': 'archived'})
