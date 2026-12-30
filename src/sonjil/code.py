"""Habits in Python code: names, imports, comments, quotes, hints."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from difflib import SequenceMatcher, get_close_matches

from .text import SonjilError

RULES = {
    "camel": ("camelCase name", "Name functions and variables in snake_case, not camelCase."),
    "star": ("star import", "Do not use star imports. Import names one by one."),
    "multi_import": ("several modules in one import", "Put each imported module on its own line."),
    "comment": ("comment", "Do not add comments that only say what the code does."),
    "docstring": ("docstring", "Do not add docstrings."),
    "no_hint": ("function without type hints", "Give functions type hints."),
    "print": ("print call", "Do not leave print calls in the code."),
    "bare_except": ("bare except", "Name the exception instead of using a bare except."),
    "old_format": ("% or .format string", "Use f-strings instead of % or .format."),
    "single_quote": ("single-quoted string", "Use double quotes for strings."),
    "double_quote": ("double-quoted string", "Use single quotes for strings."),
}
Found = tuple[str, int, str]  # key used to look for the same thing in the other version, line, what to show


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def _same(name: str) -> str:
    return name.replace("_", "").lower()


class Code:
    def __init__(self, text: str, name: str = "code"):
        try:
            self.tree = ast.parse(text)
            self.tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
        except (SyntaxError, ValueError, tokenize.TokenError, RecursionError) as e:
            raise SonjilError(f"{name} is not valid Python, so it was left out ({type(e).__name__}).") from None
        self.lines = re.split(r"\r\n|\r|\n", text)  # as Python counts lines, so not at a form feed
        self.names = [t.string for t in self.tokens if t.type == tokenize.NAME]
        self.functions = {_same(n.name): n for n in ast.walk(self.tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
        self.modules = {n.module or "" for n in ast.walk(self.tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(self.tree) if isinstance(n, ast.Import) for a in n.names}
        self.code_lines = [ln for ln in (self._bare(i) for i in range(1, len(self.lines) + 1)) if ln]
        self.strings = {}
        self.found: dict[str, list[Found]] = {k: [] for k in RULES}
        self._scan()

    def _bare(self, line: int) -> str:
        """The line without its comment."""
        if not 1 <= line <= len(self.lines):
            return ""
        s = self.lines[line - 1]
        cut = next((t.start[1] for t in self.tokens if t.type == tokenize.COMMENT and t.start[0] == line), len(s))
        return s[:cut].strip()

    def _add(self, kind: str, key: str, line: int, show: str | None = None) -> None:
        self.found[kind].append((key, line, show or self.lines[line - 1].strip()))

    def _scan(self) -> None:
        seen = set()

        def name(n: str, line: int):
            if n not in seen and re.match(r"_*[a-z]+[a-z0-9]*[A-Z]", n):
                seen.add(n)
                self._add("camel", n, line, n)

        docs = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef):
                name(n.name, n.lineno)
                args = [a for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs if a.arg not in ("self", "cls")]
                for a in args:
                    name(a.arg, a.lineno)
                if args and not any(a.annotation for a in args) and n.returns is None:
                    self._add("no_hint", _same(n.name), n.lineno)
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Module) and ast.get_docstring(n) is not None:
                docs.add(n.body[0].value.lineno)
                if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef):
                    self._add("docstring", _same(n.name), n.body[0].lineno)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                name(n.id, n.lineno)
            elif isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names):
                self._add("star", n.module or "", n.lineno)
            elif isinstance(n, ast.Import) and len(n.names) > 1:
                self._add("multi_import", n.names[0].name, n.lineno)
            elif isinstance(n, ast.ExceptHandler) and n.type is None:
                self._add("bare_except", "", n.lineno)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print":
                self._add("print", "", n.lineno)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "format" and isinstance(n.func.value, ast.Constant) and isinstance(n.func.value.value, str):
                self._add("old_format", "", n.lineno)
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str):
                self._add("old_format", "", n.lineno)
        for t in self.tokens:
            if t.type == tokenize.STRING and t.start[0] not in docs:
                m = re.match(r"[A-Za-z]*('''|\"\"\"|'|\")", t.string)
                body = t.string[m.end() : -len(m[1])]
                if len(m[1]) == 1 and "f" not in t.string[: m.end()].lower() and "'" not in body and '"' not in body:
                    kind = "single_quote" if m[1] == "'" else "double_quote"
                    self.strings.setdefault(body, set()).add(kind)
                    self._add(kind, body, t.start[0], t.string[:60])
            elif t.type == tokenize.COMMENT and not re.match(r"#(!|\s*(noqa|type:|pragma|pylint|fmt:|TODO|FIXME))", t.string):
                line = t.start[0]
                anchor = self._bare(line)
                while not anchor and line < len(self.lines):
                    line += 1
                    anchor = self._bare(line)
                self.found["comment"].append((anchor, t.start[0], t.string))


def compare(a: Code, b: Code) -> tuple[dict[str, tuple[list[tuple[str, str]], int]], list[tuple[str, str]], list[tuple[str, str]]]:
    """For each habit the changed examples and how many were left alone. Then renamed names and changed numbers."""
    out = {}
    b_comments = {c[2] for c in b.found["comment"]}
    for kind, items in a.found.items():
        changed, left = [], 0
        after = {k for k, _, _ in b.found[kind]}
        spare = len(b.found[kind])
        for key, _, show in items:
            if kind == "camel":
                if key in b.names:
                    left += 1
                elif snake(key) in b.names:
                    changed.append((show, snake(key)))
            elif kind == "comment":
                if show in b_comments:
                    left += 1
                elif key and get_close_matches(key, b.code_lines, 1, 0.6):
                    changed.append((show, "(removed)"))
            elif kind in ("star", "multi_import"):
                if key in after:
                    left += 1
                elif key in b.modules:
                    changed.append((show, "(imported another way)"))
            elif kind in ("docstring", "no_hint"):
                if key in after:
                    left += 1
                elif key in b.functions:
                    f = b.functions[key]
                    changed.append((show, "(removed)" if kind == "docstring" else b.lines[f.lineno - 1].strip()))
            elif kind in ("single_quote", "double_quote"):
                if kind in b.strings.get(key, ()):
                    left += 1
                elif key in b.strings:
                    changed.append((show, "(other quotes)"))
            elif spare > 0:
                spare -= 1
                left += 1
            else:
                changed.append((show, "(gone)"))
        out[kind] = (changed, left)
    renamed, values = {}, []
    ta = [t for t in a.tokens if t.type in (tokenize.NAME, tokenize.NUMBER, tokenize.OP)]
    tb = [t for t in b.tokens if t.type in (tokenize.NAME, tokenize.NUMBER, tokenize.OP)]
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [t.string for t in ta], [t.string for t in tb], autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            for x, y in zip(ta[i1:i2], tb[j1:j2], strict=True):
                if x.type == y.type == tokenize.NUMBER:
                    values.append((a.lines[x.start[0] - 1].strip(), b.lines[y.start[0] - 1].strip()))
                elif x.type == y.type == tokenize.NAME and x.string not in b.names and y.string not in a.names and _same(x.string) != _same(y.string):
                    renamed[x.string] = y.string
    return out, list(renamed.items()), values
