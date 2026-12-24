"""`epura completion zsh|bash|fish`: Tab completion for your shell.

The script is built from the argument parser itself, so it always knows every
command and option this version has.
"""

from __future__ import annotations

import argparse

SHELLS = ("zsh", "bash", "fish")

HOW = {
    "zsh": 'echo \'eval "$(epura completion zsh)"\' >> ~/.zshrc',
    "bash": 'echo \'eval "$(epura completion bash)"\' >> ~/.bashrc',
    "fish": "epura completion fish > ~/.config/fish/completions/epura.fish",
}


def _commands(parser: argparse.ArgumentParser) -> list[tuple[str, str, list]]:
    """(name, help, [(option, help)]) for each command."""
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    helps = {a.dest: a.help or "" for a in sub._choices_actions}
    out = []
    for name, p in sub.choices.items():
        options = [(o, a.help or "") for a in p._actions if a.help != argparse.SUPPRESS
                   for o in a.option_strings if o.startswith("--")]
        out.append((name, helps.get(name, ""), options))
    return out


def _plain(text: str) -> str:
    """Help text that can sit inside single quotes in any of the shells."""
    text = text.replace("%%", "%").replace("'", "’").replace("`", "")
    return " ".join(text.replace("\\", "").replace(":", " -").split())


def script(parser: argparse.ArgumentParser, shell: str) -> str:
    return {"zsh": _zsh, "bash": _bash, "fish": _fish}[shell](_commands(parser))


def _zsh(commands) -> str:
    names = "\n".join(f"    '{n}:{_plain(h)}'" for n, h, _ in commands)
    cases = "\n".join(
        f"    {n}) opts=({' '.join(chr(39) + o + ':' + _plain(h) + chr(39) for o, h in opts)}) ;;"
        for n, _, opts in commands)
    return f"""#compdef epura
_epura() {{
  local -a cmds opts
  cmds=(
{names}
  )
  if (( CURRENT == 2 )); then
    _describe 'command' cmds
    return
  fi
  case ${{words[2]}} in
    help) (( CURRENT == 3 )) && _describe 'command' cmds; return ;;
{cases}
  esac
  if [[ ${{words[CURRENT]}} == -* ]]; then
    _describe -o 'option' opts
  else
    _files
  fi
}}
(( $+functions[compdef] )) || {{ autoload -Uz compinit && compinit }}
compdef _epura epura
"""


def _bash(commands) -> str:
    names = " ".join(n for n, _, _ in commands)
    cases = "\n".join(f"    {n}) opts='{' '.join(o for o, _ in opts)}' ;;"
                      for n, _, opts in commands)
    return f"""_epura() {{
  local cur=${{COMP_WORDS[COMP_CWORD]}} opts=''
  COMPREPLY=()
  if [ "$COMP_CWORD" -eq 1 ] || {{ [ "$COMP_CWORD" -eq 2 ] && [ "${{COMP_WORDS[1]}}" = help ]; }}; then
    COMPREPLY=($(compgen -W '{names}' -- "$cur"))
    return
  fi
  case ${{COMP_WORDS[1]}} in
{cases}
  esac
  case $cur in
    -*) COMPREPLY=($(compgen -W "$opts" -- "$cur")) ;;
  esac
}}
complete -o default -F _epura epura
"""


def _fish(commands) -> str:
    out = ["complete -c epura -n __fish_use_subcommand -f"]
    for name, text, options in commands:
        out.append(f"complete -c epura -n __fish_use_subcommand -a {name} -d '{_plain(text)}'")
        out.extend(f"complete -c epura -n '__fish_seen_subcommand_from {name}' "
                   f"-l {o[2:]} -d '{_plain(h)}'" for o, h in options)
    return "\n".join(out) + "\n"
