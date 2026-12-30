"""Invented drafts, an invented editor with known habits plus random edits, and a count of what sonjil finds.

    python examples/simulate.py

Every number in the design notes comes from this script. Nothing here is a real document.
"""

from __future__ import annotations

import random
import re

from sonjil.learn import Pair, learn

FIRST_SEED = 700_000  # not the seeds that were looked at while the thresholds were set
NOUNS = (
    "report budget schedule survey sample meeting contract device library parser server invoice customer partner "
    "village kitchen bridge garden teacher student clinic museum harbor engine battery sensor"
).split()
VERBS = "covers explains changes supports delays improves replaces describes measures reduces follows shapes".split()
ADJS = "new small careful early local simple quiet steady useful late broad narrow plain modern old".split()
KO_NOUNS = "보고서 예산 일정 설문 표본 회의 계약 장비 자료 서버 고객 마을 정원 학생 병원 박물관 항구 엔진 전지 센서".split()
KO_VERBS = "정리 확인 검토 비교 설명 측정 개선 교체 기록 분석".split()

# What to look for in the ids of the patterns found, for each habit.
ENGLISH = {
    "em dash to comma": "mark:em_dash", "utilize to use": "phrase:utiliz", "filler phrase removed": "phrase:it is important to not that", "bold removed": "mark:bold",
    "exclamation to full stop": "mark:exclamation", "contraction written out": "mark:contraction", "long sentence split": "length:en", "closing offer deleted": "sentence:let me know if you",
}
KOREAN = {"polite to formal ending": "ending:polite", "hwalyong to sayong": "phrase:활용", "middle dot to comma": "mark:middle_dot"}


def english(r: random.Random) -> str:
    n, v, a = (lambda: r.choice(NOUNS)), (lambda: r.choice(VERBS)), (lambda: r.choice(ADJS))

    def plain() -> str:
        return r.choice([
            f"The {a()} {n()} {v()} the {n()} in {r.randint(2, 90)} days.", f"Our {n()} {v()} a {a()} {n()} and a {n()}.",
            f"Each {n()} {v()} one {a()} {n()}.", f"We compared the {n()} with the {a()} {n()}.",
        ])

    special = [
        lambda: f"The {n()} {v()} the {n()} \u2014 a {a()} {n()} \u2014 this year.",
        lambda: f"We utilize the {a()} {n()} for the {n()}.",
        lambda: f"It is important to note that the {n()} {v()} the {n()}.",
        lambda: f"The {n()} is **{a()}** and {v()} the {n()}.",
        lambda: f"The {a()} {n()} {v()} every {n()}!",
        lambda: f"The {n()} doesn't match the {a()} {n()}.",
        lambda: f"The {a()} {n()} {v()} the {n()} near the {a()} {n()} on most days of the week, and the {n()} {v()} the {a()} {n()} that the {n()} team bought for the {n()} last year.",
    ]
    body = [f() for f in special] + [plain() for _ in range(8)]
    r.shuffle(body)
    return f"# The {a()} {n()}\n\n" + "\n\n".join(" ".join(body[i : i + 4]) for i in range(0, len(body), 4)) + f"\n\nLet me know if you want more about the {n()}.\n"


def korean(r: random.Random) -> str:
    n, v = (lambda: r.choice(KO_NOUNS)), (lambda: r.choice(KO_VERBS))
    body = [f"{n()}에서 {n()} 자료를 {v()}했어요." for _ in range(6)]
    body += [f"새 {n()}에 맞춰 {n()} 내용을 활용하여 {v()}했어요.", f"{n()}\u00b7{n()} 자료를 함께 {v()}해요.", f"{n()}보다 {n()} 쪽을 먼저 {v()}해요."]
    r.shuffle(body)
    return "\n\n".join(" ".join(body[i : i + 3]) for i in range(0, len(body), 3)) + "\n"


