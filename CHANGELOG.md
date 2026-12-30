# Changelog

Notable changes to epura. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.9.0] - 2026-12-30

### Added

- Install the terminal command with `pip install epura`. The old package, `disksage`, now installs Epura.
- Agents, a new screen in the Mac app: which Claude Code and Codex sessions work, wait for you or have finished, what changed in their folders line by line, and whether that's committed and pushed. It warns when two work in one folder.
- Keep what agents delete, off until you turn it on: before an agent's command deletes files or throws away changes, Epura copies them, and Put Back returns them for a week.
- Remove the copies of projects (Git worktrees) agents left behind. Only ones with nothing to lose can go.
- Overview explains Memory, Heat and Battery as well as Storage: the last hour, which app, agent or command is behind it, and what to do about it. Battery shows how much time each one costs you.
- Stop a test run, build or dev server from Heat or Battery. It asks first, works like Control-C, and never forces.
- Park several apps at once. Each is checked again before it's asked to quit.
- Memory, a new screen in the Mac app: see what memory each app holds, helpers included, quit big apps you aren't using, and reopen them later. Nothing is ever forced to quit. Apps in use, or that can't be checked, are refused, and a browser is offered only in the cases where its tabs were tested to come back.

### Changed

- `epura` in the terminal is redesigned, and it's for storage only. It opens with what can go safely and a bar of your disk, uses the app's words and colors (Safe to remove, Check first), and offers to clean just the safe things with one key.
- The terminal's checklist fills the window: tick a whole group from its heading, find with `/`, show an item in Finder with `o`, see the running total at the top and what will happen to the highlighted item at the bottom.
- Before anything is cleaned, the terminal says what is deleted now and what goes to the Trash. Afterwards it says how much free space went up, and what's still in the Trash.
- `epura -h` shows the same short guide as `epura help`.
- Every list in the Mac app looks and works the same way: one card, the same rows, the same highlight.
- Every button, card and row in the Mac app answers the pointer.
- Less on each screen, with everything still there: Overview says what can go instead of repeating the free space, details have one row of buttons, and Downloads names how many files wait for each folder.
- The first time it opens, the Mac app says what it does and that macOS will ask about your folders, before it scans anything.
- History is one list in plain words. Clean-ups of Downloads on the same day are one line, a click shows what was in it, and the weekly chart is behind By Week.
- Rescan is a button with its name on it, and says when it's scanning.
- The Mac app's screens are arranged like the window on the website, with everything they could do before. Text and rows are larger, the chosen place in the sidebar is blue, and an item's details fill the right side instead of floating in a card.
- AI Models, Venvs & Packages, Projects and Docker & Tools open with one line that says how much is there.
- Copies of one AI model have the same colors in every app that keeps it, marked as an extra copy or the one that stays. Share One Copy does all of them at once; right-click an extra copy to do just that one.
- Overview's Make Room is one list, what's safe first. Its two sides end level.
- Downloads shows a few of the files it would sort, and Clear Out says it has duplicates and old installers.

### Fixed

- `epura grew --json` prints `null` instead of a sentence when there is nothing to compare with yet.
- Names with [brackets] are shown whole in the terminal.
- The window opens where you left it, without jumping, and comes back into view if that display is gone.
- Closing the window while Epura is still working asks once, and Keep Going brings the window back.
- Quitting stops scans at once instead of letting them finish unseen.

## [0.8.0] - 2026-12-28

### Added

- A new icon: a mint feather on black.
- Back and Forward on every screen of the Mac app (⌘[ and ⌘]). In the disk map each folder is a stop, and a button on the map itself leads out one folder.
- Move something to the Trash right from the disk map, with a way back in History. What apps, tools, iCloud or Git still need is refused, with the reason.
- Show in Disk Map, from any list and from what grew on the Overview.
- Sort Apps by size, last use or name. ⌘F finds in any list. Lists export as a spreadsheet as well as JSON.
- Remove all models of a store that shares files between them. Choose which sorting rule is checked first.

