import json
import os
from pathlib import Path

DEFAULT_API_URL = "https://lizard.build"
DEFAULT_SANDBOX_TIMEOUT_MS = 5 * 60 * 1000  # 5 minutes
DEFAULT_SANDBOX_REGION = "us-east-1"


# How long any single HTTP call to the API may take, in seconds.
#
# httpx defaults to 5s, which is shorter than a sandbox create that waits for a
# volume to bind (up to 20s server-side). The call timed out client-side while the
# server went on to succeed, so the caller got an error AND an orphaned sandbox
# whose id they never learned. 60s is comfortably above every server-side wait.
HTTP_TIMEOUT_S = 60


def cli_token() -> str | None:
    """The token `lizard login` saved (~/.lizard/config.json, or $LIZARD_HOME/.lizard).

    Used when no key is passed and LIZARD_API_KEY is unset. Coding agents often have
    the CLI signed in already; before this, the SDK still asked them for a separate
    API key and one stopped there (11 Dec 2026).
    """
    home = os.environ.get("LIZARD_HOME")
    path = (Path(home) if home else Path.home()) / ".lizard" / "config.json"
    try:
        token = (json.loads(path.read_text()).get("credentials") or {}).get("accessToken")
    except (OSError, ValueError, AttributeError):
        return None
    return token if isinstance(token, str) and token else None


class ConnectionConfig:
    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        timeout_ms: int | None = None,
    ):
        given = api_key or os.environ.get("LIZARD_API_KEY", "")
        cli = None if given else cli_token()
        self.api_key = given or cli or ""
        # A CLI sign-in is a session token unless it is a liz_ key.
        self.from_cli = bool(cli)
        self.api_url = api_url or os.environ.get("LIZARD_API_URL", DEFAULT_API_URL)
        self.timeout_ms = timeout_ms if timeout_ms is not None else DEFAULT_SANDBOX_TIMEOUT_MS

        if not self.api_key:
            raise ValueError(
                "Lizard API key is required. Set LIZARD_API_KEY, pass api_key, or sign in with `lizard login`."
            )

    @property
    def auth_headers(self) -> dict[str, str]:
        """An API key goes in X-API-Key; the platform reads a session token only from Bearer."""
        if self.from_cli and not self.api_key.startswith("liz_"):
            return {"Authorization": f"Bearer {self.api_key}"}
        return {"X-API-Key": self.api_key}

    @property
    def headers(self) -> dict[str, str]:
        return {
            **self.auth_headers,
            "Content-Type": "application/json",
        }


def path_segment(value: object) -> str:
    """Percent-encode one path segment (an id interpolated into an API path), ``/`` included."""
    from urllib.parse import quote

    return quote(str(value), safe="")
