import pytest
import requests

import google_auth


class Answer:
    def __init__(self, status_code):
        self.status_code = status_code


def test_revoke_token_sends_token_and_reports_success(monkeypatch):
    sent = {}

    def fake_post(url, **kwargs):
        sent["url"] = url
        sent["params"] = kwargs["params"]
        return Answer(200)

    monkeypatch.setattr(google_auth.requests, "post", fake_post)

    assert google_auth.revoke_token("refresh-token") is True
    assert sent["url"] == "https://oauth2.googleapis.com/revoke"
    assert sent["params"] == {"token": "refresh-token"}


@pytest.mark.parametrize("status", [400, 401, 500])
def test_revoke_token_reports_rejection(monkeypatch, status):
    monkeypatch.setattr(google_auth.requests, "post", lambda url, **kw: Answer(status))

    assert google_auth.revoke_token("refresh-token") is False


def test_revoke_token_survives_network_failure(monkeypatch):
    def broken(url, **kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(google_auth.requests, "post", broken)

    assert google_auth.revoke_token("refresh-token") is False
