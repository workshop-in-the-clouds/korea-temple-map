# 가져오기 작업 (pipeline)

공공 데이터를 가져와 **검수 대기** 데이터(`data/staging/`)를 만드는 스크립트 모음이다. 흐름은 `docs/planning.md` 8장을 따른다.

## 준비

Python 3.13에서 확인했다.

```powershell
py -m venv pipeline\.venv
pipeline\.venv\Scripts\python.exe -m pip install -r pipeline\requirements.txt
```

- `pipeline/.venv/`와 내려받은 원본 파일(`pipeline/input/`)은 커밋하지 않는다 (`.gitignore`).

## 문체부 전통사찰 현황

1. 문체부 누리집 종무 자료실에서 '전통사찰 현황' PDF를 내려받아 `pipeline/input/mcst-<기준일>/`에 둔다.
2. PDF에서 사찰 목록을 뽑아 원본 스냅숏을 만든다.

   ```powershell
   cd pipeline
   .venv\Scripts\python.exe -X utf8 mcst_extract.py `
     --pdf input\mcst-2026-06-01\mcst-traditional-temples-2026-06-01.pdf `
     --version 2026-06-01 --expected-count 991 `
     --title "전통사찰 현황(991개소, 2026.6.1.기준)" `
     --post-url "https://www.mcst.go.kr/site/s_policy/dept/deptView.jsp?pSeq=2150&pDataCD=0417000000&pType=03" `
     --file-name "★전통사찰 현황(991개소, 2026.6.1).pdf" `
     --out ..\data\staging\mcst\2026-06-01.json
   ```

   - 연번이 1부터 이어지는지, 사찰 수가 게시물 제목과 같은지, 빈 칸이 없는지 확인하고, 문제가 있으면 멈춘다.
   - 원본 값은 고치지 않는다. 옛 이름, 옛 도 이름, 군위군 주소처럼 사람이 확인할 점을 화면에 보여 준다.
   - 스냅숏에는 PDF 대신 게시물 주소와 파일 해시(SHA-256)를 남긴다.

3. **처음 한 번만:** 스냅숏으로 사찰 레코드를 만들고 자체 ID(`temple_000001`~)를 붙인다.

   ```powershell
   .venv\Scripts\python.exe -X utf8 build_temples.py `
     --snapshot ..\data\staging\mcst\2026-06-01.json --out ..\data\staging\temples.json
   ```

   - `temples.json`이 이미 있으면 멈춘다. 그 뒤의 갱신은 지난 확정본과 비교하는 절차(기획서 8.2)로 해야 하며, 아직 만들지 않았다.

## 만들어지는 파일

| 파일 | 내용 |
|---|---|
| `data/staging/mcst/<기준일>.json` | 문체부 명단 원본 스냅숏 (연번, 시도, 시군구, 주소, 사찰명, 소속) |
| `data/staging/temples.json` | 사찰 레코드 (기획서 7.2 모양). 좌표는 아직 계산하지 않아 `location`이 `null`이다 |
