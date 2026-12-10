import os
import sqlite3

from pathlib import Path
from contextlib import contextmanager


BASE_DIR = Path(__file__).resolve().parent

DB_PATH = Path(
    os.environ.get(
        "NETWORKS_DB_PATH",
        str(BASE_DIR / "messaging.db")
    )
)

SCHEMA_PATH = BASE_DIR / "schema.sql"


def get_connection():

    conn = sqlite3.connect(
        str(DB_PATH),
        timeout=5
    )

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


@contextmanager
def database_connection():

    conn = get_connection()

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def init_db():

    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with database_connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL")

        schema = SCHEMA_PATH.read_text(
            encoding="utf-8"
        )

        conn.executescript(schema)

    print(f"Database initialized: {DB_PATH}")


if __name__ == "__main__":
    init_db()