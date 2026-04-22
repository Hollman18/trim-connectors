#!/usr/bin/env python3
from runtime.config import RuntimeSettings
from runtime.services.remote_bootstrap_service import RemoteBootstrapService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService


if __name__ == '__main__':
    settings = RuntimeSettings(runtime_mode='edge')
    service = RemoteBootstrapService(
        settings=settings,
        mode_service=RuntimeModeService(settings=settings),
        profile_service=RuntimeProfileService(settings=settings),
    )
    print(service.prepare())
