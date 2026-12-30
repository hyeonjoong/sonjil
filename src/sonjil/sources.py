"""Where pairs of draft and edited version come from: two files, a folder, a Claude Code session, git history."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .learn import Pair
from .text import CODE, PROSE, SonjilError, read

DRAFT, FINAL = ("draft", "original", "before"), ("final", "edited", "after")
AGENT = r"Co-Authored-By: *(Claude|Codex|Copilot|Cursor|Gemini)|noreply@anthropic\.com"


def files(draft: Path, final: Path) -> list[Pair]:
    full, here = final.resolve(), Path.cwd()
    name = full.relative_to(here).as_posix() if full.is_relative_to(here) else final.name
    return [Pair(name, read(draft), read(final), final.suffix.lower())]


def folder(root: Path) -> list[Pair]:
    """note.draft.md with note.final.md, or draft/note.md with final/note.md."""
    found = []
    for a in DRAFT:
        for b in FINAL:
            for f in sorted(root.glob(f"*.{a}.*")):
                g = f.with_name(f.name[: -len(f".{a}{f.suffix}")] + f".{b}{f.suffix}")
                if f.suffix.lower() in PROSE | CODE and g.is_file():
                    found.append((g.name.replace(f".{b}.", "."), f, g))
            if (root / a).is_dir() and (root / b).is_dir():
                for f in sorted((root / a).rglob("*")):
                    rel = f.relative_to(root / a)
                    if f.is_file() and f.suffix.lower() in PROSE | CODE and (root / b / rel).is_file():
                        found.append((rel.as_posix(), f, root / b / rel))
    if not found:
        raise SonjilError(f"No pairs in {root}. Name them note.draft.md and note.final.md, or use two folders called draft and final.")
    return [Pair(name, read(f), read(g), g.suffix.lower()) for name, f, g in found]


def sessions(transcripts: list[Path]) -> tuple[list[Pair], list[str]]:
    """Pairs from several sessions. What an agent wrote in one of them is not a person's edit to another."""
    written: set[tuple[str, str]] = set()
    raw, notes = [], []
    for t in transcripts:
        found, more = _session(t, written)
        raw += found
        notes += more
    names: dict[str, str] = {}
    for path in dict.fromkeys(path for path, _, _ in raw):
        name = Path(path).name
        names[path] = name if name not in names.values() else path
    notes = [f"{len(notes)} file(s) the agent wrote are gone or cannot be read, so their last version was not compared."] if notes else []
    return [Pair(names[path], a, b, Path(path).suffix.lower()) for path, a, b in raw if (path, b) not in written], notes


def _session(transcript: Path, written: set[tuple[str, str]]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """What the agent wrote with its file tools, next to what the person made of it.

    The edited version is the file as it was when the agent came back to it, or else the file as it is now.
    A shell command that changed the file breaks the chain, since nobody can tell whose edit it was.
    """
    last: dict[str, str] = {}
    pairs, notes = [], []
    try:
        lines = transcript.read_text(encoding="utf-8", errors="replace").split("\n")  # not splitlines, which also cuts at U+2028 inside a text
    except OSError as e:
        raise SonjilError(f"{transcript} cannot be read: {e.strerror or e}") from None

    def pair(path: str, before: str, after: str):
        if before.strip() and after.strip() and before != after:
            pairs.append((path, before, after))

    for line in lines:
        try:
            r = json.loads(line).get("toolUseResult")
        except (ValueError, AttributeError, RecursionError):
            continue
        if not isinstance(r, dict):
            continue
        if "bashEditDiff" in r:
            text = json.dumps(r["bashEditDiff"], ensure_ascii=False)
            for path in [p for p in last if Path(p).name in text]:
                del last[path]
        path = r.get("filePath")
        if not isinstance(path, str) or Path(path).suffix.lower() not in (PROSE | CODE) - {".docx"}:
            continue
        original = r.get("originalFile")
        if path in last and isinstance(original, str):
            pair(path, last[path], original)
        if isinstance(r.get("content"), str):
            last[path] = r["content"]
        elif isinstance(original, str) and isinstance(r.get("oldString"), str) and isinstance(r.get("newString"), str) and not r.get("userModified"):
            last[path] = original.replace(r["oldString"], r["newString"], -1 if r.get("replaceAll") else 1)
        else:
            last.pop(path, None)
        if path in last:
            written.add((path, last[path]))
    for path, text in last.items():
        try:
            pair(path, text, read(Path(path)))
        except SonjilError:
            notes.append(path)
    return pairs, notes


def _git(repo: Path, *args: str) -> str:
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SonjilError(f"git did not run: {e}") from None
    if p.returncode:
        raise SonjilError("git: " + p.stderr.decode("utf-8", "replace").strip()[:300])
    return p.stdout.decode("utf-8", "replace")


def git(repo: Path, agent: str = AGENT, limit: int = 500) -> list[Pair]:
    """An agent's commit to a file followed by a person's commit to the same file."""
    try:
        who = re.compile(agent, re.I)
    except re.error as e:
        raise SonjilError(f"--agent is not a valid regular expression: {e}") from None
    log = _git(repo, "-c", "log.showSignature=false", "log", "--reverse", "--no-merges", f"--max-count={limit}", "--name-only", "-z", "--format=%x01%H%x02%an <%ae>%n%B%x02")
    pairs: list[Pair] = []
    last: dict[str, str] = {}
    for entry in log.split("\x01")[1:]:
        if entry.count("\x02") < 2:  # a control character inside a commit message
            continue
        sha, message, names = entry.split("\x02", 2)
        by_agent = bool(who.search(message))
        for name in [n.strip("\n") for n in names.split("\0") if n.strip("\n")]:
            if Path(name).suffix.lower() not in (PROSE | CODE) - {".docx"}:
                continue
            if not by_agent and name in last:
                try:
                    before, after = _git(repo, "cat-file", "blob", f"{last[name]}:{name}"), _git(repo, "cat-file", "blob", f"{sha}:{name}")
                except SonjilError:  # deleted in one of the two commits
                    before = after = ""
                if before.strip() and after.strip() and before != after:
                    pairs.append(Pair(name, before, after, Path(name).suffix.lower()))
            if by_agent:
                last[name] = sha
            else:
                last.pop(name, None)
    return pairs
