import unittest

from core.schema import COMMON_SCHEMA_EXAMPLE, validate_payload


class TestSchema(unittest.TestCase):
    def test_validate_valid_payload(self):
        payload = dict(COMMON_SCHEMA_EXAMPLE)
        validate_payload(payload)

    def test_missing_top_level_key(self):
        payload = dict(COMMON_SCHEMA_EXAMPLE)
        del payload['status']
        with self.assertRaises(ValueError):
            validate_payload(payload)

    def test_invalid_domain(self):
        payload = dict(COMMON_SCHEMA_EXAMPLE)
        payload['data'] = dict(payload['data'])
        payload['data']['domain'] = 'invalid'
        with self.assertRaises(ValueError):
            validate_payload(payload)

    def test_invalid_records_type(self):
        payload = dict(COMMON_SCHEMA_EXAMPLE)
        payload['data'] = dict(payload['data'])
        payload['data']['records'] = {}
        with self.assertRaises(ValueError):
            validate_payload(payload)


if __name__ == '__main__':
    unittest.main()
