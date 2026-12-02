"""Coordinate institutional identifier creation across profile types."""

from hashlib import blake2b

from django.db import connections

from apps.core.db.locking import LockingError


def lock_institutional_identifier(
    identifier: str,
    *,
    using: str = "default",
) -> None:
    """
    Serialize creation attempts for the same institutional identifier.

    Student and Staff identifiers are stored in separate database
    tables, so neither table's unique constraint can protect the
    shared institutional identifier namespace by itself.

    PostgreSQL transaction-level advisory locks also work when the
    identity does not exist yet. The lock is released automatically
    when the surrounding transaction finishes.
    """

    connection = connections[using]

    if not connection.in_atomic_block:
        raise LockingError(
            "Institutional identifier locks require an active transaction."
        )

    if connection.vendor != "postgresql":
        raise LockingError(
            "Institutional identifier locking requires PostgreSQL."
        )

    # Use a stable, namespaced 64-bit key. Python's built-in hash()
    # must not be used because it can differ between processes.
    key = int.from_bytes(
        blake2b(
            identifier.strip().encode("utf-8"),
            digest_size=8,
            person=b"dms.identity",
        ).digest(),
        byteorder="big",
        signed=True,
    )

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            [key],
        )