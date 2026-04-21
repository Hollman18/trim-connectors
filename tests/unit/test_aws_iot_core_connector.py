import io
import sys
import types
import unittest
from unittest.mock import patch

from connectors.iot.aws_iot_core.connector import AwsIotCoreConnector
from core.schema import validate_payload


class FakeIoTClient:
    def __init__(self):
        self.describe_endpoint_calls = []
        self.list_things_calls = []
        self.describe_thing_calls = []
        self.describe_thing_group_calls = []

    def describe_endpoint(self, endpointType=None):
        self.describe_endpoint_calls.append(endpointType)
        return {"endpointAddress": "a1b2c3d4e5f6-ats.iot.us-east-1.amazonaws.com"}

    def list_things(self, maxResults=25):
        self.list_things_calls.append(maxResults)
        return {
            "things": [
                {"thingName": "press-01", "thingArn": "arn:thing/press-01", "thingTypeName": "machine", "attributes": {"site": "A"}, "version": 3},
                {"thingName": "press-02", "thingArn": "arn:thing/press-02", "thingTypeName": "machine", "attributes": {"site": "B"}, "version": 4},
            ]
        }

    def describe_thing(self, thingName=None):
        self.describe_thing_calls.append(thingName)
        return {
            "thingName": thingName,
            "thingArn": f"arn:thing/{thingName}",
            "thingId": "abc123",
            "thingTypeName": "machine",
            "attributes": {"site": "A", "line": "1"},
            "version": 5,
        }

    def describe_thing_group(self, thingGroupName=None):
        self.describe_thing_group_calls.append(thingGroupName)
        return {
            "thingGroupName": thingGroupName,
            "thingGroupArn": f"arn:thinggroup/{thingGroupName}",
            "thingGroupId": "group-123",
            "thingGroupProperties": {"thingGroupDescription": "Primary line"},
            "version": 1,
        }

    def list_thing_groups(self, maxResults=25):
        return {"thingGroups": [{"groupName": "line-a", "groupArn": "arn:group/line-a", "version": 2}]}


class FakeIoTDataClient:
    def __init__(self):
        self.get_shadow_calls = []
        self.list_named_shadow_calls = []

    def get_thing_shadow(self, **kwargs):
        self.get_shadow_calls.append(kwargs)
        payload = io.BytesIO(
            b'{"state":{"reported":{"connected":true,"temp":24}},"metadata":{"reported":{"temp":{"timestamp":1710000000}}},"version":9,"timestamp":1710000000}'
        )
        return {"payload": payload}

    def list_named_shadows_for_thing(self, thingName=None, pageSize=25):
        self.list_named_shadow_calls.append((thingName, pageSize))
        return {"results": ["telemetry", "maintenance"]}


class FakeSession:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.iot_client = FakeIoTClient()
        self.iot_data_client = FakeIoTDataClient()
        self.client_calls = []

    def client(self, service_name, **kwargs):
        self.client_calls.append((service_name, kwargs))
        if service_name == "iot":
            return self.iot_client
        if service_name == "iot-data":
            return self.iot_data_client
        raise AssertionError(service_name)


class FakeBoto3Module:
    def __init__(self):
        self.sessions = []

    def Session(self, **kwargs):
        session = FakeSession(**kwargs)
        self.sessions.append(session)
        return session


class FakeBotocoreConfig:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeClientError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


