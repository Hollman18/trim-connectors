from core.base_connector import BaseConnector


class MicrosoftDynamics365BusinessCentralConnector(BaseConnector):
    connector_id = 'microsoft_dynamics_365_business_central'
    auth_type = 'credentials'
    category = 'erp'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
