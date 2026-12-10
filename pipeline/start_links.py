"""사찰을 위성사진에서 찾을 출발점 링크 목록(HTML)을 만든다 (기획서 7.3).

사용 예:
    python start_links.py --webmap <지도 ID> --temples ../data/confirmed/temples.json \
        --pilgrimages ../data/staging/pilgrimages.json --out work/start_links.html
    python start_links.py ... --all      (순례 사찰만이 아니라 모든 사찰)
    python start_links.py ... --sido 대구 (그 시도의 사찰 모두, 문체부 표기)

- 출발점은 국가유산청 국가유산검색 오픈API(인증키 없음)의 지정유산 좌표다. 이름에 절 이름이
  든 지정유산 가운데 시도·시군구가 같고 지정 해제되지 않은 것을 모아, 300m 안에 가장 많이
  모인 무리의 가운데를 출발점으로 삼는다.
  - '은해사 백흥암 ...'처럼 암자의 유산은 본절 유산이 없을 때만 쓴다.
  - 지정 해제되지 않은 유산에 좌표가 없으면 지정 해제된 유산의 좌표를 쓴다.
  - 출발점이 다른 절의 출발점과 200m 안에서 겹치면 표시한다. 유산을 다른 절(박물관)에
    보관하고 있을 수 있다 (예: 상원사 유산의 좌표가 월정사에 있다).
- 이 좌표는 유산의 위치라 절과 다를 수 있다. 저장하거나 배포하지 않는다 (기획서 7.3).
  그래서 결과 파일은 저장소에 올리지 않는 work/ 폴더에 둔다.
- 링크를 누르면 작업 지도가 그 자리의 위성사진으로 열린다. 절을 눈으로 확인하고 점을 찍는다
  (Claude가 찍고 관리자가 확인한 뒤 확정한다).
- 출발점이 없는 절은 같은 시군구의 다른 절 출발점을 대신 걸고, 네이버·카카오 지도에서
  주소를 검색해 보는 링크를 둔다. 그 지도의 좌표는 옮기지 않고 위치를 눈으로만 본다.
  Claude는 카카오만 보고, 네이버 링크는 관리자만 쓴다 (네이버 이용약관의 자동화된 수단 금지).
- 작업 지도(공개 공유)에 이미 찍힌 절은 '지도에 있음'으로 표시한다.
"""

import argparse
import datetime
import html
import json
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_pins import KOREA, TEMPLE_ID, load_webmap, meters_between, point_features  # noqa: E402

KHS_URL = "https://www.khs.go.kr/cha/SearchKindOpenapiList.do"
MAPVIEWER_URL = "https://www.arcgis.com/apps/mapviewer/index.html"
NAVER_SEARCH = "https://map.naver.com/p/search/{q}"
KAKAO_SEARCH = "https://map.kakao.com/?q={q}"
USER_AGENT = "korea-temple-map-pipeline"
CLUSTER_METERS = 300  # 이 안에 모인 지정유산을 한 무리로 본다
OVERLAP_METERS = 200  # 다른 절의 출발점과 이보다 가까우면 겹친다고 표시한다
START_LEVEL = 17  # 링크를 열 때의 확대 단계 (화면 너비 약 1km)
MAP_TAB = "arcgis-pin"  # 링크가 늘 같은 탭에서 열리게 하는 이름
HANGUL = "가-힣"


def search_name(name):
    """문체부 이름에서 검색할 절 이름만 남긴다. 예: '대한불교조계종 금산사' -> '금산사', '복전암(구 복전선원)' -> '복전암'."""
    plain = re.sub(r"\s*[(（][^)）]*[)）]", "", name).strip()
    return plain.split()[-1] if plain else name


