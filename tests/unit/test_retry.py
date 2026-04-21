import unittest

from core.errors import ConfigError, TransientConnectionError
from core.retry import RetryPolicy, is_transient_exception, run_with_retry


class TestRetry(unittest.TestCase):
    def test_transient_connector_error_is_transient(self):
        self.assertTrue(is_transient_exception(TransientConnectionError('temp')))

    def test_config_error_is_not_transient(self):
        self.assertFalse(is_transient_exception(ConfigError('bad config')))

    def test_retry_succeeds_after_transient_failure(self):
        state = {'calls': 0}

        def fn():
            state['calls'] += 1
            if state['calls'] < 2:
                raise TransientConnectionError('temporary')
            return 'ok'

        result, meta = run_with_retry(fn, policy=RetryPolicy(max_retries=3, base_delay_seconds=0.0, max_delay_seconds=0.0))
        self.assertEqual(result, 'ok')
        self.assertEqual(state['calls'], 2)
        self.assertTrue(meta['retried'])

    def test_no_retry_on_permanent_error(self):
        state = {'calls': 0}

        def fn():
            state['calls'] += 1
            raise ConfigError('bad config')

        with self.assertRaises(ConfigError):
            run_with_retry(fn, policy=RetryPolicy(max_retries=3, base_delay_seconds=0.0, max_delay_seconds=0.0))
        self.assertEqual(state['calls'], 1)


if __name__ == '__main__':
    unittest.main()
