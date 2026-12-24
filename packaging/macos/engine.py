"""Bundled executable. The GUI uses private pipes. Other arguments use the ordinary CLI."""

import sys

from epura import cli, desktop

if __name__ == "__main__":
    if sys.argv[1:] == ["--desktop"]:
        desktop.main()
    else:
        sys.exit(cli.main())
