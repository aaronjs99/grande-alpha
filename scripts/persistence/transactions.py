"""One serialized connection with nested savepoints."""

from contextlib import contextmanager


class Transactions:
    def __init__(self, connection, lock):
        self.connection = connection
        self.lock = lock
        self._depth = 0

    @contextmanager
    def transaction(self):
        with self.lock:
            depth = self._depth
            savepoint = f"repository_{depth}"
            self.connection.execute("BEGIN IMMEDIATE" if depth == 0 else f"SAVEPOINT {savepoint}")
            self._depth += 1
            try:
                yield self.connection
                self.connection.execute("COMMIT" if depth == 0 else f"RELEASE SAVEPOINT {savepoint}")
            except BaseException:
                if depth == 0:
                    self.connection.rollback()
                else:
                    self.connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                raise
            finally:
                self._depth -= 1
