# 관리자 웹

관리자가 가져온 데이터를 검수하고 확정하는 정적 웹페이지다 (기획서 6.6, 8장, 9장). 서버 없이 브라우저에서 GitHub REST API로 저장소 파일을 읽고 쓴다.

첫판(2026-12-10)에는 **좌표 검수·확정**만 있다 (기획서 8.4).

## 좌표 검수·확정

- `data/staging/pins.json`(`pipeline/import_pins.py`가 만든 검수 대기 좌표)의 점을 사찰마다 보여 준다.
  - 사찰 이름과 ID, 시도·시군구, 위도·경도, 확인할 점
  - 상태: `새 좌표` / `옮겨짐 ○m` / `확정됨`. 화면을 열 때 확정본의 `admin.location`과 다시 비교한다 (1m 기준, `import_pins.py`와 같음).
- 점마다 링크가 두 개 있다.
  - **위성사진**: ArcGIS Map Viewer에서 작업 지도를 그 점을 가운데에 두고 줌 18로 연다. 점이 그 절의 경내 가운데에 있는지 여기서 본다 (기획서 7.3 '찍는 자리'). 출발점 링크(`start_links.py`)와 같은 탭에서 열린다.
  - **카카오맵**: 우리 좌표를 카카오맵에 띄워 스카이뷰의 절·전각 이름과 대조한다. 카카오의 좌표는 읽거나 옮기지 않는다.
  - 이 페이지에는 지도를 띄우지 않는다. Esri의 허락은 ArcGIS 앱 안의 작업에 대한 것이기 때문이다 (기획서 11장 18번).
- 확인한 점을 골라 **고른 점 확정**을 누르면, 확정본 `data/confirmed/temples.json`에서 그 사찰의 `admin.location`이 아래 값이 된다. 한 번 확정할 때마다 커밋이 하나 생긴다.

  ```json
  { "lat": 35.487967, "lng": 129.0637, "basis": "Esri World Imagery", "pinnedAt": "2026-12-10" }
  ```

  - `pinnedAt`은 `pins.json`의 `importedAt`(점을 지도에서 가져온 날)이다 (기획서 11장 19번).
- 아래쪽에 가져오기의 `problems`(짝을 짓지 못한 점)와, 순례 사찰 가운데 작업 지도에 아직 점이 없는 절을 보여 준다.

### 지키는 것

- 출처 값(`mcst`/`manual`)과 다른 값은 바꾸지 않는다. 저장하기 전에 새 파일에서 고른 사찰의 `admin.location`만 달라졌는지 확인하고, 아니면 저장하지 않는다.
- 이런 점은 확정할 수 없다: 가져오기의 `problems`, 확정본에 없는 ID, 이름·시도·시군구가 확정본과 다른 점(다시 가져온다), 한국 밖의 좌표.
- 이럴 때는 아무 점도 확정하지 않는다: `pins.json`의 바탕 지도 경고(`basemapNote`), `basis`가 `Esri World Imagery`가 아님, 확정본 파일 모양이 이 페이지가 쓰는 모양(JSON 2칸 들여쓰기, 끝 줄바꿈)과 다름.
- 화면을 연 뒤 확정본이 바뀌었으면 저장하지 않고(GitHub 409) 다시 불러온다.
- 토큰은 이 브라우저에만 두고 api.github.com 말고는 보내지 않는다. 페이지는 api.github.com과 자기 주소에만 연결할 수 있다 (Content-Security-Policy). 외부 스크립트나 라이브러리를 쓰지 않는다.
  - 기본은 탭을 닫으면 토큰을 지운다(sessionStorage). '이 브라우저에 토큰 기억'을 고르면 localStorage에 둔다.
  - GitHub Pages에 올리면 같은 `<소유자>.github.io` 아래의 다른 Pages 사이트와 브라우저 저장 공간을 함께 쓴다. 그런 사이트가 있으면 '기억'을 쓰지 않는다.
  - **나가기**를 누르면 토큰을 지운다.

## 토큰 만들기

이 저장소 하나에만 권한을 준 fine-grained 토큰을 쓴다 (기획서 9장).

1. GitHub에서 Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token
2. Expiration: 만료일을 정한다.
3. Repository access: **Only select repositories**에서 이 저장소 하나만 고른다.
4. Permissions의 Repository permissions에서 **Contents: Read and write**를 고른다. 파일을 만들고 고치는 데 필요한 권한이다 (GitHub Docs, 기획서 9장). 나중에 [가져오기] 버튼(Actions 실행)을 만들면 Actions 쓰기 권한이 더 필요하다.
5. 만든 토큰은 관리자 웹의 로그인 칸에만 붙여 넣는다. 저장소, 문서, 메신저에 적지 않는다.

토큰을 넣지 않고 열면 보기만 할 수 있다 (공개 저장소).

## 여는 방법

GitHub Pages에는 아직 올리지 않았다 (배포 단계에서 정한다). 지금은 이 컴퓨터에서 연다.

```powershell
py -X utf8 admin\dev_server.py
```

브라우저에서 `http://127.0.0.1:8765/`를 열고 모드를 고른다.

- **로컬 시험**: `dev_server.py`가 GitHub API를 흉내 내어 이 컴퓨터의 `data/` 파일을 읽고 쓴다. 토큰이 필요 없고 GitHub에는 아무것도 보내지 않는다. 커밋도 하지 않으므로, 확정한 뒤 `git diff data/confirmed/temples.json`으로 보고 직접 커밋하거나 되돌린다.
  - 시험만 할 때는 `data/`를 다른 폴더에 복사하고 `--root <그 폴더>`를 붙인다. 저장소 파일은 바뀌지 않는다.
- **GitHub**: 저장소 소유자·이름, 브랜치(기본 `main`), 토큰을 넣는다. 확정하면 그 브랜치에 커밋이 생긴다.

`dev_server.py`는 127.0.0.1에서만 열리고 `data/` 아래 파일만 읽고 쓴다. 작업 폴더의 줄 끝이 CRLF여도(git `core.autocrlf`) GitHub에 있는 모양(LF)으로 바꿔 다룬다.

## 시험한 것 (2026-12-10)

- 로컬 시험 모드, `data/` 복사본에서 통도사·상원사·조계사를 확정했다. 확정본에서 그 세 절의 `admin.location`만 바뀌었다 (파일 비교). `import_pins.py --temples <복사본 확정본>`이 세 절을 `same`으로 읽었다.
- 확정본이 그사이 바뀌면 저장하지 않고 다시 불러왔다. 확정본 좌표와 22m 떨어진 점은 `옮겨짐 22.3m`로 보이고, 확정하면 새 좌표로 바뀌었다.
- 1MB가 넘는 파일 읽기(raw 형식)를 `dev_server.py --object-limit 100000`으로 시험했다.
- 실제 GitHub API에서 토큰 없이 `data/staging/pins.json`을 읽었다 (CORS 통과, 내용과 `sha` 일치).
- **확인 못 함:** 실제 GitHub에 토큰으로 저장하기(PUT). 관리자 토큰이 필요하다. 처음 쓸 때 한 곳만 확정해 커밋이 맞게 생기는지 본다.

## 파일

| 파일 | 내용 |
|---|---|
| `index.html` | 화면 |
| `app.js` | GitHub API 읽기·쓰기, 검사, 확정 |
| `style.css` | 모양 |
| `dev_server.py` | 로컬 시험 서버 (Python 표준 라이브러리만 씀) |
