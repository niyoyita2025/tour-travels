"""
Database routing used only while copying the site into a new database (manage.py copy_database_to).

Some older migrations move data with `Model.objects...` without naming a database, which always means the
default one. While the new database's tables are being built, `send_everything_to(alias)` makes those queries
go to the new database instead, so the database in use is never touched. Outside that block, routing is off.
"""

import threading
from contextlib import contextmanager

_state = threading.local()


@contextmanager
def send_everything_to(alias):
    previous = getattr(_state, 'alias', None)
    _state.alias = alias
    try:
        yield
    finally:
        _state.alias = previous


class CopyRouter:
    def _forced(self):
        return getattr(_state, 'alias', None)

    def db_for_read(self, model, **hints):
        return self._forced()

    def db_for_write(self, model, **hints):
        return self._forced()

    def allow_relation(self, obj1, obj2, **hints):
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        return None