class TestAwsIotCoreConnector(unittest.TestCase):
    def setUp(self):
        self.connector = AwsIotCoreConnector()

    def _config(self, **extra):
        config = {
            "region": "us-east-1",
            "aws_access_key_id": "AKIA_TEST",
            "aws_secret_access_key": "secret-value",
            "thing_name": "press-01",
            "shadow_name": "telemetry",
            "timeout_seconds": 5,
        }
        config.update(extra)
        return config

    def _patch_sdk(self, fake_boto3=None):
        fake_boto3 = fake_boto3 or FakeBoto3Module()
        fake_botocore = types.ModuleType("botocore")
        fake_botocore_config = types.ModuleType("botocore.config")
        fake_botocore_exceptions = types.ModuleType("botocore.exceptions")
        fake_botocore_config.Config = FakeBotocoreConfig
        fake_botocore_exceptions.ClientError = FakeClientError
        fake_botocore_exceptions.BotoCoreError = Exception
        fake_botocore_exceptions.EndpointConnectionError = ConnectionError
        fake_botocore_exceptions.NoCredentialsError = RuntimeError
        fake_botocore_exceptions.ProfileNotFound = RuntimeError
        fake_botocore_exceptions.ParamValidationError = ValueError
        return fake_boto3, patch.dict(
            sys.modules,
            {
                "boto3": fake_boto3,
                "botocore": fake_botocore,
                "botocore.config": fake_botocore_config,
                "botocore.exceptions": fake_botocore_exceptions,
            },
        )

    def test_connect_dry_run(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_connect_mode, "dry_run")
        self.assertEqual(self.connector._resolved_endpoint, "resolved-at-runtime")

    def test_connect_live_resolves_endpoint_and_builds_data_client(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._resolved_endpoint, "a1b2c3d4e5f6-ats.iot.us-east-1.amazonaws.com")
        session = fake_boto3.sessions[0]
        self.assertEqual(session.kwargs["region_name"], "us-east-1")
        self.assertEqual(session.client_calls[1][0], "iot-data")
        self.assertEqual(session.client_calls[1][1]["endpoint_url"], "https://a1b2c3d4e5f6-ats.iot.us-east-1.amazonaws.com")

    def test_connect_rejects_profile_and_static_keys_together(self):
        ok = self.connector.connect(self._config(profile="default"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_shadow(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"operation": "named_shadow", "thing_name": "press-01", "shadow_name": "telemetry", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["thing_name"], "press-01")
        self.assertEqual(payload["data"]["records"][0]["shadow_name"], "telemetry")

    def test_read_live_named_shadow(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect(self._config()))
            payload = self.connector.read({"operation": "named_shadow", "thing_name": "press-01", "shadow_name": "telemetry"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertEqual(record["state"]["reported"]["temp"], 24)
        self.assertEqual(record["shadow_name"], "telemetry")

    def test_read_live_thing_description(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect(self._config()))
            payload = self.connector.read({"operation": "thing", "thing_name": "press-01"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["thing_type_name"], "machine")
        validate_payload(payload)

    def test_test_returns_named_shadow_check_when_thing_is_configured(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect(self._config()))
            payload = self.connector.test()

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["named_shadows"]["count"], 2)

    def test_discover_lists_things_groups_and_named_shadows(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect(self._config()))
            entities = self.connector.discover()

        entity_types = {item["entity_type"] for item in entities}
        self.assertIn("thing", entity_types)
        self.assertIn("thing_group", entity_types)
        self.assertIn("named_shadow", entity_types)

    def test_read_returns_auth_error_from_aws_client_error(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect(self._config()))
            self.connector._iot_data_client.get_thing_shadow = lambda **kwargs: (_ for _ in ()).throw(FakeClientError("AccessDeniedException", "denied"))
            payload = self.connector.read({"operation": "thing_shadow", "thing_name": "press-01"})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_connect_redacts_secret_in_logs(self):
        fake_boto3, sdk_patch = self._patch_sdk()
        captured = []

        def fake_log(level, event, **context):
            captured.append((level, event, context))

        with sdk_patch:
            with patch("connectors.iot.aws_iot_core.connector.log_event", side_effect=fake_log):
                self.connector.connect(self._config())

        start_logs = [entry for entry in captured if entry[1] == "aws_iot_core_connect_start"]
        self.assertTrue(start_logs)
        self.assertEqual(start_logs[0][2]["config"]["aws_secret_access_key"], "***")


if __name__ == "__main__":
    unittest.main()
