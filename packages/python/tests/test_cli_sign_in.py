"""An agent with `lizard login` done should not need a second key for the SDK."""
import json

import pytest

from lizard.config import ConnectionConfig


@pytest.fixture
def sign_in(tmp_path, monkeypatch):
    monkeypatch.delenv("LIZARD_API_KEY", raising=False)
    monkeypatch.setenv("LIZARD_HOME", str(tmp_path))
    (tmp_path / ".lizard").mkdir()

    def write(token=None):
        body = {"credentials": {"accessToken": token, "userId": "u", "username": "n"}} if token else {}
        (tmp_path / ".lizard" / "config.json").write_text(json.dumps(body))

    return write


def test_cli_session_is_sent_as_bearer(sign_in):
    sign_in("eyJhbGciOi.session.token")
    headers = ConnectionConfig().headers
    assert headers["Authorization"] == "Bearer eyJhbGciOi.session.token"
    assert "X-API-Key" not in headers


def test_cli_api_key_goes_in_x_api_key(sign_in):
    sign_in("liz_from_cli")
    assert ConnectionConfig().headers["X-API-Key"] == "liz_from_cli"


def test_env_and_passed_keys_win(sign_in, monkeypatch):
    sign_in("eyJhbGciOi.session.token")
    monkeypatch.setenv("LIZARD_API_KEY", "liz_env")
    assert ConnectionConfig().headers["X-API-Key"] == "liz_env"
    assert ConnectionConfig(api_key="passed").headers["X-API-Key"] == "passed"


def test_no_sign_in_names_lizard_login(sign_in):
    sign_in()
    with pytest.raises(ValueError, match="lizard login"):
        ConnectionConfig()
