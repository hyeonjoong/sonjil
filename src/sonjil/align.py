"""Which sentence of the draft became which sentence of the edited version."""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher

from .text import Unit, words

SAME = 0.4  # below this two sentences are not versions of each other
MOVED = 0.65  # stricter, since a sentence that moved can be compared with every other one
BIG = 100_000  # above this many combinations a long run of changed sentences is paired window by window
WINDOW = 80

Bag = tuple[frozenset, frozenset]  # words and pairs of letters


def _several(items) -> frozenset:
    """A set that keeps repeats apart: the second "the" is ("the", 1). Comparing two sets is much faster than two counters."""
    return frozenset(x if not k else (x, k) for x, n in Counter(items).items() for k in range(n))


def _bag(us: list[Unit]) -> Bag:
    text = " ".join(u.text for u in us)
    low = "".join(text.lower().split())
    return _several(w.stem for w in words(text)), _several(low[i : i + 2] for i in range(len(low) - 1))


def _score(shared_words: int, shared_letters: int, a: Bag, b: Bag) -> float:
    w, c = len(a[0]) + len(b[0]), len(a[1]) + len(b[1])
    return max(2 * shared_words / w if w else 0.0, 0.9 * (2 * shared_letters / c) if c else 0.0)


def _alike(a: Bag, b: Bag) -> float:
    return _score(len(a[0] & b[0]), len(a[1] & b[1]), a, b)


def similarity(a: list[Unit], b: list[Unit]) -> float:
    return _alike(_bag(a), _bag(b))


Group = tuple[list[int], list[int]]


def _block(a: list[Unit], b: list[Unit]) -> list[Group]:
    """Best order-keeping pairing by dynamic programming, where one sentence may become two or three and two may become one."""
    n, m = len(a), len(b)
    if not n or not m or n * m > BIG:
        return []
    shapes = [(1, 1), (1, 2), (1, 3), (2, 1)]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple[int, int]]] = [[(0, 0)] * (m + 1) for _ in range(n + 1)]
    bags_a = {(i, k): _bag(a[i : i + k]) for i in range(n) for k in (1, 2) if i + k <= n}
    bags_b = {(j, k): _bag(b[j : j + k]) for j in range(m) for k in (1, 2, 3) if j + k <= m}
    both = [[(len(bags_a[i, 1][0] & bags_b[j, 1][0]), len(bags_a[i, 1][1] & bags_b[j, 1][1])) for j in range(m)] for i in range(n)]
    one = [[_score(*both[i][j], bags_a[i, 1], bags_b[j, 1]) for j in range(m)] for i in range(n)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i and best[i - 1][j] >= best[i][j]:
                best[i][j], back[i][j] = best[i - 1][j], (1, 0)
            if j and best[i][j - 1] > best[i][j]:
                best[i][j], back[i][j] = best[i][j - 1], (0, 1)
            for x, y in shapes:
                if i < x or j < y or (x + y > 2 and any(u.block in ("heading", "table", "rule") for u in a[i - x : i] + b[j - y : j])):
                    continue
                parts = [one[p][q] for p in range(i - x, i) for q in range(j - y, j)]
                if x + y > 2 and (min(parts) < 0.1 or max(parts) > 0.9):
                    continue  # a piece has nothing in common with the whole, or is the whole
                if x + y == 2:
                    s = parts[0]
                else:  # joined sentences share at most what their pieces share, and a pair of letters at each joint
                    cells = [both[p][q] for p in range(i - x, i) for q in range(j - y, j)]
                    most = _score(sum(c[0] for c in cells), sum(c[1] for c in cells) + x + y - 2, bags_a[i - x, x], bags_b[j - y, y]) + 1e-9
                    if most < SAME or best[i - x][j - y] + (x + y) * most - 0.15 * (x + y - 2) <= best[i][j]:
                        continue  # cannot win, so the slow comparison is not needed
                    s = _alike(bags_a[i - x, x], bags_b[j - y, y])
                gain = (x + y) * s - 0.15 * (x + y - 2)
                if s >= SAME and best[i - x][j - y] + gain > best[i][j]:
                    best[i][j], back[i][j] = best[i - x][j - y] + gain, (x, y)
    out, i, j = [], n, m
    while i and j:
        x, y = back[i][j]
        if x and y:
            out.append((list(range(i - x, i)), list(range(j - y, j))))
        i, j = i - x, j - y
    return out[::-1]


def _long(a: list[Unit], b: list[Unit]) -> list[Group]:
    """The same for a long run: pair a window, keep its first half, go on from there."""
    if len(a) * len(b) <= BIG:
        return _block(a, b)
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        got = _block(a[i : i + WINDOW], b[j : j + WINDOW])
        last = i + WINDOW >= len(a) and j + WINDOW >= len(b)
        got = got if last else got[: (len(got) + 1) // 2]
        out += [([i + p for p in x], [j + q for q in y]) for x, y in got]
        if last:
            break
        i, j = (out[-1][0][-1] + 1, out[-1][1][-1] + 1) if got else (i + WINDOW // 2, j + WINDOW // 2)
    return out


def align(a: list[Unit], b: list[Unit]) -> tuple[list[Group], list[Group]]:
    """Groups that kept their place, and groups that moved."""
    kept: list[Group] = []
    sm = SequenceMatcher(None, [(u.block, u.text) for u in a], [(u.block, u.text) for u in b], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            kept += [([i], [j]) for i, j in zip(range(i1, i2), range(j1, j2), strict=True)]
        elif op == "replace":
            kept += [([i1 + i for i in x], [j1 + j for j in y]) for x, y in _long(a[i1:i2], b[j1:j2])]
    used_a, used_b = {i for x, _ in kept for i in x}, {j for _, y in kept for j in y}
    moved: list[Group] = []
    spare: dict[str, list[int]] = {}
    for j in range(len(b)):
        if j not in used_b:
            spare.setdefault(b[j].text, []).append(j)
    for i, u in enumerate(a):  # the same sentence elsewhere, however short
        if i not in used_a and spare.get(u.text):
            j = spare[u.text].pop(0)
            moved.append(([i], [j]))
            used_a.add(i)
            used_b.add(j)
    for _ in range(5):  # each round finds the pairs that keep their order among what is left
        left_a = [i for i in range(len(a)) if i not in used_a and len(words(a[i].text)) >= 3]
        left_b = [j for j in range(len(b)) if j not in used_b]
        new = [([left_a[i] for i in x], [left_b[j] for j in y]) for x, y in _block([a[i] for i in left_a], [b[j] for j in left_b])]
        new = [(x, y) for x, y in new if similarity([a[i] for i in x], [b[j] for j in y]) >= MOVED]
        if not new:
            break
        moved += new
        used_a |= {i for x, _ in new for i in x}
        used_b |= {j for _, y in new for j in y}
    return kept, moved
