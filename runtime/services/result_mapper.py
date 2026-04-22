from runtime.models.result import ExecutionResult


class ResultMapper:
    """Maps raw connector outputs to runtime result envelopes."""

    def map_result(self, result):
        if isinstance(result, ExecutionResult):
            return result
        if isinstance(result, list):
            return ExecutionResult(status='ok', records=result, metadata={'mapped_from': 'list'})
        if isinstance(result, tuple):
            return ExecutionResult(status='ok', records=list(result), metadata={'mapped_from': 'tuple'})
        if isinstance(result, dict):
            records = result.get('records')
            if records is None and isinstance(result.get('data'), list):
                records = result.get('data')
            if records is None and isinstance(result.get('items'), list):
                records = result.get('items')
            if records is None:
                records = []
            return ExecutionResult(
                status=result.get('status', 'unknown'),
                records=records,
                metadata=result.get('metadata', {}),
                errors=result.get('errors', []),
            )
        if isinstance(result, bool):
            return ExecutionResult(status='ok' if result else 'error', metadata={'mapped_from': 'bool', 'value': result})
        if isinstance(result, str):
            return ExecutionResult(status='ok', metadata={'mapped_from': 'str', 'value': result})
        return ExecutionResult(status='unknown', metadata={'raw_type': type(result).__name__})