def khs_search(name):
    """국가유산청 지정유산을 이름으로 찾아 모두 내놓는다 (여러 쪽이면 끝까지)."""
    items, page = [], 1
    while True:
        query = urllib.parse.urlencode({"ccbaMnm1": name, "pageUnit": 100, "pageIndex": page})
        req = urllib.request.Request(f"{KHS_URL}?{query}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r:
            root = ET.fromstring(r.read())
        batch = [{child.tag: (child.text or "").strip() for child in item} for item in root.iter("item")]
        items.extend(batch)
        total = int(root.findtext("totalCnt") or 0)
        if not batch or len(items) >= total:
            return items
        page += 1
        time.sleep(0.3)


def heritage_points(items, name, sido, sigungu, cancelled=False):
    """절 이름이 든, 시도·시군구가 같은, 좌표가 있는 지정유산만 고른다.

    - 이름 앞에 한글이 붙어 있으면 다른 절로 본다 ('대흥국사'는 '흥국사'가 아니다).
      다만 '원주구룡사보광루'처럼 시군구 이름이 붙은 것은 받는다.
    - 국가유산청은 시도를 '전남광주'처럼 적기도 해서, 문체부 시도 이름이 들어 있으면 같다고 본다.
    - cancelled가 참이면 지정 해제된 유산만, 거짓이면 해제되지 않은 유산만 고른다.
    """
    place = re.sub(r"[시군구]$", "", sigungu or "")
    before = f"(?:(?<![{HANGUL}])|(?<={re.escape(place)}))" if len(place) >= 2 else f"(?<![{HANGUL}])"
    token = re.compile(before + re.escape(name))
    points = []
    for it in items:
        if it.get("ccbaCncl") != ("Y" if cancelled else "N"):
            continue
        if not sido or sido not in it.get("ccbaCtcdNm", "") or it.get("ccsiName") != sigungu:
            continue
        match = token.search(it.get("ccbaMnm1", ""))
        if not match:
            continue
        rest = it.get("ccbaMnm1", "")[match.end():]
        try:
            lat, lng = float(it.get("latitude") or 0), float(it.get("longitude") or 0)
        except ValueError:
            continue
        if KOREA[0] <= lat <= KOREA[1] and KOREA[2] <= lng <= KOREA[3]:
            points.append({"name": it.get("ccbaMnm1"), "kind": it.get("ccmaName"), "lat": lat, "lng": lng,
                           "hermitage": bool(re.match(f"\\s*[{HANGUL}]{{1,4}}암", rest)), "cancelled": cancelled})
    return points


def start_point(points):
    """300m 안에 가장 많이 모인 무리의 가운데(중앙값)와 그 무리, 무리 밖 점들을 돌려준다."""
    if not points:
        return None
    main = [p for p in points if not p["hermitage"]] or points

    def near(p):
        return [q for q in main if meters_between((p["lat"], p["lng"]), (q["lat"], q["lng"])) <= CLUSTER_METERS]

    best = max(main, key=lambda p: len(near(p)))
    cluster = near(best)
    lat = round(statistics.median(p["lat"] for p in cluster), 6)
    lng = round(statistics.median(p["lng"] for p in cluster), 6)
    outside = [p for p in points if p not in cluster]
    far = max((meters_between((lat, lng), (p["lat"], p["lng"])) for p in outside), default=0)
    return {"lat": lat, "lng": lng, "cluster": cluster, "outside": len(outside), "farMeters": round(far),
            "cancelled": cluster[0]["cancelled"], "overlap": None}


def mapviewer_link(webmap, lat, lng):
    return f"{MAPVIEWER_URL}?webmap={webmap}&center={lng},{lat}&level={START_LEVEL}"


def pinned_ids(webmap):
    return {title for title, _, _ in point_features(webmap) if TEMPLE_ID.match(title)}


def pick_temples(temples, pilgrimages, all_temples):
    """대상 사찰과 사찰마다 든 순례 목록 이름. 순례 사찰이 먼저, 목록 순서대로."""
    lists_of = {}
    for lst in pilgrimages["lists"]:
        for tid in lst["temples"]:
            lists_of.setdefault(tid, []).append(lst["name"])
    order = list(lists_of)
    if all_temples:
        order += [t["id"] for t in temples.values() if t["id"] not in lists_of and t["status"]["state"] == "active"]
    return [(temples[tid], lists_of.get(tid, [])) for tid in order]


def build_rows(selected, webmap_id, on_map):
    rows = []
    for record, lists in selected:
        src = record.get("mcst") or record.get("manual") or {}
        row = {"id": record["id"], "src": src, "lists": lists, "start": None, "error": None,
               "status": "확정" if (record.get("admin") or {}).get("location") else ("지도에 있음" if record["id"] in on_map else "")}
        name = search_name(src.get("name", ""))
        try:
            items = khs_search(name)
            args = (items, name, src.get("sido"), src.get("sigungu"))
            row["start"] = start_point(heritage_points(*args) or heritage_points(*args, cancelled=True))
        except (urllib.error.URLError, ET.ParseError, TimeoutError, ValueError) as e:
            row["error"] = f"국가유산청 조회 실패: {e}"
        rows.append(row)
        time.sleep(0.3)
    started = [r for r in rows if r["start"]]
    for row in started:
        for other in started:
            if other is row or len(other["start"]["cluster"]) < len(row["start"]["cluster"]):
                continue
            a, b = row["start"], other["start"]
            if meters_between((a["lat"], a["lng"]), (b["lat"], b["lng"])) <= OVERLAP_METERS:
                row["start"]["overlap"] = other["src"].get("name")
                break
    by_area = {}
    for row in rows:
        if row["start"]:
            by_area.setdefault((row["src"].get("sido"), row["src"].get("sigungu")), row)
    for row in rows:
        if row["start"]:
            row["link"] = mapviewer_link(webmap_id, row["start"]["lat"], row["start"]["lng"])
        else:
            other = by_area.get((row["src"].get("sido"), row["src"].get("sigungu")))
            row["neighbor"] = other
            row["link"] = mapviewer_link(webmap_id, other["start"]["lat"], other["start"]["lng"]) if other else None
    return rows


def render(rows, webmap_id, made_at, source_versions):
    e = html.escape
    body = []
    for row in rows:
        src, start = row["src"], row["start"]
        address = src.get("address") or ""
        q = urllib.parse.quote(address or f"{src.get('sigungu', '')} {src.get('name', '')}")
        if start:
            first = start["cluster"][0]
            basis = f"국가유산청 지정유산 {len(start['cluster'])}건 모인 곳 (예: {e(first['name'])})"
            if start["cancelled"]:
                basis += " <span class=warn>지정 해제된 유산의 좌표</span>"
            if start["overlap"]:
                basis += (f"<br><span class=warn>'{e(start['overlap'])}' 출발점과 같은 곳이다. "
                          "유산을 그 절(박물관)에 보관하고 있을 수 있으니 주소로 위치를 꼭 확인한다</span>")
            if start["outside"]:
                basis += f"<br><span class=warn>무리 밖 {start['outside']}건, 가장 먼 것 {start['farMeters']:,}m</span>"
            link = f'<a href="{e(row["link"])}" target="{MAP_TAB}">위성사진</a>'
        elif row.get("neighbor"):
            nb = row["neighbor"]["src"].get("name", "")
            basis = f"<span class=warn>출발점 없음.</span> 같은 시군구 '{e(nb)}' 출발점에서 찾아간다"
            link = f'<a href="{e(row["link"])}" target="{MAP_TAB}">{e(nb)} 근처</a>'
        else:
            basis = f"<span class=warn>{e(row['error']) if row['error'] else '출발점 없음'}</span>. 주소를 보고 직접 찾아간다"
            link = "—"
        status = f"<span class=done>{e(row['status'])}</span>" if row["status"] else ""
        body.append(
            f"<tr{' class=pinned' if row['status'] else ''}>"
            f"<td>{status}</td>"
            f"<td class=id><code>{e(row['id'])}</code> <button data-copy=\"{e(row['id'])}\">ID 복사</button></td>"
            f"<td><b>{e(src.get('name', ''))}</b></td>"
            f"<td class=area>{e(src.get('sido', ''))} {e(src.get('sigungu', ''))}</td>"
            f"<td>{e(address)}</td>"
            f"<td>{e(', '.join(row['lists']))}</td>"
            f"<td class=go>{link}</td>"
            f"<td class=basis>{basis}</td>"
            f"<td class=go><a href=\"{NAVER_SEARCH.format(q=q)}\" target=_blank rel=noopener>네이버</a> · "
            f"<a href=\"{KAKAO_SEARCH.format(q=q)}\" target=_blank rel=noopener>카카오</a></td>"
            "</tr>"
        )
    counts = {
        "all": len(rows),
        "start": sum(1 for r in rows if r["start"]),
        "neighbor": sum(1 for r in rows if not r["start"] and r.get("neighbor")),
        "none": sum(1 for r in rows if not r["start"] and not r.get("neighbor")),
        "pinned": sum(1 for r in rows if r["status"]),
    }
    versions = ", ".join(sorted(source_versions)) or "확인 못 함"
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>사찰 좌표 찍기 출발점</title>
<style>
body {{ font-family: system-ui, "Malgun Gothic", sans-serif; margin: 24px; color: #1f2328; line-height: 1.5; }}
h1 {{ font-size: 20px; margin: 0 0 4px; }}
.meta {{ color: #59636e; font-size: 13px; margin-bottom: 16px; }}
ol {{ background: #f6f8fa; border: 1px solid #d1d9e0; border-radius: 6px; padding: 12px 12px 12px 32px; font-size: 14px; max-width: 980px; }}
table {{ border-collapse: collapse; font-size: 13px; width: 100%; }}
th, td {{ border-bottom: 1px solid #d1d9e0; padding: 6px 8px; text-align: left; vertical-align: top; }}
th {{ background: #f6f8fa; position: sticky; top: 0; }}
tr.pinned td {{ color: #8c959f; }}
.id, .area {{ white-space: nowrap; }}
.go {{ white-space: nowrap; }}
.basis {{ font-size: 12px; color: #59636e; }}
.warn {{ color: #9a6700; }}
.done {{ background: #dafbe1; color: #116329; border-radius: 10px; padding: 1px 8px; white-space: nowrap; }}
button {{ font-size: 12px; cursor: pointer; }}
footer {{ margin-top: 20px; font-size: 12px; color: #59636e; }}
</style></head><body>
<h1>사찰 좌표 찍기 출발점</h1>
<div class=meta>{made_at} 만듦 · {counts['all']}곳 · 출발점 있음 {counts['start']} · 같은 시군구 다른 절에서 시작 {counts['neighbor']} · 없음 {counts['none']} · 이미 찍음 {counts['pinned']}</div>
<ol>
<li>'위성사진'을 누르면 작업 지도가 그 절 근처에서 열린다. 링크는 늘 같은 탭에서 열린다.</li>
<li>위성사진에서 절을 찾는다. 출발점은 지정유산(탑·불상 등)의 위치라 절의 중심과 다를 수 있다. 헷갈리면 오른쪽 '네이버'·'카카오'로 주소를 보고 위치를 눈으로 확인한다. 그 지도의 좌표는 옮기지 않는다. Claude는 '카카오'만 본다 (네이버 이용약관의 자동화된 수단 금지).</li>
<li>오른쪽 스케치 도구에서 '포인트'를 골라 건물이 모여 있는 경내의 가운데를 누른다. 대웅전을 꼭 찾을 필요는 없다. 떨어져 있는 암자는 경내로 치지 않는다. 선택 도구로 그 점을 누르고 '피처 이름'을 사찰 ID로 바꾼다 ('ID 복사' 버튼).</li>
<li><b>다음 절로 가기 전에 왼쪽 메뉴의 '저장'을 누른다.</b> 저장하지 않고 다른 링크를 누르면 찍은 점이 사라진다. 지도를 두 탭에서 따로 저장하면 먼저 저장한 점이 지워질 수 있다.</li>
<li>다 찍었으면 <code>import_pins.py</code>로 읽어 검수 대기에 올린다. 이 목록을 다시 만들면 찍은 절은 '지도에 있음'으로 나온다.</li>
</ol>
<table><thead><tr><th>상태</th><th>사찰 ID</th><th>이름</th><th>시도·시군구</th><th>주소</th><th>순례 목록</th><th>열기</th><th>출발점 근거</th><th>주소 보기</th></tr></thead>
<tbody>
{chr(10).join(body)}
</tbody></table>
<footer>
이름·주소: 문화체육관광부 「전통사찰 현황」({e(versions)}), 공공누리 제4유형. 글자를 고치지 않고 그대로 보여 준다. 오대산 상원사는 관리자가 원 출처를 확인해 넣은 값이다.<br>
출발점: 국가유산청 국가유산검색 오픈API의 지정유산 위치 ({made_at} 조회). 절을 찾는 데만 쓰고 저장·배포하지 않는다. 이 파일은 저장소에 올리지 않는다.<br>
작업 지도 ID: <code>{e(webmap_id)}</code>
</footer>
<script>
document.addEventListener('click', function (ev) {{
  var b = ev.target.closest('button[data-copy]');
  if (!b) return;
  var v = b.getAttribute('data-copy');
  function fallback() {{ var t = document.createElement('textarea'); t.value = v; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); }}
  var p = navigator.clipboard ? navigator.clipboard.writeText(v).catch(fallback) : Promise.resolve(fallback());
  p.then(function () {{ b.textContent = '복사됨'; setTimeout(function () {{ b.textContent = 'ID 복사'; }}, 1200); }});
}});
</script>
</body></html>
"""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--webmap", required=True, help="작업 지도 ID (공개 공유된 지도)")
    p.add_argument("--temples", required=True, type=Path)
    p.add_argument("--pilgrimages", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path, help="결과 HTML. 저장소에 올리지 않는 work/ 폴더에 둔다")
    p.add_argument("--all", action="store_true", help="순례 사찰만이 아니라 모든 사찰 (시간이 오래 걸린다)")
    p.add_argument("--sido", help="이 시도의 사찰만 (문체부 표기, 예: 대구). 순례 사찰이 아닌 절도 모두 고른다")
    args = p.parse_args()

    webmap = load_webmap(argparse.Namespace(file=None, webmap=args.webmap))
    temples = {t["id"]: t for t in json.loads(args.temples.read_text(encoding="utf-8"))["temples"]}
    pilgrimages = json.loads(args.pilgrimages.read_text(encoding="utf-8"))
    selected = pick_temples(temples, pilgrimages, args.all or bool(args.sido))
    if args.sido:
        selected = [(t, lists) for t, lists in selected
                    if (t.get("mcst") or t.get("manual") or {}).get("sido") == args.sido]
        if not selected:
            raise SystemExit(f"시도 '{args.sido}'의 사찰이 없다. 문체부 표기(예: 대구, 경북)로 쓴다.")
    print(f"{len(selected)}곳의 출발점을 국가유산청에서 찾는다...")
    rows = build_rows(selected, args.webmap, pinned_ids(webmap))

    versions = {r["src"]["sourceVersion"] for r in rows if r["src"].get("sourceVersion")}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, args.webmap, datetime.date.today().isoformat(), versions))

    start = sum(1 for r in rows if r["start"])
    neighbor = [r for r in rows if not r["start"] and r.get("neighbor")]
    none = [r for r in rows if not r["start"] and not r.get("neighbor")]
    print(f"출발점 있음 {start}, 같은 시군구 다른 절에서 시작 {len(neighbor)}, 없음 {len(none)}.")
    for r in neighbor + none:
        print(f"  - {r['id']} {r['src'].get('name')} ({r['src'].get('sigungu')}): {r['error'] or '출발점 없음'}")
    overlap = [r for r in rows if r["start"] and r["start"]["overlap"]]
    if overlap:
        print(f"다른 절 출발점과 겹치는 절 {len(overlap)}곳 (유산을 다른 절에 보관하고 있을 수 있다):")
        for r in overlap:
            print(f"  - {r['id']} {r['src'].get('name')}: '{r['start']['overlap']}' 출발점과 같은 곳")
    cancelled = [r for r in rows if r["start"] and r["start"]["cancelled"]]
    if cancelled:
        print(f"지정 해제된 유산의 좌표를 쓴 절 {len(cancelled)}곳:")
        for r in cancelled:
            print(f"  - {r['id']} {r['src'].get('name')}: {r['start']['cluster'][0]['name']}")
    spread = [r for r in rows if r["start"] and r["start"]["outside"]]
    if spread:
        print(f"무리 밖 지정유산이 있는 절 {len(spread)}곳 (출발점을 눈으로 꼭 확인):")
        for r in spread:
            print(f"  - {r['id']} {r['src'].get('name')}: 무리 {len(r['start']['cluster'])}건, 밖 {r['start']['outside']}건, 가장 먼 것 {r['start']['farMeters']:,}m")
    print(f"{args.out}에 저장했다. 이 파일은 저장소에 올리지 않는다.")


if __name__ == "__main__":
    main()
