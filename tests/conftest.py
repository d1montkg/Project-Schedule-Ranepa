import os

from cryptography.fernet import Fernet

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ.setdefault("ADMIN_ID", "1")

import pytest

import db
from tests.fakes import FakeCalendar


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "bot.db")
    db.init_db()


@pytest.fixture
def user_id():
    db.save_user(1, "login", "password", "refresh-token", "calendar-id")
    return 1


@pytest.fixture
def calendar():
    return FakeCalendar()
