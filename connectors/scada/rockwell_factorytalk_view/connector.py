from core.base_connector import BaseConnector


class RockwellFactorytalkViewConnector(BaseConnector):
    connector_id = 'rockwell_factorytalk_view'
    auth_type = 'credentials'
    category = 'scada'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
