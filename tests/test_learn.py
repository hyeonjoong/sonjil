import re
import sys
from pathlib import Path

import pytest

from sonjil.code import Code
from sonjil.learn import HEDGE, MARKS, Pair, learn
from sonjil.rules import Rule, check_text
from sonjil.text import stem, stem_regex, words

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))
import simulate  # noqa: E402


def by_id(res):
    return {p.id: p for p in res.patterns}


def pairs(*texts, suffix=".md"):
    return [Pair(f"d{i}", a, b, suffix) for i, (a, b) in enumerate(texts)]


FILLER = " The gate opens at noon. Birds sit on the old wall."


def test_replacement_with_hand_counted_numbers():
    res = learn(pairs(
        ("We utilize the shed." + FILLER, "We use the shed." + FILLER),
        ("They utilized two pumps. She utilizes one map." + FILLER, "They used two pumps. She utilizes one map." + FILLER),
        ("Teams utilize a radio." + FILLER, "Teams use a radio." + FILLER),
    ))
    p = by_id(res)["phrase:utiliz"]
    assert (p.count, p.left, p.docs, p.all_docs) == (3, 1, 3, 3)
    assert p.rule == 'Write "use", not "utilize".'
    assert p.often() == "changed 3 of 4, in 3 of 3 documents, left alone 1"
    assert [p.id for p in res.patterns] == ["phrase:utiliz"]


def test_always_is_said_only_when_true():
    one = ("Stop! Go! Wait here now!", "Stop. Go. Wait here now.")
    assert by_id(learn(pairs(one, one)))["mark:exclamation"].often() == "changed 6 of 6, in 2 of 2 documents, always"
    left = ("Stop! Go! Wait here now!", "Stop. Go. Wait here now!")
    p = by_id(learn(pairs(one, one, left)))["mark:exclamation"]
    assert p.often() == "changed 8 of 9, in 3 of 3 documents, left alone 1"


def test_not_a_habit_when_usually_left_alone_or_in_one_document():
    a, b = "We utilize it." + FILLER, "We use it." + FILLER
    assert learn(pairs((a, b), (a, b), (a, b), *[(a, a)] * 4)).patterns == []
    assert learn([Pair("same", a, b), Pair("same", a + " More.", b + " More."), Pair("same", a + " Less.", b + " Less.")]).patterns == []


def test_deleting_a_sentence_says_nothing_about_its_characters():
    a = "The pump works. The map \u2014 a new one \u2014 hangs in the hall. Birds sing."
    res = learn(pairs(*[(a, "The pump works. Birds sing.")] * 3))
    assert "mark:em_dash" not in by_id(res)


def test_numbers_and_names_stand_apart():
    res = learn(pairs(
        ("The bill was 1,000 won.", "The bill was 1000 won."), ("It costs 3만 원 now.", "It costs 30,000 원 now."), ("We saw three birds.", "We saw 3 birds."),
        ("The bill was $1,200 then.", "The bill was -$1,200 then."), ("We meet on Monday again.", "We meet on Tuesday again."), ("The train to Busan left.", "The train to Daegu left."),
        ("Growth was 12% last year.", "Growth was 21% last year."), ("You may go in May.", "You may go in May!"),
    ))
    assert [d for _, _, d in res.facts] == ["d3", "d4", "d5", "d6"]
    assert res.kinds["number or name corrected"] == 4
    assert res.patterns == []


def test_month_of_may_is_not_a_hedge():
    assert learn(pairs(("We open in May again.", "We open in June again."))).kinds["hedge removed"] == 0


def test_hedges_added():
    a = "The drug cures colds. The gate opens at noon."
    res = learn(pairs(*[(a, "The drug may cure colds. The gate opens at noon.")] * 3))
    p = by_id(res)["hedge:add"]
    assert (p.count, p.left, p.check) == (3, 3, None)


def test_sentence_length_and_split():
    long = "The {0} team bought a new pump for the north field last spring and the old pump now serves the small garden behind the {0} house."
    cut = "The {0} team bought a new pump for the north field last spring. The old pump now serves the small garden behind the {0} house."
    res = learn(pairs(*[(long.format(x) + FILLER, cut.format(x) + FILLER) for x in ("red", "blue", "green")]))
    p = by_id(res)["length:en"]
    assert p.rule == "Keep sentences to 25 words or fewer." and (p.count, p.left) == (3, 0)
    assert res.kinds["sentence split"] == 3
    assert [p.id for p in res.patterns] == ["length:en"]


def test_moved_to_the_start():
    a = "We looked at three pumps. Each ran for a week. Buy the red pump for the north field."
    b = "Buy the red pump for the north field. We looked at three pumps. Each ran for a week."
    p = by_id(learn(pairs(*[(a, b)] * 3, (a, a))))["order:first"]
    assert p.often() == "3 of 4 documents"


def test_korean():
    res = learn(pairs(*[(f"{x} 자료를 활용하여 정리했어요. 내일 {x} 회의를 해요.", f"{x} 자료를 사용하여 정리했습니다. 내일 {x} 회의를 합니다.") for x in ("병원", "정원", "서버")]))
    got = by_id(res)
    assert set(got) == {"ending:polite", "phrase:활용"}
    assert (got["ending:polite"].count, got["ending:polite"].left) == (6, 0)
    assert got["phrase:활용"].rule == 'Write "사용", not "활용".'


