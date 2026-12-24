# Standalone Mac builds

Only maintainers need this toolchain. Use macOS with Xcode or Command Line Tools and a native [uv](https://docs.astral.sh/uv/) installation. Run these commands from the repository root in a fresh checkout.

```sh
uv venv --managed-python --python 3.11
uv pip install . -r packaging/macos/requirements.txt
.venv/bin/python packaging/macos/build_dmg.py
```

The build uses the current architecture. Build separately on Apple silicon and Intel. PyInstaller embeds CPython and the CLI dependencies in a helper inside the signed SwiftUI app. The app finds its helper relative to its own location. Optional integrations such as Git and Docker use the user's installations.

The builder mounts the image read-only, copies Epura into a temporary directory, ejects the image, verifies signatures and library paths, and exercises both the command line and the Swift bridge in a disposable home. It checks confirmation, sorting and undo using a fixture. It writes the verified image and SHA-256 file to `dist/`. On a Mac with an active desktop, also test the main window (replace the filename as appropriate).

```sh
.venv/bin/python packaging/macos/verify_dmg.py dist/Epura-0.6.0-arm64.dmg --window
```

## Distribution

Default builds and the tag workflow's test artifacts use ad-hoc signatures. These are local test builds. For a public download, install a Developer ID Application certificate with its private key and [configure a notarytool keychain profile](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) on the signing Mac. Set both variables for the build.

```sh
EPURA_SIGN_IDENTITY='Developer ID Application: Your Name (TEAMID)' \
EPURA_NOTARY_PROFILE='epura-notary' \
.venv/bin/python packaging/macos/build_dmg.py
```

This signs the helper and app with hardened runtime, signs the DMG, submits it to Apple, waits for acceptance, staples and validates the ticket, then runs installation checks. Test the downloaded release candidate on a clean Mac before publishing the DMG and its matching checksum. Keep certificates and credentials outside the repository.
