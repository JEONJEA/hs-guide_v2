from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from hsu_guide.api.app import create_app
from hsu_guide.api.errors import ApiError
from hsu_guide.config.settings import Settings
from hsu_guide.infrastructure.db import Database


class SpyDatabase:
    def __init__(self, *, fail_validation=False):
        self.events = []
        self.fail_validation = fail_validation

    def open(self, *, validate=True):
        self.events.append(("open", validate))

    def validate(self):
        self.events.append("validate")
        if self.fail_validation:
            raise ApiError(503, "DATABASE_UNAVAILABLE", "Invalid schema")

    def close(self):
        self.events.append("close")


@pytest.mark.parametrize("validate_on_start", [True, False])
def test_startup_validation_option_only_controls_validation(validate_on_start):
    db = SpyDatabase()
    app = create_app(Settings(db_validate_on_start=validate_on_start), SimpleNamespace(db=db))
    with TestClient(app):
        assert db.events == [("open", False)] + (["validate"] if validate_on_start else [])
    assert db.events[-1] == "close"


def test_schema_validation_failure_closes_pool_during_startup():
    db = SpyDatabase(fail_validation=True)
    with pytest.raises(ApiError, match="Invalid schema"):
        with TestClient(create_app(Settings(), SimpleNamespace(db=db))):
            pytest.fail("App must not start with an invalid schema")
    assert db.events == [("open", False), "validate", "close"]


def test_database_open_closes_pool_if_default_schema_validation_fails(monkeypatch):
    db = Database(Settings())
    events = []
    monkeypatch.setattr(db.pool, "open", lambda **kwargs: events.append("open"))
    monkeypatch.setattr(db.pool, "close", lambda: events.append("close"))

    def fail():
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Invalid schema")

    monkeypatch.setattr(db, "validate", fail)
    with pytest.raises(ApiError, match="Invalid schema"):
        db.open()
    assert events == ["open", "close"]
