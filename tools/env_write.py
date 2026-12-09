"""Writes NAME=value lines read from stdin into an .env file, replacing earlier values of the same names and keeping
the rest. Prints nothing, so a secret never reaches the screen or a log. The file is readable by its owner only.

    printf 'NAME=%s\\n' "$value" | python3 tools/env_write.py .env
"""

import os
import re
import sys
from pathlib import Path

NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def main(env: Path) -> int:
    pairs = {}
    for line in sys.stdin.read().splitlines():
        name, sep, value = line.partition("=")
        if not sep or not NAME.fullmatch(name):
            print("Each line must be NAME=value, the name in capital letters, digits and underscores. Nothing changed.",
                  file=sys.stderr)
            return 2
        pairs[name] = value.strip()
    env.touch(mode=0o600)
    os.chmod(env, 0o600)
    kept = [l for l in env.read_text().splitlines() if l.strip().partition("=")[0].strip() not in pairs]
    env.write_text("\n".join([*kept, *(f"{name}={value}" for name, value in pairs.items())]) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