def test_python_code():
    a = "import os, sys\nfrom math import *\n\ndef getName{0}(userId):\n    # get the name\n    df = userId\n    print(df)\n    return 10\n"
    b = "import os\nimport sys\nfrom math import pi\n\ndef get_name{0}(user_id):\n    table = user_id\n    return 12\n"
    res = learn(pairs(*[(a.format(x), b.format(x)) for x in "123"], suffix=".py"))
    got = by_id(res)
    assert (got["code:camel"].count, got["code:camel"].left) == (6, 0)
    assert {"code:star", "code:multi_import", "code:comment", "code:print", "name:df"} <= set(got)
    assert got["name:df"].rule == "Name it table, not df."
    assert "code:no_hint" not in got
    assert len(res.facts) == 3
    assert "is not valid Python" in learn(pairs(("def (", "x = 1"), suffix=".py")).skipped[0]


def test_phrase_expression_agrees_with_stems():
    for word, forms in {"utilize": ["utilizes", "Utilized", "utilizing"], "활용": ["활용을", "활용하여", "활용합니다"], "use": ["used", "using", "uses"]}.items():
        rx = re.compile("(?i)" + stem_regex([stem(word)]))
        assert all(rx.fullmatch(f) for f in forms)
    assert not re.search(stem_regex(["사용"]), "사용자 설명")
    assert not re.search("(?i)" + stem_regex(["us"]), "bus and user")
    assert not re.search("(?i)" + stem_regex([stem("use")]), "tell us")
    for w in "thing string bring need does goes news this these during speed don\u2019t bus users less use uses used using us 회의를 사용자".split():
        assert re.fullmatch("(?i)" + stem_regex([words(w)[0].stem]), w), w
    assert re.search("(?i)" + stem_regex(["within", "day"]), "within 5 days")


def test_mark_expressions():
    assert len(re.findall(MARKS["bold"][2], "**light, but not *too* light** and **b**, 2 ** 3 ** 4")) == 2
    text = "It's fine (or so they say); don\u2019t \u2014 use **bold** red, blue, and green..."
    hit = {k for k, (_, _, rx) in MARKS.items() if re.search(rx, text)}
    assert hit == {"em_dash", "curly", "ellipsis", "semicolon", "bold", "contraction", "parentheses", "list_comma"}


@pytest.mark.parametrize("write, wanted", [(simulate.english, simulate.ENGLISH), (simulate.korean, simulate.KOREAN)])
def test_simulated_editor(write, wanted):
    got = [simulate.trial(write, wanted, 8, seed) for seed in range(4)]
    assert sum(len(h) for h, _ in got) >= 0.9 * 4 * len(wanted)
    assert sum(len(f) for _, f in got) <= 1
    assert sum(len(simulate.trial(write, wanted, 8, seed, with_habits=False)[1]) for seed in range(4)) <= 1


def test_nothing_changed():
    res = learn(pairs(("Same text here.", "Same text here."), ("", "")))
    assert res.patterns == [] and res.facts == []


KINDS = ("red pump", "blue shed", "green map", "old door")


@pytest.mark.parametrize("before, after", [
    ("The {} arrives in May for us.", "The {} arrives in June for us."), ("The {} goes to Busan by road.", "The {} goes to Daegu by road."),
    ("The {} was bought by Mina Park last year.", "The {} was bought by Jiho Lee last year."), ("The {} takes three weeks to arrive.", "The {} takes four weeks to arrive."),
    ("Busan gets the {}. We ship to Busan by road.", "Daegu gets the {}. We ship to Daegu by road."), ("새 {} 회의는 화요일에 합니다.", "새 {} 회의는 목요일에 합니다."),
    ("The {} costs 300 won now.", "The {} costs 450 won now."),
])
def test_a_fact_corrected_everywhere_is_not_a_habit(before, after):
    res = learn(pairs(*[(before.format(k) + FILLER, after.format(k) + FILLER) for k in KINDS]))
    assert res.patterns == []
    assert {d for _, _, d in res.facts} == {"d0", "d1", "d2", "d3"}


def test_one_long_document_does_not_outvote_the_others():
    long = " ".join(f"We utilize pump {i} in the {k}." for i in range(4) for k in KINDS)
    same = [("We utilize the " + k + "." + FILLER,) * 2 for k in KINDS]
    first = [(long, long.replace("utilize", "use")), ("We utilize a radio." + FILLER, "We use a radio." + FILLER)]
    assert learn(pairs(*first, *same)).patterns == []  # 17 of 21 places, but 2 of 6 documents
    p = by_id(learn(pairs(*first, *same[:2])))["phrase:utiliz"]
    assert p.often() == "changed 17 of 19, in 2 of 4 documents, left alone 2"


