"""SQLite helpers that preserve transaction context semantics and always close handles."""
import sqlite3

class ClosingConnection(sqlite3.Connection):
    """sqlite3 connection whose context manager commits/rolls back and then closes."""
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()

def connect(*args, **kwargs):
    kwargs.setdefault('factory', ClosingConnection)
    return sqlite3.connect(*args, **kwargs)