### Fixed

- An excluded file or folder also protects the folders around it, and Compress and shared packages leave it alone too.
- Emptying the Trash automatically never counts what was put there before you turned it on.
- Put Back no longer takes another file that has the same name in the Trash.
- A pyenv version that a virtual environment runs on isn't offered.
- Saving the AI settings keeps the key, and they open on what's saved.
- An installer counts as used only when its whole name matches an app that's at least as new. Downloads still being written aren't called unfinished.
- Sizes say what removing something really frees: files that share their bytes with others elsewhere aren't counted.
- "Why isn't more free?" adds up to the disk, and History counts neither what's still in the Trash nor what was stored the normal way again.
- Apps counts data that two apps use, and lists it with both. It used to be missing from the size.
- Choosing a folder where there's nothing to clean or compress leaves a way back to the whole disk.
- Clean Up still lists everything when the AI can't be reached, and looks again after its sizes or your exclusions change.
- In Apps, green is what can go (caches) and amber what can't be downloaded again (saves and settings), as on every other screen. They were the other way around.
- AI Models draws every model the same width: a small one could look bigger than a large one.
- The Overview's main button leads to whatever makes the most room safely.
- History always shows how many items and when, and long names keep their ending. Tick boxes in Downloads can be seen on white previews.
- In a small window the Overview no longer cuts its words off. Names on the disk map stay inside their pieces and can be read in a light window.
- The old monthly reminder from disksage is replaced by epura's.
- A folder on the disk map stays when a Git project anywhere in it has work that's only there, also in a linked worktree, a bare repository or a stash. So do the folders your Python, Node, Rust and other tools run from, and epura's own history.
- An exclusion works however it's typed: in other capitals, with accents, with brackets in the name, with `..` or through a link.
- An installer such as "Firefox 151.dmg" isn't called used while 150 is installed.
- Put Back and emptying old items still work after macOS gives the disk another number.
- Copying a big file in Finder no longer hides both from Large files. Copies that have changed since count only what's their own.
- The disk map and Overview look again after something is put back or the Trash is emptied, also while they're open. A scan that was stopped to remove something is picked up again.
- Scanning again and again no longer makes the app use more and more memory.
- Back skips folders that are gone. Accents in exported spreadsheets open right in Excel.

## [0.7.0] - 2026-12-27

### Added

- Sort downloads by your own rules (site, name, kind or size), each previewed before you save it. Epura suggests a folder when many files came from one site.
- Undo sorting for one file, one day, or everything since a day. Files go back even if you've edited them, never over another file, and ones you've moved or deleted are left alone.
- `epura auto` and the app's Automatic settings: sort new downloads, keep some space free, empty what Epura put in the Trash, and notice what a removed app leaves behind. All of it is off until you turn it on.
- Apps: what each app takes with its caches and settings, removal together with the parts you pick, and what removed apps left behind. Folders that several apps share are never offered.
- Take large files off this Mac when iCloud has all of them and you haven't opened them for a month.

### Changed

- The disk map opens at once with the last scan, even after a restart, and keeps the folder you were in. It's measured again behind that only when much has changed or it's more than six hours old, or when you press Scan Again.
- Sorting has a folder for every file: web pages, code, books and fonts get their own, and anything else goes to Other. Downloads that other programs have paused stay put.
- Downloads in the Mac app opens on sorting. It shows what goes where before you click, and has Undo right after.
- Sorting hundreds of files takes under a second instead of many.
- Confirm more while something is still being deleted: it waits its turn, and what hasn't started can be cancelled. Quitting asks first.
- Caches that a tool keeps read-only, such as virtualenv's, can be deleted. When something can't be, the app says why in plain words.
- The Mac app is redesigned: a new Overview, disk map, Clean Up with a slider for the space you need, thumbnails in Downloads, before and after bars in Compress, and a chart of what each week saved in History.
- History is ⌘Y, and the shortcuts from Compress to Docker & Tools move up by one for the new Apps screen.

