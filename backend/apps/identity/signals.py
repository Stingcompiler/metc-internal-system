"""Security events raised by identity.

Identity sits at the bottom of the application and does not know the audit
log. It announces what happened; the audit app listens and records it.
"""

from django.dispatch import Signal

# Sent with: user, action (stable code), summary (Arabic, for the audit reader).
security_event = Signal()
