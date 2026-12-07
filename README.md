# disksage

**Get back the disk space your Mac's Storage screen hides, without breaking anything.**

disksage finds what fills a developer's Mac: the same model downloaded by Ollama, LM Studio and Hugging Face, virtualenvs and `node_modules` from projects you haven't opened in months, and Xcode and Docker leftovers. It explains every item, deletes only caches that rebuild themselves, and sends your files to the Trash.

<p align="center"><img src="demo/scan.svg" alt="disksage scan: caches, a model stored by three apps, and old project folders, grouped by what deleting them costs" width="760"></p>

## Install

Needs macOS and Python 3.10 or newer.

```bash
pipx install disksage
```

Or run it once without installing anything: `uvx disksage`.

With Homebrew (it asks you to trust a tap that isn't Homebrew's own once):

```bash
brew tap ekaansh-jain/disksage
brew trust ekaansh-jain/disksage
brew install disksage
``` To install the latest code from GitHub: `pipx install git+https://github.com/Ekaansh-Jain/disksage.git`.

## Use

Run `disksage`. It scans, shows what you can free grouped by what it costs you, and asks whether to clean now:

```text
Free up to ≈1.7 GB on this Mac · 13.5 GB free now

    430.0 MB  nothing lost           3 caches that rebuild themselves
   ≈600.0 MB  nothing deleted        1 model stored by more than one app · disksage dedupe
    400.0 MB  rebuild if needed      2 folders in 2 projects untouched for 30+ days
    300.0 MB  re-download if needed  the local models themselves · disksage models

Biggest items
    300.0 MB  Ollama models             ~/.ollama/models
    260.0 MB  Python virtualenv         ~/Projects/ml-experiments/.venv · 9 months ago
    140.0 MB  Node modules              ~/Projects/old-react-app/node_modules · 9 months ago
    …

Pick what to clean? You choose each item, and nothing is removed until you type 'yes'. [Y/n]
```

Press Enter for a checklist with the same groups. Each item is marked CACHE (rebuilds itself), COPY (an extra copy), CHECK (look before you tick it) or KEEP (never touched). Only the things that cost you nothing to rebuild start ticked, and nothing changes until you type `yes`.

```bash
disksage            # scan, see what can be freed, then choose what to clean
disksage scan       # the same report without cleaning (--details lists every item)
disksage clean      # straight to the checklist; reuses a scan from the last 10 minutes
disksage models     # every local model, and which ones are stored by more than one app
disksage dedupe     # store duplicate models once, as APFS clones; every app keeps its file
disksage dedupe --packages  # the same for torch, numpy, … repeated across virtualenvs and node_modules
disksage explore    # every project, app and folder with its size; open any of them
disksage downloads  # tidy ~/Downloads: copies, installers you've used, files you forgot
disksage why        # deleted a lot but free space barely moved? this says what holds it
disksage ignore ~/Projects/thesis/data   # never show or clean this again
disksage watch --install   # a monthly notification of how your disk changed
disksage help       # what the words mean, what's safe, and how to undo
```

Add `--dry-run` to see what `clean` or `dedupe` would do without changing anything, `--rescan` to make `clean` scan again, and `--json` to `scan` or `models` for scripts and agents.

## What's different about it