## [0.6.0] - 2026-12-25

disksage is now **epura**: same tool, new name. Entries below this one use the old name.

### Renamed

- The command and the PyPI package are `epura`. The `disksage` package stays: it installs epura, and `disksage` keeps working as a command.
- Settings and history move from `~/.config/disksage` and `~/.local/state/disksage` to epura's folders the first time it runs, with links left at the old paths. `DISKSAGE_…` variables still count, and `epura watch --install` replaces the old monthly reminder.

### Added

- `epura need 30GB` gets you to that much free space while giving up as little as possible. It plans cheapest first: what's already in the Trash, caches, extra copies of files, rebuildable folders in stale projects, old language versions, rebuildable folders in active projects, then local models. It stops as soon as the target is reached and says how far short it is if it can't get there. Your own files, AI guesses and anything git tracks never go into a plan. `--dry-run` shows the plan only.
- `epura projects`: every project with its size, how much of it rebuilds itself, when you last worked on it, and its git state (uncommitted, unpushed, stashed, and ignored files that aren't rebuildable, like `.env` or `data/`).
  - `--slim` removes only what rebuilds itself.
  - `--archive` moves whole projects to the Trash. It's offered only when git has all of the project and nobody has touched it for 90 days, and the remote is checked before anything moves.
  - `--restore NAME` brings an archived project back from the Trash, or by cloning it again.
- `epura grew` says which folders grew and shrank since the last snapshot, and how much changed in places epura can't measure. The monthly reminder now takes a snapshot too and names what grew most.
- `epura docker` lists unused images, stopped containers, unused volumes and the build cache one by one, each removed with Docker's own command.
- `epura xcode` lists DerivedData per project (flagging projects that are gone), unavailable, never-booted and idle simulators, old simulator runtimes, and older device support files.
- `epura history` shows every change epura made. `epura undo` puts the last run's trashed items back where they were, if they're still in the Trash and nothing has taken their place.
- `epura compress`: stores Pythons, conda, Homebrew packages, editor extensions, SDKs and apps compressed on disk (APFS compression, as macOS does for its own apps). Nothing is deleted, every file keeps its bytes, permissions and dates, and apps still pass Gatekeeper. Each copy is checked byte for byte before it replaces the original with one atomic rename. Databases, disk images, logs, models, archives, open apps, files changed in the last day and synced folders are left alone. `--dry-run` measures by compressing a sample; `--undo PATH` stores files plain again. On the Mac it was tested on it saved 7.8 GB.
- Folders left behind by apps you've removed. A folder in `~/Library/Application Support` that no installed app uses gets its own line, "app is gone", and its own section in the checklist. Apps are found with Spotlight wherever they are (`~/Applications`, `~/Downloads`, a game launcher's folder) and matched by bundle id, name, executable and words of them. A folder counts only if no command-line tool, Homebrew package, audio plug-in, launch agent or `/Library/Application Support` folder carries its name, it isn't Apple's, and nothing in it changed for 60 days. It's CHECK, never pre-ticked, goes to the Trash, and isn't counted in the headline.
- epura looks inside a folder before judging it by its name. Game worlds and saves, a database server's data, a git repository, keys and project files keep a folder from ever being offered as a leftover, and the reason is shown ("holds 3 Minecraft worlds"). Folders named `Cache`, `Cache_Data` or `CachedData` are CACHE when their layout shows Chromium or Electron wrote them, and stay CHECK otherwise.
- New finds: Chrome's on-device AI models (Gemini Nano, about 4 GB), Spotify's downloaded update, and Minecraft's game files (assets, libraries, versions, runtime), which the launcher downloads again. Worlds in `saves/` are never offered.
- A cache whose app is open right now isn't pre-ticked, and says to quit the app first.

