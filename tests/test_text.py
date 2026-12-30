import time
import zipfile

import pytest

from sonjil.align import align
from sonjil.text import SonjilError, ending, numbers, read, sentences, stem, units


@pytest.mark.parametrize("text, value", [
    ("1,000", (1000.0, "")), ("1000", (1000.0, "")), ("3만", (30000.0, "")), ("3만 5천", (35000.0, "")), ("1억 2,000만", (120000000.0, "")),
    ("-$1,200", (-1200.0, "")), ("$-1,200", (-1200.0, "")), ("12%", (12.0, "%")), ("12 percent", (12.0, "%")), ("3.5", (3.5, "")), ("5k", (5000.0, "")),
    ("5m", (5.0, "")), ("$5m", (5000000.0, "")),
    ("5천만", (50000000.0, "")), ("3백만", (3000000.0, "")), ("2천5백만", (25000000.0, "")), ("1억 5천만", (150000000.0, "")), ("3천", (3000.0, "")), ("3백", (300.0, "")), ("19백신", (19.0, "")),
])
def test_one_number(text, value):
    assert [v for _, v in numbers(f"about {text} here")] == [value]


def test_ranges_dates_and_versions():
    assert [v for _, v in numbers("3-5 days")] == [(3.0, ""), (5.0, "")]
    assert [v for _, v in numbers("on 2026-12-30 with 3.11.2")] == ["2026-12-30", "3.11.2"]


def test_sentences_keep_abbreviations_together():
    assert sentences("회의는 2027. 1. 15. 오후에 합니다. 끝입니다.") == ["회의는 2027. 1. 15. 오후에 합니다.", "끝입니다."]
    assert sentences("It opened in 2024. 3 people came.") == ["It opened in 2024.", "3 people came."]
    assert sentences("Dr. Kim came. See e.g. The Hill. Done!") == ["Dr. Kim came.", "See e.g. The Hill.", "Done!"]


def test_units_know_blocks_and_lines_and_skip_code():
    got = [(u.block, u.text, u.line) for u in units("# Title\n\nOne two.\nThree four. Five.\n\n```\nx = 1. Y\n```\n- item\n> said\n\n---\n")]
    assert got == [("heading", "Title", 1), ("para", "One two.", 3), ("para", "Three four.", 4), ("para", "Five.", 4), ("bullet", "item", 9), ("quote", "said", 10), ("rule", "---", 12)]


def test_stems_join_forms():
    assert {stem(w) for w in ("utilize", "utilizes", "utilized", "Utilizing")} == {"utiliz"}
    assert {stem(w) for w in ("use", "uses", "used", "using")} == {"use"}
    assert stem("us") == "us"
    assert {stem(w) for w in ("활용을", "활용하여", "활용합니다", "활용해야", "활용하면서", "활용했고")} == {"활용"}


@pytest.mark.parametrize("text, kind", [
    ("자료를 확인했습니다.", "formal"), ("자료를 확인했어요!", "polite"), ("자료를 확인했다.", "plain"),
    ("자료를 확인함", "noun"), ("담당자와 협의했음", "noun"), ("내일 다시 합시다.", "formal"), ("지금 가능한 시간입니까?", "formal"),
    ("신규 결제 시스템", ""), ("담당하는 사람", ""), ("올해 시장 수요", ""), ("전체 사업 개요", ""), ("매주 월요일마다", ""), ("가격이 비싸니까", ""), ("The end.", ""), ("보고서", ""),
])
def test_endings(text, kind):
    assert ending(text) == kind


def test_align_split_moved_and_deleted():
    a = units("The red pump failed on Monday and the spare pump took over after an hour. Nobody was hurt that day. Birds sing.")
    b = units("Nobody was hurt that day. The red pump failed on Monday. The spare pump took over after an hour.")
    kept, moved = align(a, b)
    assert sorted(kept + moved) == [([0], [1, 2]), ([1], [0])]


def test_a_long_document_where_every_sentence_changed_is_still_paired():
    names = [f"{x}{y}" for x in "가나다라마바사아자차카타파하" for y in "강산들숲길논밭섬"] * 3
    old = [f"{n} 자료 {i}번을 {n} 담당자가 확인했어요." for i, n in enumerate(names)]
    a, b = units("\n\n".join(old)), units("\n\n".join(x.replace("했어요", "했습니다") for x in old))
    assert len(a) == 336
    kept, moved = align(a, b)
    assert kept == [([i], [i]) for i in range(336)] and moved == []


