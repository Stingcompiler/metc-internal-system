"""Document numbers without gaps.

A number is taken inside the transaction that writes the document. The counter
row stays locked until that transaction ends, so two documents never share a
number, and a transaction that rolls back gives its number back.
"""

from django.db import connection

_TAKE_NEXT = """
INSERT INTO audit_documentcounter (document_type, scope, last_number)
VALUES (%s, %s, 1)
ON CONFLICT (document_type, scope)
DO UPDATE SET last_number = audit_documentcounter.last_number + 1
RETURNING last_number
"""


def next_number(document_type: str, scope: str = "") -> int:
    """The next number for this kind of document. Call it inside the writing transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("A document number must be taken inside the transaction that uses it.")
    with connection.cursor() as cursor:
        cursor.execute(_TAKE_NEXT, [document_type, scope])
        row = cursor.fetchone()
    assert row is not None  # noqa: S101 - the statement always returns the counter
    return int(row[0])
