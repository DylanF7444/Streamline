"""Let recurring presentation work yield to background database operations."""

from contextlib import contextmanager


@contextmanager
def try_database_access(controller):
    """Acquire in sync's lock order without ever waiting on the Qt event loop.

    Callers retry on their next timer tick, retaining pending work and collector
    timestamps. Keep the locks until the entire tick ends to avoid a check/use race.
    Interactive mutations retain their existing transactional behavior.
    """
    acquired = []
    try:
        for lock in (controller.metrics_repository.lock, controller.database.operation_lock):
            if not lock.acquire(blocking=False):
                yield False
                return
            acquired.append(lock)
        yield True
    finally:
        for lock in reversed(acquired):
            lock.release()
