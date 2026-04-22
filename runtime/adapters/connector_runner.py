class ConnectorRunner:
    """Base adapter for running a connector through the runtime layer."""

    OPERATION_CANDIDATES = {
        'read': ['read'],
        'test': ['test'],
        'discover': ['discover'],
        'connect': ['connect'],
        'preflight': ['connect', 'test'],
    }

    def describe(self):
        return {
            'supported_operations': sorted(self.OPERATION_CANDIDATES.keys()),
            'operation_candidates': self.OPERATION_CANDIDATES,
        }

    def _resolve_method(self, connector, operation: str):
        candidates = self.OPERATION_CANDIDATES.get(operation)
        if not candidates:
            raise ValueError(f'unsupported runtime operation: {operation}')
        for method_name in candidates:
            method = getattr(connector, method_name, None)
            if method is not None:
                return method, method_name
        raise AttributeError(f'connector does not implement any method for operation: {operation}')

    def _invoke(self, method, method_name: str, query: dict):
        if method_name == 'connect':
            return method()
        try:
            return method(query or {})
        except TypeError:
            return method()

    def run(self, connector, operation: str, query: dict):
        method, method_name = self._resolve_method(connector, operation)
        return self._invoke(method, method_name, query)