- **Duplicate models across apps.** Ollama, LM Studio and Hugging Face each keep their own copy of the same weights. disksage matches them (Ollama and Hugging Face name files by SHA-256, so most matches need no hashing) and `dedupe` turns the extra copies into APFS clones. Every app keeps a working file at the same path, and the bytes are stored once.
- **Numbers you can trust.** Sizes are bytes on disk. Hard links are counted once, sparse files count only what they use, and iCloud placeholders are skipped (they free nothing, and reading them would download them). After `clean` or `dedupe`, the last line is the measured change in free space.
- **It explains what it finds.** A built-in list covers known caches. Anything else can go to an optional AI (a cloud provider, or a local model through Ollama or LM Studio) that sees only paths and sizes. The AI can explain an item but can never mark it safe to delete.
- **A safety floor the AI can't override.** Only your home folder. Never keychains, app containers, Mail, Messages, Photos and other libraries, iCloud Drive, cloud-sync folders, iPhone backups, credentials, or anything inside a macOS package. Folders with git-tracked files or unpushed commits are flagged and never pre-ticked. Project folders inside iCloud Drive are deleted directly, because moving them to the Trash can stall on iCloud, and anything else there is marked: removing it removes it from all your devices.
- **Your tools' own cleanup commands.** Docker's disk image is invisible to a file scan, so disksage asks Docker for its own numbers and puts `docker system prune` in the checklist (unticked). It also lists commands like `brew cleanup`, `uv cache prune`, `hf cache prune`, `go clean -cache` and `xcrun simctl delete unavailable` (when Xcode is installed) that free space while keeping what you still use.
- **Every language's leftovers.** Cargo, Go, Bun, CocoaPods, Deno, Gradle, JetBrains and Flutter caches, Android emulators and system images, and Node, Python and Rust versions installed by nvm, pyenv and rustup other than the one you use.

## Explore

`disksage explore` opens a map of your disk that you move through with the arrow keys. The first screen groups what it found:

```text
 Your disk › Projects  ·  12.0 GB
 ❯ [ ]    2.4 GB  ████████████████  ▸ mcp/              touched 2 months ago
   [ ]    2.2 GB  ███████████████░  ▸ worth-it-abroad/  touched today · 249.7 MB rebuildable
   [ ]    1.8 GB  ████████████░░░░  ▸ grant-evaluator/  touched 1 day ago · 1.8 GB rebuildable
   …
 ↑↓ move · → open · ← back · space tick · i ignore · q quit
```

- **Projects**: every folder with a project file, when you last touched it, and how much inside it rebuilds itself (`node_modules`, virtualenvs, build output).
- **Apps**: each app together with its data, caches and logs in `~/Library`.
- **Local AI models**: Ollama, LM Studio, Hugging Face and more.
- **Home folder**: everything, as it is on disk.

Any row opens into what's inside it, down to single files. The screen opens straight away and fills in while your disk is measured (about half a minute, once), and after that, opening a folder is instant. Press space to tick things to clean as you go. `c` takes them to the same confirmation as `clean`, so nothing changes until you type `yes`. Press `i` to ignore a folder for good. Other apps' private data (Mail, Messages, `~/Library/Containers`) is never opened.

## Ignore

`disksage ignore <path>` hides a folder or file from every command, and the scan doesn't look inside it. `~` and globs work (`~/Projects/*/data`). `disksage ignore` lists what's ignored, `--remove <path>` shows it again, and the list is a plain file you can edit: `~/.config/disksage/ignore`.

## Packages stored more than once

Each virtualenv keeps its own torch, and each `node_modules` its own copy of the same packages. `disksage dedupe --packages` finds the files that are byte-for-byte identical across your projects and turns the extra copies into APFS clones, as `dedupe` does for models. Every project keeps a working file at the same path, and if one project upgrades a package later, APFS gives it its own copy again. Files that already share their bytes (uv makes clones) are skipped, so the number shown is what you'd really get back. Projects in iCloud Drive or another synced folder are left alone: changing files there makes them upload again.

## Downloads

`disksage downloads` lists the loose files in `~/Downloads`, with where each came from and when you last opened it, both from what macOS records:

```text
346 loose files in ~/Downloads, 833.0 MB
    44.0 MB    31  Exact copies
   178.1 MB     3  Installers
   610.8 MB   312  Everything else
  31 folder(s) left alone: they may be projects or apps you unzipped.
```

