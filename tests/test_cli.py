import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sonjil.cli import main
from sonjil.sources import sessions

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture(autouse=True)
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_learn_decide_check_write(capsys):
    assert main(["learn", str(EXAMPLES / "pairs")]) == 0
    out = capsys.readouterr().out
    assert '1. Write "use", not "utilize".  [proposed]\n   wording: changed 4 of 5, in 2 of 3 documents, left alone 1' in out
    assert "Numbers and names corrected: 2." in out
    assert main(["check", str(EXAMPLES / "new-draft.md")]) == 2  # nothing accepted yet
    assert main(["rules", "accept", "1", "3"]) == 0
    assert main(["rules", "refuse", "2"]) == 0
    assert main(["rules", "edit", "4", "Start with the point."]) == 0
    capsys.readouterr()
    assert main(["check", str(EXAMPLES / "new-draft.md")]) == 1
    out = capsys.readouterr().out.replace(str(EXAMPLES), "X").replace("\\", "/")
    assert out == ('X/new-draft.md:3: rule 1: Write "use", not "utilize".\n    utilize\nX/new-draft.md:3: rule 3: Do not use semicolons.\n    ;\n'
                   "2 places to look at, 3 rules checked.\n")
    assert main(["rules", "write", "R.md"]) == 0
    assert Path("R.md").read_text(encoding="utf-8") == ('## Style rules learned from my edits\n\n- Write "use", not "utilize".\n- Do not use semicolons.\n- Start with the point.\n')
    Path("R.md").write_text("mine", encoding="utf-8")
    assert main(["rules", "write", "R.md"]) == 2
    assert Path("R.md").read_text(encoding="utf-8") == "mine"
    assert Path(".sonjil/.gitignore").read_text(encoding="utf-8") == "*\n"
    # Decisions survive another run, and the same pairs are not counted twice.
    assert main(["learn", str(EXAMPLES / "pairs")]) == 0
    out = capsys.readouterr().out
    assert "4. Start with the point.  [accepted]" in out and "2. Do not use exclamation marks.  [refused]" in out
    assert "3 documents compared." in out and "changed 4 of 5" in out


def test_one_pair_at_a_time_adds_up(capsys):
    for i, x in enumerate(("shed", "pump", "map")):
        Path(f"a{i}.md").write_text(f"We utilize the {x}. The gate opens at noon. Birds sit on the wall.", encoding="utf-8")
        Path(f"b{i}.md").write_text(f"We use the {x}. The gate opens at noon. Birds sit on the wall.", encoding="utf-8")
        assert main(["learn", f"a{i}.md", f"b{i}.md"]) == 0
        out = capsys.readouterr().out
        assert ("No habit found" in out) == (i < 2)
    assert "changed 3 of 3, in 3 of 3 documents, never left alone" in out
    assert main(["learn", "a0.md", "b0.md", "--forget"]) == 0
    assert "1 document compared." in capsys.readouterr().out


def test_two_folders_with_draft_and_final_inside(capsys):
    for d in ("p", "q"):
        for s, t in (("draft", "Stop! Go! Wait now!"), ("final", "Stop. Go. Wait now.")):
            (Path(d) / s).mkdir(parents=True)
            (Path(d) / s / "note.txt").write_text(t, encoding="utf-8")
    assert main(["learn", "p", "q"]) == 0
    assert "changed 6 of 6, in 2 of 2 documents, always" in capsys.readouterr().out


