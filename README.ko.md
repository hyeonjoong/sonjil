# sonjil (손질)

에이전트의 초안을 손으로 고친 흔적에서 문체 규칙을 배우는 도구입니다.

굵은 글씨를 지우고, 같은 낱말을 바꾸고, 같은 맺음말을 지워도 다음 초안에 또 나옵니다. 어떻게 써야 하는지는 고친 흔적에 이미 들어 있습니다. 2024년 연구는 과거 수정에서 사용자의 취향을 글로 추론해 다음 프롬프트에 썼고, 모의 사용자 실험에서 비교한 방법들보다 고칠 양이 적었습니다([arXiv 2404.15269](https://arxiv.org/abs/2404.15269)). sonjil은 앞부분을 언어 모델 없이 세어서 합니다. 되풀이되는 수정, 그리고 같은 것을 그냥 둔 횟수를 함께 보여 주고 규칙으로 제안합니다.

[English](https://github.com/hyeonjoong/sonjil/blob/main/README.md) | [기획서](https://github.com/hyeonjoong/sonjil/blob/main/docs/planning.ko.md)

## 시작하기

```bash
pip install git+https://github.com/hyeonjoong/sonjil
```

초안과 고친 글을 차례로 줍니다. 앞서 준 쌍은 보관되므로 하나씩 더해도 됩니다. 이름이 같은 파일은 한 문서의 여러 판으로 세므로, 글마다 파일 이름을 다르게 하세요.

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

마지막 명령은 받아들인 규칙을 새 파일에 씁니다. CLAUDE.md나 스킬에는 직접 옮겨야 합니다. sonjil은 그 파일들을 고치지 않고, 이미 있는 파일을 덮어쓰지 않습니다.

폴더(`note.draft.md`와 `note.final.md`), Claude Code 세션(`--session FILE.jsonl`), git 기록(`--git REPO`)에서도 배웁니다.

## 보여 주는 것

```
1. End Korean sentences in the formal style (hamnida), not in the polite style (haeyo).  [proposed]
   sentence endings: changed 6 of 6, in 3 of 3 documents, always
2. Write "사용", not "활용".  [proposed]
   wording: changed 3 of 3, in 3 of 3 documents, never left alone
```

규칙 문장은 영어로 나옵니다. `sonjil rules edit 2 "활용 대신 사용이라고 쓴다."`처럼 바꿀 수 있습니다. 숫자, 요일, 대문자로 시작하는 이름을 고친 것은 문체가 아니라 오류이므로 따로 보여 주고, 모든 문서에서 고쳤어도 규칙으로 제안하지 않습니다.

제안 조건은 문서 2개 이상에서 3번 이상 고쳤고, 그냥 둔 횟수보다 적지 않고, 그냥 두기만 한 문서보다 고친 문서가 적지 않으며, 평소 수정 비율로는 우연히 나오기 어려운(1% 기준) 경우입니다.

## 확인한 것

- 모의실험: 습관을 정해 둔 가상의 편집자가 틀로 만든 초안을 고쳤을 때, 5쌍이면 영어 습관 8개와 한국어 습관 3개를 모두 찾았고 20회에서 잘못된 규칙은 없었습니다. 3쌍에서는 71%와 77%였습니다. 실제 글은 더 어렵습니다.
- Claude Haiku로 1회 시험: 규칙 없이 쓴 글 5편의 위반은 47곳, 배운 규칙을 준 5편은 7곳이었습니다. 편집은 사람이 아니라 스크립트가 했습니다. 이것은 두 번째 시도입니다. 담담한 지시문을 쓴 첫 시도는 초안 6편에 느낌표가 2개, 축약형이 3개뿐이어서 버렸고, 생기 있는 말투와 강조를 요구하는 지시문으로 바꿨습니다.

## 글의 사본이 .sonjil/에 남습니다

`sonjil learn`은 초안과 고친 글 전체를 암호화하지 않은 채 실행한 폴더의 `.sonjil/`에 저장합니다. 규칙과 예문도 함께 들어 있습니다. 밖으로 보내는 것은 없습니다. git에는 올라가지 않게 되어 있고, 리눅스와 macOS에서는 본인 계정만 읽을 수 있습니다. 백업이나 동기화 프로그램은 복사할 수 있습니다. `--forget`은 이전 쌍만 버립니다. 규칙과 결정까지 모두 지우려면 다음과 같이 합니다.

```bash
rm -r .sonjil
```

## 한계

- 겉으로 드러나는 습관만 찾습니다. 논지나 어조는 알 수 없습니다.
- 지우거나 바꾼 것을 배웁니다. 더한 것 가운데서는 완곡한 표현만 셉니다.
- 파일을 누가 고쳤는지 모릅니다. 포매터나 다른 에이전트의 수정도 사람의 수정으로 보일 수 있습니다.
- 한글 이름은 알아보지 못합니다. 모든 문서에서 고친 한글 이름이 낱말 습관으로 제안되면 거절하세요.

MIT 라이선스.
