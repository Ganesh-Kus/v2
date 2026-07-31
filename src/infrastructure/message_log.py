"""Compatibility exports for the canonical message-log implementation.

New code should import from ``infrastructure.message_bus.log`` or the
``domain.ports.message_log`` protocol.  This module remains temporarily so
older integrations do not get a second, incompatible persistence format.
"""

from infrastructure.message_bus.log import (
    InMemoryMessageLog,
    MessageLog,
    SQLiteMessageLog,
)

# Historical constructor name preserved for callers that used
# ``infrastructure.message_log.MessageLog(path)``.
MessageLog = SQLiteMessageLog

__all__ = ["InMemoryMessageLog", "MessageLog", "SQLiteMessageLog"]
