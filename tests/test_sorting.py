"""Sorting downloads: rules, what never moves, and every way back."""

import json
import os
import plistlib
import sys
import threading
import time
import unicodedata

import pytest

from epura import downloads, rules, workspace

LONG_AGO = time.time() - 86400
mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")


@pytest.fixture
def place(monkeypatch, tmp_path):
    """A Downloads folder, with sites and state of its own."""
    root = os.path.realpath(tmp_path) + "/Downloads"
    os.mkdir(root)
    sites = {}
    monkeypatch.setattr(downloads, "DOWNLOADS", root)
    monkeypatch.setattr(downloads, "SORT_LOG", str(tmp_path / "state/sort.json"))
    monkeypatch.setattr(downloads, "installed_apps", lambda folders=None: {})
    monkeypatch.setattr(rules, "RULES", str(tmp_path / "config/downloads.json"))

    def read(path, name, limit=0):
        site = sites.get(os.path.basename(path))
        if site and name.endswith(b"kMDItemWhereFroms"):
            return plistlib.dumps(site, fmt=plistlib.FMT_BINARY)
        return None
    monkeypatch.setattr(downloads.xattrs, "read", read)

    class Place:
        path = root

        def add(self, name, body=b"x", site=None, when=LONG_AGO):
            file = os.path.join(root, name)
            os.makedirs(os.path.dirname(file), exist_ok=True)
            with open(file, "wb") as fh:
                fh.write(body)
            os.utime(file, (when, when))
            if site:
                sites[os.path.basename(name)] = site
            return file

        def rule(self, by, value, folder):
            book = rules.load()
            book.rules.append(rules.checked(by, value, folder))
            rules.save(book)

        def plan(self):
            files = downloads.collect(root)[0]
            return {os.path.relpath(a, root): os.path.relpath(b, root)
                    for a, b in downloads.plan_sort(files, root)}

        def sort(self, **about):
            files = downloads.collect(root)[0]
            return downloads.apply_sort(downloads.plan_sort(files, root), root, **about)

        def tree(self):
            return sorted(os.path.relpath(os.path.join(d, n), root)
                          for d, _, names in os.walk(root) for n in names)
    return Place()


# ---- rules ----

def test_your_rules_come_before_the_kind_and_the_first_one_wins(place):
    place.add("Invoice 7.pdf")
    place.add("mock.png", site=["https://cdn.example.net/a", "https://www.figma.com/file/1"])
    place.add("plain.pdf")
    place.add("huge.zip", b"0" * 2_000_000)
    place.rule("name", "invoice", "Money/Invoices")
    place.rule("kind", "PDF", "Papers")
    place.rule("site", "https://figma.com/", "Design")
    place.rule("size", "1.5", "Big")
    assert place.plan() == {"Invoice 7.pdf": "Money/Invoices/Invoice 7.pdf",
                            "plain.pdf": "Papers/plain.pdf",
                            "mock.png": "Design/mock.png", "huge.zip": "Big/huge.zip"}


def test_a_site_rule_covers_its_subdomains_and_not_lookalikes(place):
    rule = rules.checked("site", "figma.com", "F")
    file = downloads.DownloadFile("/x/a.png", 1, 1, 0)
    for host, fits in {"figma.com": True, "s3.figma.com": True, "notfigma.com": False,
                       "figma.com.evil.org": False}.items():
        file.hosts = (host,)
        assert rule.fits(file) is fits


@pytest.mark.parametrize("folder", ["", "  ", "/", "../Other", "a/../../b", "a//b", ".hidden",
                                    "x:y", "New\nline", "n" * 300, "Thing.app", "/etc",
                                    "~/Library/Caches/x", "~/.ssh/x", "~"])
def test_a_rule_cannot_lead_anywhere_unexpected(folder):
    with pytest.raises(rules.Refused):
        rules.checked("name", "x", folder)


@pytest.mark.parametrize("by,value", [("site", "figma"), ("site", "a b.com"), ("size", "-1"),
                                      ("size", "nan"), ("size", "big"), ("kind", "Nonsense"),
                                      ("name", " "), ("owner", "x")])
def test_a_rule_that_makes_no_sense_is_refused(by, value):
    with pytest.raises(rules.Refused):
        rules.checked(by, value, "F")


