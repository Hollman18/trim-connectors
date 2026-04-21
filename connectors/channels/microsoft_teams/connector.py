from core.base_connector import BaseConnector


class MicrosoftTeamsConnector(BaseConnector):
    connector_id = 'microsoft_teams'
    auth_type = 'credentials'
    category = 'channels'

    def connect(self, config: dict) -> bool:
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def test(self) -> dict:
        return self.fail(message='Not implemented yet', code='not_implemented')

    def discover(self) -> list:
        return []
