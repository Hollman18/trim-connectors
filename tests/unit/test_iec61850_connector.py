import tempfile
import textwrap
import unittest
from pathlib import Path

from connectors.ot.iec61850.connector import IEC61850Connector
from core.errors import ReadError, TransientConnectionError
from core.schema import validate_payload


SAMPLE_SCL = textwrap.dedent(
    """\
    <SCL xmlns="http://www.iec.ch/61850/2003/SCL">
      <IED name="RELAY_A">
        <AccessPoint name="AP1">
          <Server>
            <LDevice inst="LD0">
              <LN0 lnClass="LLN0" inst="">
                <DataSet name="Measurements">
                  <FCDA ldInst="LD0" lnClass="MMXU" lnInst="1" doName="TotW" daName="mag.f" fc="MX"/>
                </DataSet>
                <DOI name="Mod">
                  <DAI name="stVal" fc="ST"/>
                </DOI>
              </LN0>
              <LN lnClass="MMXU" inst="1">
                <DOI name="TotW">
                  <SDI name="mag">
                    <DAI name="f" fc="MX"/>
                  </SDI>
                </DOI>
                <DOI name="Hz">
                  <SDI name="mag">
                    <DAI name="f" fc="MX"/>
                  </SDI>
                </DOI>
              </LN>
            </LDevice>
          </Server>
        </AccessPoint>
      </IED>
    </SCL>
    """
)


class FakeBridge:
    instances = []

    def __init__(self, config):
        self.config = dict(config)
        self.connected = False
        self.closed = False
        self.read_failures = {}
        self.reads = {
            ("RELAY_ALD0/MMXU1.TotW.mag.f", "MX"): {"value": 12.5, "value_type": "float", "mms_type": "float"},
            ("RELAY_ALD0/MMXU1.Hz.mag.f", "MX"): {"value": 50.0, "value_type": "float", "mms_type": "float"},
            ("RELAY_ALD0/LLN0.Mod.stVal", "ST"): {"value": True, "value_type": "bool", "mms_type": "boolean"},
        }
        FakeBridge.instances.append(self)

    def describe(self):
        return {"runtime": "fake", "library": "fake-bridge"}

    def connect(self):
        self.connected = True
        return True

    def close(self):
        self.closed = True
        self.connected = False

    def get_state(self):
        return "connected"

    def list_logical_devices(self, limit=50):
        return ["RELAY_ALD0"][:limit]

    def list_server_files(self, limit=20):
        return ["config.icd"][:limit]

    def list_logical_nodes(self, logical_device, limit=50):
        return [f"{logical_device}/LLN0", f"{logical_device}/MMXU1"][:limit]

    def list_data_objects(self, logical_node_reference, limit=50):
        if logical_node_reference.endswith("LLN0"):
            return ["Mod"][:limit]
        return ["TotW", "Hz"][:limit]

    def read_object(self, object_reference, fc):
        failure_key = (object_reference, fc)
        failures = self.read_failures.get(failure_key) or []
        if failures:
            result = failures.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        if failure_key not in self.reads:
            raise ReadError(f"Unknown object {object_reference}")
        return self.reads[failure_key]


class TestIEC61850Connector(unittest.TestCase):
    def setUp(self):
        FakeBridge.instances = []
        self.connector = IEC61850Connector()
        self.connector.bridge_factory = FakeBridge
        self.tmpdir = tempfile.TemporaryDirectory()
        self.model_path = Path(self.tmpdir.name) / "relay.icd"
        self.model_path.write_text(SAMPLE_SCL, encoding="utf-8")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_connect_dry_run_loads_scl_model(self):
        ok = self.connector.connect({"dry_run": True, "model_path": str(self.model_path)})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._model_summary["ied_name"], "RELAY_A")
        self.assertIn("relay.icd", self.connector._model_summary["model_path"])
        self.assertIn("measurements", self.connector._dataset_index)
        self.assertIn("relay_ald0/mmxu1.totw.mag.f", self.connector._object_index)

    def test_connect_live_uses_fake_bridge_and_test_returns_payload(self):
        ok = self.connector.connect({"host": "127.0.0.1", "port": 102, "model_path": str(self.model_path)})
        self.assertTrue(ok)
        self.assertEqual(len(FakeBridge.instances), 1)

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["logical_device_count"], 1)

    def test_read_dataset_expands_members_from_model(self):
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "model_path": str(self.model_path)}))

        payload = self.connector.read({"dataset": "Measurements", "domain": "energy"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["domain"], "energy")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["data"]["records"][0]["object_reference"], "RELAY_ALD0/MMXU1.TotW.mag.f")
        self.assertEqual(payload["data"]["records"][0]["value"], 12.5)
        metadata = payload["data"]["metadata"]
        self.assertIn("addressing", metadata)
        self.assertIn("session", metadata)
        self.assertIn("preflight_summary", metadata)

    def test_read_profile_returns_multiple_records(self):
        self.assertTrue(self.connector.connect({
            "host": "127.0.0.1",
            "model_path": str(self.model_path),
            "profiles": {
                "measurements": {
                    "object_references": [
                        "RELAY_ALD0/MMXU1.TotW.mag.f",
                        "RELAY_ALD0/MMXU1.Hz.mag.f"
                    ],
                    "fc": "MX",
                    "domain": "energy"
                }
            }
        }))

        payload = self.connector.read({"profile": "measurements"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "measurements")
        self.assertEqual(len(payload["data"]["records"]), 2)

    def test_read_returns_partial_when_one_reference_fails(self):
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "model_path": str(self.model_path)}))

        payload = self.connector.read({
            "object_references": [
                "RELAY_ALD0/MMXU1.TotW.mag.f",
                "RELAY_ALD0/MMXU1.Unknown.mag.f"
            ],
            "fc": "MX"
        })

        self.assertEqual(payload["status"], "partial")
        validate_payload(payload)
        self.assertEqual(payload["error"]["code"], "partial_read")
        self.assertEqual(len(payload["data"]["records"]), 1)

    def test_read_reconnects_after_transient_failure(self):
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "model_path": str(self.model_path), "max_retries": 0}))
        first = FakeBridge.instances[0]
        first.read_failures[("RELAY_ALD0/MMXU1.TotW.mag.f", "MX")] = [TransientConnectionError("connection lost")]

        payload = self.connector.read({"object_reference": "RELAY_ALD0/MMXU1.TotW.mag.f", "fc": "MX"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 12.5)
        self.assertEqual(len(FakeBridge.instances), 2)
        self.assertTrue(first.closed)

    def test_discover_returns_model_and_live_preview(self):
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "model_path": str(self.model_path)}))

        items = self.connector.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertEqual(items[0]["type"], "notes")
        self.assertTrue(any(item.get("type") == "session_semantics" for item in items))
        self.assertTrue(any(item.get("type") == "model_summary" for item in items))
        self.assertEqual(items[-1]["type"], "browse_preview")
        self.assertTrue(any(item.get("type") == "preflight_summary" for item in items))
        self.assertTrue(any(item.get("type") == "datasets" for item in items))


if __name__ == "__main__":
    unittest.main()
