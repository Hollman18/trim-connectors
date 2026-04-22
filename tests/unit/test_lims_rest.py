import unittest

from connectors.integrations.lims_rest.connector import LIMSRestConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://lims.example.com/odata/v4/LIMS", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else (__import__("json").dumps(json_data) if json_data is not None else "")
        self.content = content if content is not None else self._text.encode("utf-8")
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.reason = reason

    @property
    def text(self):
        return self._text

    def json(self):
        if self._json_data is None:
            raise ValueError("no json")
        return self._json_data


class TestLIMSRestConnector(unittest.TestCase):
    def setUp(self):
        self.connector = LIMSRestConnector()

    def test_connect_builds_service_root_and_profiles(self):
        ok = self.connector.connect({
            "base_url": "https://lims.example.com",
            "service_root": "/odata/v4/LIMS",
            "api_style": "odata",
            "entity_sets": ["Samples", "Results"],
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["base_url"], "https://lims.example.com/odata/v4/LIMS")
        self.assertIn("samples", self.connector.client["profiles"])
        self.assertIn("results", self.connector.client["profiles"])

    def test_read_dry_run_builds_odata_query_from_entity_set(self):
        self.connector.connect({
            "base_url": "https://lims.example.com",
            "service_root": "/odata/v4/LIMS",
            "api_style": "odata",
            "dry_run": True,
        })
        payload = self.connector.read({
            "entity_set": "Samples",
            "select": "SampleId,Status",
            "filter": "Status eq 'Released'",
            "top": 5,
            "count": True,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["url"], "https://lims.example.com/odata/v4/LIMS/Samples")
        self.assertEqual(request["params"]["$select"], "SampleId,Status")
        self.assertEqual(request["params"]["$filter"], "Status eq 'Released'")
        self.assertEqual(request["params"]["$top"], 5)
        self.assertEqual(request["params"]["$count"], "true")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["entity_set"], "Samples")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["odata_options"], ["count", "filter", "select", "top"])

    def test_profile_metadata_uses_profile_name_as_logical_entity_hint(self):
        self.connector.connect({
            "base_url": "https://lims.example.com",
            "service_root": "/odata/v4/LIMS",
            "api_style": "odata",
            "entity_sets": ["Samples"],
            "dry_run": True,
        })
        payload = self.connector.read({"profile": "samples", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "samples")
        self.assertEqual(payload["data"]["metadata"]["logical_entity"], "samples")

    def test_read_paginates_using_odata_nextlink(self):
        self.connector.connect({
            "base_url": "https://lims.example.com",
            "service_root": "/odata/v4/LIMS",
            "api_style": "odata",
        })
        responses = [
            FakeResponse(json_data={
                "value": [{"SampleId": "S1"}],
                "@odata.nextLink": "https://lims.example.com/odata/v4/LIMS/Samples?$skip=1",
                "@odata.count": 2,
            }, url="https://lims.example.com/odata/v4/LIMS/Samples"),
            FakeResponse(json_data={
                "value": [{"SampleId": "S2"}],
                "@odata.count": 2,
            }, url="https://lims.example.com/odata/v4/LIMS/Samples?$skip=1"),
        ]
        urls = []

        def fake_request(method, url, **kwargs):
            urls.append(url)
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"entity_set": "Samples"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(urls, [
            "https://lims.example.com/odata/v4/LIMS/Samples",
            "https://lims.example.com/odata/v4/LIMS/Samples?$skip=1",
        ])
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)

    def test_discover_summarizes_service_document_and_metadata(self):
        self.connector.connect({
            "base_url": "https://lims.example.com",
            "service_root": "/odata/v4/LIMS",
            "api_style": "odata",
        })
        responses = [
            FakeResponse(json_data={
                "value": [
                    {"name": "Samples", "kind": "EntitySet", "url": "Samples"},
                    {"name": "Results", "kind": "EntitySet", "url": "Results"},
                ]
            }, url="https://lims.example.com/odata/v4/LIMS/"),
            FakeResponse(
                text="""<?xml version='1.0' encoding='utf-8'?>
                <edmx:Edmx xmlns:edmx='http://docs.oasis-open.org/odata/ns/edmx' Version='4.0'>
                  <edmx:DataServices>
                    <Schema xmlns='http://docs.oasis-open.org/odata/ns/edm' Namespace='LIMS'>
                      <EntityType Name='Sample' />
                      <EntityType Name='Result' />
                      <EntityContainer Name='Default'>
                        <EntitySet Name='Samples' EntityType='LIMS.Sample' />
                        <EntitySet Name='Results' EntityType='LIMS.Result' />
                      </EntityContainer>
                    </Schema>
                  </edmx:DataServices>
                </edmx:Edmx>""",
                headers={"Content-Type": "application/xml"},
                url="https://lims.example.com/odata/v4/LIMS/$metadata",
            ),
        ]

        def fake_request(method, url, **kwargs):
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        items = self.connector.discover()
        types = [item["type"] for item in items]
        self.assertIn("odata_service_document", types)
        self.assertIn("odata_metadata", types)
        service_doc = next(item for item in items if item["type"] == "odata_service_document")
        metadata = next(item for item in items if item["type"] == "odata_metadata")
        self.assertEqual(service_doc["entity_set_count"], 2)
        self.assertEqual(metadata["entity_type_count"], 2)
        self.assertEqual(metadata["entity_set_count"], 2)

    def test_entity_key_auto_format_uses_string_and_numeric(self):
        self.assertEqual(self.connector._entity_path("Samples", key="S-100"), "/Samples('S-100')")
        self.assertEqual(self.connector._entity_path("Results", key=42), "/Results(42)")


if __name__ == "__main__":
    unittest.main()
