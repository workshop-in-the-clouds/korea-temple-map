"""문체부 원본 스냅숏으로 처음 사찰 레코드를 만들고 자체 ID를 붙인다 (최초 1회용).

사용 예:
    python build_temples.py --snapshot ../data/staging/mcst/2026-06-01.json \
        --out ../data/staging/temples.json

- ID 형식은 temple_ + 6자리 번호다. 문체부 명단 순서대로 temple_000001부터 붙인다.
- 이미 사찰 레코드 파일이 있으면 멈춘다. 그 뒤의 갱신은 지난 확정본과 비교하는
  절차(기획서 8.2)로 해야 하며, ID를 다시 붙이면 안 된다.
- 레코드 모양은 기획서 7.2를 따른다. 좌표는 아직 계산하지 않아 null로 둔다.
"""

import argparse
import datetime
import json
import sys
from pathlib import Path

ID_PREFIX = "temple_"
ID_DIGITS = 6


def make_id(n):
    return f"{ID_PREFIX}{n:0{ID_DIGITS}d}"


def make_record(n, row, source_version):
    return {
        "id": make_id(n),
        "source": "mcst",
        "mcst": {
            "name": row["name"],
            "sido": row["sido"],
            "sigungu": row["sigungu"],
            "address": row["address"],
            "org": row["org"],
            "sourceVersion": source_version,
            "listNo": row["listNo"],
        },
        "tour": None,
        "status": {"state": "active", "since": None, "reason": None},
        "location": None,
        "photo": None,
        "admin": {"displayName": None, "description": None, "location": None, "photo": None},
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snapshot", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()

    if args.out.exists():
        print(f"오류: {args.out}이 이미 있다. 처음 한 번만 쓰는 스크립트라 덮어쓰지 않는다.", file=sys.stderr)
        sys.exit(1)

    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    if snapshot.get("source") != "mcst":
        print("오류: 문체부 스냅숏이 아니다.", file=sys.stderr)
        sys.exit(1)

    rows = sorted(snapshot["rows"], key=lambda r: r["listNo"])
    temples = [make_record(i, row, snapshot["sourceVersion"]) for i, row in enumerate(rows, start=1)]

    data = {
        "generatedAt": datetime.date.today().isoformat(),
        "mcstSourceVersion": snapshot["sourceVersion"],
        "nextId": make_id(len(temples) + 1),
        "temples": temples,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"사찰 {len(temples)}곳에 {temples[0]['id']}~{temples[-1]['id']}를 붙여 {args.out}에 저장했다.")
    print(f"다음에 쓸 ID: {data['nextId']}")


if __name__ == "__main__":
    main()