- `epura roots` lists the folders epura looks for projects in, and `--add DIR` adds your own. More common names are found by themselves: `~/dev`, `~/workspace`, `~/Sites`, `~/github`, `~/go/src` and others.
- Old Node, Python and Rust versions name the project that asks for them (`.nvmrc`, `.node-version`, `.python-version`, `.tool-versions`, `rust-toolchain`), and `need` never plans one a project asks for.
- `--json` for `need`, `docker`, `xcode` and `history`.
- `epura completion zsh|bash|fish` prints a Tab-completion script.
- `epura undo --dry-run`, and `epura history` shows the ids that `epura undo --run` takes.
- New finds in projects: CocoaPods' `Pods`, Swift's `.build`, `.svelte-kit`, `.angular`, `.parcel-cache`, `.dart_tool`, `.tox`, `.nox` and `.terraform`. New caches: pre-commit, pnpm, Yarn Berry, Corepack, golangci-lint, Composer, Ivy, NuGet, Terraform providers, Vagrant boxes, minikube, Puppeteer and Whisper.

### Changed

- `~/Library/Caches` is CACHE, as macOS defines it: only what an app can rebuild. Folders there holding account, sync or download state (iCloud, Wallet, Family Sharing, the App Store, OneDrive, SharePoint) stay CHECK. Apps' downloaded updates (`*-updater`, `*.update`) are CACHE.
- A Service Worker folder is offered by its caches only (`CacheStorage`, `ScriptCache`). Its `Database` holds sites' registrations, which web apps' notifications need.
- Matching a folder to an installed app needs a whole word in common (camelCase split, so `UnityHub` matches Unity Hub), and command-line tools match only by their full name. Before, the `open` and `launch` commands made OpenEmu and TLauncher look installed.

### Removed

- `explore`. It browsed folders but didn't help you decide anything; `epura projects` and `epura grew` answer the questions it was meant to.

### Fixed

- A git that failed or timed out counted as "git tracks nothing here" and "nothing unpushed", so a committed `build/` could be pre-ticked and a project could look fully pushed. Now epura says git couldn't tell, never pre-ticks or plans such a folder, and never archives such a project.
- `projects` and `scan` no longer make macOS download files from iCloud. `git status` in a project that "Optimize Mac Storage" had moved to iCloud waited minutes for each one, and filled the disk. epura now asks macOS not to download anything while it looks, and says which projects are partly in iCloud.
- `projects` listed every project twice, and doubled the total, when `~/Projects` also answers to `~/projects` (the default on a Mac).
- A project with linked `git worktree` folders is no longer offered for archiving: moving it would break them.
- `--root` with a folder that doesn't exist is an error. It used to report that there was nothing to clean. `--root .` and `--root=~/code` work, and `clean` reuses their scan.
- `epura compress FOLDER` offers a folder you name when it would save 1 MB or more. Below 50 MB it used to say the files don't compress, even for plain text. When every file is too new to touch, it now says that instead.
- `clean` no longer suggests `epura dedupe` for models it has just removed.
- Two runs in the same second of one process no longer share an id, which `undo` would have mixed up.
- A mistyped command suggests the right one, `need 1..5GB` explains itself, and `ignore` points out a path that isn't there.
- A leftover offered whole no longer also lists the folders inside it, so their bytes aren't counted twice.
- The caches of Firefox, Arc, Comet, Edge, Vivaldi and Chromium, uv's cache and npx's package cache are now known caches. They used to be marked CHECK and go to the Trash, which left gigabytes out of "nothing lost".
- The headline "Free up to …" counts only what epura can vouch for. "Yours to judge" (app data, your own big files, AI guesses) is listed below it, apart, instead of inflating the number.
- Claude's sandbox images say to quit Claude before removing them.
- Emptying the Trash refuses when `HOME` isn't your account's home folder, since Finder would empty a different Trash than the one epura used.
- The test suite no longer empties your real Trash. Tests that answered "y" to every prompt reached Finder's "empty trash" on macOS.

