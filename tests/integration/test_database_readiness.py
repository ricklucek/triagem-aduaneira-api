from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from app import create_app
from app.extensions import db


class Config:
    TESTING = True
    SECRET_KEY = "readiness-test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


def test_readiness_checks_a_connection_and_reports_database_failure_safely():
    app = create_app(Config)
    client = app.test_client()
    assert client.get("/health/ready").status_code == 200
    with app.app_context():
        with patch.object(
            db.engine,
            "connect",
            side_effect=OperationalError(
                "SELECT 1", {}, Exception("secret-do-not-expose")
            ),
        ):
            response = client.get("/health/ready")
            assert response.status_code == 503
            assert response.get_json() == {"status": "unavailable"}
            assert "secret-do-not-expose" not in response.get_data(as_text=True)
            assert client.get("/health").get_json() == {"status": "ok"}
