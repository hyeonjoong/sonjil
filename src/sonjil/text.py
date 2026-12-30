"""Reading files and cutting them into sentences, words and numbers."""

from __future__ import annotations

import re
import zipfile
import zlib
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate
from pathlib import Path
from xml.etree import ElementTree

PROSE, CODE = {".md", ".markdown", ".txt", ".docx"}, {".py"}
MAX_BYTES = 5_000_000
MAX_XML = 20_000_000  # unpacked, since a small Word file can unpack to a very large one


class SonjilError(Exception):
    """Something the person can fix. The message says what."""


def read(path: Path) -> str:
    path = Path(path)
    if path.suffix.lower() not in PROSE | CODE:
        raise SonjilError(f"{path}: sonjil reads .md, .txt, .docx and .py files.")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise SonjilError(f"{path} is larger than 5 MB.")
        if path.suffix.lower() == ".docx":
            return _docx(path)
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise SonjilError(f"{path} is not UTF-8 text.") from None
    except OSError as e:
        raise SonjilError(f"{path} cannot be read: {e.strerror or e}") from None


def _docx(path: Path) -> str:
    """Paragraph text only. Insertions still tracked count as text, deletions do not."""
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_XML:
                raise SonjilError(f"{path} unpacks to more than 20 MB.")
            data = z.read(info)
        plain = data.replace(b"\0", b"")  # the same letters in UTF-16
        if b"<!DOCTYPE" in plain or b"<!ENTITY" in plain:
            raise SonjilError(f"{path} has a document type declaration, which Word files do not need. It was not read.")
        root = ElementTree.fromstring(data)
    except (zipfile.BadZipFile, zlib.error, EOFError, LookupError, ValueError, RuntimeError, ElementTree.ParseError):  # also encrypted or in an unknown encoding
        raise SonjilError(f"{path} is not a readable Word file.") from None
    out: list[list[str]] = []
    todo: list = [(root, None)]
    while todo:  # a text box is a paragraph inside a paragraph, so each text goes to the nearest one only
        e, own = todo.pop()
        if e.tag == w + "p":
            own = []
            out.append(own)
        elif own is not None and e.tag in (w + "t", w + "tab", w + "br"):
            own.append(e.text or "" if e.tag == w + "t" else " ")
        todo += [(c, own) for c in reversed(e) if not str(c.tag).endswith("}Fallback")]  # the same text box for old programs
    return "\n\n".join("".join(p) for p in out)


@dataclass(frozen=True)
class Unit:
    """One sentence, heading or table row."""

    text: str
    block: str  # para, heading, bullet, number, quote, table, rule
    line: int


BLOCKS = [("heading", re.compile(r"\s{0,3}#{1,6}\s+")), ("rule", re.compile(r"\s{0,3}([-*_])(\s*\1){2,}\s*$")), ("bullet", re.compile(r"\s*[-*+\u2022]\s+")),
          ("number", re.compile(r"\s*\d{1,3}[.)]\s+")), ("quote", re.compile(r"\s{0,3}>\s?")), ("table", re.compile(r"\s*\|"))]
ABBREV = re.compile(r"\b(?:e\.g|i\.e|etc|vs|Dr|Mr|Mrs|Ms|Prof|Fig|No|al|approx)\.$", re.I)
STOP = re.compile(r"(?<![.!?\u2026])[.!?\u2026]+[\"'\u201d\u2019)\]*]*\s+")


DATE = re.compile(r"(?<!\d)\d{4}\. ?\d{1,2}\.(?: ?\d{1,2}\.)?(?!\d)")  # 2027. 1. 15. as Koreans write it


