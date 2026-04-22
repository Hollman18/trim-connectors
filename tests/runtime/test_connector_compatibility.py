import unittest

from runtime.services.connector_capability_service import ConnectorCapabilityService


class RuntimeConnectorCompatibilityTests(unittest.TestCase):
    def test_capability_hints(self):
        service = ConnectorCapabilityService()
        self.assertTrue(service.describe_connector('opcua')['supports_discover'])
        self.assertIn('supports_connection_test', service.describe_connector('rest_api'))
