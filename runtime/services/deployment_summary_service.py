from __future__ import annotations


class DeploymentSummaryService:
    def summarize(self, profiles: list[dict], post_install: dict):
        return {
            'profile_count': len(profiles),
            'profile_names': [item['profile'] for item in profiles],
            'post_install_status': post_install.get('status'),
            'checks_passed': [key for key, value in post_install.get('checks', {}).items() if value],
            'checks_failed': [key for key, value in post_install.get('checks', {}).items() if not value],
        }
