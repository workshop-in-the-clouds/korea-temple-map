"""ArcGIS 지도에 찍은 사찰 점을 읽어 좌표 검수 대기 파일을 만든다 (기획서 7.3, 8.4).

사용 예:
    python import_pins.py --webmap <지도 ID> \
        --temples ../data/confirmed/temples.json --out ../data/staging/pins.json
    python import_pins.py --file <저장한 지도 내용.json> ...

- ArcGIS Online Map Viewer에서 Esri 위성사진을 보고 스케치 도구의 '포인트'로 찍은 점을
  읽는다 (Claude가 찍고 관리자가 확인한 뒤 확정한다). 점의 '피처 이름'이 사찰 ID(예: temple_000932)여야 한다.
- --webmap으로 읽으려면 지도가 '모든 사람(공개)'으로 공유돼 있어야 한다.
  비공개 지도는 로그인 없이 읽을 수 없다.
- --temples에는 확정본(data/confirmed/temples.json)을 주어 지난 좌표와 비교한다.
- 결과는 검수 대기 파일이다. temples.json은 고치지 않는다. 확정은 관리자 웹(admin/)에서 한다
  (기획서 8.1). 확정하면 확정본의 admin.location에 들어간다.
"""

import argparse
import datetime
import json
import math
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ITEM_DATA_URL = "https://www.arcgis.com/sharing/rest/content/items/{id}/data?f=json"
WEBMAP_ID = re.compile(r"^[0-9a-f]{32}$")
TEMPLE_ID = re.compile(r"^temple_\d{6}$")
WEB_MERCATOR = {102100, 102113, 3857, 900913}
WGS84 = {4326}
EARTH_RADIUS = 6378137.0  # 웹 메르카토르가 쓰는 구의 반지름 (m)
SAME_METERS = 1.0  # 이보다 가까우면 지난 좌표와 같은 점으로 본다
TEXT_SYMBOLS = {"esriTS", "CIMTextSymbol"}
KOREA = (33.0, 39.0, 124.0, 132.0)  # 남한을 넉넉히 감싸는 위도·경도 범위 (남, 북, 서, 동)


