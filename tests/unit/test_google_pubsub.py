import json
import sys
import types
import unittest
from unittest.mock import patch

from connectors.integrations.google_pubsub.connector import GooglePubSubConnector
from core.schema import validate_payload


class SimpleObject:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class FakeTimestamp:
    def __init__(self, seconds, nanos=0):
        self.seconds = seconds
        self.nanos = nanos


class FakePullResponse:
    def __init__(self, received_messages):
        self.received_messages = received_messages


class FakePublisherClient:
    def __init__(self, credentials=None, client_options=None):
        self.credentials = credentials
        self.client_options = client_options
        self.get_topic_calls = []
        self.list_topics_calls = []
        self.topics = [
            SimpleObject(name="projects/demo-project/topics/orders", labels={"domain": "sales"}, kms_key_name=None),
            SimpleObject(name="projects/demo-project/topics/events", labels={"domain": "events"}, kms_key_name=None),
        ]

    def topic_path(self, project_id, topic_name):
        return f"projects/{project_id}/topics/{topic_name}"

    def list_topics(self, request=None):
        self.list_topics_calls.append(request)
        return list(self.topics)

    def get_topic(self, request=None):
        self.get_topic_calls.append(request)
        topic_name = request["topic"]
        for topic in self.topics:
            if topic.name == topic_name:
                return topic
        raise FakeNotFound(f"Topic not found: {topic_name}")


class FakeSubscriberClient:
    def __init__(self, credentials=None, client_options=None):
        self.credentials = credentials
        self.client_options = client_options
        self.get_subscription_calls = []
        self.list_subscriptions_calls = []
        self.list_topic_subscriptions_calls = []
        self.pull_calls = []
        self.ack_calls = []
        self.subscriptions = [
            SimpleObject(
                name="projects/demo-project/subscriptions/orders-sub",
                topic="projects/demo-project/topics/orders",
                ack_deadline_seconds=20,
                retain_acked_messages=False,
                labels={"team": "ops"},
                enable_exactly_once_delivery=False,
                enable_message_ordering=True,
                detached=False,
            ),
            SimpleObject(
                name="projects/demo-project/subscriptions/events-sub",
                topic="projects/demo-project/topics/events",
                ack_deadline_seconds=10,
                retain_acked_messages=False,
                labels={},
                enable_exactly_once_delivery=False,
                enable_message_ordering=False,
                detached=False,
            ),
        ]
        self.pull_response = FakePullResponse([
            SimpleObject(
                ack_id="ack-1",
                message=SimpleObject(
                    data=b'{"order_id": 123}',
                    attributes={"type": "order.created"},
                    message_id="m-1",
                    ordering_key="",
                    publish_time=FakeTimestamp(1713571200),
                ),
            )
        ])

    def subscription_path(self, project_id, subscription_name):
        return f"projects/{project_id}/subscriptions/{subscription_name}"

    def list_subscriptions(self, request=None):
        self.list_subscriptions_calls.append(request)
        return list(self.subscriptions)

    def list_topic_subscriptions(self, request=None):
        self.list_topic_subscriptions_calls.append(request)
        topic_name = request["topic"]
        return [sub.name for sub in self.subscriptions if sub.topic == topic_name]

    def get_subscription(self, request=None):
        self.get_subscription_calls.append(request)
        sub_name = request["subscription"]
        for sub in self.subscriptions:
            if sub.name == sub_name:
                return sub
        raise FakeNotFound(f"Subscription not found: {sub_name}")

    def pull(self, request=None, timeout=None):
        self.pull_calls.append({"request": request, "timeout": timeout})
        return self.pull_response

    def acknowledge(self, request=None):
        self.ack_calls.append(request)
        return None


class FakePubSubModule:
    def __init__(self):
        self.publishers = []
        self.subscribers = []

    def PublisherClient(self, credentials=None, client_options=None):
        client = FakePublisherClient(credentials=credentials, client_options=client_options)
        self.publishers.append(client)
        return client

    def SubscriberClient(self, credentials=None, client_options=None):
        client = FakeSubscriberClient(credentials=credentials, client_options=client_options)
        self.subscribers.append(client)
        return client


