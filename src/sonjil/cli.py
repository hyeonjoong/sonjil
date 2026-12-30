from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__, sources
from .learn import Result, clip, learn
from .rules import STORE, add_pairs, check_file, load, load_pairs, locked, merge, save, save_pairs, snippet
from .text import SonjilError


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sonjil", description="Learn style rules from the way you correct an agent's drafts.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def cmd(name, text):
        return sub.add_parser(name, help=text, description=text)

    p = cmd("learn", "find habits in pairs of draft and edited version")
    p.add_argument("path", nargs="*", type=Path, help="two files (draft, edited) or folders of pairs")
    p.add_argument("--session", action="append", default=[], type=Path, metavar="JSONL", help="a Claude Code session file: what the agent wrote, next to what you made of it")
    p.add_argument("--git", action="append", default=[], type=Path, metavar="REPO", help="git history: an agent's commit followed by yours to the same file")
    p.add_argument("--agent", default=sources.AGENT, metavar="REGEX", help="how to know an agent's commit by its author or message")
    p.add_argument("--forget", action="store_true", help="drop the pairs kept from earlier runs; your decisions on rules stay")
    p.add_argument("--json", action="store_true", help="print JSON and save nothing")
    p = cmd("rules", "list the rules, or accept, edit, refuse them, or write the accepted ones to a file")
    p.add_argument("action", nargs="?", choices=["list", "accept", "refuse", "edit", "write"], default="list")
    p.add_argument("args", nargs="*", metavar="N", help="rule numbers; for edit a number and the new text; for write a file name")
    p = cmd("check", "point out where a new draft breaks the accepted rules")
    p.add_argument("file", nargs="+", type=Path)
    p.add_argument("--all", action="store_true", help="also check proposals you have not decided on")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        return {"learn": _learn, "rules": _rules, "check": _check}[a.cmd](a)
    except (SonjilError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


def _learn(a) -> int:
    pairs, notes = [], []
    paths = a.path
    if len(paths) == 2 and all(p.is_file() for p in paths):
        pairs += sources.files(*paths)
    else:
        for p in paths:
            if not p.is_dir():
                raise SonjilError(f"{p} is not a folder of pairs. Give two files (draft, then edited version) or folders.")
            found = sources.folder(p)
            for one in found if len(paths) > 1 else []:  # two folders may hold files of the same name
                one.name = f"{p}/{one.name}"
            pairs += found
    if a.session:
        found, notes = sources.sessions(a.session)
        pairs += found
    for repo in a.git:
        pairs += sources.git(repo, a.agent)
    if not (paths or a.session or a.git):
        raise SonjilError("Nothing to learn from. Give two files, a folder of pairs, --session or --git.")
    if not pairs:
        raise SonjilError("No file was found that the agent wrote and somebody changed afterwards.")
    if a.json:
        res = learn(add_pairs([] if a.forget else load_pairs(), pairs))
        print(json.dumps(res.to_dict() | {"notes": notes}, ensure_ascii=False, indent=1))
        return 0
    with locked():
        return _learn_and_save(pairs, notes, a.forget)


def _learn_and_save(pairs: list, notes: list[str], forget: bool) -> int:
    earlier = [] if forget else load_pairs()
    pairs = add_pairs(earlier, pairs)
    res = learn(pairs)
    rules = merge(load(), res)
    print(report(res, {r.pattern.id: r for r in rules}))
    for n in notes + res.skipped:
        print(f"Note: {n}")
    if len(earlier):
        print(f"Note: {len(earlier)} pair(s) from earlier runs are counted too. To start over use --forget.")
    save_pairs(pairs)
    save(rules)
    print(f"\nSaved in {STORE.parent}, with a copy of the text of the pairs. Nothing else was changed. To remove it all, delete that folder.")
    if rules:
        print("Decide with: sonjil rules accept N, refuse N, edit N \"new text\"")
    return 0


def report(res: Result, rules: dict) -> str:
    out = [f"{res.docs} document{'s' * (res.docs != 1)} compared."]
    kinds = [f"{k} {n}" for k, n in res.kinds.most_common() if n]
    out += ["Edits: " + ", ".join(kinds) + "."] if kinds else ["No edits."]
    if res.patterns:
        out += ["", "Habits"]
        for p in res.patterns:
            r = rules[p.id]
            out += [f"\n{r.number}. {r.text}  [{r.state}]", f"   {p.kind}: {p.often()}" + ("" if p.check else ". No machine check")]
            for x, y, doc in p.examples[:2]:
                out += [f"   - {clip(x)}", f"     {'became' if y[:1] != '(' else 'then'}: {clip(y)}  ({doc})"]
    else:
        out += ["", "No habit found. A habit needs 3 changes in 2 documents, and you have to change it at least as often as you leave it."]
    if res.facts:
        out += ["", f"Numbers and names corrected: {len(res.facts)}. These are errors to look into, not style."]
        out += [f"   - {clip(x)}\n     became: {clip(y)}  ({doc})" for x, y, doc in res.facts[:10]]
        if len(res.facts) > 10:
            out.append(f"   and {len(res.facts) - 10} more (see --json)")
    return "\n".join(out)


def _numbers(args: list[str], rules: list) -> list:
    if not args:
        raise SonjilError("Say which rule, by number.")
    known = {str(r.number): r for r in rules}
    if bad := [x for x in args if x not in known]:
        raise SonjilError(f"There is no rule {bad[0]}. See: sonjil rules")
    return [known[x] for x in args]


def _rules(a) -> int:
    if not load():
        raise SonjilError("There are no rules here yet. Start with: sonjil learn DRAFT FINAL")
    if a.action in ("list", "write"):
        return _decide(a)
    with locked():
        return _decide(a)


def _decide(a) -> int:
    rules = load()
    if a.action == "list":
        for r in rules:
            print(f"{r.number}. {r.text}  [{r.state}]\n   {r.pattern.kind}: {r.pattern.often()}" + ("" if r.pattern.check else ". No machine check"))
    elif a.action in ("accept", "refuse"):
        for r in _numbers(a.args, rules):
            r.state = a.action + "ed" if a.action == "accept" else "refused"
            print(f"{r.state}: {r.text}")
        save(rules)
    elif a.action == "edit":
        if len(a.args) != 2 or not a.args[1].strip():
            raise SonjilError('Use: sonjil rules edit N "new text"')
        r = _numbers(a.args[:1], rules)[0]
        r.text, r.state = " ".join(a.args[1].split()), "accepted"
        save(rules)
        print(f"accepted: {r.text}")
        if r.pattern.check:
            print("The machine check is still the one that was learned.")
    else:
        if len(a.args) != 1:
            raise SonjilError("Use: sonjil rules write FILE")
        text = snippet(rules)
        try:
            with open(a.args[0], "x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except FileExistsError:
            raise SonjilError(f"{a.args[0]} exists already and was not touched. Choose a new file name and copy the lines over yourself.") from None
        print(f"Wrote {a.args[0]}. Copy the lines you want into CLAUDE.md or a skill.")
    return 0


def _check(a) -> int:
    rules = load()
    use = [r for r in rules if r.state == "accepted" or (a.all and r.state == "proposed")]
    if not use:
        raise SonjilError("No accepted rules to check against. See: sonjil rules" + ("" if a.all else ", or add --all to use the proposals"))
    found = {str(f): check_file(f, use) for f in a.file}
    total = sum(map(len, found.values()))
    if a.json:
        print(json.dumps({f: [asdict(v) for v in vs] for f, vs in found.items()}, ensure_ascii=False, indent=1))
        return int(total > 0)
    for f, vs in found.items():
        for v in vs:
            print(f"{f}:{v.line}: rule {v.number}: {v.rule}\n    {clip(v.shown)}")
    soft = [r for r in use if not r.pattern.check]
    print(f"{total} place{'s' * (total != 1)} to look at, {len(use) - len(soft)} rule{'s' * (len(use) - len(soft) != 1)} checked.")
    if soft:
        print("Not checkable by machine: " + " ".join(r.text for r in soft))
    return int(total > 0)
