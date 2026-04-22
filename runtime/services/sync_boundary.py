class SyncBoundary:
    """Coordinates sync/async boundaries for future runtime execution."""

    def execute(self, fn, *args, **kwargs):
        return fn(*args, **kwargs)