def test_session(capsys):
    def write(name, text):
        return {"type": "user", "toolUseResult": {"type": "create", "filePath": str(Path(name).resolve()), "content": text, "originalFile": None}}

    rows = []
    for x in "abc":
        rows.append(write(f"{x}.md", f"The {x} pump works! It is new! Birds sing."))
        Path(f"{x}.md").write_text(f"The {x} pump works. It is new. Birds sing.", encoding="utf-8")
    # A file that a shell command changed is not compared, and neither is one that another session wrote.
    rows += [write("d.md", "Run! Run!"), {"toolUseResult": {"bashEditDiff": {"files": ["d.md"]}}}, write("e.md", "Hop! Hop!"), "junk", write("gone.md", "Hi! Hi!")]
    Path("d.md").write_text("Run. Run.", encoding="utf-8")
    Path("e.md").write_text("Hop. Hop.", encoding="utf-8")
    Path("s1.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    Path("s2.jsonl").write_text(json.dumps(write("e.md", "Hop. Hop.")), encoding="utf-8")
    assert main(["learn", "--session", "s1.jsonl", "--session", "s2.jsonl"]) == 0
    out = capsys.readouterr().out
    assert "3 documents compared." in out
    assert "changed 6 of 6, in 3 of 3 documents, always" in out
    assert "1 file(s) the agent wrote are gone" in out


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_git(capsys):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=P", "-c", "user.email=p@example.org", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)

    git("init", "-b", "main")
    names = ["one.md", "two words.md", "\uc14b.md"]
    for n in names:
        Path(n).write_text("Stop! Go! Birds sing.", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "Draft\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    for n in names:
        Path(n).write_text("Stop. Go. Birds sing.", encoding="utf-8")
    git("commit", "-am", "Fix")
    Path("one.md").write_text("Something else.", encoding="utf-8")
    git("commit", "-am", "A person's edit of a person's text")
    assert main(["learn", "--git", "."]) == 0
    assert "changed 6 of 6, in 3 of 3 documents, always" in capsys.readouterr().out
    assert main(["learn", "--git", ".", "--agent", "nobody"]) == 2


def test_check_code_and_length(capsys):
    a, b = "def getName(userId: int) -> int:\n    return userId\n", "def get_name(user_id: int) -> int:\n    return user_id\n"
    for i in range(3):
        Path(f"{i}.draft.py").write_text(a, encoding="utf-8")
        Path(f"{i}.final.py").write_text(b, encoding="utf-8")
    assert main(["learn", "."]) == 0
    assert main(["rules", "accept", "1"]) == 0
    Path("new.py").write_text("x = 1\nmyValue = 2\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["check", "new.py"]) == 1
    assert capsys.readouterr().out == "new.py:2: rule 1: Name functions and variables in snake_case, not camelCase.\n    myValue\n1 place to look at, 1 rule checked.\n"
    Path("ok.py").write_text("x = 1\n", encoding="utf-8")
    assert main(["check", "ok.py"]) == 0


@pytest.mark.parametrize("argv, message", [
    (["learn"], "Nothing to learn from"), (["learn", "none"], "not a folder of pairs"), (["learn", "."], "No pairs in"), (["rules"], "no rules here yet"),
    (["check", "x.md"], "No accepted rules"),
])
def test_messages(argv, message, capsys):
    assert main(argv) == 2
    assert message in capsys.readouterr().err


def test_broken_store(capsys):
    Path(".sonjil").mkdir()
    Path(".sonjil/rules.json").write_text("{", encoding="utf-8")
    assert main(["rules"]) == 2
    assert "cannot be read" in capsys.readouterr().err


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_the_copies_are_private():
    assert main(["learn", str(EXAMPLES / "pairs")]) == 0
    assert Path(".sonjil").stat().st_mode & 0o777 == 0o700
    assert {f.name: f.stat().st_mode & 0o777 for f in Path(".sonjil").glob("*.json")} == {"pairs.json": 0o600, "rules.json": 0o600}


def test_runs_at_the_same_time_lose_no_pair():
    for i in range(3):
        Path(f"a{i}.md").write_text(f"The pump {i} works!", encoding="utf-8")
        Path(f"b{i}.md").write_text(f"The pump {i} works.", encoding="utf-8")
    runs = [subprocess.Popen([sys.executable, "-P", "-m", "sonjil", "learn", f"a{i}.md", f"b{i}.md"], stdout=subprocess.DEVNULL) for i in range(3)]
    assert [p.wait(60) for p in runs] == [0, 0, 0]
    assert len(json.loads(Path(".sonjil/pairs.json").read_text(encoding="utf-8"))["pairs"]) == 3
    assert sorted(f.name for f in Path(".sonjil").iterdir()) == [".gitignore", "pairs.json", "rules.json"]


def edits(name, *texts):
    """A session in which the agent writes a file, and writes it again after somebody edited it."""
    return [json.dumps({"toolUseResult": {"filePath": str(Path(name).resolve()), "content": new, "originalFile": before}}, ensure_ascii=False) for before, new in texts]


def test_session_with_a_line_separator_inside_a_text():
    Path("a.md").write_text("Stop. Go.\u2028", encoding="utf-8")
    Path("s.jsonl").write_text("\n".join(edits("a.md", (None, "Stop! Go!"), ("Stop! Go!", "Stop. Go.\u2028"))), encoding="utf-8")
    assert sessions([Path("s.jsonl")]) == ([], [])  # both versions are the agent's


def test_two_files_of_one_name_in_a_session_stay_two_documents():
    rows = []
    for d in "ab":
        Path(d).mkdir()
        Path(d, "README.md").write_text(d + " three", encoding="utf-8")
        rows += edits(d + "/README.md", (None, d + " one!"), (d + " one", d + " two!"))
    Path("s.jsonl").write_text("\n".join(rows), encoding="utf-8")
    got = sessions([Path("s.jsonl")])[0]
    assert len(got) == 4 and len({p.name for p in got}) == 2


def test_a_pair_given_as_files_and_then_with_its_folder_counts_once(capsys):
    Path("n.draft.md").write_text("Stop! Go!", encoding="utf-8")
    Path("n.final.md").write_text("Stop. Go.", encoding="utf-8")
    assert main(["learn", "n.draft.md", "n.final.md"]) == 0 and main(["learn", "."]) == 0
    assert capsys.readouterr().out.count("1 document compared.") == 2
