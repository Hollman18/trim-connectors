import unittest
from pathlib import Path


class TestDocsCoverage(unittest.TestCase):
    def test_manifests_and_docs_match(self):
        manifests = {p.stem for p in Path('/root/trim-connectors/manifests').glob('*.json')}
        docs = {
            p.stem
            for p in Path('/root/trim-connectors/docs/connectors').glob('*.md')
            if not p.stem.endswith('-hardening-notes')
        }
        self.assertEqual(manifests, docs)


if __name__ == '__main__':
    unittest.main()
