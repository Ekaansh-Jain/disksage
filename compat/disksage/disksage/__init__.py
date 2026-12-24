"""disksage is now epura. This keeps `disksage` and `python -m disksage` working."""

import sys


def main() -> int:
    from epura.cli import main as epura
    # Only for a person at a terminal: scripts, --json and the monthly reminder
    # get exactly what epura prints.
    if sys.stdout.isatty() and sys.stderr.isatty():
        print("disksage is now epura (same tool): pipx install epura\n", file=sys.stderr)
    return epura()