def sentences(text: str) -> list[str]:
    out, start = [], 0
    dates = {i for d in DATE.finditer(text) for i in range(d.start(), d.end())}
    for m in STOP.finditer(text):
        if m.start() in dates:
            continue
        tail = text[max(start, m.end() - 20) : m.end()].strip()
        if ABBREV.search(tail) or re.search(r"(?:^|\s)[A-Z]\.$", tail) or text[m.end() : m.end() + 1].islower():
            continue
        out.append(text[start : m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def units(text: str) -> list[Unit]:
    """Sentences with the kind of block they stand in. Fenced code is left out."""
    out: list[Unit] = []
    para: list[str] = []
    block, first, fence = "para", 1, ""

    def flush():
        if para:
            whole = " ".join(s.strip() for s in para)
            parts = [whole] if block in ("heading", "table", "rule") else sentences(whole)
            at = 0
            starts = list(accumulate((len(s.strip()) + 1 for s in para[:-1]), initial=0))
            for s in parts:
                at = max(whole.find(s, at), at)
                out.append(Unit(s, block, first + bisect_right(starts, at) - 1))
                at += len(s)
            para.clear()

    for n, line in enumerate(text.splitlines(), 1):
        m = re.match(r"\s*(```+|~~~+)", line)
        if fence:
            if m and m[1].startswith(fence):
                fence = ""
            continue
        if m:
            flush()
            fence = m[1]
            continue
        if not line.strip():
            flush()
            block = "para"
            continue
        kind = next(((k, r.match(line)) for k, r in BLOCKS if r.match(line)), None)
        if kind:
            if kind[0] == "quote" and block == "quote" and para:
                para.append(line[kind[1].end() :])
                continue
            flush()
            block, first = kind[0], n
            para.append(line if block in ("table", "rule") else line[kind[1].end() :])
            if block in ("heading", "table", "rule"):
                flush()
                block = "para"
        else:
            if not para:
                block, first = "para", n
            para.append(line)
    flush()
    return out


def blank(text: str) -> str:
    """Inline code, links and character entities are not prose. Spaces keep the positions."""
    return re.sub(r"`[^`\n]*`|https?://\S+|&#?\w{1,10};", lambda m: " " * len(m[0]), text)


# Words. A stem is only used to compare, so it does not have to be a real word.
HANGUL = "\uac00-\ud7a3"
WORD = re.compile(rf"[A-Za-z]+(?:['-][A-Za-z]+)*|[{HANGUL}]+")
KO_ENDINGS = sorted(
    "하겠습니다 하였습니다 하십시오 하겠다 하였다 하세요 하지 하도록 "
    "했습니다 합니다 했어요 해요 했다 한다 하다 하여 하고 하는 하며 하면 하기 해서 해야 하면서 하려고 하려면 하거나 했고 했으며 했던 "
    "한 할 함 해 됐습니다 되었습니다 됩니다 됐어요 돼요 됐다 되었다 된다 되다 되는 되어 되고 된 될 됨 "
    "에서는 으로는 에서 에게 으로 까지 부터 이며 이고 입니다 이에요 예요 이다 습니다 어요 아요 다 을 를 은 는 이 가 의 에 로 와 과 도 만".split(),
    key=len, reverse=True)
EN_ENDINGS = ("ing", "ed", "es", "s", "e")


@dataclass(frozen=True)
class Word:
    text: str
    stem: str


@lru_cache(maxsize=50_000)
def stem(w: str) -> str:
    w = w.lower()
    if re.match(rf"[{HANGUL}]", w):
        return next((w[: -len(e)] for e in KO_ENDINGS if w.endswith(e) and len(w) - len(e) >= 2), w)
    if w in ("use", "uses", "used", "using"):
        return "use"
    if "'" in w or len(w) <= 3 or w.endswith("ss"):
        return w
    return next((w[: -len(e)] for e in EN_ENDINGS if w.endswith(e) and len(w) - len(e) >= 3), w)


def words(text: str) -> list[Word]:
    return [Word(m[0], stem(m[0])) for m in WORD.finditer(text.replace("\u2019", "'"))]


def stem_regex(stems: list[str]) -> str:
    """A regular expression for a phrase in all the forms that share its stems."""
    out = []
    for s in stems:
        if re.match(rf"[{HANGUL}]", s):
            out.append(rf"(?<![{HANGUL}]){re.escape(s)}(?:{'|'.join(KO_ENDINGS)})?(?![{HANGUL}])")
        elif s == "use":
            out.append(r"\bus(?:e|es|ed|ing)\b")
        elif "'" in s or len(s) < 3:
            out.append(r"\b" + re.escape(s).replace("'", "['\u2019]") + r"\b")
        else:
            out.append(rf"\b{re.escape(s)}(?:e|es|s|ed|ing)?\b")
    return r"[\W\d]+".join(out)  # words() does not see digits, so "within 5 days" is the phrase "within days"


# Numbers
UNIT = {"십": 10, "백": 100, "천": 1e3, "만": 1e4, "억": 1e8, "조": 1e12, "k": 1e3, "m": 1e6, "bn": 1e9, "%": 1, "퍼센트": 1, "percent": 1}
CUR = "$\u20ac\u00a3\u20a9"
_ONE = r"\d+(?:,\d{3})*(?:\.\d+)?"
_KO = r"(?:천[조억만]?|[십백](?:[조억만]|(?=[\s\d원명개]|$))|[조억만])"  # 5천만, 3백만, 2천5백만
NUMBER = re.compile(
    rf"(?P<literal>(?<![\w.])\d+(?:[-./:]\d+){{2,}})|(?P<sign>(?<![\w)])[-\u2212])?(?:(?P<cur>[{CUR}])(?P<sign2>-)?)?"
    rf"(?P<big>{_ONE}\s?{_KO}(?:\s?{_ONE}\s?{_KO})*|{_ONE}(?:\s?(?:%|percent\b|퍼센트)|(?:k|m|bn)\b)?)", re.I)
SPELLED = {w: float(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def numbers(text: str) -> list[tuple[str, object]]:
    """Every number as written, with a value that is equal for 1,000 and 1000 or for 3만 and 30,000."""
    out: list[tuple[str, object]] = []
    for m in NUMBER.finditer(text):
        if m["literal"]:
            out.append((m[0], m[0]))
            continue
        total, part, percent = 0.0, 0.0, False  # part: what still waits for its 만 or 억, as the 2천 in 2천5백만
        for n, u in re.findall(rf"({_ONE})\s?({_KO}|%|percent|퍼센트|bn|k|m)?", m["big"], re.I):
            if u and u[0] in "십백천조억만":
                part += float(n.replace(",", "")) * (UNIT[u[0]] if u[0] in "십백천" else 1)
                if u[-1] in "조억만":
                    total, part = total + part * UNIT[u[-1]], 0.0
                continue
            metres = u == "m" and not m["cur"]  # 5m is a length, $5m and 5M are millions
            total += float(n.replace(",", "")) * (1 if metres else UNIT.get(u.lower(), 1))
            percent = percent or u.lower() in ("%", "percent", "퍼센트")
        total += part
        if m["sign"] or m["sign2"]:
            total = -total
        out.append((m[0].strip(), (total, "%" if percent else "")))
    return out


# Korean sentence endings
NOT_ENDINGS = re.compile(r"(?:수요|필요|중요|개요|주요|소요|동요|마다|보다|바다)$")  # nouns and particles that look like an ending
NOUN_ENDING = re.compile(r"(?:[함됨임짐줌봄옴감킴]|[있없같않많적었았였했됐겠높낮좋싫맞]음|드림|바람|느낌)$")
PLAIN_NOUNS = re.compile(r"(?:모임|게임|책임|프레임|타임|결함|명함|직함|영감|독감|마감|공감|체감|요금|짐)$")
def ending(text: str) -> str:
    """formal (hamnida), polite (haeyo), plain (handa), noun (ham), or an empty string."""
    t = re.sub(rf"[^{HANGUL}A-Za-z0-9]+$", "", text)
    if not t or not re.match(rf"[{HANGUL}]", t[-1]) or len(t.split()) < 2:
        return ""
    if NOT_ENDINGS.search(t):
        return ""
    closed = len(t) > 2 and "가" <= t[-3] <= "힣" and (ord(t[-3]) - 0xAC00) % 28 == 17  # hamnikka and hapsida, but not hanikka (since)
    if t.endswith(("니다", "시오")) or (closed and t.endswith(("니까", "시다"))):
        return "formal"
    if t.endswith(("요", "죠")):
        return "polite"
    if t.endswith("다"):
        return "plain"
    return "noun" if NOUN_ENDING.search(t) and not PLAIN_NOUNS.search(t) else ""
