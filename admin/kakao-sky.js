"use strict";

// 카카오 스카이뷰에 우리 좌표의 점 하나만 표시한다 (카카오 지도 JavaScript API).
// 카카오의 좌표나 장소 정보를 읽지 않는다. 지도는 보기만 한다.
// 주소 # 뒤: k=카카오 JavaScript 키, lat=위도, lng=경도. 관리자 웹이 점을 바꾸면 # 뒤만 바뀌어 지도는 그대로 두고 점만 옮긴다.

(() => {
  const KEY_RE = /^[0-9a-f]{32}$/i;
  const LEVEL = 2; // 카카오 지도 확대 수준 (1이 가장 가깝다). 관리자 웹의 Esri 줌 18과 비슷하게 맞춘다.
  const KOREA = { minLat: 33, maxLat: 39, minLng: 124, maxLng: 132 };
  const LOAD_TIMEOUT_MS = 15000;

  const $ = (id) => document.getElementById(id);
  let map = null;
  let marker = null;
  let loadingKey = null;
  let loading = null;

  const here = () => `${location.protocol}//${location.host}`; // sandbox 안에서는 location.origin이 "null"이다.

  function say(text) {
    $("msg").textContent = text || "";
    $("msg").hidden = !text;
  }

  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const lat = Number(p.get("lat"));
    const lng = Number(p.get("lng"));
    const inKorea =
      p.get("lat") !== null && p.get("lng") !== null &&
      lat >= KOREA.minLat && lat <= KOREA.maxLat && lng >= KOREA.minLng && lng <= KOREA.maxLng;
    return { key: (p.get("k") || "").trim(), lat, lng, inKorea };
  }

  function loadSdk(key) {
    if (loading) return loading;
    loadingKey = key;
    loading = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${encodeURIComponent(key)}&autoload=false`;
      // 카카오 스크립트는 지도 본체를 따로 불러온다. 그것이 막히면 아무 소식이 없으므로 시간 제한을 둔다.
      const timer = setTimeout(() => reject(new Error("timeout")), LOAD_TIMEOUT_MS);
      const done = (fn) => (arg) => {
        clearTimeout(timer);
        fn(arg);
      };
      script.onload = () => {
        if (window.kakao && window.kakao.maps && typeof window.kakao.maps.load === "function") window.kakao.maps.load(done(resolve));
        else done(reject)(new Error("sdk"));
      };
      script.onerror = done(() => reject(new Error("sdk")));
      document.head.append(script);
    });
    return loading;
  }

  function show(lat, lng) {
    const { maps } = window.kakao;
    const pos = new maps.LatLng(lat, lng);
    if (!map) {
      map = new maps.Map($("map"), { center: pos, level: LEVEL, mapTypeId: maps.MapTypeId.SKYVIEW });
      map.addControl(new maps.ZoomControl(), maps.ControlPosition.RIGHT);
      marker = new maps.Marker({ position: pos, map });
      $("show-labels").addEventListener("change", (ev) => {
        map.setMapTypeId(ev.target.checked ? maps.MapTypeId.HYBRID : maps.MapTypeId.SKYVIEW);
      });
      $("labels").hidden = false;
    } else {
      map.relayout();
      map.setLevel(LEVEL);
      map.setCenter(pos);
      marker.setPosition(pos);
    }
  }

  async function update() {
    const { key, lat, lng, inKorea } = readHash();
    if (!key) {
      say("카카오 지도 키가 없다.\n관리자 웹 로그인 화면의 '카카오 지도 키'에 카카오 JavaScript 키를 넣으면\n여기에 카카오 스카이뷰가 뜬다 (admin/README.md).");
      return;
    }
    if (!KEY_RE.test(key)) {
      say("카카오 지도 키 모양이 아니다 (영문·숫자 32자).\n관리자 웹 로그인 화면에서 고친다.");
      return;
    }
    if (loading && key !== loadingKey) {
      location.reload(); // 키가 바뀌면 처음부터 다시 불러온다.
      return;
    }
    if (!inKorea) {
      say("이 점의 좌표가 없거나 한국 밖이다.");
      return;
    }
    if (!map) say("불러오는 중…");
    try {
      await loadSdk(key);
    } catch (_) {
      say(
        "카카오 지도를 불러오지 못했다.\n" +
          "키가 맞는지, 카카오 개발자 사이트의 그 앱에 이 사이트 주소\n" +
          `${here()}\n` +
          "를 등록하고 카카오맵 사용을 켰는지 본다 (admin/README.md).",
      );
      return;
    }
    say("");
    show(lat, lng);
  }

  window.addEventListener("hashchange", update);
  window.addEventListener("resize", () => {
    if (map) map.relayout();
  });
  update();
})();