## [0.5.0] - 2026-12-07

### Added

- `disksage explore`: a map of your disk you move through with the arrow keys. The first screen groups what it found into Projects (each with when you last touched it and how much rebuilds itself), Apps (each app with its data, caches and logs in `~/Library`), Local AI models and your Home folder. Every row opens into what's inside it, down to single files. Your disk is measured once in the background and the screen fills in as it goes. Tick items with space and press `c` for `clean`'s usual confirmation, or press `i` to ignore one.
- `disksage ignore <path>` hides a folder or file from every command, and the scan doesn't look inside it. Globs and `~` work. With no path it lists what's ignored, and `--remove` undoes it. The list is `~/.config/disksage/ignore`.
- `disksage dedupe --packages` stores package files that are identical across virtualenvs and `node_modules` once, as APFS clones. Nothing is deleted, and every project keeps its files. Files that already share their bytes (uv's clones) are skipped, so the number shown is real, and projects in synced folders are left alone.
- More places are recognized: the Cargo registry and git checkouts, Go's build and module caches, CocoaPods, Bun, Deno, TypeScript, node-gyp and JetBrains caches, Gradle distributions, VS Code's extension installers, Flutter's pub cache, Poetry, Android emulators and system images.
- Node, Python and Rust versions installed by nvm, pyenv and rustup are listed one by one as CHECK, except the one you use (the default, and anything on your PATH).
- `go clean -cache`, `bun pm cache rm` and `pod cache clean --all` are listed with the other tools' own cleanups when installed.

## [0.4.3] - 2026-12-06

### Added

- `disksage help` is a short guide: where to start, what every command does, what the words in the lists mean, what disksage never does, and how to undo. `disksage help clean` (or any command) shows that command's options.

### Changed

- Long lines wrap under their own text in every command, not only `why`, and never in the middle of a path or a `command`. Your tools' own cleanup commands are listed one per line. Piped output isn't wrapped.
- The labels for each item say what happens to it: CACHE (rebuilds itself, deleted), COPY (an extra copy, to the Trash), CHECK (look before you tick it, to the Trash) and KEEP. These replace SAFE, DUP, REVIEW and KEEP. The final list before you type 'yes' shows what each item is ("Browser offline cache") instead of a tag.
- After a scan, the question is "Pick what to clean? You choose each item, and nothing is removed until you type 'yes'." instead of "Review and clean now?", which read as if it might clean right away.
- When everything you cleaned went to the Trash, disksage says free space hasn't changed yet because it's in the Trash, instead of "went up by 0 B".
- When the Trash can't be emptied, disksage says why (cancelled, no permission to control Finder, or an item in use) instead of showing Finder's error code.
- Checklist rows fit narrow terminals: the label shortens too, so a row never wraps and breaks the checklist.

### Fixed

- `disksage downloads` no longer lets every copy of a file go: ticking "all" ticked the copy meant to stay as well. When every copy of a file is ticked, it asks to keep one (Enter keeps it).
- The monthly reminder survives `brew upgrade`. It started the Python inside Homebrew's versioned folder, which the upgrade deletes, and failed without a word. It now starts Homebrew's stable path, writes errors to a log instead of discarding them, and `disksage watch` repairs a reminder that can't run. `disksage doctor` says whether the reminder works.
- Something you deleted between the scan and `clean` shows as "already gone", not "skipped (protected)".
- `downloads --sort` writes its undo record before each move, all at once, so a crash or power cut mid-sort can still be undone.
- "Yours to judge" in the summary was white, so it disappeared on a light terminal. Every color is now one the terminal's own theme sets, light or dark, and both checklists use the same colors.

## [0.4.2] - 2026-12-06

### Changed

- Counts read like sentences everywhere: "1 file", "31 folders", "1 item above carries a git warning", instead of "file(s)".
- `disksage why` has color, like `scan`: bold headings, green checks, yellow warnings. Long lines wrap under their own text instead of at the left edge.
- `disksage --help` lists `scan`, `clean` and `why` first, each with a one-line description (`scan` and `clean` had none), and shows `downloads --sort`.
- `disksage downloads` no longer says "of the rest" or "the other" when nothing else was listed before.

### Fixed

- `disksage why` no longer lists tiny places (a 4 KB `~/.gitconfig`) as rows. Places under 100 MB are added up into one "other places" line.
- The Homebrew formula's test checks for what `why` prints now, so the formula is built and tested again on each release. 0.4.1's formula installed fine, but its test still looked for the old wording.

## [0.4.1] - 2026-12-06

### Changed

- `disksage why` now says where your space is, with sizes. It shows macOS's own parts (the locked system, startup files and downloaded updates, swap), then your apps and files folder by folder, with the biggest apps inside `~/Library/Application Support`, and one total for what macOS keeps private (Mail, Messages, sandboxed apps). Below that, a ✓ or ! for each thing that can keep space after you delete, and numbered steps for what to do. It takes about half a minute and only reads.
- When macOS has downloaded an update and is waiting to install it, `why` says so: its files and snapshot hold space until it's installed.

## [0.4.0] - 2026-12-06

### Added

- `disksage why` explains why free space rose by less than you deleted. It shows purgeable space (what macOS frees by itself when an app needs room), Time Machine and Software Update snapshots, what's in the Trash, iCloud Drive catching up, Docker's reclaimable space, and Xcode simulator runtimes you haven't used in 6 months, each with what would free it. It only reads, and `--json` works.
- `disksage downloads --sort` files the loose files in `~/Downloads` into `PDFs/`, `Slides/`, `Images/`, `Installers/` and other folders. Nothing is deleted, no file overwrites another, unfinished and just-downloaded files stay put, and `disksage downloads` still finds sorted files. `--undo-sort` puts them all back.
- `disksage watch --install` sets up a monthly (or `--every week`) macOS notification: free space and how much Downloads collected since last time. It never deletes anything. `--uninstall` removes it, and `disksage watch` prints the same text.
- Xcode Archives and watchOS device support files are listed in `scan`, as yours to judge, and iOS device support files now have a label.
- A Homebrew formula: each release now builds it from PyPI, installs and tests it on a Mac, and attaches it to the GitHub release (`packaging/brew_formula.py`).
- The README shows a real `scan` (rendered from the demo home in `demo/`).

### Changed

- On macOS, items go to the Trash through the system's own `FileManager.trashItem`, the way current Mac apps do it, instead of send2trash's deprecated Carbon call. Nothing extra to install: it's called with ctypes. If macOS refuses, the old route gets a try before the error is shown (it has worked on iCloud Drive where the new one didn't), and on other systems send2trash is used as before.
- After `clean` or `downloads`, a line points to `disksage why` in case free space rose by less than expected.

