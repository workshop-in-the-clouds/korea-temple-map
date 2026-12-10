# 가져오기 작업 (pipeline)

문체부 명단과 관리자가 찍은 좌표를 가져와 **검수 대기** 데이터(`data/staging/`)를 만드는 스크립트 모음이다. 흐름은 `docs/planning.md` 8장을 따른다.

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
   - 확정본(`data/confirmed/temples.json`)은 2026-12-10에 이 파일을 그대로 복사해 시작했다 (기획서 8.1). 좌표 같은 관리자 값은 확정본에만 들어간다.

## 위성사진에 찍은 좌표 (기획서 7.3, 8.4)

Claude가 관리자 계정의 Map Viewer에서 찍고, 관리자가 확인한 뒤 확정한다 (2026-12-10 결정). 관리자가 직접 찍어도 된다.

1. 절을 찾을 출발점 링크 목록을 만든다.

   ```powershell
   cd pipeline
   .venv\Scripts\python.exe -X utf8 start_links.py --webmap <지도 ID> `
     --temples ..\data\confirmed\temples.json --pilgrimages ..\data\staging\pilgrimages.json `
     --out work\start_links.html
   ```

   - 기본은 순례 사찰만 만든다. `--all`을 붙이면 모든 사찰이다 (사찰마다 국가유산청을 한 번씩 조회해 오래 걸린다).
   - 출발점은 국가유산청 국가유산검색 오픈API(인증키 없음)의 지정유산 좌표다. 이름에 절 이름이 든 지정유산 가운데 시도·시군구가 같은 것을 모아, 300m 안에 가장 많이 모인 무리의 가운데를 쓴다. 암자 유산('은해사 백흥암 ...')은 본절 유산이 없을 때만, 지정 해제된 유산은 해제되지 않은 유산에 좌표가 없을 때만 쓴다.
   - 다른 절의 출발점과 200m 안에서 겹치면 표시한다. 유산을 다른 절(박물관)에 보관하는 경우다 (예: 상원사 → 월정사).
   - 출발점이 없으면 같은 시군구 다른 절의 출발점을 대신 건다. 절마다 네이버·카카오 지도에서 주소를 검색해 보는 링크도 둔다. 그 지도의 좌표는 옮기지 않고 위치를 눈으로만 본다. Claude는 카카오만 보고, 네이버 링크는 관리자만 쓴다 (네이버 이용약관의 자동화된 수단 금지, `docs/data-sources.md` 7장).
   - 작업 지도에 이미 찍힌 절은 '지도에 있음'으로 표시한다.
   - **결과 파일은 `pipeline/work/`에 두고 커밋하지 않는다** (`.gitignore`). 국가유산청 좌표는 저장·배포하지 않기로 했다 (기획서 7.3).
2. 목록의 '위성사진' 링크를 누르면 작업 지도가 그 절 근처의 Esri 위성사진으로 열린다 (`?webmap=<지도 ID>&center=경도,위도&level=17`). 스케치 도구의 '포인트'로 건물이 모여 있는 경내의 가운데에 점을 찍고 (기획서 7.3 '찍는 자리'), 선택 도구로 그 점을 눌러 '피처 이름'을 사찰 ID(예: `temple_000932`)로 바꾼다. 다음 절로 가기 전에 지도를 저장한다.
   - 링크는 늘 같은 탭에서 열린다. 지도를 두 탭에서 따로 저장하면 먼저 저장한 점이 지워질 수 있다.
3. 지도에서 점을 읽어 좌표 검수 대기 파일을 만든다.

   ```powershell
   cd pipeline
   .venv\Scripts\python.exe -X utf8 import_pins.py --webmap <지도 ID> `
     --temples ..\data\confirmed\temples.json --out ..\data\staging\pins.json
   ```

   - 지도 ID는 Map Viewer 주소의 `webmap=` 뒤 32자다. 지금 작업 지도는 `e8691edb26da4476a1a151d7ee5b4dce`('사찰 좌표 시험', 공개)다.
   - `--webmap`은 '모든 사람(공개)'으로 공유한 지도만 읽을 수 있다. 비공개 지도는 로그인 없이 읽을 수 없다 (2026-12-09 확인, 403 오류). 지도 내용을 JSON 파일로 가지고 있으면 `--file`로 읽는다.
   - 웹 메르카토르 x·y를 위도·경도(소수 6자리)로 바꾼다. 글자 상자는 읽지 않는다.
   - `--temples`에는 확정본을 준다. 사찰마다 확정본의 지난 좌표(`admin.location`)와 비교해 `new`(처음) / `same`(1m 안) / `moved`(옮겨짐, 거리 m)를 적는다.
   - 피처 이름이 사찰 ID가 아닌 점, 없는 ID, 같은 ID의 점이 여러 개인 경우, 한국 밖의 점은 `problems`로 따로 모은다. 같은 ID가 여러 개면 그 사찰은 좌표를 올리지 않는다.
   - 바탕 지도가 Esri 위성사진이 아니면 경고한다.
   - `temples.json`은 고치지 않는다. 확정은 관리자 웹에서 한다.
4. 관리자 웹(`admin/`, 쓰는 법은 `admin/README.md`)의 좌표 검수 화면에서 점마다 위성사진을 보고, 확인한 점을 골라 확정한다. 확정하면 확정본의 `admin.location`에 들어간다 (기획서 8.4).

## 만들어지는 파일

| 파일 | 내용 |
|---|---|
| `data/staging/mcst/<기준일>.json` | 문체부 명단 원본 스냅숏 (연번, 시도, 시군구, 주소, 사찰명, 소속) |
| `data/staging/temples.json` | 처음 만든 사찰 레코드 (기획서 7.2 모양, `build_temples.py`). 관리자 값은 넣지 않는다 |
| `data/confirmed/temples.json` | 확정본 사찰 레코드. 관리자 웹이 확정한 좌표(`admin.location`)가 여기에 들어간다. 배포는 확정본으로 한다 (기획서 8.1) |
| `data/staging/pilgrimages.json` | 순례 목록 4개 (기획서 7.2) |
| `data/staging/pins.json` | 위성사진에 찍은 좌표의 검수 대기 파일 (`import_pins.py`) |
| `pipeline/work/start_links.html` | 절을 찾을 출발점 링크 목록 (`start_links.py`). 국가유산청 좌표가 들어 있어 커밋하지 않는다 |