class FakeClientOptions:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeCredentialsFactory:
    file_calls = []
    info_calls = []

    @classmethod
    def reset(cls):
        cls.file_calls = []
        cls.info_calls = []

    @classmethod
    def from_service_account_file(cls, path, scopes=None):
        cls.file_calls.append({"path": path, "scopes": scopes})
        return {"kind": "file", "path": path, "scopes": scopes}

    @classmethod
    def from_service_account_info(cls, info, scopes=None):
        cls.info_calls.append({"info": info, "scopes": scopes})
        return {"kind": "info", "info": info, "scopes": scopes}


class FakePermissionDenied(Exception):
    pass


class FakeServiceUnavailable(Exception):
    pass


class FakeNotFound(Exception):
    pass


class TestGooglePubSubConnector(unittest.TestCase):
    def setUp(self):
        self.connector = GooglePubSubConnector()
        FakeCredentialsFactory.reset()

    def _patch_sdk(self):
        pubsub_module = FakePubSubModule()
        google_module = types.ModuleType("google")
        google_cloud = types.ModuleType("google.cloud")
        google_cloud.pubsub_v1 = pubsub_module
        google_api_core = types.ModuleType("google.api_core")
        google_api_core_exceptions = types.ModuleType("google.api_core.exceptions")
        google_api_core_exceptions.PermissionDenied = FakePermissionDenied
        google_api_core_exceptions.ServiceUnavailable = FakeServiceUnavailable
        google_api_core_exceptions.NotFound = FakeNotFound
        google_api_core_client_options = types.ModuleType("google.api_core.client_options")
        google_api_core_client_options.ClientOptions = FakeClientOptions
        google_oauth2 = types.ModuleType("google.oauth2")
        google_oauth2_service_account = types.ModuleType("google.oauth2.service_account")
        google_oauth2_service_account.Credentials = FakeCredentialsFactory
        return pubsub_module, patch.dict(
            sys.modules,
            {
                "google": google_module,
                "google.cloud": google_cloud,
                "google.api_core": google_api_core,
                "google.api_core.exceptions": google_api_core_exceptions,
                "google.api_core.client_options": google_api_core_client_options,
                "google.oauth2": google_oauth2,
                "google.oauth2.service_account": google_oauth2_service_account,
            },
        )

    def test_connect_dry_run(self):
        ok = self.connector.connect({"project_id": "demo-project", "subscription": "orders-sub", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_connect_mode, "dry_run")

    def test_connect_live_with_service_account_info(self):
        pubsub_module, sdk_patch = self._patch_sdk()
        with sdk_patch:
            ok = self.connector.connect({
                "project_id": "demo-project",
                "topic": "orders",
                "subscription": "orders-sub",
                "auth_mode": "service_account_info",
                "service_account_info": json.dumps({"client_email": "svc@example.com", "private_key": "secret"}),
                "api_endpoint": "us-central1-pubsub.googleapis.com:443",
                "connect_check": "subscription",
            })

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(FakeCredentialsFactory.info_calls[0]["info"]["client_email"], "svc@example.com")
        self.assertEqual(pubsub_module.subscribers[0].client_options.kwargs["api_endpoint"], "us-central1-pubsub.googleapis.com:443")
        self.assertEqual(self.connector._last_connect_details["connect_check"], "subscription")

    def test_connect_rejects_missing_project(self):
        ok = self.connector.connect({"subscription": "orders-sub"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_pull_acks_messages(self):
        pubsub_module, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "subscription": "orders-sub"}))
            payload = self.connector.read({"mode": "pull", "ack_messages": True, "max_messages": 1})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["acked_count"], 1)
        self.assertEqual(payload["data"]["records"][0]["data_encoding"], "utf8")
        self.assertEqual(pubsub_module.subscribers[0].ack_calls[0]["ack_ids"], ["ack-1"])

    def test_read_pull_returns_partial_when_under_requested_max(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "subscription": "orders-sub"}))
            payload = self.connector.read({"mode": "pull", "max_messages": 5})

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "read_partial")
        self.assertEqual(payload["data"]["metadata"]["returned_count"], 1)

    def test_read_pull_returns_partial_when_empty(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "subscription": "orders-sub"}))
            self.connector._subscriber.pull_response = FakePullResponse([])
            payload = self.connector.read({"mode": "pull", "max_messages": 1})

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "read_empty")
        self.assertEqual(payload["data"]["records"], [])

    def test_read_topic_metadata(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "topic": "orders", "connect_check": "topic"}))
            payload = self.connector.read({"mode": "topic", "topic": "orders"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["name"], "projects/demo-project/topics/orders")

    def test_read_binary_payload_uses_base64(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "subscription": "orders-sub"}))
            self.connector._subscriber.pull_response = FakePullResponse([
                SimpleObject(
                    ack_id="ack-bin",
                    message=SimpleObject(
                        data=b"\xff\x00\x10",
                        attributes={},
                        message_id="m-bin",
                        ordering_key="",
                        publish_time=FakeTimestamp(1713571200),
                    ),
                )
            ])
            payload = self.connector.read({"mode": "pull", "max_messages": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["data_encoding"], "base64")
        self.assertEqual(payload["data"]["records"][0]["data"], "/wAQ")

    def test_test_and_discover(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "topic": "orders", "subscription": "orders-sub"}))
            test_payload = self.connector.test()
            discovered = self.connector.discover()

        self.assertEqual(test_payload["status"], "ok")
        validate_payload(test_payload)
        entity_types = {item["entity_type"] for item in discovered}
        self.assertIn("scope", entity_types)
        self.assertIn("inventory_summary", entity_types)
        self.assertIn("topic", entity_types)
        self.assertIn("subscription", entity_types)
        self.assertIn("topic_subscription", entity_types)

    def test_read_maps_not_found_to_read_error(self):
        _, sdk_patch = self._patch_sdk()
        with sdk_patch:
            self.assertTrue(self.connector.connect({"project_id": "demo-project", "topic": "orders"}))
            payload = self.connector.read({"mode": "topic", "topic": "missing-topic"})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_connect_redacts_service_account_info_in_logs(self):
        _, sdk_patch = self._patch_sdk()
        captured = []

        def fake_log(level, event, **context):
            captured.append((level, event, context))

        with sdk_patch:
            with patch("connectors.integrations.google_pubsub.connector.log_event", side_effect=fake_log):
                self.connector.connect({
                    "project_id": "demo-project",
                    "auth_mode": "service_account_info",
                    "service_account_info": {"client_email": "svc@example.com", "private_key": "secret"},
                    "dry_run": True,
                })

        start_events = [entry for entry in captured if entry[1] == "google_pubsub.connect.start"]
        self.assertTrue(start_events)
        self.assertEqual(start_events[0][2]["config"]["service_account_info"]["private_key"], "***")

    def test_connect_redacts_service_account_info_json_string_in_logs(self):
        _, sdk_patch = self._patch_sdk()
        captured = []

        def fake_log(level, event, **context):
            captured.append((level, event, context))

        with sdk_patch:
            with patch("connectors.integrations.google_pubsub.connector.log_event", side_effect=fake_log):
                self.connector.connect({
                    "project_id": "demo-project",
                    "auth_mode": "service_account_info",
                    "service_account_info": json.dumps({"client_email": "svc@example.com", "private_key": "secret"}),
                    "dry_run": True,
                })

        start_events = [entry for entry in captured if entry[1] == "google_pubsub.connect.start"]
        self.assertTrue(start_events)
        self.assertEqual(start_events[0][2]["config"]["service_account_info"]["private_key"], "***")


if __name__ == "__main__":
    unittest.main()
