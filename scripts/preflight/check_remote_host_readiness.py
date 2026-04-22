#!/usr/bin/env python3
from runtime.config import RuntimeSettings
from runtime.services.remote_host_readiness_service import RemoteHostReadinessService
from runtime.services.runtime_mode_service import RuntimeModeService


if __name__ == '__main__':
    settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01')
    service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
    print(service.run().to_dict())
