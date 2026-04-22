#!/usr/bin/env python3
from runtime.config import RuntimeSettings
from runtime.services.deployment_profile_service import DeploymentProfileService
from runtime.services.remote_host_readiness_service import RemoteHostReadinessService
from runtime.services.remote_install_summary_service import RemoteInstallSummaryService
from runtime.services.runtime_mode_service import RuntimeModeService


if __name__ == '__main__':
    settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01')
    profiles = DeploymentProfileService().list_profiles()
    readiness = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings)).run().to_dict()
    summary = RemoteInstallSummaryService().build(profiles, readiness)
    print(summary)
