# sonjil

Learns style rules from the way you correct an agent's drafts by hand.

You delete the same bold text, replace the same word and cut the same closing sentence in every draft, and the next draft has them again. The edits already say what you want. A 2024 study inferred a written description of a person's preference from past edits and used it in later prompts. With a simulated user, this led to less editing than the baselines it was compared with ([arXiv 2404.15269](https://arxiv.org/abs/2404.15269)). sonjil does the first part by counting, without a language model: it shows which edits come back, how often you left the same thing alone, and turns them into rules you can accept or refuse.

Sonjil is Korean for touching something up by hand.

[한국어 안내](https://github.com/hyeonjoong/sonjil/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/sonjil/blob/main/docs/planning.ko.md)

## What it shows

Output for the three invented pairs in `examples/pairs`, shortened:

```
3 documents compared.

Habits

1. Write "use", not "utilize".  [proposed]
   wording: changed 4 of 5, in 2 of 3 documents, left alone 1
   - Volunteers can utilize the small shed.
     became: Volunteers can use the small shed.  (garden.md)

2. Do not use exclamation marks.  [proposed]
   characters or formatting: changed 3 of 3, in 3 of 3 documents, never left alone

5. Leave out sentences like "Let me know if you want more detail about the seeds."  [proposed]
   sentence deleted: changed 3 of 3, in 3 of 3 documents, never left alone

Numbers and names corrected: 2. These are errors to look into, not style.
   - We utilize the old one as a copy until May.
     became: We utilize the old one as a copy until June.  (server.md)
```

## Start

```bash
pip install git+https://github.com/hyeonjoong/sonjil
```

Give it the draft and your version. Pairs from earlier runs are kept, so you can add one at a time. Files with the same name count as versions of one document, so do not call every text `edited.md`.

```bash
sonjil learn draft.md edited.md
```

```bash
sonjil rules accept 1 2
```

```bash
sonjil check new-draft.md
```

```bash
sonjil rules write my-style.md
```

The last command writes the accepted rules to a new file. Copy the lines into CLAUDE.md or a skill yourself. sonjil never edits those files and does not overwrite an existing file.

Other places to learn from:

| command | pairs |
|---|---|
| `sonjil learn FOLDER` | `note.draft.md` with `note.final.md`, or folders `draft/` and `final/` with the same file names |
| `sonjil learn --session FILE.jsonl` | what the agent wrote in a Claude Code session, next to the file when the agent came back to it or as it is now |
| `sonjil learn --git REPO` | an agent's commit to a file, followed by a commit by somebody else to the same file |

`sonjil rules` lists the rules. `sonjil rules edit 3 "new text"` changes the wording and accepts it, `sonjil rules refuse 3` keeps a rule from coming back as a proposal. `sonjil check` ends with status 1 when it finds something.

## How it works

1. Drafts are cut into sentences and matched with your version, including sentences you split, joined or moved.
2. Edits are sorted: wording, characters and formatting, sentence length, order, hedges, Korean sentence endings, whole sentences deleted, numbers and names, and for Python names, imports, comments, quotes, type hints and a few more.
3. For every kind of edit sonjil also counts the places where you left the same thing alone. A character in a sentence you deleted counts as neither, and inline code and links are not looked at.
4. An edit becomes a proposal when you made it at least 3 times in at least 2 documents, at least as often as you left it, in at least as many documents as you left it alone in, and more often than your general rate of editing would explain by chance (1% limit). Two kinds have looser conditions: hedges you add (3 times, in half of the documents) and a later sentence moved to the start (3 documents, and at least half). A number, day or capitalized name you replaced is listed as a correction and never becomes a rule, even if you corrected it everywhere. "Always" is only printed for 5 or more changes and none left alone.
5. Most rules get a check: a regular expression, a word limit, a sentence ending or a look at the Python syntax tree. Rules about order and about adding hedges have none and are listed as such.

## Your text is kept in .sonjil/

`sonjil learn` saves a full copy of every draft and edited version, unencrypted, in `.sonjil/` in the folder where you run it, together with the rules and example sentences. Nothing is sent anywhere. The folder tells git to ignore it, and on Linux and macOS only your user can read it. Backup and sync programs may still copy it. `--forget` drops the pairs of earlier runs but keeps the rules with their examples. To delete everything, including your decisions:

```bash
rm -r .sonjil
```

In PowerShell: `Remove-Item -Recurse -Force .sonjil`. `sonjil learn --json` saves nothing.

## What was tested

Simulation (`python examples/simulate.py`): invented drafts from sentence templates, an invented editor who overlooks 10% of the places and makes a random edit in 25% of the sentences, 20 runs each, with seeds that were not used while setting the thresholds.

| pairs | English, 8 habits found | false rules per run | Korean, 3 habits found | false rules per run |
|---|---|---|---|---|
| 2 | 12% | 0.05 | 33% | 0.00 |
| 3 | 71% | 0.20 | 77% | 0.00 |
| 4 | 92% | 0.05 | 93% | 0.00 |
| 5 | 100% | 0.00 | 100% | 0.00 |
| 8 | 96% | 0.00 | 100% | 0.00 |
| 20 | 99% | 0.00 | 100% | 0.00 |

With 8 pairs and an editor who overlooks half of the places, 61% (English) and 63% (Korean) were found. Template sentences are easier than real writing, so expect worse on yours.

One trial with Claude Haiku: it wrote 6 short blog posts from a prompt that asked for a lively tone and some emphasis. The editor was a script, not a person: it removed bold text and exclamation marks, wrote out contractions and deleted a few random words. sonjil proposed these three rules and no other. Haiku then wrote 5 posts on new topics with the rules in the prompt and 5 without. A separate count found 47 violations without the rules and 7 with them. Six of the 7 were bold text, and the prompt had asked for some emphasis. This was the second round. The first, with a plainer prompt, was dropped after its 6 drafts turned out to hold only 2 exclamation marks and 3 contractions, so the prompt was chosen to produce what the rules forbid. This is one small trial with a scripted editor, not a measured effect on people.

## Similar tools

[writing-style-skill](https://github.com/jzOcb/writing-style-skill) also compares the first and the final version, and asks a language model to extract rules for a skill file. [tellonce](https://github.com/YujunZhou/tellonce) ([arXiv 2606.13174](https://arxiv.org/abs/2606.13174)) and [claude-reflect](https://github.com/BayramAnnakov/claude-reflect) learn from corrections you type in the conversation. sonjil works from the edited files, needs no model, and shows counts including the cases that speak against a rule. A model can name subtler preferences than counting can.

## Limits

- It finds surface habits. Tone, argument and "this is not what I meant" are out of reach.
- It learns what you take out or change. Of the things you add, it only counts hedges.
- It cannot know who changed a file. A formatter, a script or another agent looks like you. Shell changes recorded in a session and files written by another session you pass along are left out.
- With fewer than 4 pairs many habits are missed, with 2 pairs most of them.
- A habit that depends on context ("no bold in letters, but in manuals") is seen as one habit with exceptions.
- Names are known by their capital letter. A Korean name you corrected everywhere looks like a wording habit, so refuse that one.
- Hedges, Korean endings and word forms are matched by lists and simple endings, so some forms are missed or mixed up.
- Characters are looked for sentence by sentence, so bold text that runs over two sentences is missed.
- Word files are read as plain paragraphs. Bold, lists and tables in them are not seen.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n auto
```

No dependencies. MIT license.
