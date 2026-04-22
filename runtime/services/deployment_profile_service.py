from __future__ import annotations


class DeploymentProfileService:
    def list_profiles(self):
        return [
            {
                'profile': 'local-default',
                'mode': 'local',
                'install_type': 'developer',
            },
            {
                'profile': 'edge-node',
                'mode': 'edge',
                'install_type': 'remote-node',
            },
            {
                'profile': 'integrated-runtime',
                'mode': 'integrated',
                'install_type': 'platform-sidecar',
            },
        ]
