"""The rules file: proposals, the person's decision on each, and checking a new draft."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .code import Code
from .learn import Pair, Pattern, Result, language, size
from .text import CODE, SonjilError, blank, ending, read, units

STORE = Path(".sonjil") / "rules.json"
PAIRS = Path(".sonjil") / "pairs.json"
MOST_PAIRS = 500
STATES = ("proposed", "accepted", "refused")


@dataclass
class Rule:
    number: int
    state: str
    pattern: Pattern
    text: str  # the person's wording, which starts as the proposed one


def load(root: Path = Path(".")) -> list[Rule]:
    f = root / STORE
    if not f.exists():
        return []
    try:
        rows = json.loads(f.read_text(encoding="utf-8"))["rules"]
        out = [Rule(int(r["number"]), r["state"], Pattern(**r["pattern"]), str(r["text"])) for r in rows]
        if any(r.state not in STATES for r in out):
            raise ValueError("unknown state")
        return out
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SonjilError(f"{f} cannot be read ({type(e).__name__}: {e}). Repair it, or move it away and learn again.") from None


def save(rules: list[Rule], root: Path = Path(".")) -> Path:
    return _write(root / STORE, {"rules": [asdict(r) for r in rules]})


def load_pairs(root: Path = Path(".")) -> list[Pair]:
    f = root / PAIRS
    if not f.exists():
        return []
    try:
        return [Pair(**p) for p in json.loads(f.read_text(encoding="utf-8"))["pairs"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SonjilError(f"{f} cannot be read ({type(e).__name__}). Move it away and learn again.") from None


def add_pairs(old: list[Pair], new: list[Pair]) -> list[Pair]:
    """All pairs seen so far. The same draft of the same document counts once, with its newest edited version.

    A kept pair that comes again under another name (first as two files, then with its folder) counts once too."""
    again = {(p.draft, p.final) for p in new}
    old = [p for p in old if (p.draft, p.final) not in again]
    return list({(p.name, p.draft): p for p in old + new}.values())[-MOST_PAIRS:]


def save_pairs(pairs: list[Pair], root: Path = Path(".")) -> Path:
    return _write(root / PAIRS, {"pairs": [asdict(p) for p in pairs]})


@contextmanager
def locked(root: Path = Path("."), wait: float = 10):
    """One sonjil at a time may read, change and save, or a pair learned at the same moment would be lost."""
    f = root / STORE.parent / "lock"
    f.parent.mkdir(mode=0o700, exist_ok=True)
    end = time.monotonic() + wait
    while True:
        try:
            os.close(os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except (FileExistsError, PermissionError) as e:  # Windows reports a lock that is just being deleted as the second
            if time.monotonic() > end:
                raise SonjilError(f"Another sonjil is at work here ({type(e).__name__}). If there is none, delete {f}.") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        f.unlink(missing_ok=True)


def _write(f: Path, data: dict) -> Path:
    f.parent.mkdir(mode=0o700, exist_ok=True)
    if not (f.parent / ".gitignore").exists():  # it holds sentences from the person's documents
        (f.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    fd, tmp = tempfile.mkstemp(dir=f.parent, suffix=".tmp")  # readable by the owner only, and so is the file it becomes
    with open(fd, "w", encoding="utf-8") as out:
        out.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, f)
    return f


def merge(old: list[Rule], res: Result) -> list[Rule]:
    """New findings join the old ones. Decisions and wording stay, undecided proposals that were not found again go."""
    known = {r.pattern.id: r for r in old}
    found = {p.id for p in res.patterns}
    out = [r for r in old if r.state != "proposed" or r.pattern.id in found]
    top = max((r.number for r in old), default=0)
    for p in res.patterns:
        if p.id in known:
            r = known[p.id]
            if r.text == r.pattern.rule:
                r.text = p.rule
            r.pattern = p
        else:
            top += 1
            out.append(Rule(top, "proposed", p, p.rule))
    return out


def snippet(rules: list[Rule]) -> str:
    lines = [f"- {r.text}" for r in rules if r.state == "accepted"]
    if not lines:
        raise SonjilError("No rule has been accepted yet. Look at them with: sonjil rules")
    return "## Style rules learned from my edits\n\n" + "\n".join(lines) + "\n"


@dataclass(frozen=True)
class Violation:
    line: int
    number: int
    rule: str
    shown: str


def check_text(text: str, rules: list[Rule], suffix: str = ".md", name: str = "draft") -> list[Violation]:
    out = []
    is_code = suffix in CODE
    code = Code(text, name) if is_code else None
    us = [] if is_code else units(text)
    for r in rules:
        c = r.pattern.check
        if not c or (c["type"] in ("code", "name")) != is_code:
            continue
        hits: list[tuple[int, str]] = []
        if c["type"] == "regex":
            try:
                rx = re.compile(c["pattern"])
            except re.error as e:
                raise SonjilError(f"The check of rule {r.number} is not a valid regular expression: {e}") from None
            hits = [(u.line, m[0]) for u in us for m in rx.finditer(blank(u.text))]
        elif c["type"] == "block":
            hits = [(u.line, u.text) for u in us if u.block == c["block"]]
        elif c["type"] == "length":
            hits = [(u.line, f"{size(u.text)} words: {u.text}") for u in us if u.block not in ("heading", "table", "rule") and language(u.text) == c["lang"] and size(u.text) > c["words"]]
        elif c["type"] == "ending":
            hits = [(u.line, u.text) for u in us if u.block not in ("heading", "table") and ending(u.text) == c["ending"]]
        elif c["type"] == "code":
            hits = [(line, show) for _, line, show in code.found[c["name"]]]
        elif c["type"] == "name":
            hits = sorted({(t.start[0], c["name"]) for t in code.tokens if t.type == 1 and t.string == c["name"]})
        out += [Violation(line, r.number, r.text, show) for line, show in hits]
    return sorted(out, key=lambda v: (v.line, v.number))


def check_file(path: Path, rules: list[Rule]) -> list[Violation]:
    return check_text(read(path), rules, path.suffix.lower(), path.name)
