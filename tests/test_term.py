"""The checklist every command shares, and how lines are written."""

import pytest

from epura import cli, term
from epura.term import Checklist, Choice, Group

MB = 1024 * 1024


def sheet(n=3, **kw):
    caches = Group("Caches", "apps make these again", tone="green", choices=[
        Choice(value=f"c{i}", name=f"Cache {i}", size=(i + 1) * MB, note=f"~/Library/Caches/{i}",
               why="Comes back. Deleted now.", ticked=True) for i in range(n)])
    models = Group("AI models", "you'd download them again", tone="yellow", choices=[
        Choice(value="m", name="Ollama models", size=50 * MB, note="~/.ollama/models")])
    return Checklist("Choose what to clean", [caches, models], **kw)


def lines(s, columns=100, rows=30):
    return ["".join(t for _, t in line) for line in s.draw(columns, rows)]


@pytest.mark.parametrize("columns", (40, 60, 80, 120, 220))
@pytest.mark.parametrize("rows", (14, 24, 60))
def test_every_line_fits_the_window(columns, rows):
    s = sheet(40)
    s.groups[0].choices[3].name = "日本語のとても長い名前のフォルダーです、本当に長い名前"
    s.groups[0].choices[4].note = "~/Library/" + "a-very-long-folder-name/" * 12
    for at in (0, 1, 4, 5, 20, len(s.rows()) - 1):
        s.at = at
        drawn = lines(s, columns, rows)
        assert len(drawn) == rows
        assert max(map(term.width_of, drawn)) <= columns
        assert sum("❯" in line for line in drawn) == 1      # you never lose the highlight


def test_the_total_follows_what_is_ticked():
    s = sheet()
    assert "3 of 4 ticked · 6.0 MB" in lines(s)[1] or f"3 of 4 ticked · {cli.human(6 * MB)}" in lines(s)[1]
    s.tick()                                        # the highlighted cache
    assert s.picked() == ["c1", "c2"] and "2 of 4 ticked" in lines(s)[1]
    s.tick_all()
    assert s.picked() == ["c0", "c1", "c2", "m"]
    s.tick_all()
    assert s.picked() == [] and "nothing yet" in lines(s)[1]


def test_a_title_ticks_everything_under_it():
    s = sheet()
    s.move(-1)
    assert s.rows()[s.at][1] is None
    s.tick()
    assert s.picked() == []
    s.tick()
    assert s.picked() == ["c0", "c1", "c2"]


def test_find_only_ticks_what_it_shows_and_keeps_the_rest():
    s = sheet()
    s.search("ollama")
    assert [c.value for _, c in s.rows() if c] == ["m"]
    s.tick_all()
    s.search("")
    assert s.picked() == ["c0", "c1", "c2", "m"]
    s.search("no such thing")
    s.tick(), s.move(1), s.move(-1)
    assert s.picked() == ["c0", "c1", "c2", "m"]
    assert "Nothing called" in "\n".join(lines(s))


def press(keys, s=None, **size):
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    with create_pipe_input() as pipe:
        pipe.send_text(keys)
        return term.ask(s or sheet(), input=pipe, output=DummyOutput())


def test_keys():
    down, up = "\x1b[B", "\x1b[A"
    assert press("\r") == ["c0", "c1", "c2"]
    assert press(" \r") == ["c1", "c2"]
    assert press(down + " \r") == ["c0", "c2"]
    assert press(down + down + up + " \r") == ["c0", "c2"]
    assert press("a\r") == ["c0", "c1", "c2", "m"]
    assert press("/olla\r \r") == ["c0", "c1", "c2", "m"]       # find, keep it, tick, done
    assert press("/a q\x1b\r") == ["c0", "c1", "c2"]            # letters are words while finding


def test_leaving_never_picks_anything():
    for keys in ("q", "\x03", " q"):
        assert press(keys) is None


def test_enter_with_nothing_ticked_stays_and_says_so():
    s = sheet(1)
    s.tick()
    assert press("\r \r", s) == ["c0"]
    s = sheet(1)
    s.tick()
    s.told = "Nothing is ticked yet."
    assert any("Nothing is ticked yet" in line for line in lines(s))


def test_brackets_in_a_name_are_not_colors(capsys):
    cli._line(cli._console(), f"  [bold]{term.esc('app/[slug]/[bold]')}[/bold]")
    cli._line(None, f"  [dim]{term.esc('app/[slug]')}[/dim]")
    out = capsys.readouterr().out
    assert "app/[slug]/[bold]" in out and out.count("[slug]") == 2 and "[dim]" not in out


@pytest.mark.parametrize("free,go", ((0, 0), (100, 0), (10, 90), (1, 1), (50, 200)))
def test_the_disk_bar_is_always_the_same_length(free, go):
    bar = term.plain(term.disk_bar(100, free, go, 80))
    assert len(bar) == 60 and set(bar) <= {"━", "─"}


def test_no_checklist_without_a_real_terminal(monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setenv("TERM", "dumb")
    assert not term.can_draw()


def test_a_long_review_never_hides_a_warning(monkeypatch, capsys):
    import os
    from argparse import Namespace

    from epura.scan import Item
    items = [Item(path=os.path.join(cli.HOME, f"x/{i}/build"), size=(100 - i) * MB, tier="review",
                  label=f"Build {i}", source="knowledge") for i in range(40)]
    monkeypatch.setattr(cli, "git_risk", lambda p: "unpushed work" if "/39/" in p else None)
    assert cli._confirm_and_clean(items, Namespace(dry_run=True), cli._console()) == 0
    out = capsys.readouterr().out
    assert "Build 39" in out and "unpushed work" in out and "27 smaller items" in out
