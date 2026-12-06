import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool, QueuePool

from app.database_config import database_settings


def test_existing_vm_fields_remain_the_fallback_and_password_is_not_reparsed():
    url, options = database_settings(
        {
            "DB_HOST": "10.10.1.2",
            "DB_NAME": "appdb",
            "DB_USER": "appuser",
            "DB_PASSWORD": "special@:/password",
        }
    )
    assert (url.host, url.port, url.database, url.username, url.password) == (
        "10.10.1.2",
        5432,
        "appdb",
        "appuser",
        "special@:/password",
    )
    assert "sslmode" not in url.query
    engine = create_engine(url, **options)
    assert isinstance(engine.pool, QueuePool)
    assert options["connect_args"]["connect_timeout"] == 10
    engine.dispose()


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg2"])
def test_secret_url_takes_precedence_and_transaction_pool_avoids_local_queue(scheme):
    url, options = database_settings(
        {
            "DATABASE_URL": f"{scheme}://app.project:p%40ss%3Aword@pooler.example.invalid:6543/postgres",
            "DB_HOST": "10.10.1.2",
            "DB_PASSWORD": "old",
            "DB_POOL_MODE": "transaction",
            "DB_POOL_SIZE": "5",
            "DB_MAX_OVERFLOW": "10",
        }
    )
    assert url.drivername == "postgresql+psycopg2"
    assert url.host == "pooler.example.invalid" and url.database == "postgres"
    assert url.password == "p@ss:word" and url.query["sslmode"] == "require"
    assert "pool_size" not in options and "max_overflow" not in options
    engine = create_engine(url, **options)
    assert isinstance(engine.pool, NullPool)
    engine.dispose()


def test_ssl_and_timeout_can_be_configured_without_losing_other_url_options():
    url, options = database_settings(
        {
            "DATABASE_URL": "postgresql://app:fake@db.example.invalid/postgres?sslmode=verify-full&sslrootcert=/ca.pem&connect_timeout=8",
            "DB_CONNECT_TIMEOUT": "12",
            "DB_POOL_MODE": "queue",
            "DB_POOL_SIZE": "2",
            "DB_MAX_OVERFLOW": "0",
        }
    )
    assert (
        url.query["sslmode"] == "verify-full" and url.query["sslrootcert"] == "/ca.pem"
    )
    assert options["connect_args"]["connect_timeout"] == 12
    assert options["pool_size"] == 2 and options["max_overflow"] == 0


@pytest.mark.parametrize(
    "values, message",
    [
        (
            {"DATABASE_URL": "postgresql://user:do-not-print@host:not-a-port/db"},
            "DATABASE_URL inválida",
        ),
        ({"DATABASE_URL": "sqlite:///do-not-print"}, "PostgreSQL"),
        ({"DB_POOL_MODE": "invalid"}, "DB_POOL_MODE"),
        ({"DB_SSLMODE": "invalid"}, "DB_SSLMODE"),
        ({"DB_CONNECT_TIMEOUT": "0"}, "DB_CONNECT_TIMEOUT"),
        ({"DB_POOL_SIZE": "0"}, "DB_POOL_SIZE"),
        ({"DB_MAX_OVERFLOW": "-1"}, "DB_MAX_OVERFLOW"),
    ],
)
def test_invalid_settings_fail_without_printing_credentials(values, message):
    with pytest.raises(ValueError, match=message) as error:
        database_settings(values)
    assert "do-not-print" not in str(error.value)
