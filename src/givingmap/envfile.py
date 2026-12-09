"""Settings and secrets: from the environment first (the GitHub job), else from the .env file (the Mac).

Values are returned, never printed.
"""

import os
from pathlib import Path


def value(name: str, env: Path) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    for line in env.read_text().splitlines() if env.exists() else ():
        key, sep, rest = line.strip().partition("=")
        if sep and key.strip() == name:
            return rest.strip().strip('"').strip("'") or None
    return None