def habits(s: str, r: random.Random, keep: float) -> str:
    """The editor's habits. Each place is overlooked with probability keep."""
    def sub(rx, to, text):
        return re.sub(rx, lambda m: m[0] if r.random() < keep else m.expand(to), text)

    s = sub(" \u2014 ", ", ", s)
    s = sub(r"\butilize\b", "use", s)
    s = re.sub(r"It is important to note that (\w)", lambda m: m[0] if r.random() < keep else m[1].upper(), s)
    s = sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = sub("!", ".", s)
    s = sub(r"\bdoesn't\b", "does not", s)
    s = re.sub(r", and the (\w+ \w+ the \w+ \w+ that)", lambda m: m[0] if r.random() < keep else f". The {m[1]}", s)
    s = sub(r"\n\nLet me know if .*\n", "\n", s)
    s = sub("했어요", "했습니다", s)
    s = sub("해요", "합니다", s)
    s = sub("활용하여", "사용하여", s)
    return sub("\u00b7", ", ", s)


def noise(s: str, r: random.Random, rate: float) -> str:
    """One-off edits: another word, a word less, another number, a sentence less."""
    paras = []
    for p in s.split("\n\n"):
        out = []
        for one in re.split(r"(?<=[.!]) ", p):
            if r.random() < rate:
                ws, kind = one.split(" "), r.random()
                i = r.randrange(len(ws))
                pool = KO_NOUNS if re.search("[가-힣]", one) else NOUNS + ADJS
                if kind < 0.5 and ws[i].isalpha():
                    ws[i] = r.choice(pool)
                elif kind < 0.75 and len(ws) > 4 and 0 < i < len(ws) - 1:
                    del ws[i]
                elif kind < 0.9:
                    ws = [str(int(w) + 3) if w.isdigit() else w for w in ws]
                elif len(out):
                    continue
                one = " ".join(ws)
            out.append(one)
        paras.append(" ".join(out))
    return "\n\n".join(paras)


def trial(write, wanted: dict, pairs: int, seed: int, keep: float = 0.1, rate: float = 0.25, with_habits: bool = True) -> tuple[set, list]:
    """Habits found, and patterns that belong to no habit."""
    r = random.Random(seed)
    docs = []
    for i in range(pairs):
        d = write(r)
        docs.append(Pair(f"doc{i}", d, noise(habits(d, r, keep) if with_habits else d, r, rate)))
    found = [p.id for p in learn(docs).patterns]
    hit = {h for h, key in wanted.items() if with_habits and any(p.startswith(key) for p in found)}
    return hit, [p for p in found if not (with_habits and any(p.startswith(k) for k in wanted.values()))]


def main() -> None:
    runs = 20
    for name, write, wanted in (("English", english, ENGLISH), ("Korean", korean, KOREAN)):
        print(f"{name}: {len(wanted)} habits, each place overlooked 10% of the time, a random edit in 25% of sentences, {runs} runs")
        for pairs in (2, 3, 4, 5, 8, 12, 20):
            got = [trial(write, wanted, pairs, FIRST_SEED + 1000 * pairs + s) for s in range(runs)]
            missed = {h: sum(h not in g for g, _ in got) for h in wanted}
            print(f"  {pairs:2} pairs: {sum(len(g) for g, _ in got) / runs / len(wanted):4.0%} of habits found, {sum(len(f) for _, f in got) / runs:.2f} false patterns per run"
                  + (f"  (missed: {', '.join(f'{h} {n}' for h, n in missed.items() if n)})" if any(missed.values()) else ""))
        for pairs in (5, 20):
            got = [trial(write, wanted, pairs, FIRST_SEED + s, with_habits=False, rate=0.5) for s in range(runs)]
            print(f"  {pairs:2} pairs, random edits in half of the sentences and no habit: {sum(len(f) for _, f in got) / runs:.2f} false patterns per run")
        for keep, rate in ((0.3, 0.25), (0.5, 0.25), (0.1, 0.5)):
            got = [trial(write, wanted, 8, FIRST_SEED + s, keep, rate) for s in range(runs)]
            hits, wrong = sum(len(g) for g, _ in got) / runs / len(wanted), sum(len(f) for _, f in got) / runs
            print(f"   8 pairs, {keep:.0%} overlooked, random edit in {rate:.0%} of sentences: {hits:4.0%} found, {wrong:.2f} false")


if __name__ == "__main__":
    main()
