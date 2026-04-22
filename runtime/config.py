from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class RuntimeSettings:
    base_dir: Path = Path('runtime_data')
    tenants_dir_name: str = 'tenants'
    auth_tokens_filename: str = 'auth_tokens.json'
    auth_policy_filename: str = 'auth_policy.json'
    runs_filename: str = 'runs.json'
    evidence_filename: str = 'evidence.json'
    state_filename: str = 'state.json'
    http_host: str = '127.0.0.1'
    http_port: int = 8787
    runtime_mode: str = 'local'
    node_id: str = 'local-node'
    default_tenant_id: str | None = None
    site_id: str | None = None

    @property
    def tenants_dir(self) -> Path:
        return self.base_dir / self.tenants_dir_name

    @property
    def auth_tokens_path(self) -> Path:
        return self.base_dir / self.auth_tokens_filename

    @property
    def auth_policy_path(self) -> Path:
        return self.base_dir / self.auth_policy_filename

    @property
    def runs_path(self) -> Path:
        return self.base_dir / self.runs_filename

    @property
    def evidence_path(self) -> Path:
        return self.base_dir / self.evidence_filename

    @property
    def state_path(self) -> Path:
        return self.base_dir / self.state_filename

    def describe(self) -> dict:
        return {
            'base_dir': str(self.base_dir),
            'tenants_dir': str(self.tenants_dir),
            'auth_tokens_path': str(self.auth_tokens_path),
            'auth_policy_path': str(self.auth_policy_path),
            'runs_path': str(self.runs_path),
            'evidence_path': str(self.evidence_path),
            'state_path': str(self.state_path),
            'http_host': self.http_host,
            'http_port': self.http_port,
            'runtime_mode': self.runtime_mode,
            'node_id': self.node_id,
            'default_tenant_id': self.default_tenant_id,
            'site_id': self.site_id,
        }