def load_webmap(args):
    if args.file:
        return json.loads(args.file.read_text(encoding="utf-8"))
    if not WEBMAP_ID.match(args.webmap):
        sys.exit(f"오류: 지도 ID 형식이 아니다: {args.webmap} (영문 소문자와 숫자 32자)")
    req = urllib.request.Request(ITEM_DATA_URL.format(id=args.webmap), headers={"User-Agent": "korea-temple-map-pipeline"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        sys.exit(f"오류: 지도를 내려받지 못했다: {e}")
    if "error" in data:
        err = data["error"]
        hint = " 지도를 '모든 사람(공개)'으로 공유했는지 확인한다." if err.get("code") in (403, 498, 499) else ""
        message = (err.get("message") or "").rstrip(".")
        sys.exit(f"오류: ArcGIS가 거절했다: {err.get('code')} {message}.{hint}")
    return data


def walk_layers(layers):
    """그룹 레이어 안까지 들어가며 레이어를 하나씩 내놓는다."""
    for layer in layers or []:
        yield layer
        yield from walk_layers(layer.get("layers"))


def point_features(webmap):
    """스케치 레이어(피처 모음)에 든 점을 (제목, 지오메트리)로 내놓는다. 글자 상자는 뺀다."""
    for layer in walk_layers(webmap.get("operationalLayers")):
        for sub in (layer.get("featureCollection") or {}).get("layers", []):
            definition = sub.get("layerDefinition") or {}
            feature_set = sub.get("featureSet") or {}
            geometry_type = definition.get("geometryType") or feature_set.get("geometryType")
            if geometry_type != "esriGeometryPoint" or definition.get("name") == "Text":
                continue
            for f in feature_set.get("features", []):
                symbol = f.get("symbol") or {}
                inner = symbol.get("symbol") or {}
                if symbol.get("type") in TEXT_SYMBOLS or inner.get("type") in TEXT_SYMBOLS:
                    continue
                title = ((f.get("attributes") or {}).get("title") or "").strip()
                yield title, f.get("geometry") or {}, definition.get("spatialReference") or {}


def to_lat_lng(geometry, layer_sr):
    x, y = geometry.get("x"), geometry.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    sr = geometry.get("spatialReference") or layer_sr
    wkid = sr.get("latestWkid") or sr.get("wkid")
    if wkid in WEB_MERCATOR:
        lng = math.degrees(x / EARTH_RADIUS)
        lat = math.degrees(math.atan(math.sinh(y / EARTH_RADIUS)))
    elif wkid in WGS84:
        lng, lat = x, y
    else:
        return None
    return round(lat, 6), round(lng, 6)


def meters_between(a, b):
    """두 위경도 사이의 거리 (m, 짧은 거리용 근사)."""
    dy = (b[0] - a[0]) * 111320
    dx = (b[1] - a[1]) * 111320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def basemap_note(webmap):
    urls = [l.get("url") or l.get("styleUrl") or "" for l in (webmap.get("baseMap") or {}).get("baseMapLayers", [])]
    if any("World_Imagery" in u for u in urls):
        return None
    return "바탕 지도가 Esri 위성사진(World_Imagery)이 아닌 것 같다. 위성사진을 보고 찍었는지 확인한다: " + (", ".join(urls) or "(바탕 지도 정보 없음)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--webmap", help="ArcGIS 지도 ID (공개 공유된 지도)")
    src.add_argument("--file", type=Path, help="지도 내용 JSON 파일")
    p.add_argument("--temples", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()

    webmap = load_webmap(args)
    temples = {t["id"]: t for t in json.loads(args.temples.read_text(encoding="utf-8"))["temples"]}

    by_id, problems = {}, []
    total = 0
    for title, geometry, layer_sr in point_features(webmap):
        total += 1
        latlng = to_lat_lng(geometry, layer_sr)
        if latlng is None:
            problems.append({"kind": "bad-geometry", "title": title})
            continue
        if not (KOREA[0] <= latlng[0] <= KOREA[1] and KOREA[2] <= latlng[1] <= KOREA[3]):
            problems.append({"kind": "outside-korea", "title": title, "lat": latlng[0], "lng": latlng[1]})
        elif not TEMPLE_ID.match(title):
            problems.append({"kind": "no-id", "title": title, "lat": latlng[0], "lng": latlng[1]})
        elif title not in temples:
            problems.append({"kind": "unknown-id", "title": title, "lat": latlng[0], "lng": latlng[1]})
        else:
            by_id.setdefault(title, []).append(latlng)

    pins = []
    for tid in sorted(by_id):
        points = by_id[tid]
        if len(points) > 1:
            for lat, lng in points:
                problems.append({"kind": "duplicate-id", "title": tid, "lat": lat, "lng": lng})
            continue
        lat, lng = points[0]
        record = temples[tid]
        src = record.get("mcst") or record.get("manual") or {}
        pin = {"id": tid, "name": src.get("name"), "sido": src.get("sido"), "sigungu": src.get("sigungu"),
               "lat": lat, "lng": lng}
        old = (record.get("admin") or {}).get("location")
        if not old:
            pin["check"] = "new"
        else:
            moved = meters_between((old["lat"], old["lng"]), (lat, lng))
            pin["check"] = "same" if moved < SAME_METERS else "moved"
            if pin["check"] == "moved":
                pin["movedMeters"] = round(moved, 1)
        pins.append(pin)

    out = {
        "importedAt": datetime.date.today().isoformat(),
        "webmap": args.webmap,
        "basis": "Esri World Imagery",
        "pins": pins,
        "problems": problems,
    }
    note = basemap_note(webmap)
    if note:
        out["basemapNote"] = note
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")

    count = lambda k: sum(1 for x in pins if x["check"] == k)
    print(f"점 {total}개를 읽었다. 사찰 {len(pins)}곳 (새 좌표 {count('new')}, 그대로 {count('same')}, 옮겨짐 {count('moved')}).")
    if problems:
        print(f"확인할 점 {len(problems)}개:")
        names = {"no-id": "피처 이름이 사찰 ID가 아님", "unknown-id": "없는 사찰 ID", "duplicate-id": "같은 ID의 점이 여러 개",
                 "bad-geometry": "좌표를 읽을 수 없음",
                 "outside-korea": "한국 밖의 점"}
        for x in problems:
            print(f"  - {names[x['kind']]}: '{x['title']}' {x.get('lat', '')} {x.get('lng', '')}")
    if note:
        print("주의: " + note)
    print(f"{args.out}에 저장했다. 사찰 레코드는 고치지 않았다 (확정은 관리자 웹에서).")


if __name__ == "__main__":
    main()
