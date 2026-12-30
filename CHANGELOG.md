# Changelog

## 0.1.1 (2026-12-30)

Fixes for wrong results. Run `sonjil learn` again on any pair to renew the counts and checks of rules learned with 0.1.0.

- Korean amounts such as 5천만, 3백만 and 1억 5천만 were read as 5,000, 3 and 100,005,000. Writing 5천만 as 5,000만 was reported as a corrected number.
- "아마존", "아마추어" and "것으로 보고되었다" (was reported) counted as hedges, in the rule and in `sonjil check`.
- In a session file, an agent's own edit could be taken for yours when its text held the character U+2028. Two files of the same name could be counted as one document.
- A pair given first as two files and later with its folder was counted as two documents.
- Dates such as "2027. 1. 15." were cut into several sentences.
- Korean forms such as 활용해야 and 활용하면서 were not recognized as forms of the same word.
- A form feed in a Python file shifted the lines shown.
- Matching 1,000 rewritten sentences was 1.1 to 3.7 times as fast in our measurements (invented texts, 2 to 5 seconds instead of 2 to 12), with the same pairs.

## 0.1.0 (2026-12-30)

First release: learns habits from pairs of draft and edited version (two files, folders, Claude Code sessions, git history), shows how often each was changed and left alone, keeps your decision on each proposed rule, writes accepted rules to a new file and checks new drafts. English and Korean prose in Markdown, plain text and Word files, and Python code.
