"""Errors reported to the user without a traceback."""


class SyncError(Exception):
    """The sync cannot continue safely."""
