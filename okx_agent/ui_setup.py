"""Creates the private login file for FreqUI once. Git ignores it (*.local.json)."""

import json
import secrets
import sys

from okx_agent.safety import DEFAULT_CONFIG


UI_CONFIG = DEFAULT_CONFIG.parent / "ui.local.json"


def main() -> int:
    login = {
        "api_server": {
            "enabled": True,
            "listen_ip_address": "127.0.0.1",
            "listen_port": 8080,
            "verbosity": "error",
            "enable_openapi": False,
            "CORS_origins": [],
            "username": "local",
            "password": secrets.token_urlsafe(18),
            "jwt_secret_key": secrets.token_hex(32),
            "ws_token": secrets.token_urlsafe(24),
        }
    }
    try:
        with UI_CONFIG.open("x", encoding="utf-8") as file:
            json.dump(login, file, indent=4)
    except FileExistsError:
        return 0
    print(f"Created a new login. The username and password are in {UI_CONFIG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
