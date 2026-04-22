#!/usr/bin/env python3
from runtime.services.deployment_profile_service import DeploymentProfileService


if __name__ == '__main__':
    for profile in DeploymentProfileService().list_profiles():
        print(f"{profile['profile']}|{profile['mode']}|{profile['install_type']}")
