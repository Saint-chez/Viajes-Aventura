from contextlib import contextmanager
import os
from typing import Iterator
import mysql.connector
from mysql.connector.connection import MySQLConnection


def get_connection() -> MySQLConnection:
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DATABASE", "viajes_aventura"),
        autocommit=False,
    )


@contextmanager
def transaction() -> Iterator[MySQLConnection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()