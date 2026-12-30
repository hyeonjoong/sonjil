"""From pairs of draft and edited version to habits, each with how often it happened and how often it did not."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from math import comb

from . import code
from .align import align
from .text import CODE, HANGUL, SPELLED, Unit, Word, blank, ending, numbers, stem_regex, units, words

MIN_COUNT, MIN_DOCS, MIN_RATE, MAX_CHANCE = 3, 2, 0.5, 0.01
LONGEST = 8  # words in a phrase
LIMITS = (10, 12, 15, 20, 25, 30, 35, 40)

# id: name, rule, regular expression. Written with escapes so that this file stays plain ASCII where it matters.
MARKS = {
    "em_dash": ("em dash", "Do not use em dashes.", "\u2014"),
    "en_dash": ("en dash", "Do not use en dashes.", "\u2013"),
    "arrow": ("arrow", "Do not use arrow characters.", "[\u2190-\u21ff]"),
    "emoji": ("emoji", "Do not use emoji or pictograms.", "[\U0001f300-\U0001faff\u2600-\u27bf]"),
    "middle_dot": ("middle dot", "Do not use middle dots.", "\u00b7"),
    "curly": ("curly quote", "Use straight quotes, not curly ones.", "[\u201c\u201d\u2018\u2019]"),
    "ellipsis": ("ellipsis", "Do not use an ellipsis.", "\u2026|\\.\\.\\."),
    "exclamation": ("exclamation mark", "Do not use exclamation marks.", r"!(?![\[=])"),
    "semicolon": ("semicolon", "Do not use semicolons.", r";"),
    "bold": ("bold text", "Do not use bold text.", r"\*\*(?=\S)(?:[^*\n]|\*(?!\*))+\*\*|\b__[^_\n]+__\b"),
    "contraction": ("contraction", "Write contractions out (do not, it is).", r"(?i)\b\w+(?:n['\u2019]t|['\u2019](?:re|ll|ve|m))\b|\b(?:it|that|there|what|let|here)['\u2019]s\b"),
    "parentheses": ("text in parentheses", "Do not put text in parentheses.", r"(?<!\])\([^()\n]{3,}\)"),
    "list_comma": ("comma before the last and", "No comma before the last item of a list.", r",[^,.;:\n]+, (?:and|or)\b"),
}
BLOCK_RULES = {
    "bullet": ("bullet item", "Write running text instead of bullet lists."),
    "number": ("numbered item", "Do not use numbered lists."),
    "heading": ("heading", "Do not add headings."),
    "quote": ("block quote", "Do not use block quotes."),
    "rule": ("horizontal rule", "Do not use horizontal rules."),
    "table": ("table row", "Do not use tables."),
}
# "may" only in lower case, since May is a month. Not "것으로 보고되었다" (was reported) and not "아마존".
HEDGE = re.compile(r"\b(?:(?-i:may)|might|could|perhaps|possibly|probably|likely|seems?|appears?|suggests?)\b"
                   r"|수도 있|것으로 보(?=[이인일입임여였았며]|고 )|듯하|듯합|아마(?=도?(?![가-힣]))|추정|가능성", re.I)
STYLES = {"formal": "the formal style (hamnida)", "polite": "the polite style (haeyo)", "plain": "the plain style (handa)", "noun": "noun endings (ham, im)"}
CALENDAR = set("monday tuesday wednesday thursday friday saturday sunday january february march april june july august september october november december "
               "월요일 화요일 수요일 목요일 금요일 토요일 일요일 오전 오후".split())
HEDGE_SHOWN = {"수도 있": "수도 있다", "것으로 보": "것으로 보인다", "듯하": "듯하다", "듯합": "듯하다"}


@dataclass
class Pattern:
    id: str
    kind: str
    rule: str
    count: int  # times the person changed it
    left: int  # times the person left the same thing alone
    docs: int  # documents in which it was changed
    all_docs: int
    examples: list[tuple[str, str, str]]
    check: dict | None = None
    unit: str = "times"

    def often(self) -> str:
        total = self.count + self.left
        if self.unit == "documents":
            return f"{self.count} of {total} documents"
        n = f"changed {self.count} of {total}, in {self.docs} of {self.all_docs} documents"
        return n + (", always" if not self.left and self.count >= 5 else f", left alone {self.left}" if self.left else ", never left alone")


@dataclass
class Result:
    patterns: list[Pattern] = field(default_factory=list)
    facts: list[tuple[str, str, str]] = field(default_factory=list)  # before, after, document
    kinds: Counter = field(default_factory=Counter)
    docs: int = 0
    skipped: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"docs": self.docs, "kinds": dict(self.kinds), "facts": self.facts, "skipped": self.skipped, "patterns": [asdict(p) for p in self.patterns]}


@dataclass
class Pair:
    name: str  # pairs with the same name are versions of one document
    draft: str
    final: str
    suffix: str = ".md"


def chance(changed: int, total: int, base: float) -> float:
    """How likely this many changes would be if this thing were edited no more than anything else."""
    return sum(comb(total, k) * base**k * (1 - base) ** (total - k) for k in range(changed, total + 1))


def language(text: str) -> str:
    return "ko" if len(re.findall(rf"[{HANGUL}]", text)) > len(re.findall(r"[A-Za-z]", text)) else "en"


def size(text: str) -> int:
    return len([w for w in text.split() if re.search(r"\w", w)])


GLUE = set("a an the and or but so of in on at to for with by from that which who is are was were be it its this these as".split())


class Tally:
    """Counts for one habit across documents."""

    def __init__(self):
        self.count = self.left = 0
        self.docs: set[str] = set()
        self.left_docs: set[str] = set()
        self.examples: list[tuple[str, str, str]] = []
        self.outcomes: Counter = Counter()

    def add(self, doc: str, changed: int, left: int, before: str = "", after: str = "") -> None:
        self.count += changed
        self.left += left
        if left:
            self.left_docs.add(doc)
        if changed:
            self.docs.add(doc)
            if len(self.examples) < 40:
                self.examples.append((before, after, doc))

    def holds(self, base: float) -> bool:
        n = self.count + self.left
        if len(self.docs) < len(self.left_docs - self.docs):  # one long document must not outvote the others
            return False
        return self.count >= MIN_COUNT and len(self.docs) >= MIN_DOCS and self.count / n >= MIN_RATE and chance(self.count, n, min(max(base, 0.05), 0.9)) <= MAX_CHANCE

    def shown(self) -> list[tuple[str, str, str]]:
        """Three examples, from different documents when possible."""
        first, rest, seen = [], [], set()
        for e in self.examples:
            (rest if e[2] in seen else first).append(e)
            seen.add(e[2])
        return (first + rest)[:3]


@dataclass
class Matched:
    """A piece of the draft next to what became of it."""

    doc: str
    before: list[Unit]
    after: list[Unit]

    def __post_init__(self):
        self.a, self.b = " ".join(u.text for u in self.before), " ".join(u.text for u in self.after)
        self.wa, self.wb = words(blank(self.a)), words(blank(self.b))
        self.sa, self.sb = tuple(w.stem for w in self.wa), tuple(w.stem for w in self.wb)
        self.gone: set[int] = set()  # words of the draft that were replaced or taken out
        self.facts: set[int] = set()  # words of the draft that were a wrong name, day or number
        self.restyled = len(self.after) >= 1 and ending(self.a) != ending(self.b)


def grams(stems: tuple[str, ...], longest: int = LONGEST) -> Counter:
    return Counter(stems[i : i + n] for n in range(1, longest + 1) for i in range(len(stems) - n + 1))


def learn(pairs: list[Pair]) -> Result:
    res = Result()
    matched: list[Matched] = []
    deleted: list[tuple[str, Unit]] = []
    tallies: dict[str, Tally] = defaultdict(Tally)
    prose, scripts = {p.name for p in pairs if p.suffix not in CODE}, set()
    for p in pairs:
        if p.suffix in CODE:
            try:
                a, b = code.Code(p.draft, p.name + " (draft)"), code.Code(p.final, p.name + " (edited)")
            except code.SonjilError as e:
                res.skipped.append(str(e))
                continue
            scripts.add(p.name)
            _code(p, a, b, tallies, res)
            continue
        ua, ub = units(p.draft), units(p.final)
        kept, moved = align(ua, ub)
        here = [Matched(p.name, [ua[i] for i in x], [ub[j] for j in y]) for x, y in kept + moved]
        matched += here
        gone = set(range(len(ua))) - {i for x, _ in kept + moved for i in x}
        deleted += [(p.name, ua[i]) for i in sorted(gone)]
        res.kinds["sentence deleted"] += len(gone)
        res.kinds["order changed"] += len(moved)
        _blocks(p.name, here, [ua[i] for i in sorted(gone)], ua, ub, tallies)
        _order(p.name, ua, ub, moved, tallies)
    prose_docs, code_docs = len(prose), len(scripts)
    res.docs = prose_docs + code_docs
    total = sum(len(m.sa) for m in matched) or 1
    # The last word of a sentence whose Korean ending changed says nothing about wording.
    base = sum((Counter(m.sa[: len(m.sa) - m.restyled]) - Counter(m.sb)).total() for m in matched) / total
    names = _names([u for m in matched for u in m.before + m.after])
    for m in matched:
        _sentence(m, names, tallies, res)

    out: list[Pattern] = []

    def propose(key: str, kind: str, rule: str, check: dict | None, docs: int, unit: str = "times"):
        t = tallies[key]
        out.append(Pattern(key, kind, rule, t.count, t.left, len(t.docs), docs, t.shown(), check, unit))

    for k, (_, rule, rx) in MARKS.items():
        if tallies[f"mark:{k}"].holds(base):
            propose(f"mark:{k}", "characters or formatting", rule, {"type": "regex", "pattern": rx}, prose_docs)
    for k, (_, rule) in BLOCK_RULES.items():
        if tallies[f"block:{k}"].holds(max(base, len(deleted) / (len(deleted) + len(matched) or 1))):
            propose(f"block:{k}", "characters or formatting", rule, {"type": "block", "block": k}, prose_docs)
    for x in STYLES:
        t = tallies[f"ending:{x}"]
        if t.holds(base):
            to, n = t.outcomes.most_common(1)[0]
            rule = f"End Korean sentences in {STYLES[to]}, not in {STYLES[x]}." if n >= 0.6 * t.count else f"Do not end Korean sentences in {STYLES[x]}."
            propose(f"ending:{x}", "sentence endings", rule, {"type": "ending", "ending": x}, prose_docs)
    for lang in ("en", "ko"):
        _length(lang, matched, tallies, propose, prose_docs)
    if (t := tallies["order:first"]).count >= MIN_COUNT and t.count / (t.count + t.left) >= MIN_RATE:
        propose("order:first", "order", "Open with the main point. You moved a later sentence to the start.", None, prose_docs, "documents")
    add, cut = tallies["hedge:add"], tallies["hedge:cut"]
    if add.count >= MIN_COUNT and len(add.docs) >= max(MIN_DOCS, prose_docs / 2) and add.count >= 3 * cut.count:
        propose("hedge:add", "hedging", "State uncertain claims with a hedge (may, suggests). You added one where the draft was too sure.", None, prose_docs)
    if cut.holds(base) and len(cut.outcomes) > 1:
        most = dict.fromkeys(HEDGE_SHOWN.get(h, h) for h, _ in cut.outcomes.most_common(3))
        propose("hedge:cut", "hedging", f"State claims directly, without hedges such as {', '.join(most)}.", {"type": "regex", "pattern": "(?i)" + HEDGE.pattern}, prose_docs)
    taken = [re.compile(MARKS[p.id[5:]][2]) for p in out if p.id.startswith("mark:")]
    out += _phrases(matched, base, prose_docs, taken)
    out += _closing(matched, deleted, prose_docs)
    for k, (_, rule) in code.RULES.items():
        if tallies[f"code:{k}"].holds(0.1):
            propose(f"code:{k}", "code style", rule, {"type": "code", "name": k}, code_docs)
    for key in [k for k in tallies if k.startswith("name:")]:
        t, old = tallies[key], key[5:]
        new, n = t.outcomes.most_common(1)[0] if t.outcomes else ("", 0)
        if t.holds(0.1) and n / t.count >= 0.6:
            propose(key, "code style", f"Name it {new}, not {old}.", {"type": "name", "name": old}, code_docs)
    res.facts = list(dict.fromkeys(res.facts))
    res.patterns = sorted(out, key=lambda p: (-p.count, p.id))
    return res


def _names(us: list[Unit]) -> set[str]:
    """Words with a capital inside a sentence and never without one."""
    inside, small = set(), set()
    for u in us:
        ws = words(blank(u.text))
        small |= {w.text.lower() for w in ws if w.text[0].islower()}
        if u.block != "heading":
            inside |= {w.text.lower() for w in ws[1:] if w.text[0].isupper()}
    return inside - small


def _sentence(m: Matched, names: set[str], tallies: dict[str, Tally], res: Result) -> None:
    if m.a == m.b and [u.block for u in m.before] == [u.block for u in m.after]:
        res.kinds["left as it was"] += len(m.before)
    if len(m.after) > len(m.before):
        res.kinds["sentence split"] += 1
    elif size(m.b) < 0.85 * size(m.a):
        res.kinds["sentence shortened"] += 1
    a, b = blank(m.a), blank(m.b)
    for k, (_, _, rx) in MARKS.items():
        n, now = len(re.findall(rx, a)), len(re.findall(rx, b))
        if n:
            tallies[f"mark:{k}"].add(m.doc, max(0, n - now), min(n, now), m.a, m.b)
        if now < n:
            res.kinds["characters or formatting removed"] += 1
    # Endings: only when one sentence stayed one sentence.
    if len(m.before) == len(m.after) == 1 and m.before[0].block not in ("heading", "table"):
        x, y = ending(m.a), ending(m.b)
        if x:
            tallies[f"ending:{x}"].add(m.doc, int(bool(y) and x != y), int(x == y), m.a, m.b)
            if y and x != y:
                tallies[f"ending:{x}"].outcomes[y] += 1
                res.kinds["sentence ending changed"] += 1
    h, now = HEDGE.findall(a), HEDGE.findall(b)
    if not h:
        tallies["hedge:add"].add(m.doc, int(bool(now)), int(not now), m.a, m.b)
        res.kinds["hedge added"] += bool(now)
    else:
        tallies["hedge:cut"].add(m.doc, max(0, len(h) - len(now)), min(len(h), len(now)), m.a, m.b)
        tallies["hedge:cut"].outcomes += Counter(x.lower() for x in h) - Counter(x.lower() for x in now)
        res.kinds["hedge removed"] += len(now) < len(h)
    if m.sa != m.sb:
        res.kinds["words in another order" if Counter(m.sa) == Counter(m.sb) else "wording changed"] += 1
    facts = _facts(m, names)
    res.facts += [(m.a, m.b, m.doc)] if facts else []
    res.kinds["number or name corrected"] += facts


def _facts(m: Matched, names: set[str]) -> bool:
    """True when a number changed its value, or a name or date was replaced by another. Notes which words those were."""
    na, nb = numbers(m.a), numbers(m.b)
    va, vb = Counter(v for _, v in na), Counter(v for _, v in nb)
    lost, new = va - vb, vb - va
    for text, came in ((m.a, new), (m.b, lost)):  # "three" written as 3 is not a correction
        for w in re.findall(r"[a-z]+", text.lower()):
            if w in SPELLED and (SPELLED[w], "") in came:
                came[SPELLED[w], ""] -= 1
    heading = m.before[0].block == "heading"

    def name(w: Word, i: int, text: str) -> bool:
        if not w.text[0].isupper():
            return False
        first = not i or re.search(rf"[.!?:]\W+{re.escape(w.text)}", text)
        return w.text.lower() in names if first or heading else True  # a capital means nothing at the start or in a heading

    for op, i1, i2, j1, j2 in SequenceMatcher(None, m.sa, m.sb, autojunk=False).get_opcodes():
        if op != "replace":
            continue
        new_words = m.wb[j1:j2]
        for i in range(i1, i2):
            x = m.wa[i]
            if (any(k(x) and any(map(k, new_words)) for k in (_calendar, _spelled)) or (name(x, i, m.a) and any(name(y, j, m.b) for j, y in enumerate(new_words, j1)))):
                m.facts.add(i)
    return bool(m.facts) or bool(+lost and +new)


def _calendar(w: Word) -> bool:
    return w.text.lower() in CALENDAR or w.stem in CALENDAR


def _spelled(w: Word) -> bool:
    return w.text.lower() in SPELLED


def _blocks(doc: str, here: list[Matched], gone: list[Unit], ua: list[Unit], ub: list[Unit], tallies: dict[str, Tally]) -> None:
    for m in here:
        for k in BLOCK_RULES:
            n = sum(u.block == k for u in m.before)
            if n:
                stays = any(u.block == k for u in m.after)
                tallies[f"block:{k}"].add(doc, 0 if stays else n, n if stays else 0, m.a, m.b)
    for k in ("heading", "rule"):  # these have no words to turn into something else, so taking one out is the edit
        fewer = sum(u.block == k for u in ua) - sum(u.block == k for u in ub)
        for n, u in enumerate([u for u in gone if u.block == k]):  # the others got a new text
            tallies[f"block:{k}"].add(doc, int(n < fewer), int(n >= fewer), u.text, "(removed)")


def _order(doc: str, ua: list[Unit], ub: list[Unit], moved: list, tallies: dict[str, Tally]) -> None:
    body_a, body_b = ([i for i, u in enumerate(us) if u.block not in ("heading", "rule", "table")] for us in (ua, ub))
    if len(body_a) < 3 or not body_b:
        return
    up = next(((x[0], y[0]) for x, y in moved if y[0] == body_b[0] and x[0] in body_a[1:]), None)
    tallies["order:first"].add(doc, int(up is not None), int(up is None), ua[up[0]].text if up else "", "(moved to the start)")


def _length(lang: str, matched: list[Matched], tallies: dict[str, Tally], propose, docs: int) -> None:
    rows = [(size(m.a), max(size(u.text) for u in m.after), m) for m in matched if len(m.before) == 1 and m.before[0].block not in ("heading", "table", "rule") and language(m.a) == lang]
    best = None
    for limit in LIMITS:
        t = Tally()
        for n, now, m in rows:
            if n > limit:
                cut = now <= limit and (len(m.after) > 1 or now <= 0.85 * n)
                t.add(m.doc, int(cut), int(not cut), m.a, m.b)
        short = [now <= 0.85 * n for n, now, _ in rows if n <= limit]
        if t.holds(sum(short) / len(short) if short else 0) and t.count / (t.count + t.left) >= 0.8 and (best is None or t.count >= best[1].count):
            best = (limit, t)
    if best:
        limit, tallies[f"length:{lang}"] = best
        what = "Korean sentences" if lang == "ko" else "sentences"
        propose(f"length:{lang}", "sentence length", f"Keep {what} to {limit} words or fewer.", {"type": "length", "words": limit, "lang": lang}, docs)


def _phrases(matched: list[Matched], base: float, docs: int, taken: list[re.Pattern]) -> list[Pattern]:
    """Words and phrases that were replaced or taken out."""
    changed = [m for m in matched if m.sa != m.sb]
    wanted: set[tuple[str, ...]] = set()
    outcome: dict[tuple[str, ...], Counter] = defaultdict(Counter)
    surface: dict[tuple[str, ...], Counter] = defaultdict(Counter)
    for m in changed:
        for op, i1, i2, j1, j2 in SequenceMatcher(None, m.sa, m.sb, autojunk=False).get_opcodes():
            if op not in ("replace", "delete") or m.facts.intersection(range(i1, i2)):  # a corrected fact is no habit
                continue
            if m.restyled and i2 == len(m.sa):
                i2, j2 = i2 - 1, max(j1, j2 - 1)
            run = m.sa[i1:i2]
            m.gone |= set(range(i1, i2))
            wanted |= {g for g in grams(run) if any(len(s) > 1 or re.match("[A-Za-z]", s) for s in g)}
            if op == "delete" and len(run) > 1 and i2 < len(m.sa) and m.sa[i2] in ("to", "of", "that"):
                # "in order to" became "to": show the whole phrase and what is left of it.
                run, j2 = m.sa[i1 : i2 + 1], j1 + 1
                wanted.add(run)
                m.gone.add(i2)
            if run:
                ko = language(" ".join(run)) == "ko"
                outcome[run][_shown(m.wb[j1:j2]) if ko else " ".join(w.text.lower() for w in m.wb[j1:j2])] += 1
    tallies: dict[tuple[str, ...], Tally] = defaultdict(Tally)
    for m in matched:
        split, now, places = len(m.after) > len(m.before), grams(m.sb), defaultdict(list)
        for n in range(1, LONGEST + 1):
            for i in range(len(m.sa) - n + 1):
                if (g := m.sa[i : i + n]) in wanted and not (split and GLUE.issuperset(g)):  # a split takes out "and the" by itself
                    places[g].append(i)
        for g, at in places.items():
            # Taken out means every word of it went. If only some went, a shorter phrase tells the story.
            out_of = [i for i in at if m.gone.issuperset(range(i, i + len(g)))]
            tallies[g].add(m.doc, min(len(out_of), max(0, len(at) - now[g])), min(len(at), now[g]), m.a, m.b)
            surface[g][_shown(m.wa[at[0] : at[0] + len(g)])] += 1
    good = {g: t for g, t in tallies.items() if t.holds(base)}
    out = []
    for g in _widest(good):
        t = good[g]
        old = surface[g].most_common(1)[0][0]
        if any(rx.fullmatch(old) for rx in taken):
            continue
        new, n = outcome[g].most_common(1)[0] if outcome[g] else ("", 0)
        if new and n >= 2 and n / t.count >= 0.5:
            kind, rule = "wording", f'Write "{new}", not "{old}".'
        else:
            kind, rule = "wording", f'Do not write "{old}".'
        out.append(Pattern("phrase:" + " ".join(g), kind, rule, t.count, t.left, len(t.docs), docs, t.shown(), {"type": "regex", "pattern": "(?i)" + stem_regex(list(g))}))
    return out


def _shown(ws: list[Word]) -> str:
    """The words as a person would write them. One Korean noun or hada verb stands without its ending."""
    if len(ws) == 1 and re.match(rf"[{HANGUL}]", ws[0].stem):
        rest = ws[0].text[len(ws[0].stem) :]
        return ws[0].text if rest in ("다", "습니다", "어요", "아요") else ws[0].stem
    return " ".join(w.text.lower() for w in ws)


def _inside(q: tuple, p: tuple) -> bool:
    return len(q) < len(p) and any(p[i : i + len(q)] == q for i in range(len(p) - len(q) + 1))


def _widest(good: dict[tuple[str, ...], Tally]) -> list[tuple[str, ...]]:
    """Of phrases inside each other keep the longer one, unless the shorter one was changed clearly more often."""
    drop = set()
    for p in good:
        for q in good:
            if _inside(q, p):
                drop.add(p if good[q].count > 1.25 * good[p].count else q)
    keep = sorted((g for g in good if g not in drop), key=lambda g: (-good[g].count, -len(g), g))
    out: list[tuple[str, ...]] = []
    for g in keep:  # windows over one long phrase overlap; one of them is enough
        if not any(len(g) > 2 and len(h) > 2 and set(g) & set(h) and len(set(g) & set(h)) >= 0.6 * len(set(g)) for h in out):
            out.append(g)
    return out


def _closing(matched: list[Matched], deleted: list[tuple[str, Unit]], docs: int) -> list[Pattern]:
    """Whole sentences that are taken out again and again, known by a phrase they share."""
    base = len(deleted) / (len(deleted) + len(matched) or 1)
    tallies: dict[tuple[str, ...], Tally] = defaultdict(Tally)
    for doc, u in deleted:
        ws = words(u.text)
        least = 2 if language(u.text) == "ko" else 3
        for g in grams(tuple(w.stem for w in ws)):
            if len(g) >= least:
                tallies[g].add(doc, 1, 0, u.text, "(removed)")
    for m in matched:
        for g in grams(m.sa):
            if g in tallies:
                tallies[g].add(m.doc, 0, 1)
    good = {g: t for g, t in tallies.items() if t.holds(base)}
    out = []
    for g in _widest(good):
        t = good[g]
        rule = f'Leave out sentences like "{clip(t.examples[0][0], 60)}"'
        out.append(Pattern("sentence:" + " ".join(g), "sentence deleted", rule, t.count, t.left, len(t.docs), docs, t.shown(), {"type": "regex", "pattern": "(?i)" + stem_regex(list(g))}))
    return out


def clip(s: str, n: int = 100) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 3].rstrip() + "..."


def _code(p: Pair, a: code.Code, b: code.Code, tallies: dict[str, Tally], res: Result) -> None:
    habits, renamed, values = code.compare(a, b)
    for k, (changed, left) in habits.items():
        tallies[f"code:{k}"].add(p.name, 0, left)
        for x, y in changed:
            tallies[f"code:{k}"].add(p.name, 1, 0, x, y)
        res.kinds["code style changed"] += len(changed)
    for x, y in renamed:
        tallies[f"name:{x}"].add(p.name, 1, 0, x, y)
        tallies[f"name:{x}"].outcomes[y] += 1
        res.kinds["name changed in code"] += 1
    p_names = set(a.names) & set(b.names)
    for n in p_names:
        tallies[f"name:{n}"].add(p.name, 0, 1)
    res.facts += [(x, y, p.name) for x, y in values]
    res.kinds["number or name corrected"] += len(values)
