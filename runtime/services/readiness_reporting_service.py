from __future__ import annotations


class ReadinessReportingService:
    def summarize(self, results: list[dict]):
        by_status = {}
        by_family = {}
        evidence_ids = []
        for item in results:
            by_status[item['status']] = by_status.get(item['status'], 0) + 1
            family = item.get('preflight', {}).get('checks', {}).get('family', 'unknown')
            by_family[family] = by_family.get(family, 0) + 1
            if item.get('evidence_id') is not None:
                evidence_ids.append(item['evidence_id'])
        return {
            'count': len(results),
            'by_status': by_status,
            'by_family': by_family,
            'connectors': [item['connector_id'] for item in results],
            'evidence_ids': evidence_ids,
        }
