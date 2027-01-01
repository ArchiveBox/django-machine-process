import json
import re
import shlex
from typing import Any

SHELL_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def stringify_env_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "True" if value else "False"
    return json.dumps(value, separators=(",", ":"))


def is_sensitive_config_key(key):
    return any(needle in str(key).upper() for needle in ("TOKEN", "SECRET", "API_KEY", "APIKEY", "PASSWORD", "PRIVATE_KEY"))


def is_redacted_env_key(key: str, sensitive=is_sensitive_config_key) -> bool:
    # Old rows can still contain passwords and credentials inline.
    # Preserve the broader KEY exclusion used by shell exports as well.
    return "KEY" in str(key or "").upper() or sensitive(key)


def redact_env(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> dict[str, Any]:
    """Return a copy without names containing `KEY` or matching the supplied test for sensitive names.

    Filtering uses variable names alone.
    """
    if not isinstance(env, dict):
        return {}
    return {str(key): value for key, value in env.items() if key is not None and not is_redacted_env_key(str(key), sensitive)}


def env_to_dotenv_text(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> str:
    """Format filtered environment variables as shell-quoted assignments, one per line.

    Skip invalid names and `None` values.
    """
    redacted_env = redact_env(env, sensitive)
    return "\n".join(
        f"{key}={shlex.quote(stringify_env_value(value))}"
        for key, value in sorted(redacted_env.items())
        if value is not None and SHELL_ENV_KEY_RE.fullmatch(str(key))
    )


def env_to_shell_exports(env: dict[str, Any] | None, sensitive=is_sensitive_config_key) -> str:
    """Return space-separated, shell-quoted assignments for a command. Omit sensitive names and `None` values."""
    redacted_env = redact_env(env, sensitive)
    return " ".join(
        f"{key}={shlex.quote(stringify_env_value(value))}"
        for key, value in sorted(redacted_env.items())
        if value is not None and SHELL_ENV_KEY_RE.fullmatch(str(key))
    )