Exact copies (the contents match a file that stays), installers for apps you already have, and downloads that never finished (Safari's included) start ticked. When identical files are found, the one with the tidier name stays (`notes.pdf`, not `notes (1).pdf` or `notes copy.pdf`). Everything else is listed least recently used first, unticked, for you to pick. It all goes to the Trash.

`disksage downloads --sort` files the loose files into `PDFs/`, `Slides/`, `Images/`, `Installers/` and so on, inside Downloads. Nothing is deleted, files never overwrite each other, unfinished and just-downloaded files stay put, and `disksage downloads` still finds them there. `--undo-sort` puts everything back.

## Where did my space go?

`disksage why` measures where your disk's space is, then lists what can keep space after you delete files, and what to do about each:

```text
Your disk: 245.1 GB  ·  211.5 GB used  ·  33.6 GB free

Where the 211.5 GB is
    18.0 GB  macOS itself (locked; it can't be changed or cleaned)
    15.7 GB  macOS startup files and a downloaded macOS update
   171.9 GB  your apps and files:
    40.1 GB    ~/Library/Application Support  · apps' data
               biggest: Claude 12.7 GB, Google 12.5 GB, minecraft 2.6 GB
    17.1 GB    ~/Desktop
     9.0 GB    /Applications  · apps
    …
    69.9 GB    not measured: Mail, Messages, sandboxed apps' data (~/Library/Containers), …

Why deleting files might not free space
  ✓  The Trash is empty.
  ✓  No Time Machine snapshots are keeping deleted files.
  !  macOS has downloaded an update and is waiting to install it. Its files and snapshot hold space until then.

What you can do
  1. Install the waiting update: System Settings > General > Software Update, then restart.
  2. Run `disksage` to clear caches and old project folders in the places above.
```

It takes about half a minute, and only reads. It never opens other apps' private data (Mail, Messages, `~/Library/Containers`), so that part is shown as one unmeasured total. Docker's reclaimable space and old Xcode simulators are listed when you have them.

## A monthly reminder

`disksage watch --install` adds a macOS LaunchAgent that shows one notification a month (`--every week` for weekly): free space and how much Downloads collected since last time. It never deletes anything. `disksage watch` prints the same without a notification, and `disksage watch --uninstall` removes it.

## How it decides

```text
scan  ->  built-in list  ->  optional AI labels for the rest  ->  safety floor  ->  you choose
```

| Label | Meaning | In `clean` |
|---|---|---|
| CACHE | Rebuilds itself (built-in list only) | Ticked; deleted directly |
| COPY | Identical to another file | Unticked; goes to the Trash |
| CHECK | Reclaimable, but you'd re-download or rebuild it: look before you tick it | Unticked; goes to the Trash |
| KEEP | Your data | Never offered |

Project folders such as `node_modules`, `.venv` and `build` are only ticked when the project hasn't been touched for 30 days, and they go to the Trash. Model caches are CHECK: re-downloading them costs gigabytes, so use `disksage dedupe` or each app's own remove command instead.

## AI labels (optional)

Run `disksage setup` and pick a provider: Groq or Google Gemini (free cloud APIs, paste a key once), a local model server (Ollama, LM Studio, llama.cpp, Jan, … are detected automatically), or none. Without an AI, unrecognized folders simply stay CHECK. `disksage doctor` shows which provider is active.

## Privacy

- Scanning happens on your Mac. Nothing is uploaded unless you set up a cloud AI provider.
- With a cloud provider, only folder paths (your home folder shown as `~`) and sizes are sent, to the provider you picked. With a local model, nothing leaves your Mac.
- Choose "No AI" in `disksage setup`, or add `--no-ai`, and nothing is sent anywhere, not even to a local model.
- No telemetry.

## When to use something else

- For an all-in-one Mac cleaner with an app uninstaller and system maintenance, use [Mole](https://github.com/tw93/Mole).
- To clear only `node_modules`, `npx npkill` is quick.
- To turn duplicates of all your files (photos, documents) into clones, look at [Hyperspace](https://hypercritical.co/hyperspace/).

disksage focuses on developer and local-AI clutter, and on explaining what it finds.

## Contributing

The most useful contribution is teaching disksage a folder it doesn't recognize, which takes about five minutes: see [CONTRIBUTING.md](CONTRIBUTING.md). If it ever offers to delete something it shouldn't, please report it privately ([SECURITY.md](SECURITY.md)).

## License

MIT
