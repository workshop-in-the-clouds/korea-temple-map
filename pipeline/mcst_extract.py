"""문체부 '전통사찰 현황' PDF에서 사찰 목록을 뽑아 원본 스냅숏 JSON을 만든다.

사용 예:
    python mcst_extract.py \
        --pdf input/mcst-2026-06-01/mcst-traditional-temples-2026-06-01.pdf \
        --version 2026-06-01 --expected-count 991 \
        --title "전통사찰 현황(991개소, 2026.6.1.기준)" \
        --post-url "https://www.mcst.go.kr/site/s_policy/dept/deptView.jsp?pSeq=2150&pDataCD=0417000000&pType=03" \
        --file-name "★전통사찰 현황(991개소, 2026.6.1).pdf" \
        --out ../data/staging/mcst/2026-06-01.json

PDF는 저장소에 커밋하지 않는다. 스냅숏에는 게시물 주소와 파일 해시만 남긴다.
"""

import argparse
import datetime
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber

HEADER = ("구분", "시도", "시군구", "상세주소", "사찰명", "소속단체(종단)")
FIELDS = ("listNo", "sido", "sigungu", "address", "name", "org")


def clean(cell):
    """칸 안의 줄바꿈과 겹친 공백을 하나의 공백으로 정리한다. 하이픈 등 기호는 건드리지 않는다."""
    return re.sub(r"\s+", " ", cell or "").strip()


def read_rows(pdf_path):
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for table in page.extract_tables():
                for raw in table:
                    cells = [clean(c) for c in raw]
                    if not cells or not cells[0].isdigit():
                        continue  # 제목, 기준일, 머리글 행
                    if len(cells) != len(FIELDS):
                        raise ValueError(f"{page_no}쪽: 열 수가 {len(cells)}개인 행이 있다: {cells}")
                    row = dict(zip(FIELDS, cells))
                    row["listNo"] = int(row["listNo"])
                    rows.append(row)
    return rows


def validate(rows, expected_count):
    problems = []
    numbers = [r["listNo"] for r in rows]
    if numbers != list(range(1, len(rows) + 1)):
        problems.append("연번이 1부터 차례대로 이어지지 않는다")
    if expected_count is not None and len(rows) != expected_count:
        problems.append(f"사찰 수가 {len(rows)}곳으로, 기대한 {expected_count}곳과 다르다")
    for r in rows:
        empty = [f for f in FIELDS if r[f] in ("", None)]
        if empty:
            problems.append(f"{r['listNo']}번: 빈 칸 {empty}")
    return problems


# 주소 맨 앞에 남아 있는 옛 광역 이름이나 줄임말. 좌표를 계산할 때 바꿔서 조회해야 한다.
OLD_REGION_NAMES = ("강원도", "전라북도", "제주도", "경기", "대구시")


def review_notes(rows):
    """원본 데이터에서 사람이 확인해야 할 점을 모은다. 값은 고치지 않는다."""
    notes = []
    common_orgs = {org for org, n in Counter(r["org"] for r in rows).items() if n >= 2}
    old_region = Counter()
    for r in rows:
        tag = f"{r['listNo']}번 {r['sido']} {r['sigungu']} {r['name']}"
        if "(" in r["name"] or " " in r["name"]:
            notes.append(f"{tag}: 사찰명에 괄호나 공백이 있다 (옛 이름, 산 이름, 종단 이름이 붙었을 수 있다)")
        if " " in r["org"] or (r["org"] not in common_orgs and r["org"].endswith(("사", "암"))):
            notes.append(f"{tag}: 소속 값이 '{r['org']}'이다")
        first = r["address"].split(" ", 1)[0]
        if first in OLD_REGION_NAMES:
            old_region[first] += 1
        if r["sido"] == "대구" and first == "경상북도":
            notes.append(f"{tag}: 시도는 대구인데 주소는 경상북도다 (군위군 대구 편입 전 주소)")
    for name, n in old_region.most_common():
        notes.append(f"주소가 '{name}'로 시작하는 곳 {n}곳 (바뀐 행정구역 이름이거나 줄임말)")
    return notes


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pdf", required=True, type=Path)
    p.add_argument("--version", required=True, help="문체부 명단 기준일, 예: 2026-06-01")
    p.add_argument("--title", required=True, help="게시물 제목")
    p.add_argument("--post-url", required=True)
    p.add_argument("--file-name", required=True, help="게시물에 올라온 첨부 파일 이름")
    p.add_argument("--expected-count", type=int, help="게시물 제목에 적힌 사찰 수")
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()

    datetime.date.fromisoformat(args.version)  # 형식 확인
    rows = read_rows(args.pdf)
    problems = validate(rows, args.expected_count)
    if problems:
        for msg in problems:
            print("오류:", msg, file=sys.stderr)
        sys.exit(1)

    snapshot = {
        "source": "mcst",
        "title": args.title,
        "sourceVersion": args.version,
        "postUrl": args.post_url,
        "fileName": args.file_name,
        "fileSha256": hashlib.sha256(args.pdf.read_bytes()).hexdigest(),
        "extractedAt": datetime.date.today().isoformat(),
        "count": len(rows),
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"{len(rows)}곳을 뽑아 {args.out}에 저장했다.")
    print("시도별:", dict(Counter(r["sido"] for r in rows).most_common()))
    notes = review_notes(rows)
    print(f"\n검수할 점 {len(notes)}건:")
    for n in notes:
        print(" -", n)


if __name__ == "__main__":
    main()
