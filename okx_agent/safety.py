"""Refuses any configuration that is not keyless OKX spot paper trading.

Checks what Freqtrade would really use: the file, the files it includes, and the
FREQTRADE__* environment variables, which silently override the file.
"""

import sys
from pathlib import Path
from typing import Any

from freqtrade.configuration.environment_vars import environment_vars_to_dict
from freqtrade.configuration.load_config import load_from_files
from freqtrade.misc import deep_merge_dicts


DEFAULT_CONFIG = Path(__file__).parent.parent / "user_data" / "config.json"
CREDENTIAL_KEYS = {
    "key", "apikey", "secret", "password", "passphrase", "uid", "login", "token",
    "accountid", "walletaddress", "privatekey", "twofa",
}  # fmt: skip


def effective_config(*paths: Path | str) -> dict[str, Any]:
    files = [str(path) for path in paths or (DEFAULT_CONFIG,)]
    return deep_merge_dicts(environment_vars_to_dict(), load_from_files(files))


def _credentials(node: Any, where: str) -> list[str]:
    if isinstance(node, list):
        return [hit for item in node for hit in _credentials(item, where)]
    if not isinstance(node, dict):
        return []
    hits = []
    for name, value in node.items():
        here = f"{where}.{name}"
        if str(name).lower().replace("_", "") in CREDENTIAL_KEYS and value:
            hits.append(here)
        else:
            hits += _credentials(value, here)
    return hits


# Settings Freqtrade lets a configuration (a file, or a FREQTRADE__* variable) put over the strategy's own.
# Each of these would change how a trade is left or enlarged behind the gate's back: the analyst that opened
# a trade would no longer close it, or the engine would close and add by rules nobody measured.
MUST_BE_OFF = ("exit_profit_only", "trailing_stop", "use_custom_stoploss", "position_adjustment_enable", "ignore_roi_if_entry_signal")
# Ways to steer or watch the bot from outside this computer. The local page and FreqUI on 127.0.0.1 are the only ones.
REMOTE = ("telegram", "webhook", "discord", "external_message_consumer")


def _exits_and_remote(config: dict[str, Any]) -> list[str]:
    found = []
    if config.get("use_exit_signal", True) is not True:
        found.append("use_exit_signal must not be false: the analyst that opened a trade could no longer close it")
    found += [f"{name} must be false: it changes how trades are left or enlarged" for name in MUST_BE_OFF if config.get(name)]
    if config.get("minimal_roi"):
        found.append("minimal_roi must be empty: no profit target is part of any strategy here")
    if config.get("timeframe") not in (None, "1h"):
        found.append("timeframe must be '1h'")
    if config.get("process_only_new_candles", True) is not True:
        found.append("process_only_new_candles must not be false")
    for name in REMOTE:
        part = config.get(name)
        if isinstance(part, dict) and part.get("enabled"):
            found.append(f"{name}.enabled must be false: nothing outside this computer may steer or watch the bot")
    return found


def readable(error: Exception) -> str:
    """What may be said of a configuration that could not be read: its first line, and nothing of the file.

    Freqtrade adds the text around a syntax error to its message, up to 160 characters of the file. In the
    file of the local login that can be the password, and the message goes to the screen and into the journal.
    """
    lines = str(error).splitlines() or [""]
    return f"{type(error).__name__}: {lines[0][:200]}"


def violations(config: dict[str, Any]) -> list[str]:
    """Reasons to refuse this configuration. Never includes a credential's value."""
    found = []
    if config.get("dry_run") is not True:
        found.append("dry_run must be exactly true")
    if config.get("trading_mode") != "spot":
        found.append("trading_mode must be 'spot'")
    if config.get("force_entry_enable"):
        found.append("force_entry_enable must be false")
    # The gate check reads user_data/strategies. A strategy of the same name loaded from elsewhere would pass it unread.
    if config.get("strategy_path") or config.get("recursive_strategy_search"):
        found.append("strategy_path and recursive_strategy_search must be empty: strategies load from user_data/strategies only")

    exchange = config.get("exchange") or {}
    if exchange.get("name") != "okx":
        found.append("exchange.name must be 'okx'")
    found += [f"{path} must be empty" for path in _credentials(exchange, "exchange")]

    api = config.get("api_server") or {}
    if api.get("enabled"):
        if api.get("listen_ip_address") != "127.0.0.1":
            found.append("api_server must listen on 127.0.0.1 only")
        for name in ("password", "jwt_secret_key"):
            if len(str(api.get(name) or "")) < 16:
                found.append(f"api_server.{name} must have at least 16 characters")
    return found + _exits_and_remote(config)


def main() -> int:
    """Arguments: the configuration files, in the order Freqtrade gets them."""
    try:
        found = violations(effective_config(*sys.argv[1:]))
    except Exception as error:
        print(f"REFUSED: configuration could not be read: {readable(error)}")
        return 1
    for reason in found:
        print(f"REFUSED: {reason}")
    if found:
        try:
            from okx_agent import journal  # here, so that the check itself needs nothing else

            journal.incident("safety", "; ".join(found))
        except Exception as error:
            print(f"The refusal could not be recorded: {error}")
    if not found:
        print("SAFE: OKX spot, dry_run=true, no credentials")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
