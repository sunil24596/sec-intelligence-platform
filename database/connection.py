"""
database/connection.py
----------------------
MySQL connection manager using a connection pool.
All database operations go through the DatabaseManager class.

Usage:
    from database.connection import DatabaseManager

    db = DatabaseManager()
    with db.get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM funds LIMIT 10")
        rows = cursor.fetchall()
"""

from contextlib import contextmanager
from typing import Generator

import mysql.connector
from mysql.connector import pooling, Error as MySQLError

from config.settings import DB_CONFIG
from utils.logger import logger


class DatabaseManager:
    """
    Manages a MySQL connection pool.
    Use as a singleton — import the instance `db` at bottom of this file.
    """

    _pool: pooling.MySQLConnectionPool = None

    def __init__(self, pool_size: int = 5):
        self._pool_size = pool_size
        self._initialize_pool()

    def _initialize_pool(self):
        """Create the connection pool. Called once at startup."""
        try:
            self._pool = mysql.connector.pooling.MySQLConnectionPool(
                pool_name="sec_pool",
                pool_size=self._pool_size,
                pool_reset_session=True,
                **DB_CONFIG
            )
            logger.info(
                "MySQL connection pool created — host: {}, db: {}",
                DB_CONFIG["host"], DB_CONFIG["database"]
            )
        except MySQLError as e:
            logger.error("Failed to create connection pool: {}", e)
            raise

    @contextmanager
    def get_connection(self) -> Generator:
        """
        Context manager that yields a connection from the pool.
        Auto-commits on success, rolls back on error, always returns
        the connection to the pool.

        Usage:
            with db.get_connection() as conn:
                cursor = conn.cursor(dictionary=True)
                cursor.execute(...)
        """
        conn = None
        try:
            conn = self._pool.get_connection()
            yield conn
            conn.commit()
        except MySQLError as e:
            if conn:
                conn.rollback()
            logger.error("Database error: {}", e)
            raise
        finally:
            if conn and conn.is_connected():
                conn.close()

    def execute_query(self, query: str, params: tuple = None) -> list[dict]:
        """
        Run a SELECT query and return results as list of dicts.

        Args:
            query:  SQL SELECT statement
            params: Tuple of bind parameters (prevents SQL injection)

        Returns:
            List of row dicts, e.g. [{"fund_name": "Berkshire", "cik": "1067983"}]
        """
        with self.get_connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(query, params or ())
            return cursor.fetchall()

    def execute_write(self, query: str, params: tuple = None) -> int:
        """
        Run INSERT/UPDATE/DELETE and return the affected row count.

        Args:
            query:  SQL DML statement
            params: Tuple of bind parameters

        Returns:
            Number of rows affected
        """
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params or ())
            return cursor.rowcount

    def execute_many(self, query: str, data: list[tuple]) -> int:
        """
        Bulk insert/update using executemany (much faster than looping).

        Args:
            query: SQL with %s placeholders
            data:  List of tuples

        Returns:
            Number of rows affected
        """
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.executemany(query, data)
            return cursor.rowcount

    def test_connection(self) -> bool:
        """Quick health check — returns True if DB is reachable."""
        try:
            result = self.execute_query("SELECT 1 AS ok")
            return result[0]["ok"] == 1
        except Exception as e:
            logger.error("Connection test failed: {}", e)
            return False


# ─── Singleton instance ────────────────────────────────────────────────────────
# Import this in other modules:  from database.connection import db
db = DatabaseManager()
