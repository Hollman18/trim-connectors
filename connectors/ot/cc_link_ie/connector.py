from core.base_connector import BaseConnector


class CcLinkIeConnector(BaseConnector):
    connector_id = 'cc_link_ie'
    auth_type = 'credentials'
    category = 'ot'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
