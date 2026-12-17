from contextlib import contextmanager

from django.db import DatabaseError, connection

from config.operational_logging import event


@contextmanager
def exclusive_execution(namespace, identifier):
    """Hold a session lock across the command's individually committed units."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", [namespace, identifier])
        acquired = cursor.fetchone()[0]
    owner = connection.connection
    try:
        yield acquired
    finally:
        if acquired and connection.connection is owner:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [namespace, identifier])
            except DatabaseError:
                connection.close()
                event("advisory_lock_release", outcome="connection_closed")