def test_a_broken_rules_file_is_kept_aside_not_lost(place):
    os.makedirs(os.path.dirname(rules.RULES))
    with open(rules.RULES, "w") as fh:
        fh.write("{ my rules")
    assert rules.load() == rules.Book()
    place.rule("name", "a", "A")
    assert open(rules.RULES + ".unreadable").read() == "{ my rules"
    with open(rules.RULES, "w") as fh:
        json.dump({"rules": [{"by": "name", "value": "a", "folder": "../up", "id": "1"}, 7,
                             {"by": "name", "value": "b", "folder": "B", "id": "2"}],
                   "off": "PDF"}, fh)
    assert [r.folder for r in rules.load().rules] == ["B"] and rules.load().off == []


def test_an_existing_folder_keeps_its_spelling_and_accents_match(place):
    os.mkdir(os.path.join(place.path, "pdfs"))
    place.add(unicodedata.normalize("NFD", "Résumé.pdf"))
    place.add("b.png")
    assert set(place.plan().values()) >= {"Images/b.png"}
    assert any(v.startswith("pdfs/") for v in place.plan().values())
    place.rule("name", unicodedata.normalize("NFC", "RÉSUMÉ"), "CV")
    assert any(v.startswith("CV/") for v in place.plan().values())


def test_a_kind_can_be_left_loose(place):
    place.add("a.pdf")
    place.add("b.png")
    rules.save(rules.Book(off=["PDF"]))
    assert place.plan() == {"b.png": "Images/b.png"}


def test_a_site_with_many_files_is_suggested_until_ruled_or_refused(place):
    for n in range(6):
        place.add(f"{n}.png", bytes([n]), site=["https://x.cdn.net/1", "https://figma.com/f"])
    for n in range(9):
        place.add(f"l{n}.png", site=["http://127.0.0.1:8000/x"])
    files = downloads.collect(place.path)[0]
    assert downloads.suggest(files, rules.Book()) == ("figma.com", 6)
    assert downloads.suggest(files, rules.Book(no_thanks=["Figma.com"])) == ("", 0)
    book = rules.Book([rules.checked("site", "figma.com", "F")])
    assert downloads.suggest(files, book) == ("", 0)


# ---- what stays put ----

def test_downloads_that_are_not_finished_stay(place):
    place.add("a.pdf")                              # Firefox: an empty file and its .part
    place.add("a.pdf.part")
    place.add("b.zip.crdownload")
    place.add("c.pdf", when=time.time())
    os.mkdir(os.path.join(place.path, "d.zip.download"))
    place.add("e.pdf")
    place.rule("name", ".", "All")                  # even a rule that fits everything
    assert place.plan() == {"e.pdf": "All/e.pdf"}


def test_folders_links_and_hidden_files_stay(place):
    place.add("project/main.pdf")
    place.add(".secret.pdf")
    os.symlink("/etc/hosts", os.path.join(place.path, "link.pdf"))
    place.add("real.pdf")
    assert set(place.plan()) == {"real.pdf"}


def test_something_else_called_pdfs_is_not_sorted_into(place, tmp_path):
    place.add("a.pdf")
    place.add("b.png")
    place.add("PDFs")                               # a file with the folder's name
    os.mkdir(tmp_path / "elsewhere")
    os.symlink(tmp_path / "elsewhere", os.path.join(place.path, "Images"))
    assert place.plan() == {"PDFs": "Other/PDFs"}   # the file itself is just another file


def test_a_move_never_lands_on_an_existing_file(place):
    a = place.add("a.pdf", b"mine")
    b = place.add("PDFs/a.pdf", b"yours")
    with pytest.raises(OSError):
        downloads._move(a, b)
    assert open(b, "rb").read() == b"yours" and os.path.exists(a)


def test_one_file_that_cannot_move_does_not_stop_the_rest(place, monkeypatch):
    place.add("a.pdf")
    place.add("b.pdf")
    real = downloads._move

    def refuse(src, dst):
        if src.endswith("a.pdf"):
            raise PermissionError(1, "Operation not permitted")
        real(src, dst)
    monkeypatch.setattr(downloads, "_move", refuse)
    problems = []
    assert len(place.sort(problems=problems)) == 1
    assert problems == ["a.pdf: Operation not permitted"]
    assert [m.dst for m in downloads.sorted_moves(place.path)] == [place.path + "/PDFs/b.pdf"]


# ---- the way back ----

