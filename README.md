# epura

**Get back the disk space your Mac's Storage screen hides, without breaking anything.**

epura finds what fills a developer's Mac: the same model downloaded by Ollama, LM Studio and Hugging Face, virtualenvs and `node_modules` from projects you haven't opened in months, and Xcode and Docker leftovers. It explains every item, deletes only caches that rebuild themselves, and sends your files to the Trash.

**[Download Epura for Mac](https://github.com/Ekaansh-Jain/disksage/releases/download/macos-0.7.0/Epura-0.7.0-arm64.dmg)** · Apple silicon · macOS 13 or later · 18 MB

<p align="center"><img src="demo/scan.svg" alt="epura scan: caches, a model stored by three apps, and old project folders, grouped by what deleting them costs" width="760"></p>

## Install

### Standalone Mac app

1. [Download the DMG](https://github.com/Ekaansh-Jain/disksage/releases/download/macos-0.7.0/Epura-0.7.0-arm64.dmg) on a Mac with Apple silicon.
2. Open the disk image and drag **Epura** into **Applications**.
3. Eject the disk image and open **Epura** from Applications.

The app includes everything needed for a local scan. No Python or Terminal setup is required. Integrations such as Docker require the corresponding tool.

**First launch** — This build is ad-hoc signed and hasn't been notarized by Apple. If macOS can't verify the developer, confirm you downloaded it from [this release](https://github.com/Ekaansh-Jain/disksage/releases/tag/macos-0.7.0). Only if you trust the download, follow [Apple’s instructions](https://support.apple.com/en-us/102445) under **System Settings → Privacy & Security → Open Anyway**. Stop if macOS reports malware or damage.

[Release notes](https://github.com/Ekaansh-Jain/disksage/releases/tag/macos-0.7.0) · [SHA-256 checksum](https://github.com/Ekaansh-Jain/disksage/releases/download/macos-0.7.0/Epura-0.7.0-arm64.dmg.sha256)

### Command line

The optional CLI is also included at `/Applications/Epura.app/Contents/Helpers/EpuraEngine.app/Contents/MacOS/epura`. To install the standalone command in your shell with pipx, use Python 3.10 or newer on macOS.

```bash
pipx install epura
```

Or run it once without installing anything: `uvx epura`.

With Homebrew (it asks you to trust a tap that isn't Homebrew's own once):

```bash
brew tap ekaansh-jain/disksage
brew trust ekaansh-jain/disksage
brew install epura
```

To install the latest code from GitHub: `pipx install git+https://github.com/Ekaansh-Jain/disksage.git`.

epura was called disksage until version 0.6. `pip install disksage` still works and installs epura, and your settings, ignore list and history carry over the first time it runs.

## Mac app

If you installed the CLI, `epura app` opens the standalone app in Applications. When no standalone app is installed, it can build a Python-linked copy in `~/Applications` using Apple's Command Line Tools. Only that development copy needs the original Python environment. Run `epura app` again after updating it.

macOS asks once before Epura may read Desktop, Documents and Downloads. An app you build yourself asks again after every update, because its signature changes. To stop that, create a code signing certificate named “Epura Local Signing” in Keychain Access (Certificate Assistant → Create a Certificate → Self-Signed Root, Code Signing). `epura app` uses it when it’s there.

Overview shows what fills the disk and what you can do about it, and each screen in the sidebar is one way to make room. Green means safe to remove, amber means check first and grey means Epura leaves it alone. Click an item to see where it is, why it's listed and what else you can do with it. The last results appear at once when you open the app, and a fresh scan runs behind them.

| In the app | What you can do |
| --- | --- |
| Overview (⌘1) | See the disk by kind, how much each way of making room would free, free space over time and which folders grew. |
| Disk Map (⌘2) | Explore folders as rings. Click to go in, click the center to go back, right-click to show in Finder. It opens with the last scan and updates behind it. |
| **Make Room** | |
| Clean Up (⌘3) | Go through what is safe to remove, what to check first and what isn't touched. Drag **Make room for** to pick the least painful items for a target. Take large files you haven't opened for a month off this Mac when iCloud has them. **Ask AI what these are** explains unknown folders. |
| Downloads (⌘4) | Remove extra copies, used installers and files you haven't opened in 3 months. **Sort Into Folders** shows where each file will go, moves them with one click, and can keep doing it by itself. Add your own rules, and put back a file, a day or everything since a day. **Clear Out** is for what can go to the Trash. |
| Apps (⌘5) | See what each app takes with its caches and settings, and remove an app together with the parts you tick. Also lists what apps you've already removed left behind. |
| Compress (⌘6) | Store tools and apps smaller, and share identical package files. |
| **Developer** | |
| AI Models (⌘7) | See each Ollama, LM Studio and Hugging Face model, and the models that other apps and your projects keep. You can remove LM Studio models one at a time, and keep one copy of a model that several apps store. Remove an Ollama model with `ollama rm`. |
| Venvs & Packages (⌘8) | Remove Python environments, `node_modules` and build output from projects you're done with. |
| Projects (⌘9) | Check each project's size and Git status, or archive idle ones whose Git remote has everything. |
| Docker & Tools (⌘0) | Remove Docker images and old Xcode files, or let Homebrew, uv and conda clean up after themselves. |
| History (⌘Y) | See what each clean-up saved, from the app or the terminal, put items back, or empty the Trash. |
| Settings (⌘,) | Choose what Epura does by itself, set a reminder, list limits, exclusions and AI labels. |

**Nothing changes without a confirmation.** Tick items and click the button at the bottom. A sheet lists them and marks any that can't be undone in red. You can keep ticking and confirming while it works: the next ones wait their turn. Files go to the Trash by default. Verified caches can be deleted right away if you turn that on. Each item is checked again just before it moves: one that changed in the meantime is skipped and reported, and the rest go ahead. Emptying the Trash affects everything in Finder's Trash. Cleanup commands for tools such as Docker can also remove data for good.

The app never removes anything from synced folders, including build files that the terminal command can delete there. Scans use built-in rules unless you turn on AI labels in Clean Up or Settings. When enabled, the provider you configured receives unknown paths and sizes. File contents stay on your Mac. The app uses the same exclusions and history as the terminal. Exported lists contain local paths.

## Use

Run `epura`. It scans, shows what you can free grouped by what it costs you, and asks whether to clean now:

```text
Free up to ≈1.7 GB on this Mac · 13.5 GB free now

    430.0 MB  nothing lost           3 caches that rebuild themselves
   ≈600.0 MB  nothing deleted        1 model stored by more than one app · epura dedupe
    400.0 MB  rebuild if needed      2 folders in 2 projects untouched for 30+ days
    300.0 MB  re-download if needed  the local models themselves · epura models

Biggest items
    300.0 MB  Ollama models             ~/.ollama/models
    260.0 MB  Python virtualenv         ~/Projects/ml-experiments/.venv · 9 months ago
    140.0 MB  Node modules              ~/Projects/old-react-app/node_modules · 9 months ago
    …

Pick what to clean? You choose each item, and nothing is removed until you type 'yes'. [Y/n]
```

Press Enter for a checklist with the same groups. Each item is marked CACHE (rebuilds itself), COPY (an extra copy), CHECK (look before you tick it) or KEEP (never touched). Only the things that cost you nothing to rebuild start ticked, and nothing changes until you type `yes`.

```bash
epura            # scan, see what can be freed, then choose what to clean
epura app        # open the native Mac app
epura scan       # the same report without cleaning (--details lists every item)
epura clean      # straight to the checklist; reuses a scan from the last 10 minutes
epura need 30GB  # get to 30 GB free, giving up as little as possible
epura projects   # every project: size, what rebuilds itself, git state; slim or archive
epura grew       # what took your space since last time
epura docker     # Docker's images, containers, volumes and build cache, one by one
epura xcode      # DerivedData, simulators, runtimes and device support, one by one
epura history    # what epura changed; `epura undo` puts the last run back
epura models     # every local model, and which ones are stored by more than one app
epura dedupe     # store duplicate models once, as APFS clones; every app keeps its file
epura dedupe --packages  # the same for torch, numpy, … repeated across virtualenvs and node_modules
epura compress   # store toolchains, conda, packages and apps compressed: same files, less space
epura downloads  # tidy ~/Downloads: copies, installers you've used, files you forgot
epura why        # deleted a lot but free space barely moved? this says what holds it
epura ignore ~/Projects/thesis/data   # never show or clean this again
epura roots --add ~/clients   # look for projects there too
epura watch --install   # a monthly notification of how your disk changed
epura help       # what the words mean, what's safe, and how to undo
```

Add `--dry-run` to see what `clean`, `need`, `projects` or `dedupe` would do without changing anything, `--rescan` to make `clean` scan again, and `--json` to `scan`, `need`, `projects`, `why`, `grew`, `models`, `downloads`, `docker`, `xcode` or `history` for scripts and agents. `epura need 20GB --json` changes nothing and exits with 1 when it can't get there.

Tab completion, for zsh (bash and fish work too, see `epura completion --help`):

```bash
echo 'eval "$(epura completion zsh)"' >> ~/.zshrc
```

## What's different about it

- **Duplicate models across apps.** Ollama, LM Studio and Hugging Face each keep their own copy of the same weights. epura matches them (Ollama and Hugging Face name files by SHA-256, so most matches need no hashing) and `dedupe` turns the extra copies into APFS clones. Every app keeps a working file at the same path, and the bytes are stored once.
- **Numbers you can trust.** Sizes are bytes on disk. Hard links are counted once, sparse files count only what they use, and iCloud placeholders are skipped (they free nothing, and reading them would download them). After `clean` or `dedupe`, the last line is the measured change in free space.
- **It explains what it finds.** A built-in list covers known caches. Anything else can go to an optional AI (a cloud provider, or a local model through Ollama or LM Studio) that sees only paths and sizes. The AI can explain an item but can never mark it safe to delete.
- **A safety floor the AI can't override.** Only your home folder. Never keychains, app containers, Mail, Messages, Photos and other libraries, iCloud Drive, cloud-sync folders, iPhone backups, credentials, or anything inside a macOS package. Folders with git-tracked files or unpushed commits are flagged and never pre-ticked. Project folders inside iCloud Drive are deleted directly, because moving them to the Trash can stall on iCloud, and anything else there is marked: removing it removes it from all your devices.
- **Your tools' own cleanup commands.** Docker's disk image is invisible to a file scan, so epura asks Docker for its own numbers and puts `docker system prune` in the checklist (unticked). It also lists commands like `brew cleanup`, `uv cache prune`, `hf cache prune`, `go clean -cache` and `xcrun simctl delete unavailable` (when Xcode is installed) that free space while keeping what you still use.
- **Leftovers of apps you've removed.** Dragging an app to the Trash leaves its folder in `~/Library/Application Support`. epura finds every installed app with Spotlight, wherever it lives, and offers only the folders nothing uses: no app, command-line tool, plug-in or launch agent matches them, and nothing in them changed for 60 days. They go to the Trash, unticked.
- **Every language's leftovers.** Cargo, Go, Bun, CocoaPods, Deno, Gradle, JetBrains and Flutter caches, Android emulators and system images, and Node, Python and Rust versions installed by nvm, pyenv and rustup other than the one you use. If a project's `.nvmrc`, `.python-version`, `.tool-versions` or `rust-toolchain` asks for a version, epura names the project, and `need` leaves that version alone.

## Need space for something?

`epura need 30GB` builds the cheapest plan to get to 30 GB free and stops as soon as it gets there:

```text
You want 75.0 GB free and have 60.0 GB: 15.0 GB to find.

The cheapest way there
  1.    1.8 GB  caches that rebuild themselves  · nothing lost
  2.    1.2 GB  old language versions and device support files  · reinstall if a project needs it
                744.9 MB  ~/.pyenv/versions/3.10.13
  3.    2.7 GB  rebuildable folders in projects you work on  · rebuild next time you work on it
  4.    4.9 GB  local AI models  · download again to use

That frees 10.6 GB, for 70.5 GB free.
It's 4.5 GB short of 75.0 GB. For the rest, look at `epura why`, `epura docker`, …
```

The order is: what's already in the Trash, caches, extra copies of files, rebuildable folders in projects you haven't touched for a month, old language versions, rebuildable folders in projects you're working on, and local models. Within a step, if one item covers what's left it takes the smallest such item, so a 1 GB gap never costs a 20 GB folder. Your own files, AI guesses and anything git tracks never go into a plan. You see the full list and type `yes`, like `clean`.

## Projects

`epura projects` lists every project folder with what it costs and what you can safely do about it:

```text
41 projects · 10.7 GB · 4.5 GB rebuilds itself

  project                        size   rebuilds  touched        git
  ml-experiments               2.4 GB     2.8 MB  2 months ago   not in git: .env, checkpoints/…
  api-server                   1.8 GB     1.8 GB  3 days ago     not in git: .env
  old-react-app              643.5 MB   410.2 MB  14 months ago  all pushed  → can archive
  thesis-code                193.7 MB    25.4 MB  39 days ago    1 uncommitted · 3 unpushed
```

epura looks in every folder of your home folder, whatever it's called, except `~/Library`, `~/Applications` and hidden folders. SDKs and package managers kept there (Flutter, Homebrew, conda, the Android SDK) aren't listed as projects. If macOS keeps epura out of a folder, the app says so. `epura projects --everywhere`, or the switches in the app's settings, also look in hidden folders (Git repositories only), apps' own folders and external drives. What's found there is only shown: epura never removes anything from those places. A project whose files are partly in iCloud says so, and epura never downloads them to look.

A folder counts as a project if it's in version control or has its language's own files: Node, Python, Rust, Go, Java, Kotlin, Swift and Xcode, Flutter, .NET, Unity, Unreal, Godot, PHP, Ruby, Elixir, Haskell, C and C++, Arduino, Terraform and more. Notebooks, LaTeX, a virtualenv, a file such as `app.py` or a few source files side by side count too, when there's no other project inside. [`epura/kinds.py`](epura/kinds.py) has the whole list, and adding a kind is one line.

Folders with everyday names (`bin`, `vendor`, `Library`) are build output only when the file they rebuild from is right beside them. When nothing beside a virtualenv lists its packages, epura says so and never ticks it for you, because only the virtualenv knows what was installed.

- `--slim` removes only what rebuilds itself (`node_modules`, virtualenvs whatever their name, `target`, build output). Your code and data stay. Projects untouched for a month start ticked.
- `--archive` moves a whole project to the Trash, but only when git has all of it: a remote, nothing uncommitted, no commits missing from the remote on any branch, no stash, no linked worktrees, and nothing ignored that isn't rebuildable (`.env`, `data/`, `models/` block it). It's offered only after 90 days without changes, and epura asks the remote itself that it has the current commit before anything moves.
- `--restore NAME` brings an archived project back: from the Trash if it's still there, otherwise by cloning the remote and branch that epura saved.

## What grew?

`epura grew` measures the same places as `why`, one folder deeper, and compares with the last snapshot:

```text
Since Dec 3, 10:00 (7 days): free space went down by 14.2 GB

Grew
     +3.0 GB  ~/Library/Developer/Xcode/DerivedData  · Xcode DerivedData
     +1.6 GB  ~/Downloads
   +917.7 MB  ~/Library/Caches/com.brave.Browser  · App cache

     +8.6 GB  in places epura can't measure: other apps' private data, Docker's disk,
              snapshots and macOS itself
```

The first run saves a baseline. The monthly reminder (`epura watch --install`) takes a snapshot on each run and names the folder that grew most. `--since 7d` compares with a snapshot at least a week old. It only reads.

## Docker and Xcode

`epura docker` asks Docker for its own numbers and lists each image no container uses, each stopped container, each volume no container uses, and the build cache, every one as its own item. Volumes say what they may hold (a database's files), and nothing starts ticked.

`epura xcode` lists DerivedData per project (projects whose folder is gone come first), simulators that are unavailable, never booted or idle for 90 days, simulator runtimes not used in 6 months, and device support files for every iOS version except the newest. Simulators and runtimes are removed with `xcrun simctl`, so Xcode's own records stay right.

## History and undo

Every change epura makes is recorded: what was deleted, moved to the Trash, archived, cloned or run, and for each item in the Trash, exactly where it landed. `epura history` shows the recent runs, and `epura undo` puts the last run's items back where they were, as long as they're still in the Trash and nothing new has taken their place. `epura undo --run ID` does it for an earlier run (`epura history` shows the ids), and `--dry-run` shows what would come back. Deleted caches can't come back, but they rebuild themselves.

## Ignore

`epura ignore <path>` hides a folder or file from every command, and the scan doesn't look inside it. `~` and globs work (`~/Projects/*/data`). `epura ignore` lists what's ignored, `--remove <path>` shows it again, and the list is a plain file you can edit: `~/.config/epura/ignore`.

## Packages stored more than once

Each virtualenv keeps its own torch, and each `node_modules` its own copy of the same packages. `epura dedupe --packages` finds the files that are byte-for-byte identical across your projects and turns the extra copies into APFS clones, as `dedupe` does for models. Every project keeps a working file at the same path, and if one project upgrades a package later, APFS gives it its own copy again. Files that already share their bytes (uv makes clones) are skipped, so the number shown is what you'd really get back. Projects in iCloud Drive or another synced folder are left alone: changing files there makes them upload again.

## Same files, less space

`epura compress` stores Pythons, conda, Homebrew packages, editor extensions, SDKs and apps compressed on disk, the way macOS stores its own apps. Nothing is deleted and nothing changes for whatever uses them: every file keeps its name, place, bytes, permissions and dates, and macOS unpacks it as it's read. They take 30–55% less space.

```
$ epura compress --dry-run
Compressing these would free about 7.6 GB, and nothing is deleted:
     2.1 GB  of    3.4 GB  pyenv's Pythons          ~/.pyenv/versions
     1.8 GB  of    2.9 GB  conda                    /opt/anaconda3
     1.2 GB  of    2.1 GB  Homebrew packages        /opt/homebrew/Cellar
   637.7 MB  of    1.1 GB  VS Code extensions       ~/.vscode/extensions
   …
  Left out: Firefox (open now), Google Chrome (open now). Quit an app to include it.
```

Each file is copied compressed beside itself, checked byte for byte against the original, and swapped in with one rename, so a path always holds a whole file. It leaves alone what's written to (databases, disk images, logs), what's already compressed (archives, media, models), files changed in the last day, files with hard links or that aren't yours, apps that are open, and anything synced to iCloud Drive, where a rewritten file is uploaded again. Name folders to do just those (`epura compress ~/code/app/.venv`). A file that's written to later, by an update or `pip install`, is stored plain again, so run it now and then. `epura compress --undo PATH` stores a folder's files plain again.

## Downloads

`epura downloads` lists the loose files in `~/Downloads`, with where each came from and when you last opened it, both from what macOS records:

```text
346 loose files in ~/Downloads, 833.0 MB
    44.0 MB    31  Exact copies
   178.1 MB     3  Installers
   610.8 MB   312  Everything else
  31 folder(s) left alone: they may be projects or apps you unzipped.
```

Exact copies (the contents match a file that stays), installers for apps you already have, and downloads that never finished (Safari's included) start ticked. When identical files are found, the one with the tidier name stays (`notes.pdf`, not `notes (1).pdf` or `notes copy.pdf`). Everything else is listed least recently used first, unticked, for you to pick. It all goes to the Trash.

`epura downloads --sort` files the loose files into `PDFs/`, `Images/`, `Web Pages/`, `Code/` and so on, inside Downloads, and the rest into `Other/`. Your own folders stay as they are. Nothing is deleted, files never overwrite each other, unfinished and just-downloaded files stay put, and `epura downloads` still finds them there. `--undo-sort` puts everything back.

In the app, rules decide where files go: by the site they came from, words in the name, the kind of file or its size. A rule shows which files fit before you save it, and any folder can be switched off. Each file that moved has its own **Put Back**, and **Go Back to a Day** returns Downloads to how it was. A file you put back stays put. Files you've edited since still go back, and never over another file. Ones you've moved or deleted yourself are left alone.

## Let it run by itself

Everything here is off until you turn it on, in the app's settings or with `epura auto`. It uses a macOS LaunchAgent, which checks once an hour and when a new download arrives, and the app doesn't have to be open.

```bash
epura auto                    # what's on, and what it did
epura auto --sort hour        # sort each download after it has waited an hour (now, hour, day, week, off)
epura auto --keep-free 20GB   # delete caches that rebuild themselves when less than this is free
epura auto --empty-after 30   # empty what epura put in the Trash after 30 days
epura auto --leftovers on     # say what an app left behind when you remove it
```

It never empties anything you put in the Trash yourself, never clears a cache whose app is open, and never touches a file that's still downloading. `epura auto` lists the last things it did, and `epura history` has the caches it cleared.

## Where did my space go?

`epura why` measures where your disk's space is, then lists what can keep space after you delete files, and what to do about each:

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
  2. Run `epura` to clear caches and old project folders in the places above.
```

It takes about half a minute, and only reads. It never opens other apps' private data (Mail, Messages, `~/Library/Containers`) or your Photos and Music libraries, so that part is shown as one unmeasured total. Docker's reclaimable space and old Xcode simulators are listed when you have them.

## A monthly reminder

`epura watch --install` adds a macOS LaunchAgent that shows one notification a month (`--every week` for weekly): free space and how much Downloads collected since last time. It never deletes anything. `epura watch` prints the same without a notification, and `epura watch --uninstall` removes it.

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

Project folders such as `node_modules`, `.venv` and `build` are only ticked when the project hasn't been touched for 30 days, and they go to the Trash. Model caches are CHECK: re-downloading them costs gigabytes, so use `epura dedupe` or each app's own remove command instead.

## AI labels (optional)

Run `epura setup` and pick a provider: Groq or Google Gemini (free cloud APIs, paste a key once), a local model server (Ollama, LM Studio, llama.cpp, Jan, … are detected automatically), or none. Without an AI, unrecognized folders simply stay CHECK. `epura doctor` shows which provider is active.

## Privacy

- Scanning happens on your Mac. Nothing is uploaded unless you set up a cloud AI provider.
- With a cloud provider, only folder paths (your home folder shown as `~`) and sizes are sent, to the provider you picked. With a local model, nothing leaves your Mac.
- Choose "No AI" in `epura setup`, or add `--no-ai`, and nothing is sent anywhere, not even to a local model.
- No telemetry.

## When to use something else

- For an all-in-one Mac cleaner with an app uninstaller and system maintenance, use [Mole](https://github.com/tw93/Mole).
- To clear only `node_modules`, `npx npkill` is quick.
- To turn duplicates of all your files (photos, documents) into clones, look at [Hyperspace](https://hypercritical.co/hyperspace/).

epura focuses on developer and local-AI clutter, and on explaining what it finds.

## Contributing

The most useful contribution is teaching epura a folder it doesn't recognize, which takes about five minutes: see [CONTRIBUTING.md](CONTRIBUTING.md). If it ever offers to delete something it shouldn't, please report it privately ([SECURITY.md](SECURITY.md)).

## License

MIT
