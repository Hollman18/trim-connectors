from core.base_connector import BaseConnector


class UsrM300EdgeGatewayConnector(BaseConnector):
    connector_id = 'usr_m300_edge_gateway'
    auth_type = 'credentials'
    category = 'iot'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
