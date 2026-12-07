"""PostgreSQL connection settings shared by VM and managed database deployments."""

import os

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool


def _integer(env, name, default, minimum=0):
    try:
        value = int(env.get(name) or default)
    except (ValueError, TypeError):
        raise ValueError(f"{name} deve ser um número inteiro.") from None
    if value < minimum:
        raise ValueError(f"{name} deve ser maior ou igual a {minimum}.")
    return value


def database_settings(env=None):
    env = os.environ if env is None else env
    raw_url = (env.get("DATABASE_URL") or "").strip()
    if raw_url:
        try:
            url = make_url(raw_url)
        except (ArgumentError, ValueError):
            # Never include the URL (and its credentials) in a startup error.
            raise ValueError("DATABASE_URL inválida.") from None
        if url.drivername not in ("postgres", "postgresql", "postgresql+psycopg2"):
            raise ValueError("DATABASE_URL deve usar PostgreSQL com psycopg2.")
        url = url.set(drivername="postgresql+psycopg2")
    else:
        url = URL.create(
            drivername="postgresql+psycopg2",
            username=env.get("DB_USER"),
            password=env.get("DB_PASSWORD", ""),
            host=env.get("DB_HOST"),
            port=_integer(env, "DB_PORT", 5432, 1),
            database=env.get("DB_NAME"),
        )

    sslmode = (
        env.get("DB_SSLMODE")
        or url.query.get("sslmode")
        or ("require" if raw_url else None)
    )
    if sslmode:
        if sslmode not in (
            "disable",
            "allow",
            "prefer",
            "require",
            "verify-ca",
            "verify-full",
        ):
            raise ValueError("DB_SSLMODE inválido.")
        url = url.update_query_dict({"sslmode": sslmode})

    options = {
        "pool_pre_ping": True,
        "connect_args": {
            "connect_timeout": _integer(
                env, "DB_CONNECT_TIMEOUT", url.query.get("connect_timeout", 10), 1
            )
        },
    }
    mode = (env.get("DB_POOL_MODE") or "queue").strip().lower()
    if mode == "transaction":
        options["poolclass"] = NullPool
    elif mode == "queue":
        options.update(
            {
                "pool_size": _integer(env, "DB_POOL_SIZE", 5, 1),
                "max_overflow": _integer(env, "DB_MAX_OVERFLOW", 10),
                "pool_timeout": _integer(env, "DB_POOL_TIMEOUT", 30, 1),
            }
        )
    else:
        raise ValueError("DB_POOL_MODE deve ser queue ou transaction.")
    return url, options