def test_a_heading_with_a_new_text_was_not_removed():
    a, b = "# Overview\n\nThe {} works." + FILLER, "# What changed in spring\n\nThe {} works." + FILLER
    assert learn(pairs(*[(a.format(k), b.format(k)) for k in KINDS])).patterns == []
    p = by_id(learn(pairs(*[(a.format(k), b.format(k).split("\n\n")[1]) for k in KINDS])))["block:heading"]
    assert (p.count, p.left) == (4, 0)


def test_code_and_links_are_left_out_of_the_counts_as_in_the_check():
    a = "The {} works; it is new. Type `a; b` or see https://example.org/a;b now."
    p = by_id(learn(pairs(*[(a.format(k), a.format(k).replace("works; it", "works. It")) for k in KINDS])))["mark:semicolon"]
    assert p.often() == "changed 4 of 4, in 4 of 4 documents, never left alone"
    assert [v.shown for v in check_text(a, [Rule(1, "accepted", p, p.rule)])] == [";"]


# Invented business messages. Counted by hand: 9 haeyo sentences changed, 1 kept ("공유해 주세요"), 진행 cut 4 times, "것으로 보입니다" 3 times.
NOTES = [
    ("회의 일정이 바뀌었어요. 원래 화요일이었는데 목요일로 옮겼어요. 회의실은 그대로 5층이에요. 자료는 수요일까지 공유해 주세요.",
     "회의 일정이 바뀌었습니다. 원래 화요일이었는데 목요일로 옮겼습니다. 회의실은 그대로 5층입니다. 자료는 수요일까지 공유해 주세요."),
    ("견적서를 첨부해요. 운송비는 포함하지 않았어요. 검토 부탁드려요.", "견적서를 첨부합니다. 운송비는 포함하지 않았습니다. 검토 부탁드립니다."),
    ("출장비 정산은 매달 25일에 마감돼요. 늦으면 다음 달로 넘어가요. 양식은 게시판에 있어요.", "출장비 정산은 매달 25일에 마감됩니다. 늦으면 다음 달로 넘어갑니다. 양식은 게시판에 있습니다."),
    ("고객 설문을 진행했습니다. 배송 지연이 가장 큰 불만인 것으로 보입니다. 물류팀과 협의를 진행하겠습니다.", "고객 설문을 했습니다. 배송 지연이 가장 큰 불만입니다. 물류팀과 협의하겠습니다."),
    ("신제품 시험을 진행했습니다. 내구성은 기준을 넘은 것으로 보입니다. 견본은 내일 도착합니다.", "신제품을 시험했습니다. 내구성은 기준을 넘었습니다. 견본은 내일 도착합니다."),
    ("홈페이지 개편은 예정대로 진행 중입니다. 첫 화면이 복잡한 것으로 보입니다. 온라인으로 신청할 수 있습니다.",
     "홈페이지 개편은 예정대로 되고 있습니다. 첫 화면이 복잡합니다. 온라인으로 신청할 수 있습니다."),
]


def test_korean_business_messages_counted_by_hand():
    got = by_id(learn(pairs(*NOTES)))
    assert {k: (p.count, p.left) for k, p in got.items()} == {"ending:polite": (9, 1), "phrase:진행": (4, 0), "phrase:것으 보입니": (3, 0)}
    assert got["phrase:것으 보입니"].rule == 'Do not write "것으로 보입니다".' and got["phrase:진행"].rule == 'Do not write "진행".'
    rules = [Rule(i, "accepted", p, p.rule) for i, p in enumerate(got.values())]
    assert check_text("결제는 카드로 할 수 있습니다. 내일 회의를 합니다. 신규 결제 시스템 개요", rules) == []
    assert len(check_text("검토를 진행하겠습니다. 효과가 있는 것으로 보입니다. 내일 다시 알려 드릴게요.", rules)) == 3


def test_mixed_new_endings_are_not_called_one_style():
    res = learn(pairs(*[(f"{x} 자료를 봤어요. 새 {x} 문서를 냈어요.", f"{x} 자료를 봤습니다. 새 {x} 문서를 냈다.") for x in ("병원", "정원", "서버")]))
    assert by_id(res)["ending:polite"].rule == "Do not end Korean sentences in the polite style (haeyo)."


def test_reported_and_amazon_are_not_hedges():
    assert HEDGE.findall("아마존에서 샀다. 아마추어 대회다. 부작용이 없는 것으로 보고되었다. 끝난 것으로 보도됐다.") == []
    assert HEDGE.findall("아마도 맞다. 아마 맞다. 효과가 있는 것으로 보인다. 원인으로 본 것으로 보고 있다.") == ["아마", "아마", "것으로 보", "것으로 보"]


def test_the_same_korean_amount_written_another_way_is_not_a_correction():
    res = learn(pairs(("예산은 5천만 원입니다.", "예산은 5,000만 원입니다."), ("비용은 3백만 원입니다.", "비용은 300만 원입니다."), ("예산은 5천만 원입니다.", "예산은 5천 원입니다.")))
    assert [d for _, _, d in res.facts] == ["d2"]


def test_a_form_feed_does_not_shift_the_lines_of_code():
    assert Code("a = 1\n\x0c\nmyName = 2\nimport os, sys\n").found["multi_import"] == [("os", 4, "import os, sys")]
