#!/usr/bin/env python3
"""Write the Homebrew formula for a disksage release published on PyPI.

    python3 packaging/brew_formula.py 0.4.0 [dist/disksage-0.4.0-py3-none-any.whl] > disksage.rb

Homebrew installs Python apps into their own virtualenv from source archives,
so the formula lists every dependency as a `resource` with its sdist's URL and
sha256. This reads them from PyPI: the version of each dependency is the
newest one that a fresh install of disksage resolves to (read with
`pip install --dry-run --report`). Give the wheel a release just built and
the dependencies are resolved from it, so pip never waits for PyPI's index
to list the new version (it can lag the JSON API by many minutes).
Standard library only, besides pip.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import urllib.request

HEADER = '''class Disksage < Formula
  include Language::Python::Virtualenv

  desc "Developer disk cleaner for macOS that never deletes your files without asking"
  homepage "https://github.com/Ekaansh-Jain/disksage"
  url "{url}"
  sha256 "{sha256}"
  license "MIT"

  depends_on :macos
  depends_on "python@3.13"
'''

FOOTER = '''
  def install
    virtualenv_install_with_resources
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/disksage --version")
    assert_match "Your disk:", shell_output("#{bin}/disksage why")
  end
end
'''


def sdist(name: str, version: str, tries: int = 1) -> tuple[str, str]:
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json",
                                        timeout=30) as r:
                data = json.load(r)
            break
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(15)
    for f in data["urls"]:
        if f["packagetype"] == "sdist":
            return f["url"], f["digests"]["sha256"]
    raise SystemExit(f"{name} {version} has no source archive on PyPI")


def resolved(requirement: str) -> dict[str, str]:
    """{name: version} of everything installing `requirement` brings."""
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--dry-run",
                        "--ignore-installed", "--no-cache-dir", "--report", report.name,
                        requirement],
                       check=True)
        data = json.load(open(report.name))
    return {item["metadata"]["name"].lower(): item["metadata"]["version"]
            for item in data["install"]}


def main() -> None:
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    version = sys.argv[1]
    requirement = sys.argv[2] if len(sys.argv) == 3 else f"disksage=={version}"
    url, sha = sdist("disksage", version, tries=20)
    out = [HEADER.format(url=url, sha256=sha)]
    for name, ver in sorted(resolved(requirement).items()):
        if name == "disksage":
            continue
        r_url, r_sha = sdist(name, ver)
        out.append(f'\n  resource "{name}" do\n    url "{r_url}"\n    sha256 "{r_sha}"\n  end\n')
    out.append(FOOTER)
    sys.stdout.write("".join(out))


if __name__ == "__main__":
    main()
