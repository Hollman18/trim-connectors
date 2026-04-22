import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.storage.evidence_store import EvidenceStore


class RuntimeEvidenceLifecycleTests(unittest.TestCase):
    def test_evidence_extra_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            store = EvidenceStore(settings=settings)
            record = store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'operation': 'read', 'run_id': 1, 'outcome': 'success', 'environment': 'lab', 'promotion_hint': 'candidate', 'summary': 'ok'})
            self.assertEqual(record['environment'], 'lab')
            self.assertEqual(record['promotion_hint'], 'candidate')
            self.assertEqual(record['summary'], 'ok')