### Fixed

- `scan` suggested `xcrun simctl delete unavailable` on Macs with only the Command Line Tools, where it fails: simctl comes with Xcode. It's suggested only when simctl is there.

## [0.3.1] - 2026-12-06

### Fixed

- When identical files are found in `~/Downloads`, the one that stays is the one with the tidier name: `main.tex` over `main 2.tex`, `notes.pdf` over `notes copy.pdf` or `notes (1).pdf`, even if the copy arrived first.
- Two identical installers for an app you already have are both listed as installers. Before, one was listed as a copy of the other while that other was ticked too, so the "file that stays" didn't stay.
- Long file names show in full in the `downloads` checklist. The note after a name (such as "same as …") is shortened first.

### Added

- Safari's unfinished downloads (`file.zip.download` folders that stopped more than a day ago) are offered with the other unfinished downloads. Ones that may still be running are left alone.

## [0.3.0] - 2026-12-06

### Added

- `disksage downloads` tidies the loose files in `~/Downloads`. It groups them into exact copies (`report (1).pdf` with the same contents as `report.pdf`; the original stays), installers for apps already in `/Applications`, downloads that never finished, and everything else, least recently used first. Each file shows where it was downloaded from and when you last opened it, both read from what macOS records. Only the first three groups start ticked, everything goes to the Trash, and folders in Downloads are never offered: they may be projects or apps you unzipped. `--dry-run` and `--json` work as elsewhere.
- `scan` mentions `disksage downloads` when `~/Downloads` has 20 or more loose files.

