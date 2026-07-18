"""Per-office event bus for live operator surfaces.

See tasks/todo.md P6 for the design rationale. Single-process only;
P7 is the multi-worker variant via Postgres LISTEN/NOTIFY.
"""

from .office_bus import (
    OfficeEventBus,
    get_office_bus,
    tee_to_office_bus,
)

__all__ = ["OfficeEventBus", "get_office_bus", "tee_to_office_bus"]
