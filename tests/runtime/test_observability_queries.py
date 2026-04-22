import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.models.request import ExecutionRequest
from runtime.services.execution_dispatcher import ExecutionDispatcher


class RuntimeObservabilityTests(unittest.TestCase):
    def test_run_summary_and_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            dispatcher = ExecutionDispatcher(settings=settings)
            request = ExecutionRequest(connector_id='rest_api', operation='read', tenant_id='t1', actor_id='alice')
            result = dispatcher.execute(request)
            run_id = result.metadata['runtime']['run_id']
            summary = dispatcher.observability.summarize_run(run_id)
            self.assertEqual(summary['run_id'], run_id)
            self.assertGreaterEqual(summary['event_count'], 1)
