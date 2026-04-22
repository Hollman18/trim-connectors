from __future__ import annotations

from runtime.models.secret_reference import SecretReference


class RemoteSecretPostureService:
    def build(self):
        return [
            SecretReference(name='auth_token', ref='secret://runtime/auth_token', kind='token').to_dict(),
            SecretReference(name='api_key', ref='secret://runtime/api_key', kind='api_key').to_dict(),
            SecretReference(name='certificate_ref', ref='secret://runtime/certificate_ref', kind='certificate').to_dict(),
        ]

    def summarize(self):
        items = self.build()
        return {
            'count': len(items),
            'names': [item['name'] for item in items],
            'kinds': sorted({item['kind'] for item in items}),
        }
