"""Postgres connection using the settings in .env (or real environment variables)."""

import os

import psycopg
from dotenv import load_dotenv

load_dotenv()


def connect(dbname: str | None = None, **kwargs) -> psycopg.Connection:
    """Connect to POSTGRES_DB, or to `dbname` if given (tests use a separate database)."""
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5433")),
        dbname=dbname or os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        **kwargs,
    )