def test_put_one_file_back_and_the_rest_stay_sorted(place):
    for name in ("a.pdf", "b.pdf", "c.png"):
        place.add(name)
    place.sort()
    assert downloads.put_back({place.path + "/PDFs/a.pdf"}, place.path) == (1, [])
    assert place.tree() == ["Images/c.png", "PDFs/b.pdf", "a.pdf"]
    assert downloads.put_back(root=place.path) == (2, [])
    assert place.tree() == ["a.pdf", "b.pdf", "c.png"]
    assert not os.path.exists(place.path + "/PDFs")


def test_a_taken_name_comes_back_with_a_number(place):
    place.add("invoice.pdf", b"march")
    place.sort()
    place.add("invoice.pdf", b"april")
    place.sort()
    place.add("invoice.pdf", b"may")
    assert downloads.put_back(root=place.path) == (2, [])
    assert place.tree() == ["invoice 2.pdf", "invoice 3.pdf", "invoice.pdf"]
    assert open(place.path + "/invoice.pdf", "rb").read() == b"may"


def test_a_file_you_moved_on_is_skipped_and_others_come_back(place):
    place.add("a.pdf")
    place.add("b.pdf")
    place.sort()
    os.rename(place.path + "/PDFs/a.pdf", place.path + "/PDFs/renamed.pdf")
    assert [m.here for m in downloads.sorted_moves(place.path)].count(False) == 1
    assert downloads.put_back(root=place.path) == (1, [])
    assert place.tree() == ["PDFs/renamed.pdf", "b.pdf"]       # your file, your folder


def test_a_folder_that_was_yours_is_never_removed(place):
    os.mkdir(place.path + "/PDFs")
    place.add("a.pdf")
    place.add("b.png")
    place.sort()
    downloads.put_back(root=place.path)
    assert os.path.isdir(place.path + "/PDFs") and not os.path.exists(place.path + "/Images")


def test_logs_from_before_dates_still_undo(place):
    place.add("PDFs/a.pdf")
    place.add("b.pdf")
    os.makedirs(os.path.dirname(downloads.SORT_LOG))
    with open(downloads.SORT_LOG, "w") as fh:
        json.dump({"root": place.path, "folders": [place.path + "/PDFs"],
                   "moves": [[place.path + "/a.pdf", place.path + "/PDFs/a.pdf"]]}, fh)
    place.sort()
    old = [m for m in downloads.sorted_moves(place.path) if not m.when]
    assert len(old) == 1 and len(downloads.sorted_moves(place.path)) == 2
    data = json.load(open(downloads.SORT_LOG))
    assert all(len(m) == 2 for m in data["moves"])              # an older Epura can read it too
    assert downloads.put_back(root=place.path) == (2, [])
    assert place.tree() == ["a.pdf", "b.pdf"]


@pytest.mark.parametrize("text", ["", "[]", "{", '{"root": 5}', '{"root": "/x", "moves": 3}',
                                  '{"root": "ROOT", "moves": [1, ["a"], [1, 2]], "folders": [9],'
                                  ' "about": 4, "kept": []}'])
def test_a_damaged_log_never_stops_sorting(place, text):
    os.makedirs(os.path.dirname(downloads.SORT_LOG))
    with open(downloads.SORT_LOG, "w") as fh:
        fh.write(text.replace("ROOT", place.path))
    place.add("a.pdf")
    assert downloads.sorted_moves(place.path) == []
    assert len(place.sort()) == 1
    assert downloads.put_back(root=place.path) == (1, [])


def test_sorting_another_folder_keeps_the_first_ones_way_back(place, tmp_path):
    place.add("a.pdf")
    place.sort()
    other = os.path.realpath(tmp_path) + "/usb"
    os.mkdir(other)
    file = other + "/z.png"
    open(file, "w").close()
    os.utime(file, (1, 1))
    downloads.apply_sort([(file, other + "/Images/z.png")], other)
    assert downloads.sorted_folders(place.path) == [place.path + "/PDFs"]
    assert downloads.put_back(root=place.path) == (1, [])
    assert os.path.exists(place.path + "/a.pdf") and not os.path.exists(file)
    assert downloads.put_back(root=other) == (1, []) and os.path.exists(file)


