"""Read-only connectors to the utility's systems of record.

Hard boundary (criterion 7): the agent can never write to GIS or CMMS. These
classes expose lookups only; every write-style method raises ReadOnlyViolation,
returned records are copies, and the underlying data is held in immutable
structures. tests/test_boundaries.py proves it.
"""


class ReadOnlyViolation(PermissionError):
    """Raised on any attempt to write to a system of record."""


class _ReadOnly:
    def _deny(self, *args, **kwargs):
        raise ReadOnlyViolation(f"{type(self).__name__} is read-only; writes to the system of record are not allowed")

    write = update = insert = delete = save = upsert = _deny

    def __setattr__(self, name, value):
        if getattr(self, "_sealed", False):
            raise ReadOnlyViolation(f"{type(self).__name__} is read-only")
        object.__setattr__(self, name, value)
