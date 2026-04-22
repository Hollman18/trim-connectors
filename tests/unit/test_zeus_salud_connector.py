import json
import os
import tempfile
import unittest

from connectors.erp.zeus_salud.connector import ZeusSaludConnector
from core.schema import validate_payload


JSON_SAMPLE = {
    "transaccion": {
        "id": "trx-100",
        "numeroFactura": "FEV-9001"
    },
    "usuarios": [
        {
            "tipoDocumento": "CC",
            "numeroDocumento": "123",
            "servicios": {
                "consultas": [
                    {"codigo": "890201", "valor": 50000}
                ],
                "medicamentos": [
                    {"codigo": "MED-01", "valor": 10000}
                ]
            }
        }
    ]
}

XML_SAMPLE = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<RIPS>
  <Transaccion>
    <NumeroFactura>FEV-9002</NumeroFactura>
    <UUID>trx-xml-200</UUID>
  </Transaccion>
  <Usuarios>
    <Usuario>
      <TipoDocumento>CC</TipoDocumento>
      <NumeroDocumento>999</NumeroDocumento>
    </Usuario>
  </Usuarios>
  <Servicios>
    <Consulta>
      <Codigo>890202</Codigo>
    </Consulta>
    <Medicamento>
      <Codigo>MED-02</Codigo>
    </Medicamento>
  </Servicios>
</RIPS>
"""


class TestZeusSaludConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ZeusSaludConnector()

    def test_connect_dry_run(self):
        ok = self.connector.connect({"export_path": "/tmp/zeus_exports", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "siesa_zeus")

    def test_connect_rejects_missing_path(self):
        ok = self.connector.connect({})
        self.assertFalse(ok)

    def test_test_reads_json_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            export_file = os.path.join(tmp, "rips.json")
            with open(export_file, "w", encoding="utf-8") as handle:
                json.dump(JSON_SAMPLE, handle)

            self.assertTrue(self.connector.connect({"export_path": export_file}))
            payload = self.connector.test()

            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["data"]["records"][0]["invoice_number"], "FEV-9001")
            self.assertEqual(payload["data"]["records"][0]["users_count"], 1)
            self.assertEqual(payload["data"]["metadata"]["preflight"]["candidate_files"], 1)
            validate_payload(payload)

    def test_read_summary_from_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.json"), "w", encoding="utf-8") as handle:
                json.dump(JSON_SAMPLE, handle)
            with open(os.path.join(tmp, "b.xml"), "w", encoding="utf-8") as handle:
                handle.write(XML_SAMPLE)

            self.assertTrue(self.connector.connect({"export_path": tmp}))
            payload = self.connector.read({"mode": "summary"})

            self.assertEqual(payload["status"], "ok")
            self.assertEqual(len(payload["data"]["records"]), 2)
            self.assertEqual(payload["data"]["metadata"]["files_scanned"], 2)
            self.assertEqual(payload["data"]["metadata"]["files_matched"], 2)
            self.assertEqual(payload["data"]["metadata"]["request"]["mode"], "summary")
            validate_payload(payload)

    def test_read_full_includes_raw_when_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            export_file = os.path.join(tmp, "rips.json")
            with open(export_file, "w", encoding="utf-8") as handle:
                json.dump(JSON_SAMPLE, handle)

            self.assertTrue(self.connector.connect({"export_path": export_file}))
            payload = self.connector.read({"mode": "full", "include_raw": True})

            self.assertEqual(payload["status"], "ok")
            self.assertIn("raw", payload["data"]["records"][0])
            self.assertEqual(payload["data"]["records"][0]["services_count"], 2)
            validate_payload(payload)

    def test_read_filters_by_format_and_invoice(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.json"), "w", encoding="utf-8") as handle:
                json.dump(JSON_SAMPLE, handle)
            with open(os.path.join(tmp, "b.xml"), "w", encoding="utf-8") as handle:
                handle.write(XML_SAMPLE)

            self.assertTrue(self.connector.connect({"export_path": tmp}))
            payload = self.connector.read({
                "mode": "summary",
                "format": "json",
                "invoice_number": "FEV-9001",
            })

            self.assertEqual(payload["status"], "ok")
            self.assertEqual(len(payload["data"]["records"]), 1)
            self.assertEqual(payload["data"]["records"][0]["format"], "json")
            self.assertEqual(payload["data"]["metadata"]["files_scanned"], 2)
            self.assertEqual(payload["data"]["metadata"]["files_matched"], 1)
            validate_payload(payload)

    def test_read_dry_run_supports_env_path_and_string_bools(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["ZEUS_EXPORT_PATH"] = tmp
            try:
                self.assertTrue(self.connector.connect({
                    "export_path": "env:ZEUS_EXPORT_PATH",
                    "dry_run": "true",
                    "recursive": "false",
                }))
                payload = self.connector.read({
                    "dry_run": "true",
                    "include_raw": "false",
                    "contains_key": "usuarios",
                })
            finally:
                os.environ.pop("ZEUS_EXPORT_PATH", None)

            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
            self.assertEqual(payload["data"]["metadata"]["request"]["contains_key"], "usuarios")
            self.assertFalse(payload["data"]["metadata"]["request"]["include_raw"])
            validate_payload(payload)

    def test_discover_previews_detected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "rips.xml"), "w", encoding="utf-8") as handle:
                handle.write(XML_SAMPLE)

            self.assertTrue(self.connector.connect({"export_path": tmp}))
            items = self.connector.discover()

            self.assertEqual(items[0]["type"], "coverage")
            self.assertEqual(items[1]["type"], "configuration")
            self.assertEqual(items[2]["type"], "files")
            self.assertEqual(items[2]["count"], 1)
            self.assertEqual(items[2]["preview"][0]["invoice_number"], "FEV-9002")

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"mode": "summary"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")


if __name__ == "__main__":
    unittest.main()
