from __future__ import annotations


class ReadinessGatingService:
    VALID_STATUSES = {
        'ready_local',
        'ready_with_dependencies',
        'blocked_by_dependency',
        'blocked_by_host',
        'blocked_by_config',
        'remote_pending',
        'real_validation_pending',
    }

    def classify(self, preflight_result: dict):
        status = preflight_result.get('status', 'blocked_by_config')
        if status not in self.VALID_STATUSES:
            return 'blocked_by_config'
        return status
