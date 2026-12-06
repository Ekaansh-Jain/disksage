#!/usr/bin/env python3
"""Write the Homebrew formula for a disksage release published on PyPI.

    python3 packaging/brew_formula.py 0.4.0 > Formula/disksage.rb

Homebrew installs Python apps into their own virtualenv from source archives,
so the formula lists every dependency as a `resource` with its sdist's URL and
sha256. This reads them from PyPI: the version of each dependency is the
newest one that a fresh install of disksage resolves to (read with
`pip install --dry-run --report`). Standard library only, besides pip.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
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
    assert_match "free of", shell_output("#{bin}/disksage why")
  end
end
'''


def sdist(name: str, version: str) -> tuple[str, str]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as r:
        data = json.load(r)
    for f in data["urls"]:
        if f["packagetype"] == "sdist":
            return f["url"], f["digests"]["sha256"]
    raise SystemExit(f"{name} {version} has no source archive on PyPI")


def resolved(version: str) -> dict[str, str]:
    """{name: version} of everything `pip install disksage==version` brings."""
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--dry-run",
                        "--ignore-installed", "--report", report.name, f"disksage=={version}"],
                       check=True)
        data = json.load(open(report.name))
    return {item["metadata"]["name"].lower(): item["metadata"]["version"]
            for item in data["install"]}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    version = sys.argv[1]
    url, sha = sdist("disksage", version)
    out = [HEADER.format(url=url, sha256=sha)]
    for name, ver in sorted(resolved(version).items()):
        if name == "disksage":
            continue
        r_url, r_sha = sdist(name, ver)
        out.append(f'\n  resource "{name}" do\n    url "{r_url}"\n    sha256 "{r_sha}"\n  end\n')
    out.append(FOOTER)
    sys.stdout.write("".join(out))


if __name__ == "__main__":
    main()
