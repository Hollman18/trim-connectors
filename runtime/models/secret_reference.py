from dataclasses import dataclass


@dataclass
class SecretReference:
    name: str
    ref: str
    kind: str

    def to_dict(self):
        return {
            'name': self.name,
            'ref': self.ref,
            'kind': self.kind,
        }
