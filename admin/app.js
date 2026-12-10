// 관리자 웹: 좌표 검수·확정 (기획서 6.6, 8.4, 9장)
//
// - 가져오기 결과(data/staging/pins.json)의 점을 사찰마다 보여 주고, 관리자가 고른 점을
//   확정본(data/confirmed/temples.json)의 admin.location에 쓴다. 출처 값(mcst/manual)은 건드리지 않는다.
// - 데이터는 GitHub REST API(Contents)로 읽고 쓴다. 저장할 때마다 커밋이 하나 남는다.
// - 토큰은 이 브라우저에만 둔다 (sessionStorage, '기억'을 고르면 localStorage). api.github.com 말고는 보내지 않는다.
// - 로컬 시험 모드에서는 admin/dev_server.py가 흉내 내는 같은 API로 이 컴퓨터의 파일을 읽고 쓴다.
"use strict";

(() => {
  const PATHS = {
    pins: "data/staging/pins.json",
    temples: "data/confirmed/temples.json",
    pilgrimages: "data/staging/pilgrimages.json",
  };
  const BASIS = "Esri World Imagery";
  const GITHUB_API = "https://api.github.com";
  const MAPVIEWER = "https://www.arcgis.com/apps/mapviewer/index.html";
  const WORLD_IMAGERY = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer";
  const MAP_TAB = "arcgis-pin"; // pipeline/start_links.py와 같은 탭 이름: 작업 지도를 한 탭에서만 연다
  const REVIEW_LEVEL = 18;
  const SAME_METERS = 1.0; // import_pins.py와 같은 기준
  const KOREA = [33.0, 39.0, 124.0, 132.0]; // 남, 북, 서, 동 (import_pins.py와 같음)
  const TEMPLE_ID = /^temple_\d{6}$/;
  const WEBMAP_ID = /^[0-9a-f]{32}$/;
  const DATE = /^\d{4}-\d{2}-\d{2}$/;
  const IS_LOCAL_HOST = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  const STORE = { settings: "ktm-admin-settings", token: "ktm-admin-token" };
  const PROBLEM_NAMES = {
    "no-id": "피처 이름이 사찰 ID가 아님",
    "unknown-id": "없는 사찰 ID",
    "duplicate-id": "같은 ID의 점이 여러 개",
    "bad-geometry": "좌표를 읽을 수 없음",
    "outside-korea": "한국 밖의 점",
  };

  const $ = (id) => document.getElementById(id);
  const state = { api: null, cfg: null, data: null, selected: new Set(), busy: false, current: null, visible: [] };

  // ---------- 작은 도구 ----------

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : String(v));
    }
    for (const c of children.flat()) if (c != null && c !== false) node.append(c);
    return node;
  }

  const serialize = (doc) => JSON.stringify(doc, null, 2) + "\n"; // Python json.dump(indent=2, ensure_ascii=False)와 같은 모양

  function metersBetween(a, b) {
    // import_pins.py의 meters_between과 같은 근사
    const dy = (b.lat - a.lat) * 111320;
    const dx = (b.lng - a.lng) * 111320 * Math.cos((a.lat * Math.PI) / 180);
    return Math.hypot(dx, dy);
  }

  const inKorea = (lat, lng) =>
    Number.isFinite(lat) && Number.isFinite(lng) && lat >= KOREA[0] && lat <= KOREA[1] && lng >= KOREA[2] && lng <= KOREA[3];

  function mapViewerLink(webmap, lat, lng) {
    const center = `center=${lng},${lat}&level=${REVIEW_LEVEL}`;
    if (WEBMAP_ID.test(webmap || "")) return `${MAPVIEWER}?webmap=${webmap}&${center}`;
    return `${MAPVIEWER}?${center}&basemapUrl=${WORLD_IMAGERY}`;
  }

  // ArcGIS Instant Apps 'Basic': Esri가 제공하는 보기 전용 앱. 공개된 작업 지도를 Esri 위성사진 위에 띄운다.
  const INSTANT_BASIC = "https://www.arcgis.com/apps/instant/basic/index.html";
  const esriEmbedLink = (webmap, lat, lng) =>
    WEBMAP_ID.test(webmap || "") ? `${INSTANT_BASIC}?webmap=${webmap}&center=${lng},${lat}&level=${REVIEW_LEVEL}` : null;

  // 카카오 스카이뷰 칸(kakao-sky.html)은 sandbox 틀에 넣어 이 페이지와 출처를 떼어 놓는다. 값은 # 뒤로 넘긴다.
  const KAKAO_KEY = /^[0-9a-f]{32}$/i;
  const kakaoSkyLink = (key, lat, lng) =>
    `kakao-sky.html#${new URLSearchParams({ k: key || "", lat: String(lat), lng: String(lng) })}`;

  const kakaoLink = (name, lat, lng) => `https://map.kakao.com/link/map/${encodeURIComponent(name)},${lat},${lng}`;

  function b64ToBytes(b64) {
    const bin = atob(b64.replace(/\s+/g, ""));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function bytesToB64(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }

  async function blobSha(bytes) {
    // git이 파일 내용에 붙이는 SHA-1. GitHub API의 sha와 같다.
    if (!(globalThis.crypto && crypto.subtle)) return null;
    const head = new TextEncoder().encode(`blob ${bytes.length}\0`);
    const all = new Uint8Array(head.length + bytes.length);
    all.set(head);
    all.set(bytes, head.length);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-1", all));
    return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
  }

  // ---------- GitHub Contents API ----------

  function makeClient(cfg) {
    const local = cfg.mode === "local";
    const base = local ? `${location.origin}/api` : GITHUB_API;
    const owner = local ? "local" : cfg.owner;
    const repo = local ? "repo" : cfg.repo;
    const repoUrl = `${base}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
    const contentsUrl = (path) => `${repoUrl}/contents/${path.split("/").map(encodeURIComponent).join("/")}`;
    const headers = (accept) => {
      const h = { Accept: accept, "X-GitHub-Api-Version": "2022-11-28" };
      if (!local && cfg.token) h.Authorization = `Bearer ${cfg.token}`; // 토큰은 GitHub에만 보낸다
      return h;
    };

    async function call(url, options) {
      try {
        return await fetch(url, { cache: "no-store", ...options });
      } catch (e) {
        throw new Error(`연결하지 못했다 (${e.message}). ${local ? "dev_server.py가 켜져 있는지 확인한다." : "인터넷 연결을 확인한다."}`);
      }
    }

    async function fail(r, what) {
      let msg = "";
      try {
        msg = (await r.json()).message || "";
      } catch (_) {
        /* 본문 없음 */
      }
      const hints = {
        401: "토큰이 맞지 않거나 만료됐다.",
        403: "권한이 없다. 토큰이 이 저장소에 Contents 읽기·쓰기 권한을 가졌는지 확인한다 (또는 API 사용 한도).",
        404: "찾지 못했다. 저장소 이름, 브랜치, 토큰의 저장소 권한을 확인한다.",
        409: "그사이 파일이 바뀌었다 (충돌).",
        422: "GitHub이 요청을 받지 않았다.",
      };
      const err = new Error(`${what}: ${r.status} ${hints[r.status] || ""} ${msg}`.trim());
      err.status = r.status;
      return err;
    }

    return {
      local,
      canWrite: local || Boolean(cfg.token),
      label: local ? "로컬 시험 (이 컴퓨터의 파일)" : `${owner}/${repo}`,

      async checkRepo() {
        const r = await call(repoUrl, { headers: headers("application/vnd.github+json") });
        if (!r.ok) throw await fail(r, "저장소를 열지 못했다");
      },

      async read(path) {
        const url = `${contentsUrl(path)}?ref=${encodeURIComponent(cfg.branch)}`;
        const r = await call(url, { headers: headers("application/vnd.github+json") });
        if (!r.ok) throw await fail(r, `${path}을(를) 읽지 못했다`);
        const meta = await r.json();
        if (meta.type !== "file") throw new Error(`${path}은(는) 파일이 아니다`);
        let bytes;
        if (meta.encoding === "base64") {
          bytes = b64ToBytes(meta.content || "");
        } else {
          // 1MB가 넘는 파일은 JSON 응답에 내용이 없다. raw로 다시 받는다 (GitHub Docs).
          const raw = await call(url, { headers: headers("application/vnd.github.raw+json") });
          if (!raw.ok) throw await fail(raw, `${path}을(를) 읽지 못했다`);
          bytes = new Uint8Array(await raw.arrayBuffer());
        }
        const sha = await blobSha(bytes);
        if (sha && sha !== meta.sha) throw new Error(`${path}: 받은 내용이 sha와 맞지 않는다. 다시 불러온다.`);
        return { text: new TextDecoder("utf-8", { fatal: true }).decode(bytes), sha: meta.sha };
      },

      async write(path, text, sha, message) {
        const body = { message, content: bytesToB64(new TextEncoder().encode(text)), sha, branch: cfg.branch };
        const r = await call(contentsUrl(path), {
          method: "PUT",
          headers: { ...headers("application/vnd.github+json"), "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!r.ok) throw await fail(r, `${path}을(를) 저장하지 못했다`);
        const j = await r.json();
        return { sha: j.content && j.content.sha, commitSha: j.commit && j.commit.sha, commitUrl: j.commit && j.commit.html_url };
      },
    };
  }

  // ---------- 설정과 로그인 ----------

  function guessRepo() {
    // GitHub Pages 주소 <소유자>.github.io/<저장소>/admin/ 에서 저장소를 짐작한다.
    const m = location.hostname.match(/^([a-z0-9-]+)\.github\.io$/i);
    if (!m) return {};
    const first = location.pathname.split("/").filter(Boolean)[0];
    return { owner: m[1], repo: first && first !== "admin" ? first : `${m[1]}.github.io` };
  }

  function loadSettings() {
    let saved = {};
    try {
      saved = JSON.parse(localStorage.getItem(STORE.settings)) || {};
    } catch (_) {
      saved = {};
    }
    const guess = guessRepo();
    const token = sessionStorage.getItem(STORE.token) || localStorage.getItem(STORE.token) || "";
    return {
      mode: IS_LOCAL_HOST ? saved.mode || "local" : "github",
      owner: saved.owner || guess.owner || "",
      repo: saved.repo || guess.repo || "",
      branch: saved.branch || "main",
      token,
      remember: Boolean(localStorage.getItem(STORE.token)),
      kakaoKey: typeof saved.kakaoKey === "string" ? saved.kakaoKey : "",
    };
  }

  function saveSettings(cfg) {
    localStorage.setItem(STORE.settings, JSON.stringify({ mode: cfg.mode, owner: cfg.owner, repo: cfg.repo, branch: cfg.branch, kakaoKey: cfg.kakaoKey }));
    sessionStorage.removeItem(STORE.token);
    localStorage.removeItem(STORE.token);
    if (cfg.mode === "github" && cfg.token) (cfg.remember ? localStorage : sessionStorage).setItem(STORE.token, cfg.token);
  }

  function showSignin(cfg, error) {
    $("review").hidden = true;
    $("signin").hidden = false;
    $("who").replaceChildren();
    const form = $("signin-form");
    $("mode-row").hidden = !IS_LOCAL_HOST;
    for (const radio of form.elements.mode) radio.checked = radio.value === cfg.mode;
    $("owner").value = cfg.owner;
    $("repo").value = cfg.repo;
    $("branch").value = cfg.branch;
    $("token").value = cfg.token;
    $("remember").checked = cfg.remember;
    $("kakao-key").value = cfg.kakaoKey || "";
    updateModeFields();
    $("signin-error").hidden = !error;
    $("signin-error").textContent = error || "";
  }

  function updateModeFields() {
    const mode = IS_LOCAL_HOST ? $("signin-form").elements.mode.value : "github";
    for (const node of document.querySelectorAll(".gh-only")) node.hidden = mode !== "github";
  }

  async function onSignin(ev) {
    ev.preventDefault();
    const form = $("signin-form");
    const cfg = {
      mode: IS_LOCAL_HOST ? form.elements.mode.value : "github",
      owner: $("owner").value.trim(),
      repo: $("repo").value.trim(),
      branch: $("branch").value.trim() || "main",
      token: $("token").value.trim(),
      remember: $("remember").checked,
      kakaoKey: $("kakao-key").value.trim(),
    };
    if (cfg.mode === "github" && !(cfg.owner && cfg.repo)) return showSignin(cfg, "저장소의 소유자와 이름을 넣는다.");
    if (cfg.kakaoKey && !KAKAO_KEY.test(cfg.kakaoKey)) return showSignin(cfg, "카카오 지도 키는 영문·숫자 32자다. 모르면 비운다.");
    const api = makeClient(cfg);
    try {
      await api.checkRepo();
    } catch (e) {
      return showSignin(cfg, e.message);
    }
    saveSettings(cfg);
    state.cfg = cfg;
    state.api = api;
    state.selected.clear();
    state.current = null;
    $("signin").hidden = true;
    $("review").hidden = false;
    renderWho();
    await reload();
  }

  function signOut() {
    sessionStorage.removeItem(STORE.token);
    localStorage.removeItem(STORE.token);
    const cfg = { ...state.cfg, token: "", remember: false };
    state.api = null;
    state.data = null;
    showSignin(cfg);
  }

  function renderWho() {
    const { api, cfg } = state;
    const access = api.local ? "쓰기 가능" : cfg.token ? "토큰 있음" : "보기만 (토큰 없음)";
    $("who").replaceChildren(
      el("span", { class: api.local ? "badge local" : "badge" }, api.label),
      ` 브랜치 ${cfg.branch} · ${access} `,
      el("button", { type: "button", onclick: signOut }, "나가기"),
    );
  }

  // ---------- 불러오기와 검사 ----------

  async function reload() {
    $("result").hidden = true;
    setNotices([el("p", { class: "muted" }, "불러오는 중…")]);
    $("pins").tBodies[0].replaceChildren();
    try {
      state.data = await loadData(state.api);
    } catch (e) {
      state.data = null;
      setNotices([el("p", { class: "error" }, e.message)]);
      $("summary").replaceChildren();
      updateSelection();
      return;
    }
    for (const id of [...state.selected]) {
      const row = state.data.rows.find((r) => r.pin.id === id);
      if (!row || !row.confirmable) state.selected.delete(id);
    }
    render();
  }

  function parseJson(file, path) {
    try {
      return JSON.parse(file.text);
    } catch (e) {
      throw new Error(`${path}이(가) JSON이 아니다: ${e.message}`);
    }
  }

  async function loadData(api) {
    const [pinsFile, templesFile, pilFile] = await Promise.all([
      api.read(PATHS.pins),
      api.read(PATHS.temples),
      api.read(PATHS.pilgrimages).catch(() => null),
    ]);
    const pinsDoc = parseJson(pinsFile, PATHS.pins);
    const templesDoc = parseJson(templesFile, PATHS.temples);
    const pilgrimages = pilFile ? parseJson(pilFile, PATHS.pilgrimages) : null;
    if (!Array.isArray(pinsDoc.pins)) throw new Error(`${PATHS.pins}에 pins 목록이 없다`);
    if (!Array.isArray(templesDoc.temples)) throw new Error(`${PATHS.temples}에 temples 목록이 없다`);

    const byId = new Map(templesDoc.temples.map((t) => [t.id, t]));
    const blockers = [];
    const warnings = [];
    if (pinsDoc.basis !== BASIS) blockers.push(`가져오기 파일의 basis가 '${BASIS}'가 아니다: ${pinsDoc.basis}`);
    if (pinsDoc.basemapNote) blockers.push(`가져오기 경고: ${pinsDoc.basemapNote}`);
    if (!DATE.test(pinsDoc.importedAt || "")) blockers.push(`가져온 날(importedAt)이 날짜가 아니다: ${pinsDoc.importedAt}`);
    if (serialize(templesDoc) !== templesFile.text)
      blockers.push(`${PATHS.temples}의 모양(줄 바꿈·들여쓰기)이 이 페이지가 쓰는 모양과 달라, 저장하면 파일 전체가 바뀐다.`);
    if (byId.size !== templesDoc.temples.length) blockers.push(`${PATHS.temples}에 같은 사찰 ID가 두 번 이상 있다.`);
    if (!api.canWrite) warnings.push("토큰 없이 열었다. 보기만 할 수 있다.");
    if (!pilgrimages) warnings.push(`${PATHS.pilgrimages}을(를) 읽지 못해 순례 사찰 표시를 뺐다.`);

    const listsOf = new Map();
    for (const list of (pilgrimages && pilgrimages.lists) || []) {
      for (const id of list.temples || []) listsOf.set(id, [...(listsOf.get(id) || []), list.name]);
    }

    const seen = new Map();
    for (const pin of pinsDoc.pins) seen.set(pin.id, (seen.get(pin.id) || 0) + 1);
    const rows = pinsDoc.pins.map((pin) => checkPin(pin, byId, seen, blockers.length > 0, api.canWrite));
    rows.forEach((row) => (row.lists = listsOf.get(row.pin.id) || []));

    return { pinsDoc, templesDoc, templesFile, byId, rows, blockers, warnings, listsOf };
  }

  function checkPin(pin, byId, seen, globallyBlocked, canWrite) {
    const problems = []; // 확정을 막는 것
    const notes = []; // 알려 주기만 하는 것
    const record = byId.get(pin.id);
    const source = record ? record[record.source] : null;
    if (!TEMPLE_ID.test(pin.id || "")) problems.push("사찰 ID 형식이 아니다");
    else if (!record) problems.push("확정본에 없는 사찰 ID");
    if (seen.get(pin.id) > 1) problems.push("가져오기 파일에 같은 ID가 여러 번 있다");
    if (record && !source) problems.push(`출처 값(${record.source})이 없다`);
    if (source && (source.name !== pin.name || source.sido !== pin.sido || source.sigungu !== pin.sigungu))
      problems.push(`이름·시도·시군구가 확정본(${source.name}, ${source.sido} ${source.sigungu})과 다르다. 다시 가져온다.`);
    if (record && !(record.admin && typeof record.admin === "object")) problems.push("확정본 레코드에 admin 블록이 없다");
    if (!inKorea(pin.lat, pin.lng)) problems.push("좌표가 숫자가 아니거나 한국 밖이다");
    if (record && record.status && record.status.state !== "active") notes.push(`상태: ${record.status.state}`);
    if (record && record.source === "manual") notes.push("관리자가 직접 입력한 절 (문체부 명단에 없음)");

    const old = record && record.admin ? record.admin.location : null;
    let check = "new";
    let movedMeters = null;
    if (old && inKorea(old.lat, old.lng)) {
      movedMeters = metersBetween(old, pin);
      check = movedMeters < SAME_METERS ? "same" : "moved";
    }
    const confirmable = canWrite && !globallyBlocked && problems.length === 0 && check !== "same";
    return { pin, record, old, check, movedMeters, problems, notes, confirmable };
  }

  // ---------- 그리기 ----------

  function setNotices(nodes) {
    $("notices").replaceChildren(...nodes);
  }

  function render() {
    const { data } = state;
    const count = (k) => data.rows.filter((r) => r.check === k).length;
    const located = data.templesDoc.temples.filter((t) => t.admin && t.admin.location).length;
    const webmap = data.pinsDoc.webmap;
    $("summary").replaceChildren(
      el("span", {}, `가져온 날 ${data.pinsDoc.importedAt}`),
      el("span", {}, webmap ? `작업 지도 ${webmap}` : "작업 지도 ID 없음 (파일에서 가져옴)"),
      el("span", {}, `점 ${data.rows.length}개: 새 좌표 ${count("new")} · 옮겨짐 ${count("moved")} · 확정됨 ${count("same")}`),
      el("span", {}, `짝 못 지은 점 ${(data.pinsDoc.problems || []).length}`),
      el("span", {}, `확정본: 사찰 ${data.templesDoc.temples.length}곳 중 좌표 있음 ${located}`),
    );
    setNotices([
      ...data.blockers.map((m) => el("p", { class: "error" }, `확정할 수 없다: ${m}`)),
      ...data.warnings.map((m) => el("p", { class: "warn" }, m)),
    ]);
    renderRows();
    renderProblems();
    renderMissing();
    updateSelection();
  }

  function statusCell(row) {
    if (row.check === "new") return el("span", { class: "tag new" }, "새 좌표");
    if (row.check === "same") return el("span", { class: "tag same" }, `확정됨 (${row.old.pinnedAt || "날짜 없음"})`);
    return el(
      "span",
      {},
      el("span", { class: "tag moved" }, `옮겨짐 ${row.movedMeters.toFixed(1)}m`),
      el("br"),
      el("small", { class: "muted" }, `확정본: ${row.old.lat}, ${row.old.lng}`),
    );
  }

  function toggleSelected(id, on) {
    if (on) state.selected.add(id);
    else state.selected.delete(id);
    const box = document.querySelector(`#pins tbody tr[data-id="${id}"] input[type="checkbox"]`);
    if (box) box.checked = on;
    if (state.current === id) $("current-select").checked = on;
    updateSelection();
  }

  function renderRows() {
    const onlyOpen = $("only-open").checked;
    const tbody = $("pins").tBodies[0];
    const webmap = state.data.pinsDoc.webmap;
    const rows = state.data.rows.filter((r) => !onlyOpen || r.check !== "same" || r.problems.length);
    state.visible = rows;
    if (!rows.length) {
      tbody.replaceChildren(el("tr", {}, el("td", { colspan: 6, class: "muted center" }, "확정할 점이 없다.")));
      showPin(null);
      return;
    }
    tbody.replaceChildren(
      ...rows.map((row) => {
        const { pin } = row;
        const box = el("input", {
          type: "checkbox",
          "aria-label": `${pin.name} 고르기`,
          disabled: !row.confirmable,
          checked: state.selected.has(pin.id),
          onchange: (ev) => toggleSelected(pin.id, ev.target.checked),
        });
        const checks = [
          ...row.problems.map((p) => el("div", { class: "error" }, p)),
          ...row.notes.map((n) => el("div", { class: "muted" }, n)),
        ];
        const links = inKorea(pin.lat, pin.lng)
          ? [el("a", { href: mapViewerLink(webmap, pin.lat, pin.lng), target: MAP_TAB }, "위성사진")]
          : [];
        const classes = [row.problems.length ? "blocked" : row.check === "same" ? "done" : "", "clickable"];
        if (state.current === pin.id) classes.push("current");
        return el(
          "tr",
          {
            class: classes.join(" ").trim(),
            "data-id": pin.id,
            tabindex: 0,
            onclick: (ev) => {
              if (!ev.target.closest("input, a, button, label")) showPin(pin.id);
            },
            onkeydown: (ev) => {
              if (ev.key === "Enter" && ev.target === ev.currentTarget) showPin(pin.id);
            },
          },
          el("td", { class: "c-sel" }, box),
          el(
            "td",
            {},
            el("b", {}, pin.name || "(이름 없음)"),
            " ",
            el("span", { class: "muted" }, `${pin.sido || ""} ${pin.sigungu || ""}`),
            el("br"),
            el("small", { class: "muted mono" }, pin.id),
            row.lists.length ? el("div", { class: "lists" }, row.lists.join(" · ")) : null,
          ),
          el("td", { class: "mono" }, `${pin.lat}, ${pin.lng}`),
          el("td", {}, statusCell(row)),
          el("td", {}, checks.length ? checks : el("span", { class: "muted" }, "없음")),
          el("td", { class: "links" }, links),
        );
      }),
    );
    updatePanel();
  }

  // ---------- 지도 대조 패널 ----------
  // 위: Esri 위성사진. ArcGIS 앱(Instant Apps 'Basic')을 틀(iframe)에 그대로 띄운다. 작업 지도의 점이 보인다.
  // 아래: 카카오 스카이뷰. kakao-sky.html이 카카오 지도 API로 우리 좌표의 점 하나만 표시한다.
  //   sandbox="allow-scripts" 틀이라 출처가 떨어져, 카카오 스크립트는 이 페이지의 저장 공간(토큰)을 읽을 수 없다.
  // 이 페이지에는 다른 서비스의 스크립트를 넣지 않고, 틀 안의 내용도 읽지 않는다.

  function setFrame(frameId, emptyId, url, emptyText) {
    const frame = $(frameId);
    if (url) {
      if (frame.dataset.url !== url) {
        frame.dataset.url = url;
        frame.src = url;
      }
      $(emptyId).hidden = true;
    } else {
      delete frame.dataset.url;
      frame.removeAttribute("src");
      $(emptyId).hidden = false;
      if (emptyText) $(emptyId).textContent = emptyText;
    }
  }

  function showPin(id) {
    const row = id && state.data ? state.data.rows.find((r) => r.pin.id === id) : null;
    state.current = row ? id : null;
    const pin = row && inKorea(row.pin.lat, row.pin.lng) ? row.pin : null;
    const webmap = state.data ? state.data.pinsDoc.webmap : null;
    const kakao = pin ? kakaoLink(pin.name || pin.id, pin.lat, pin.lng) : null;
    const sky = pin ? kakaoSkyLink(state.cfg.kakaoKey, pin.lat, pin.lng) : null;
    const esri = pin ? esriEmbedLink(webmap, pin.lat, pin.lng) : null;
    setFrame("kakao-frame", "kakao-empty", sky, "목록에서 줄을 누르면 여기에 카카오 스카이뷰가 열린다.");
    setFrame("esri-frame", "esri-empty", esri,
      pin ? "작업 지도 ID가 없어 위성사진을 띄울 수 없다. 'Map Viewer에서 열기'를 쓴다." : "목록에서 줄을 누르면 여기에 위성사진이 열린다.");
    $("kakao-newtab").hidden = !kakao;
    if (kakao) $("kakao-newtab").href = kakao;
    $("current-arcgis").hidden = !pin;
    if (pin) $("current-arcgis").href = mapViewerLink(webmap, pin.lat, pin.lng);
    for (const tr of document.querySelectorAll("#pins tbody tr")) tr.classList.toggle("current", tr.dataset.id === state.current);
    const tr = state.current && document.querySelector(`#pins tbody tr[data-id="${state.current}"]`);
    if (tr) tr.scrollIntoView({ block: "nearest" });
    updatePanel();
  }

  function updatePanel() {
    const row = state.current && state.data ? state.data.rows.find((r) => r.pin.id === state.current) : null;
    const index = row ? state.visible.indexOf(row) : -1;
    $("kakao-title").replaceChildren(
      row
        ? el("span", {}, el("b", {}, row.pin.name || row.pin.id), ` ${row.pin.sido || ""} ${row.pin.sigungu || ""} `,
            el("small", { class: "muted" }, index >= 0 ? `(${index + 1}/${state.visible.length})` : ""))
        : "지도 대조",
    );
    $("prev").disabled = !state.visible.length || index === 0;
    $("next").disabled = !state.visible.length || index === state.visible.length - 1;
    const box = $("current-select");
    box.disabled = !(row && row.confirmable);
    box.checked = Boolean(row && state.selected.has(row.pin.id));
  }

  function step(delta) {
    if (!state.visible.length) return;
    const row = state.current ? state.data.rows.find((r) => r.pin.id === state.current) : null;
    const index = row ? state.visible.indexOf(row) : -1;
    const next = index < 0 ? (delta > 0 ? 0 : state.visible.length - 1) : index + delta;
    if (next >= 0 && next < state.visible.length) showPin(state.visible[next].pin.id);
  }

  function renderProblems() {
    const problems = state.data.pinsDoc.problems || [];
    $("problems-panel").hidden = problems.length === 0;
    const webmap = state.data.pinsDoc.webmap;
    $("problems").replaceChildren(
      ...problems.map((p) => {
        const where = inKorea(p.lat, p.lng)
          ? [" ", el("a", { href: mapViewerLink(webmap, p.lat, p.lng), target: MAP_TAB }, "위성사진")]
          : [];
        const at = Number.isFinite(p.lat) ? ` (${p.lat}, ${p.lng})` : "";
        return el("li", {}, `${PROBLEM_NAMES[p.kind] || p.kind}: '${p.title || ""}'${at}`, where);
      }),
    );
  }

  function renderMissing() {
    const { data } = state;
    const pinned = new Set(data.rows.map((r) => r.pin.id));
    const noLocation = data.templesDoc.temples.filter((t) => !(t.admin && t.admin.location));
    const active = noLocation.filter((t) => !t.status || t.status.state === "active");
    const pilgrimage = noLocation.filter((t) => data.listsOf.has(t.id));
    const nameOf = (t) => {
      const s = t[t.source] || {};
      return `${s.name} (${s.sido} ${s.sigungu}, ${t.id})`;
    };
    const unpinned = pilgrimage.filter((t) => !pinned.has(t.id));
    const items = unpinned.map((t) =>
      el("li", {}, nameOf(t), el("span", { class: "muted" }, ` · ${data.listsOf.get(t.id).join(", ")}`)),
    );
    $("missing").replaceChildren(
      el("p", {}, `확정본에서 좌표가 없는 절: ${noLocation.length}곳 (그중 상태가 active인 절 ${active.length}곳). 좌표가 없는 절은 앱 지도에 나오지 않는다.`),
      data.listsOf.size
        ? el(
            "p",
            {},
            `그중 순례 사찰 ${pilgrimage.length}곳: 점이 위 목록에 있음 ${pilgrimage.length - unpinned.length}곳, ` +
              `작업 지도에 아직 점이 없음 ${unpinned.length}곳${unpinned.length ? ":" : ""}`,
          )
        : null,
      items.length ? el("ul", {}, items) : null,
    );
  }

  function updateSelection() {
    const n = state.selected.size;
    $("selected-count").textContent = n ? `${n}곳 고름` : "";
    $("confirm").disabled = state.busy || n === 0 || !state.data || state.data.blockers.length > 0;
  }

  // ---------- 확정 ----------

  function describe(row) {
    const { pin } = row;
    const how = row.check === "moved" ? `옮겨짐 ${row.movedMeters.toFixed(1)}m` : "새 좌표";
    return `${pin.id} ${pin.name} (${pin.sido} ${pin.sigungu}) ${pin.lat}, ${pin.lng} ${how}`;
  }

  function commitMessage(rows, data) {
    const first = rows[0].pin;
    const title = rows.length === 1 ? `좌표 확정: ${first.name} (${first.id})` : `좌표 확정: ${first.name} 외 ${rows.length - 1}곳`;
    const map = data.pinsDoc.webmap ? `, 작업 지도 ${data.pinsDoc.webmap}` : "";
    return [
      title,
      "",
      "관리자 웹에서 Esri 위성사진 위의 점을 확인하고 확정했다 (기획서 8.4).",
      `pinnedAt은 가져온 날 ${data.pinsDoc.importedAt}${map}.`,
      "",
      ...rows.map((r) => `- ${describe(r)}`),
    ].join("\n");
  }

  // 새 확정본 글자를 만든다. 고른 사찰의 admin.location 말고는 아무것도 바뀌지 않았는지 다시 확인한다.
  function buildConfirmed(data, rows) {
    const doc = JSON.parse(data.templesFile.text);
    const byId = new Map(doc.temples.map((t) => [t.id, t]));
    for (const { pin } of rows) {
      const record = byId.get(pin.id);
      record.admin.location = { lat: pin.lat, lng: pin.lng, basis: BASIS, pinnedAt: data.pinsDoc.importedAt };
    }
    const text = serialize(doc);

    const check = JSON.parse(text);
    const before = JSON.parse(data.templesFile.text);
    const beforeById = new Map(before.temples.map((t) => [t.id, t]));
    const checkById = new Map(check.temples.map((t) => [t.id, t]));
    for (const { pin } of rows) {
      const loc = checkById.get(pin.id).admin.location;
      if (loc.lat !== pin.lat || loc.lng !== pin.lng || loc.basis !== BASIS || loc.pinnedAt !== data.pinsDoc.importedAt)
        throw new Error(`${pin.id}의 admin.location이 기대와 다르다. 저장하지 않았다.`);
      checkById.get(pin.id).admin.location = beforeById.get(pin.id).admin.location;
    }
    if (serialize(check) !== data.templesFile.text)
      throw new Error("admin.location 말고 다른 값이 바뀌었다. 저장하지 않았다.");
    return text;
  }

  function askConfirm(rows) {
    const dialog = $("confirm-dialog");
    const { api, cfg } = state;
    $("confirm-text").textContent = `${rows.length}곳의 좌표를 확정본에 넣는다. pinnedAt은 가져온 날(${state.data.pinsDoc.importedAt})이다.`;
    $("confirm-list").replaceChildren(...rows.map((r) => el("li", {}, describe(r))));
    $("confirm-target").textContent = api.local
      ? `쓰는 곳: 이 컴퓨터의 ${PATHS.temples} (로컬 시험, 커밋은 하지 않는다)`
      : `쓰는 곳: ${api.label}의 ${cfg.branch} 브랜치 ${PATHS.temples} — 커밋이 하나 생긴다`;
    dialog.returnValue = "";
    return new Promise((resolve) => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
      dialog.showModal();
    });
  }

  async function onConfirm() {
    const data = state.data;
    const rows = data.rows.filter((r) => state.selected.has(r.pin.id) && r.confirmable);
    if (!rows.length) return;
    if (!(await askConfirm(rows))) return;
    state.busy = true;
    updateSelection();
    const result = $("result");
    result.hidden = false;
    result.className = "result";
    result.textContent = "저장하는 중…";
    try {
      const text = buildConfirmed(data, rows);
      const saved = await state.api.write(PATHS.temples, text, data.templesFile.sha, commitMessage(rows, data));
      state.selected.clear();
      state.busy = false;
      await reload();
      result.hidden = false;
      result.className = "result ok";
      const where = saved.commitUrl
        ? ["커밋 ", el("a", { href: saved.commitUrl, target: "_blank", rel: "noopener noreferrer" }, (saved.commitSha || "").slice(0, 7))]
        : [`${PATHS.temples}에 저장했다 (로컬 시험, 커밋 안 함)`];
      result.replaceChildren(`${rows.length}곳을 확정했다. `, ...where);
    } catch (e) {
      state.busy = false;
      result.className = "result error";
      if (e.status === 409) {
        state.selected.clear();
        await reload();
        result.hidden = false;
        result.className = "result error";
        result.textContent = "확정본이 그사이 바뀌어 저장하지 않았다. 다시 불러왔으니 상태를 다시 보고 확정한다.";
      } else {
        result.textContent = e.message;
      }
      updateSelection();
    }
  }

  // ---------- 시작 ----------

  function selectVisible(on) {
    if (!state.data) return;
    if (on) {
      const onlyOpen = $("only-open").checked;
      for (const r of state.data.rows) if (r.confirmable && (!onlyOpen || r.check !== "same")) state.selected.add(r.pin.id);
    } else {
      state.selected.clear();
    }
    renderRows();
    updateSelection();
  }

  $("signin-form").addEventListener("submit", onSignin);
  $("signin-form").addEventListener("change", updateModeFields);
  $("reload").addEventListener("click", reload);
  $("only-open").addEventListener("change", renderRows);
  $("select-all").addEventListener("click", () => selectVisible(true));
  $("select-none").addEventListener("click", () => selectVisible(false));
  $("confirm").addEventListener("click", onConfirm);
  $("prev").addEventListener("click", () => step(-1));
  $("next").addEventListener("click", () => step(1));
  $("current-select").addEventListener("change", (ev) => {
    if (state.current) toggleSelected(state.current, ev.target.checked);
  });
  showSignin(loadSettings());
})();