## [0.2.2] - 2026-12-06

### Fixed

- `clean` no longer hangs on project folders in iCloud Drive. With "Desktop & Documents Folders" turned on, moving a big `node_modules` or venv out of `~/Desktop` to the Trash waits on iCloud, and on one Mac it waited forever. Rebuildable project folders (a real project's `node_modules`, venv, `build`, …, with nothing git tracks) inside iCloud Drive or another synced folder are now deleted directly, under their own heading in the final review.

### Added

- Anything else in an iCloud Drive folder is marked in the final review: removing it removes it from all your devices, and it may take minutes.
- If one item takes more than 30 seconds, `clean` says what it's waiting for, and Ctrl+C still stops it. Nothing is ever half-moved.

## [0.2.1] - 2026-12-06

### Fixed

- The AI works with Groq again. Groq's firewall refuses Python's default User-Agent with HTTP 403, which disksage reported as "the API key was rejected" even for a valid key. Requests now send a disksage User-Agent, and a firewall refusal is no longer reported as a bad key.
- The model set in `~/.config/disksage/.env` (`DISKSAGE_GROQ_MODEL`, `DISKSAGE_GEMINI_MODEL`) is used. It was read before the config file was loaded, so it was ignored.
- macOS's own personal data is now protected: Contacts, call history, Safari, Calendars, Reminders, accounts, cookies and privacy settings could previously be moved to the Trash.
- An app's whole folder in Application Support (a browser's profiles, a game's saves) is no longer offered for the Trash or counted in "Free up to". Only the caches found inside it are offered. On a test Mac this took 22 GB of app data out of the headline.
- `node_modules`, `venv`, `build`, `target`, … are only pre-ticked when they belong to a project: a `package.json`, `Cargo.toml`, `pyvenv.cfg` or other project file must be there. A folder that only shares the name, like `~/Documents/Sales/target`, is listed as "Folder named target" and never pre-ticked.
- A project counts as touched when any file at its top level changed, not only `package.json` or git's files, so a project you edit without committing isn't called stale.
- The npm cache (`~/.npm/_cacache`) and conda's package cache are found. Both had rules but were never scanned. The conda rule no longer matches any folder called `pkgs`.
- Sizes use decimal units (1 GB = 1,000,000,000 bytes) like Finder and the Storage screen, instead of binary units labelled "GB".

### Changed

- Unrecognized folders go to the AI 40 at a time, so a long list can't overflow one reply.
- The checklist prompt is one short line. A long prompt wrapped, and terminals that can't report the cursor position redrew it as a new copy on every key press.
- `dedupe` reads a model shared by several copies once instead of once per copy.

## [0.2.0] - 2026-11-07

### Added

- `disksage` in a terminal scans, shows a summary, and asks "Review and clean now?", then goes straight to the checklist using the same scan. Piped, it stays the read-only report.
- The summary groups what can be freed by what it costs you (nothing lost, nothing deleted, rebuild if needed, re-download if needed, Docker's own cleanup, yours to judge), then lists the 8 biggest items. `scan --details` shows every item.
- A live file and byte counter while scanning, "Scanned N files in X s" at the end, a spinner per item while cleaning, and progress bars while hashing model files.
- `clean` reuses a scan from the last 10 minutes (`--rescan` to scan again). Only paths and sizes are reused; tiers are always worked out again from the rules.
- Docker's cleanup is a checklist item, with Docker's own numbers.
- `models --paths` and `dedupe --paths` show where files are; by default you see model and file names instead of hashes.
- `disksage models` lists every model file across Ollama, LM Studio and the Hugging Face cache, and finds the same file stored by more than one app.
- `disksage dedupe` replaces duplicate model files with APFS clones: every app keeps a working file, and the bytes are stored once. It verifies contents by SHA-256 first, swaps files atomically, and remembers the clones it made.
- `--dry-run` for `clean` and `dedupe`, and `--json` for `scan` and `models`.
- Docker's own space report in `scan`, and `clean` offers `docker system prune` after asking. `scan` also lists other tools' cleanup commands (Homebrew, Xcode simulators, uv, pnpm, conda, Hugging Face).
- Folders marked with a `CACHEDIR.TAG` file are recognized as caches.
- ML leftovers in projects (`wandb`, `mlruns`, `lightning_logs`, `.ipynb_checkpoints`) are listed as REVIEW.
- CI on macOS and Ubuntu, a release workflow that publishes to PyPI, issue forms, a PR template, CONTRIBUTING.md and SECURITY.md.

### Fixed

- Sizes are bytes on disk, so sparse files and hard links no longer inflate totals.
- A hard-linked file is no longer offered as a duplicate of itself.
- iCloud and other cloud placeholders are skipped, and never downloaded during duplicate checks.
- Hugging Face and PyTorch caches are REVIEW instead of pre-ticked SAFE, and the Hugging Face login token is never offered.
- `clean` frees space right away: caches that rebuild themselves are deleted, your files still go to the Trash, and on macOS you can empty the Trash at the end. The last line shows the measured change in free space.
- `~/.Trash` is no longer offered as an item (it can't be moved into itself).
- Nothing inside a macOS package (Photos libraries, apps, Final Cut and Logic projects, VM bundles) is scanned or offered.
- Folders with git-tracked files get a warning and are never pre-ticked.
- `.turbo` is labelled "Turbo cache".

### Changed

- Paths are shown as `~/…`. Long ones lose their middle but keep whole folder names and the project name.
- Project folders are walked once instead of twice, and Docker and the duplicate-model estimate are checked while the scan runs instead of after it.
- Ctrl+C stops a scan cleanly, and stops `clean` after the current item with a count of what was done.
- The AI labels and explains folders but can never mark anything SAFE. Paths are sent as `~/…`, so your username isn't shared.
- Duplicates start unticked, and project folders like `node_modules` are pre-ticked only when the project hasn't been touched for 30 days.
- The first run shows results straight away; the scan suggests `disksage setup` when an AI could identify more.
- Protected: iCloud Drive, cloud-sync folders, iPhone backups and credential folders (`~/.ssh`, `~/.aws`, `~/.config`, …).
- Dropped the `openai` dependency: one standard-library HTTP request talks to every provider, and every dependency is pure Python.
- Requires Python 3.10 or newer.

### Security

- Choosing "No AI" in `disksage setup` turns the AI off. Before, a running local model server, or a Groq or Gemini key exported in your shell, was still used, and the paths and sizes of unrecognized folders were sent to it.
- A cloud provider is used only when you choose it in `disksage setup` or with `--provider`. A Groq or Gemini key that's set in your shell for another tool is no longer used on its own.
- disksage no longer reads a `.env` file from the folder you run it in. A `.env` in a cloned project could pick the server that received your folder paths. Settings live in `~/.config/disksage/.env`, and variables set in your shell still work.
- The settings file that holds your API key is created readable only by you. Before, the key was written first and the file made private afterwards.

## [0.1.0] - 2026-09-29

- First release.