@pytest.mark.parametrize("text", ["." * 300_000, "a. b. " * 20_000, "word word\n" * 20_000, "\n" * 300_000, " " * 300_000, '.")' * 100_000])
def test_odd_input_does_not_take_forever(text):
    t = time.process_time()
    units(text)
    assert time.process_time() - t < 5


def test_paragraphs_in_another_order():
    a = ["The old pump failed on Monday. We called the repair shop at once.", "The garden needs water every day! Volunteers utilize the long hose.",
         "Tickets cost five dollars at the gate. Children enter without a ticket.", "Thank you."]
    b = [x.replace("day!", "day.").replace("utilize", "use") for x in a]
    place = {0: [0, 1], 1: [2, 3], 2: [4, 5], 3: [6]}  # the sentences of each paragraph
    for order in ((2, 0, 1, 3), (3, 2, 1, 0), (1, 2, 0, 3)):
        kept, moved = align(units("\n\n".join(a)), units("\n\n".join(b[i] for i in order)))
        assert sorted(kept + moved) == sorted(([i], [j]) for j, i in enumerate(i for p in order for i in place[p]))


def test_text_box_in_a_word_file_is_read_once(tmp_path):
    f = tmp_path / "a.docx"
    box = "<w:txbxContent><w:p><w:r><w:t>Inside.</w:t></w:r></w:p></w:txbxContent>"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/markup-compatibility/2006">'
                   f"<w:p><w:r><w:t>Outside.</w:t><m:AlternateContent><m:Choice>{box}</m:Choice><m:Fallback>{box}</m:Fallback></m:AlternateContent></w:r></w:p></w:document>")
    assert read(f) == "Outside.\n\nInside."


def test_hostile_docx(tmp_path):
    f = tmp_path / "a.docx"
    bomb = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "bb"><!ENTITY c SYSTEM "file:///etc/hosts">]><x>&a;&c;</x>'
    for data, message in ((bomb.encode("utf-16"), "document type"), (b" " * 20_000_001, "more than 20 MB"), (b'<?xml version="1.0" encoding="none"?><x/>', "not a readable")):
        with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", data)
        with pytest.raises(SonjilError, match=message):
            read(f)
    raw = bytearray(f.read_bytes())
    raw[6] |= 1  # says that it is encrypted, in both headers
    raw[raw.index(b"PK\x01\x02") + 8] |= 1
    f.write_bytes(raw)
    with pytest.raises(SonjilError, match="not a readable"):
        read(f)


def test_docx(tmp_path):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    f = tmp_path / "a.docx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("word/document.xml", f"<w:document {w}><w:body><w:p><w:r><w:t>One </w:t></w:r><w:ins><w:r><w:t>two.</w:t></w:r></w:ins>"
                   "<w:del><w:r><w:delText>old</w:delText></w:r></w:del></w:p><w:p><w:r><w:t>Three.</w:t></w:r></w:p></w:body></w:document>")
    assert read(f) == "One two.\n\nThree."
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("word/document.xml", "<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>")
    with pytest.raises(SonjilError, match="document type"):
        read(f)
    f.write_text("no zip", encoding="utf-8")
    with pytest.raises(SonjilError, match="not a readable Word file"):
        read(f)


def test_unreadable_files_are_named(tmp_path):
    (tmp_path / "a.md").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(SonjilError, match="not UTF-8"):
        read(tmp_path / "a.md")
    with pytest.raises(SonjilError, match="cannot be read"):
        read(tmp_path / "none.md")
    with pytest.raises(SonjilError, match="sonjil reads"):
        read(tmp_path / "a.pdf")


def test_a_long_rewritten_document_takes_seconds():
    old, new = (". ".join(f"The {x[i % 7]} team {x[i % 5]} moved part {i} of the {x[i % 3]} wall near the {x[i % 6]} gate" for i in range(1000)) + "."
                for x in (["red", "blue", "green", "old", "new", "tall", "wet"], ["pump", "shed", "map", "lamp", "bell", "rope", "cart"]))
    t = time.process_time()
    kept, _ = align(units(old), units(new))
    assert len(kept) > 900 and time.process_time() - t < 30