def test_two_sorts_at_once_lose_nothing(place):
    for n in range(40):
        place.add(f"{n}.pdf", bytes([n]))
    files = downloads.collect(place.path)[0]
    moves = downloads.plan_sort(files, place.path)
    threads = [threading.Thread(target=downloads.apply_sort, args=(part, place.path))
               for part in (moves[::2], moves[1::2], moves)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(downloads.sorted_moves(place.path)) == 40
    assert downloads.put_back(root=place.path) == (40, [])
    assert len([t for t in place.tree() if "/" not in t]) == 40


def test_the_log_forgets_what_is_long_gone(place, monkeypatch):
    place.add("a.pdf")
    place.sort()
    os.remove(place.path + "/PDFs/a.pdf")
    monkeypatch.setattr(downloads, "FORGET", -1)
    place.add("b.pdf")
    place.sort()
    assert [os.path.basename(m.dst) for m in downloads.sorted_moves(place.path)] == ["b.pdf"]


def test_a_rule_may_file_things_elsewhere_in_your_home_folder(place):
    with_home = os.path.join(rules.HOME, "Receipts")
    os.makedirs(with_home, exist_ok=True)
    place.add("receipt.pdf")
    place.rule("name", "receipt", "~/Receipts")
    if os.stat(rules.HOME).st_dev != os.stat(place.path).st_dev:
        pytest.skip("the test home is on another disk")
    place.sort()
    assert os.path.exists(with_home + "/receipt.pdf")
    assert downloads.sorted_folders(place.path) == []       # not counted as Downloads
    assert downloads.put_back(root=place.path) == (1, [])
    assert os.path.isdir(with_home) and place.tree() == ["receipt.pdf"]


# ---- through the window ----

def ask(mode, **values):
    return workspace.dispatch(dict(mode=mode, **values))


def test_the_window_lists_and_undoes_single_files(place):
    place.add("a.pdf")
    place.add("b.png")
    place.sort(auto=True, batch="one")
    report = ask("sorting")
    about = json.loads(report["summary"])
    assert {r["name"] for r in report["rows"]} == {"a.pdf", "b.png"}
    assert {r["tag"] for r in report["rows"]} == {"one"}
    pdfs = next(s for s in about["spots"] if s["folder"] == "PDFs")
    assert pdfs["files"] == 1 and about["settings"]["sort"] is False
    row = next(r for r in report["rows"] if r["name"] == "a.pdf")
    result = ask("sorting", ids=[row["id"]], confirm="yes")
    assert result["done"] == [row["id"]]
    assert place.tree() == ["Images/b.png", "a.pdf"]
    assert downloads.kept_loose(place.path) == {place.path + "/a.pdf"}


def test_rules_are_added_tried_and_removed_from_the_window(place):
    place.add("Invoice.pdf")
    fits = ask("rule", op="try", by="name", value="invoice")
    assert [r["name"] for r in fits["rows"]] == ["Invoice.pdf"] and rules.load().rules == []

    def change(**values):
        rows = ask("rule", **values)["rows"]
        return ask("rule", **values, ids=[rows[0]["id"]], confirm="yes")["done"]
    new = dict(op="add", by="name", value="invoice", folder="Money")
    assert change(**new)
    with pytest.raises(ValueError, match="already"):
        ask("rule", **new)
    rule = rules.load().rules[0]
    assert change(op="add", id=rule.id, by="name", value="invoice", folder="Bills")
    assert [(r.id, r.folder) for r in rules.load().rules] == [(rule.id, "Bills")]
    assert change(op="off", value="PDF") and rules.load().off == ["PDF"]
    assert change(op="on", value="PDF") and rules.load().off == []
    assert change(op="remove", id=rule.id) and rules.load().rules == []


@mac
def test_a_file_dropped_in_today_arrived_today(tmp_path):
    from epura import xattrs
    file = tmp_path / "old.pdf"
    file.write_text("x")
    os.utime(file, (1, 1))
    assert abs(xattrs.added_time(str(file)) - time.time()) < 60
    assert xattrs.added_time(str(tmp_path / "missing")) is None


def test_undo_after_you_changed_the_sorted_files(tmp_path):
    """Edited and replaced files go back; ones you moved or deleted are left alone."""
    root, log = tmp_path / "Downloads", str(tmp_path / "log.json")
    root.mkdir()
    names = ("edited", "replaced", "moved", "deleted")
    for n in names:
        (root / f"{n}.pdf").write_text("old")
    pdfs = root / "PDFs"
    downloads.apply_sort([(str(root / f"{n}.pdf"), str(pdfs / f"{n}.pdf")) for n in names],
                         str(root), log)
    (pdfs / "edited.pdf").write_text("new words")
    (tmp_path / "other").write_text("another file")
    (tmp_path / "other").replace(pdfs / "replaced.pdf")
    (pdfs / "moved.pdf").rename(tmp_path / "moved.pdf")
    (pdfs / "deleted.pdf").unlink()

    assert downloads.put_back(log=log) == (2, [])
    assert {p.name: p.read_text() for p in root.iterdir()} == {
        "edited.pdf": "new words", "replaced.pdf": "another file"}
    assert (tmp_path / "moved.pdf").read_text() == "old"


def test_no_file_is_left_lying_about(place):
    """Web pages and LaTeX used to stay loose while the app said all was sorted."""
    where = {"page.html": "Web Pages", "link.webloc": "Web Pages", "main 2.tex": "Code",
             "data.JSON": "Code", "novel.epub": "Books", "Inter.ttf": "Fonts",
             "no extension": "Other", "strange.qqq": "Other", "PDF.pdf": "PDFs"}
    for name in where:
        place.add(name)
    assert place.plan() == {n: f"{folder}/{n}" for n, folder in where.items()}
    assert len(place.sort()) == len(where) and place.plan() == {}
    assert downloads.put_back() == (len(where), []) and place.tree() == sorted(where)


def test_paused_downloads_of_other_programs_stay(place):
    for name in ("a.zip.aria2", "a.zip", "b.mkv.!ut", "c.iso.!qB", "d.tmp", "e.bin.xltd"):
        place.add(name)
    assert place.plan() == {}


def test_the_window_says_what_goes_where_and_what_waits(place):
    place.add("a.pdf")
    place.add("b.pdf")
    place.add("page.html")
    place.add("movie.mkv.crdownload")
    place.add("just now.pdf", when=time.time())
    place.add("c.png")
    os.mkdir(place.path + "/My project")
    rules.save(rules.Book(off=["Image"]))
    info = json.loads(workspace.dispatch({"mode": "sorting"})["summary"])
    going = {s["folder"]: (s["next"], s["names"]) for s in info["spots"] if s["next"]}
    assert going == {"PDFs": (2, ["a.pdf", "b.pdf"]), "Web Pages": (1, ["page.html"])}
    assert (info["loose"], info["waiting"], info["arriving"], info["folders"]) == (6, 3, 2, 1)
    # The same files the button sorts.
    assert len(workspace.dispatch({"mode": "sort"})["rows"]) == info["waiting"]


def test_five_hundred_files_sort_in_a_moment(place):
    for i in range(500):
        place.add(f"file {i}.pdf")
    rows = workspace.dispatch({"mode": "sort"})["rows"]
    began = time.time()
    done = workspace.dispatch({"mode": "sort", "ids": [r["id"] for r in rows],
                               "paths": [r["path"] for r in rows], "confirm": "yes"})
    assert len(done["done"]) == 500 and time.time() - began < 20


def test_a_power_cut_halfway_can_be_undone(place, monkeypatch, tmp_path):
    names = [f"{n}.pdf" for n in "abcde"]
    for name in names:
        place.add(name)
    real, moved = downloads._move, []

    def move(src, dst):
        real(src, dst)
        moved.append(dst)
        if len(moved) == 2:                         # the log as the power goes out
            (tmp_path / "then.json").write_bytes(open(downloads.SORT_LOG, "rb").read())
            raise SystemExit
    monkeypatch.setattr(downloads, "_move", move)
    with pytest.raises(SystemExit):
        place.sort()
    monkeypatch.setattr(downloads, "_move", real)
    os.replace(tmp_path / "then.json", downloads.SORT_LOG)
    assert len(place.tree()) == 5 and downloads.put_back() == (2, [])
    assert place.tree() == names


def test_files_that_cannot_go_are_named_and_the_rest_go(place):
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        place.add(name)
    rows = workspace.dispatch({"mode": "sort"})["rows"]
    place.add("a.pdf", b"changed since", when=LONG_AGO + 5)
    place.add("PDFs/b.pdf", b"arrived meanwhile")
    out = workspace.dispatch({"mode": "sort", "ids": [r["id"] for r in rows],
                              "paths": [r["path"] for r in rows], "confirm": "yes"})
    # b's name was taken in the meantime, so it isn't what was reviewed any more.
    assert place.tree() == ["PDFs/b.pdf", "PDFs/c.pdf", "a.pdf", "b.pdf"]
    assert len(out["done"]) == 1 and out["problems"]
    assert open(place.path + "/PDFs/b.pdf", "rb").read() == b"arrived meanwhile"
