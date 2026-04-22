from __future__ import annotations


class RemoteOperationBoundaryService:
    ALLOWED_REMOTE = {'read', 'discover', 'test', 'preflight'}
    APPROVAL_REQUIRED = {'write', 'connect'}
    BLOCKED_REMOTE = {'delete', 'mutate', 'admin'}

    def evaluate(self, operation: str, mode: str):
        if mode not in {'edge', 'remote_managed'}:
            return {'status': 'not_remote_mode', 'operation': operation, 'mode': mode}
        if operation in self.ALLOWED_REMOTE:
            return {'status': 'allowed', 'operation': operation, 'mode': mode}
        if operation in self.APPROVAL_REQUIRED:
            return {'status': 'approval_required', 'operation': operation, 'mode': mode}
        return {'status': 'blocked', 'operation': operation, 'mode': mode}
