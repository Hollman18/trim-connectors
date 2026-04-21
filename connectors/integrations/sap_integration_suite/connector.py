from core.base_connector import BaseConnector


class SapIntegrationSuiteConnector(BaseConnector):
    connector_id = 'sap_integration_suite'
    auth_type = 'credentials'
    category = 'integrations'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
