/* MusicDock 前端：原生 JS，无构建步骤。所有用户数据都走 textContent，避免 XSS。 */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const ACTIVE_STATES = new Set(["queued", "resolving", "downloading", "tagging"]);
const SUGGESTIONS = ["晴天 周杰伦", "五月天 温柔", "久石让 summer", "lofi"];
const SOURCE_WEIGHT = {
  netease: 9,
  kuwo: 8,
  qq: 7,
  kugou: 7,
  audius: 5,
  ccmixter: 5,
  wikimedia: 5,
  jamendo: 4,
  fma: 4,
  internetarchive: 3,
  "5sing": 2,
};
const LOW_PRIORITY_WORDS = ["伴奏", "翻唱", "原唱", "cover", "karaoke", "ktv", "纯音乐"];

const state = {
  view: "search",
  // Windows 上「在文件夹中显示」打开的是资源管理器，文案跟着平台走
  isWindows: /windows/i.test(navigator.userAgent || ""),
  sources: [],
  enabled: new Set(),
  results: new Map(),
  order: [],
  selected: new Set(),
  quality: "lossless",
  search: {
    active: false,
    done: false,
    keyword: "",
    total: 0,
    expected: 0,
    status: {},
  },
  queue: { active: [], recent: [] },
  library: [],
  settings: null,
  net: null,
  playing: null,
  searchSource: null,
  libraryFilter: "",
  animatedRows: new Set(),
  lyrics: { lines: [], active: -1, token: 0 },
};

let blankTemplate = null;

/* ---------- 小工具 ---------- */

function icon(name, cls = "") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  if (cls) svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "style") node.setAttribute("style", value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "checked") node.checked = value;
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function normalizeMatch(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[\s\-_·.,，。!！?？()（）\[\]【】'"]+/g, "");
}

function sortResults() {
  const target = normalizeMatch(state.search.keyword);
  const tokens = state.search.keyword
    .split(/\s+/)
    .map(normalizeMatch)
    .filter(Boolean);
  const score = (track) => {
    const title = normalizeMatch(track.title);
    const haystack = title + normalizeMatch(track.artist_text);
    const matched = tokens.filter((token) => haystack.includes(token)).length;
    const titleHits = tokens.filter((token) => title.includes(token)).length;
    const exact = title === target ? 1 : 0;
    const penalty = LOW_PRIORITY_WORDS.some((word) => title.includes(word)) ? 1 : 0;
    return (
      (SOURCE_WEIGHT[track.source] || 3) * 100 +
      exact * 25 -
      penalty * 18 +
      (tokens.length && matched === tokens.length ? 10 : 0) +
      titleHits * 4 +
      matched * 2 +
      (track.lossless ? 3 : 0)
    );
  };
  state.order.sort((a, b) => {
    const left = state.results.get(a);
    const right = state.results.get(b);
    if (!left || !right) return 0;
    return score(right) - score(left);
  });
}

function fmtDuration(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}

function fmtBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(2)} GB`;
  if (value >= 1024 ** 2) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(0)} KB`;
  return `${value} B`;
}

function fmtSpeed(bytesPerSecond) {
  const value = Number(bytesPerSecond) || 0;
  if (value <= 0) return "";
  return `${(value / 1024 / 1024).toFixed(1)} MB/s`;
}

function sourceMeta(key) {
  return state.sources.find((item) => item.key === key) || {
    key,
    name: key,
    short: key,
    accent: "#8d9187",
  };
}

function safeColor(value) {
  return /^#[0-9a-f]{3,8}$/i.test(value || "") ? value : "#8d9187";
}

function toast(title, message = "", kind = "info", timeout = 4200) {
  const container = $("#toasts");
  const node = el(
    "div",
    { class: `toast ${kind === "error" ? "is-error" : kind === "success" ? "is-success" : ""}` },
    el("div", {}, el("strong", { text: title }), message ? el("p", { text: message }) : null)
  );
  container.prepend(node);
  while (container.children.length > 4) container.lastElementChild.remove();
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transform = "translateX(12px)";
    node.style.transition = "opacity 180ms ease, transform 180ms ease";
    setTimeout(() => node.remove(), 220);
  }, timeout);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : `请求失败（${response.status}）`;
    throw new Error(detail);
  }
  return payload;
}

/* ---------- 启动 ---------- */

async function init() {
  blankTemplate = $("#blankState").cloneNode(true);
  bindGlobalEvents();
  buildSuggestions();
  initAmbient();
  initPlaceholder();
  await Promise.all([loadSources(), loadSettings()]);
  connectEvents();
  routeFromHash();
  refreshLibraryStats();
  registerServiceWorker();
  const initialQuery = new URLSearchParams(location.search).get("q");
  if (initialQuery) {
    $("#searchInput").value = initialQuery;
    runSearch(initialQuery);
  }
}

function registerServiceWorker() {
  // 只在「装到桌面 / 手机 App」的形态下注册；桌面浏览器直接刷新时不要插手
  if (!("serviceWorker" in navigator)) return;
  if (!window.MusicDockNative && !window.matchMedia("(max-width: 820px)").matches) return;
  navigator.serviceWorker
    .register("/sw.js", { scope: "/" })
    .catch(() => {
      /* 注册失败不影响在线使用 */
    });
}

function bindGlobalEvents() {
  $$("[data-view]").forEach((node) => {
    node.addEventListener("click", (event) => {
      event.preventDefault();
      switchView(node.dataset.view);
    });
  });

  $("#searchForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const keyword = $("#searchInput").value.trim();
    if (!keyword) {
      $("#searchInput").focus();
      return;
    }
    runSearch(keyword);
  });

  $("#suggestions").addEventListener("click", (event) => {
    const button = event.target.closest("[data-q]");
    if (!button) return;
    $("#searchInput").value = button.dataset.q;
    runSearch(button.dataset.q);
  });

  $("#qualitySelect").addEventListener("change", (event) => {
    state.quality = event.target.value;
    localStorage.setItem("musicdock.quality", state.quality);
  });

  $("#sourceFilter").addEventListener("click", (event) => {
    const chip = event.target.closest("[data-source]");
    if (!chip) return;
    toggleSource(chip.dataset.source);
  });

  $("#results").addEventListener("click", (event) => {
    const suggestion = event.target.closest("[data-q]");
    if (suggestion) {
      $("#searchInput").value = suggestion.dataset.q;
      runSearch(suggestion.dataset.q);
      return;
    }
    const action = event.target.closest("[data-act]");
    if (action) {
      const row = action.closest("[data-uid]");
      const track = state.results.get(row?.dataset.uid);
      if (!track) return;
      if (action.dataset.act === "preview") playTrack(track);
      if (action.dataset.act === "download") enqueueTracks([track]);
    }
  });

  $("#results").addEventListener("change", (event) => {
    if (event.target.id === "selectAll") {
      const checked = event.target.checked;
      for (const track of visibleResults()) {
        if (checked) state.selected.add(track.uid);
        else state.selected.delete(track.uid);
      }
      renderResults();
      updateSelectionBar();
      return;
    }
    if (event.target.classList.contains("row-check")) {
      const row = event.target.closest("[data-uid]");
      if (!row) return;
      if (event.target.checked) state.selected.add(row.dataset.uid);
      else state.selected.delete(row.dataset.uid);
      row.classList.toggle("is-selected", event.target.checked);
      updateSelectionBar();
    }
  });

  $("#clearSelection").addEventListener("click", () => {
    state.selected.clear();
    renderResults();
    updateSelectionBar();
  });

  $("#downloadSelected").addEventListener("click", () => {
    const tracks = [...state.selected].map((uid) => state.results.get(uid)).filter(Boolean);
    if (!tracks.length) return;
    enqueueTracks(tracks);
    state.selected.clear();
    renderResults();
    updateSelectionBar();
  });

  $("#queueBtn").addEventListener("click", openQueue);
  $("#closeQueue").addEventListener("click", closeQueue);
  $("#overlay").addEventListener("click", closeQueue);
  $("#queueFolderBtn").addEventListener("click", openMusicFolder);
  $("#folderBtn").addEventListener("click", openMusicFolder);
  $("#libraryFolderBtn").addEventListener("click", openMusicFolder);
  $("#openFolderBtn").addEventListener("click", openMusicFolder);

  $("#libraryFilter").addEventListener("input", (event) => {
    state.libraryFilter = event.target.value.trim();
    renderLibrary();
  });

  $("#settingsForm").addEventListener("submit", saveSettings);
  $("#libraryList").addEventListener("click", handleLibraryAction);

  $("#playlistBtn").addEventListener("click", openPlaylistModal);
  $("#modalClose").addEventListener("click", closeModal);
  $("#modalLayer").addEventListener("click", (event) => {
    if (event.target.id === "modalLayer") closeModal();
  });

  $("#playerToggle").addEventListener("click", togglePlayback);
  $("#playerClose").addEventListener("click", closePlayer);
  $("#playerLyrics").addEventListener("click", toggleLyrics);
  initLyricsDrag();
  $("#playerSeek").addEventListener("input", (event) => {
    const duration = engine.duration;
    if (duration > 0) engine.seek((Number(event.target.value) / 1000) * duration);
  });

  // 迷你播放器：点封面区域展开全屏播放器，点右侧按钮切换播放
  $("#miniToggle").addEventListener("click", (event) => {
    event.stopPropagation();
    togglePlayback();
  });
  $("#miniExpand").addEventListener("click", openFullPlayer);
  $("#exportAllBtn").addEventListener("click", exportLibrary);

  const setPlayIcons = (playing) => {
    const name = playing ? "pause" : "play";
    $("#playerToggle").replaceChildren(icon(name));
    $("#playerToggle").setAttribute("aria-label", playing ? "暂停" : "播放");
    $("#miniToggle").replaceChildren(icon(name));
    $("#miniToggle").setAttribute("aria-label", playing ? "暂停" : "播放");
    document.body.classList.toggle("is-playing", playing);
  };

  engine.on("timeupdate", updatePlayerProgress);
  engine.on("loadedmetadata", updatePlayerProgress);
  engine.on("durationchange", updatePlayerProgress);
  engine.on("play", () => setPlayIcons(true));
  engine.on("playing", () => setPlayIcons(true));
  engine.on("pause", () => setPlayIcons(false));
  engine.on("ended", () => setPlayIcons(false));
  engine.on("error", () => {
    if (state.playing) toast("试听失败", "这个音源暂时取不到可播放地址，下载后仍可本地播放。", "error");
  });

  document.addEventListener("keydown", (event) => {
    const tag = document.activeElement?.tagName;
    const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    if (event.key === "/" && !typing) {
      event.preventDefault();
      switchView("search");
      $("#searchInput").focus();
    }
    if (event.key === "Escape") {
      if (!$("#modalLayer").hidden) closeModal();
      else if ($("#queueDrawer").classList.contains("is-open")) closeQueue();
      else if (!$("#player").hidden) closePlayer();
    }
    if (event.code === "Space" && !typing && state.playing) {
      event.preventDefault();
      togglePlayback();
    }
  });

  window.addEventListener("hashchange", routeFromHash);
}

function buildSuggestions() {
  const container = $("#suggestions");
  container.replaceChildren();
  for (const keyword of SUGGESTIONS) {
    container.append(el("button", { type: "button", dataset: { q: keyword }, text: keyword }));
  }
}

/* ---------- 数据加载 ---------- */

async function loadSources() {
  try {
    const payload = await api("/api/sources");
    state.sources = payload.sources;
    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem("musicdock.sources") || "null");
    } catch {
      saved = null;
    }
    const valid = new Set(state.sources.map((source) => source.key));
    const initial = Array.isArray(saved) ? saved.filter((key) => valid.has(key)) : null;
    // 新版本新增的音源（浏览器里从没见过）自动并入默认选择，用户自己关掉的保持关闭
    let known = null;
    try {
      known = JSON.parse(localStorage.getItem("musicdock.sources.known") || "null");
    } catch {
      known = null;
    }
    let merged = initial;
    if (initial && initial.length) {
      const seen = new Set(Array.isArray(known) ? known : initial);
      for (const source of state.sources) {
        if (!seen.has(source.key) && source.default_enabled && !merged.includes(source.key)) {
          merged = [...merged, source.key];
        }
      }
    }
    state.enabled = new Set(
      merged && merged.length ? merged : state.sources.filter((source) => source.default_enabled).map((source) => source.key)
    );
    localStorage.setItem("musicdock.sources.known", JSON.stringify(state.sources.map((source) => source.key)));
    if (merged && merged.length) localStorage.setItem("musicdock.sources", JSON.stringify(merged));
    if (!state.enabled.size) state.enabled.add(state.sources[0].key);
    renderSourceFilter();
    renderSourceBoard();
    renderSourceNotes();
  } catch (error) {
    toast("音源列表加载失败", error.message, "error");
  }
}

async function loadSettings() {
  try {
    const settings = await api("/api/settings");
    state.settings = settings;
    $("#saveDir").value = settings.save_dir;
    $("#concurrency").value = String(settings.concurrency);
    $("#mirrorToggle").checked = settings.mirror_enabled;
    const quality = localStorage.getItem("musicdock.quality");
    state.quality = quality || settings.quality_pref || "lossless";
    $("#qualitySelect").value = state.quality;
    $("#defaultQuality").value = settings.quality_pref || "lossless";
    $("#versionText").textContent = `v${settings.version}`;
  } catch (error) {
    toast("设置加载失败", error.message, "error");
  }
  loadEnvironment();
}

/* ---------- 运行环境与导出 ---------- */

async function loadEnvironment() {
  try {
    const info = await api("/api/net");
    state.net = info;
    $("#exportedCount").textContent = String(info.exported || 0);

    const rows = [
      ["平台", info.platform === "android" ? "Android App" : info.platform],
      ["监听", info.loopback_only ? "仅本机" : `${info.host}:${info.port}`],
      ["下载目录", info.save_dir || "--"],
      ["本机地址", (info.addresses || []).join(" / ") || "没有局域网地址"],
    ];
    const list = $("#envList");
    list.replaceChildren();
    for (const [label, value] of rows) {
      list.append(el("dt", { text: label }), el("dd", { text: value }));
    }
    // 桌面端没有 MediaStore，导出按钮留着但要说清为什么点了没反应
    $("#exportAllBtn").disabled = info.platform !== "android";
    $("#exportHint").textContent = info.platform === "android"
      ? "导出会复制到系统音乐库；卸载 App 时这些副本也会一起清掉。"
      : "当前是桌面浏览器，导出到系统曲库只在 Android App 里可用。";
  } catch (error) {
    $("#exportHint").textContent = `环境信息读取失败：${error.message}`;
  }
}

async function exportLibrary() {
  const button = $("#exportAllBtn");
  button.disabled = true;
  button.classList.add("is-busy");
  try {
    const payload = await api("/api/library/export-all", { method: "POST", body: "{}" });
    $("#exportedCount").textContent = String(payload.total || 0);
    if (payload.failed?.length) {
      toast(
        "部分曲目没导出",
        `${payload.exported} 首已写入，${payload.failed.length} 首失败：${payload.failed[0].error}`,
        "error"
      );
    } else {
      toast("导出完成", `${payload.exported} 首已写入系统音乐库。`, "success");
    }
  } catch (error) {
    toast("导出失败", error.message, "error");
  } finally {
    button.disabled = false;
    button.classList.remove("is-busy");
  }
}

async function refreshLibraryStats() {
  try {
    const payload = await api("/api/library?limit=1");
    const stats = payload.stats || { count: 0, size: 0 };
    $("#libraryStats").textContent = stats.count
      ? `${stats.count} 首 · ${fmtBytes(stats.size)}${state.settings ? ` · ${state.settings.save_dir}` : ""}`
      : "还没有下载记录。";
  } catch {
    /* 统计失败不打扰 */
  }
}

/* ---------- 音源状态 ---------- */

function renderSourceFilter() {
  const container = $("#sourceFilter");
  container.replaceChildren();
  for (const source of state.sources) {
    const on = state.enabled.has(source.key);
    const chip = el(
      "button",
      {
        type: "button",
        class: `chip ${on ? "is-on" : "is-off"}`,
        dataset: { source: source.key },
        title: source.note,
        "aria-pressed": on ? "true" : "false",
      },
      el("span", { class: "dot", style: `--c:${safeColor(source.accent)}` }),
      source.short
    );
    container.append(chip);
  }
}

function renderSourceBoard() {
  const board = $("#sourceBoard");
  board.replaceChildren();
  for (const source of state.sources) {
    const status = state.search.status[source.key] || {};
    let uiState = "idle";
    let label = "待命";
    if (!state.enabled.has(source.key)) {
      uiState = "off";
      label = "关闭";
    } else if (state.search.active && !status.done) {
      uiState = status.error ? "error" : "busy";
      label = status.error ? "失败" : "搜索中";
    } else if (status.done) {
      uiState = status.error ? "error" : "ok";
      label = status.error ? "失败" : `${status.count ?? 0} 首`;
    }
    board.append(
      el(
        "li",
        { dataset: { state: uiState }, title: status.error || source.note || "" },
        el("span", { class: "dot" }),
        el("span", { class: "b-name", text: source.name }),
        el("span", { class: "b-state", text: label })
      )
    );
  }
  const enabled = state.sources.filter((source) => state.enabled.has(source.key));
  if (state.search.active) {
    const done = enabled.filter((source) => state.search.status[source.key]?.done).length;
    $("#sourceSummary").textContent = `${done}/${enabled.length} 已返回`;
  } else if (state.search.done) {
    $("#sourceSummary").textContent = `${state.search.total} 首`;
  } else {
    $("#sourceSummary").textContent = `${enabled.length} / ${state.sources.length} 启用`;
  }
}

function renderSourceNotes() {
  const list = $("#sourceNotes");
  list.replaceChildren();
  for (const source of state.sources) {
    list.append(
      el(
        "li",
        {},
        el("span", { class: "dot", style: `--c:${safeColor(source.accent)}` }),
        el("span", { class: "name", text: source.name }),
        el("span", { text: source.note || (source.supports_lossless ? "支持无损" : "公开音源") })
      )
    );
  }
}

function toggleSource(key) {
  if (state.enabled.has(key)) {
    if (state.enabled.size === 1) {
      toast("至少保留一个音源", "全部关掉就搜不了歌了。", "error");
      return;
    }
    state.enabled.delete(key);
  } else {
    state.enabled.add(key);
  }
  localStorage.setItem("musicdock.sources", JSON.stringify([...state.enabled]));
  renderSourceFilter();
  renderSourceBoard();
}

/* ---------- 搜索 ---------- */

function visibleResults() {
  return state.order.map((uid) => state.results.get(uid)).filter(Boolean);
}

function runSearch(keyword) {
  state.searchSource?.close();
  document.body.classList.add("has-search");
  const url = new URL(location.href);
  url.searchParams.set("q", keyword);
  history.replaceState(null, "", url);
  state.search = {
    active: true,
    done: false,
    keyword,
    total: 0,
    expected: state.enabled.size,
    status: {},
  };
  state.results.clear();
  state.order = [];
  state.selected.clear();
  state.animatedRows.clear();
  updateSelectionBar();
  document.body.classList.add("is-searching");
  ambientPulse();
  $("#searchBtn").disabled = true;
  $("#searchBtn").textContent = "搜索中";
  renderSourceBoard();
  renderResults();
  updateSearchMeta();

  const keys = [...state.enabled].join(",");
  const source = new EventSource(
    `/api/search/stream?q=${encodeURIComponent(keyword)}&sources=${encodeURIComponent(keys)}&limit=12`
  );
  state.searchSource = source;
  let received = false;

  source.onmessage = (event) => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    if (payload.type === "start") {
      for (const item of payload.sources) {
        state.search.status[item.key] = { done: false, count: 0, error: null };
      }
      renderSourceBoard();
      return;
    }
    if (payload.type === "result") {
      received = true;
      state.search.status[payload.source] = {
        done: true,
        count: payload.count,
        error: payload.error,
        ms: payload.ms,
      };
      if (payload.tracks?.length) {
        for (const track of payload.tracks) {
          if (!state.results.has(track.uid)) {
            state.results.set(track.uid, track);
            state.order.push(track.uid);
          }
        }
      }
      state.search.total = state.order.length;
      sortResults();
      renderSourceBoard();
      renderResults();
      updateSearchMeta();
      return;
    }
    if (payload.type === "done") {
      finishSearch();
      return;
    }
    if (payload.type === "error") {
      finishSearch(payload.message);
    }
  };

  source.onerror = () => {
    if (!state.search.active) return;
    source.close();
    if (!received) fallbackSearch(keyword);
    else finishSearch("连接中断，已收到部分结果");
  };
}

async function fallbackSearch(keyword) {
  try {
    const keys = [...state.enabled].join(",");
    const payload = await api(
      `/api/search?q=${encodeURIComponent(keyword)}&sources=${encodeURIComponent(keys)}&limit=12`
    );
    for (const [key, result] of Object.entries(payload.results)) {
      state.search.status[key] = { done: true, count: result.count, error: result.error, ms: result.ms };
      for (const track of result.tracks) {
        if (!state.results.has(track.uid)) {
          state.results.set(track.uid, track);
          state.order.push(track.uid);
        }
      }
    }
    state.search.total = state.order.length;
    sortResults();
    finishSearch();
  } catch (error) {
    finishSearch(error.message);
  }
}

function finishSearch(message = "") {
  state.search.active = false;
  state.search.done = true;
  state.searchSource?.close();
  state.searchSource = null;
  document.body.classList.remove("is-searching");
  $("#searchBtn").disabled = false;
  $("#searchBtn").textContent = "搜索";
  renderSourceBoard();
  renderResults();
  updateSearchMeta(message);
  if (!state.order.length) {
    toast("没有找到结果", "换个关键词，或者少开几个音源再试。", "error");
  }
}

function updateSearchMeta(message = "") {
  const meta = $("#searchMeta");
  meta.replaceChildren();
  const enabledCount = state.enabled.size;
  if (state.search.active) {
    meta.append(el("span", { class: "spinner" }));
    const done = Object.values(state.search.status).filter((item) => item.done).length;
    meta.append(
      el("span", { class: "meta-strong", text: `正在搜索「${state.search.keyword}」` }),
      el("span", { text: `已收到 ${state.search.total} 首 · ${done}/${enabledCount} 个音源返回` })
    );
    return;
  }
  if (state.search.done) {
    const failed = Object.entries(state.search.status).filter(([, value]) => value.error);
    meta.append(
      el("span", { class: "meta-strong", text: `「${state.search.keyword}」` }),
      el("span", { text: `${state.search.total} 首` })
    );
    if (failed.length) {
      meta.append(
        el("span", {
          text: `${failed.length} 个音源失败`,
          title: failed.map(([key, value]) => `${sourceMeta(key).name}: ${value.error}`).join("\n"),
        })
      );
    }
    if (message) meta.append(el("span", { text: message }));
  }
}

/* ---------- 结果渲染 ---------- */

function renderResults() {
  const container = $("#results");
  container.replaceChildren();
  container.classList.toggle(
    "is-empty",
    !state.order.length && !state.search.active && !state.search.done
  );

  if (state.search.active && !state.order.length) {
    for (let i = 0; i < 5; i += 1) container.append(skeletonRow(i));
    return;
  }

  if (!state.order.length) {
    if (state.search.done) {
      container.append(emptyResults());
    } else {
      container.append(blankTemplate.cloneNode(true));
    }
    return;
  }

  container.append(resultHead());
  const fragment = document.createDocumentFragment();
  visibleResults().forEach((track, index) => fragment.append(trackRow(track, index)));
  container.append(fragment);
}

function resultHead() {
  const allSelected = visibleResults().every((track) => state.selected.has(track.uid));
  return el(
    "div",
    { class: "result-head" },
    el(
      "label",
      { class: "check" },
      el("input", {
        type: "checkbox",
        id: "selectAll",
        checked: allSelected,
        "aria-label": "全选当前结果",
      })
    ),
    el("span", { text: "歌曲" }),
    el("span", { text: "专辑" }),
    el("span", { text: "时长" }),
    el("span", { text: "音质" }),
    el("span", { text: "音源" }),
    el("span", { text: "操作", style: "text-align:right" })
  );
}

function trackRow(track, index = 0) {
  const meta = sourceMeta(track.source);
  const selected = state.selected.has(track.uid);
  const playing = state.playing?.uid === track.uid;
  const isNew = !state.animatedRows.has(track.uid);
  if (isNew) state.animatedRows.add(track.uid);
  const row = el("div", {
    class: `track-row${selected ? " is-selected" : ""}${playing ? " is-playing" : ""}${isNew ? " row-enter" : ""}`,
    dataset: { uid: track.uid },
    style: `--i:${Math.min(index, 12)}`,
  });

  row.append(
    el(
      "label",
      { class: "check" },
      el("input", {
        type: "checkbox",
        class: "row-check",
        checked: selected,
        "aria-label": `选择 ${track.title}`,
      })
    ),
    el(
      "div",
      { class: "track-main" },
      coverNode(track, "cover"),
      el(
        "div",
        { class: "track-text" },
        el("span", { class: "t-title", text: track.title, title: track.title }),
        el("span", { class: "t-artist", text: track.artist_text, title: track.artist_text })
      )
    ),
    el("div", { class: "t-album", text: track.album || "—", title: track.album || "" }),
    el("div", { class: "t-duration", text: track.duration ? fmtDuration(track.duration) : "—" }),
    el(
      "div",
      { class: "col-quality" },
      el("span", {
        class: `badge q-${track.max_quality}`,
        text: track.max_quality === "flac" ? "无损" : track.max_quality_label,
      })
    ),
    el(
      "div",
      { class: "col-source" },
      el(
        "span",
        { class: "source-pill" },
        el("span", { class: "dot", style: `--c:${safeColor(meta.accent)}` }),
        meta.short
      )
    ),
    el(
      "div",
      { class: "row-actions" },
      el(
        "button",
        {
          type: "button",
          class: "row-btn",
          dataset: { act: "preview" },
          title: "试听",
          "aria-label": `试听 ${track.title}`,
        },
        icon("play")
      ),
      el(
        "button",
        {
          type: "button",
          class: "row-btn is-accent",
          dataset: { act: "download" },
          title: "下载",
          "aria-label": `下载 ${track.title}`,
        },
        icon("download")
      )
    )
  );
  return row;
}

function skeletonRow(index) {
  return el(
    "div",
    { class: "skeleton-row" },
    el("span"),
    el(
      "div",
      { class: "track-main" },
      el("span", { class: "sk sk-cover" }),
      el("div", { style: "flex:1" }, el("div", { class: "sk sk-title" }), el("div", { class: "sk sk-sub" }))
    ),
    el("span", { class: "sk sk-album" }),
    el("span", { class: "sk sk-duration" }),
    el("span", { class: "sk sk-quality" }),
    el("span", { class: "sk sk-source" }),
    el("span")
  );
}

function emptyResults() {
  return el(
    "div",
    { class: "blank-state" },
    el(
      "div",
      { class: "blank-art", "aria-hidden": "true" },
      ...[28, 54, 42, 72, 46, 62, 34, 58, 40, 68, 44, 60].map((height) =>
        el("span", { style: `--h:${height}%` })
      )
    ),
    el("h2", { text: "没有找到" }),
    el("p", { text: "换个关键词试试，或者打开更多音源。" }),
    el(
      "div",
      { class: "suggestions" },
      ...SUGGESTIONS.slice(0, 3).map((keyword) =>
        el("button", { type: "button", dataset: { q: keyword }, text: keyword })
      )
    )
  );
}

function coverNode(track, className) {
  if (track.cover_url && /^https?:\/\//i.test(track.cover_url)) {
    const image = el("img", {
      class: className,
      src: track.cover_url,
      alt: "",
      loading: "lazy",
      referrerpolicy: "no-referrer",
    });
    image.addEventListener("error", () => {
      image.replaceWith(fallbackCover(className));
    }, { once: true });
    return image;
  }
  return fallbackCover(className);
}

function fallbackCover(className) {
  return el("div", { class: `${className} cover-fallback` }, icon("music"));
}

function updateSelectionBar() {
  const bar = $("#selectionBar");
  const count = state.selected.size;
  bar.hidden = count === 0;
  $("#selectionCount").textContent = String(count);
}

/* ---------- 下载 ---------- */

async function enqueueTracks(tracks) {
  if (!tracks.length) return;
  try {
    const payload = await api("/api/downloads", {
      method: "POST",
      body: JSON.stringify({
        items: tracks.map((track) => ({ uid: track.uid })),
        quality: state.quality,
      }),
    });
    toast(
      `已加入队列`,
      `${payload.count} 首 · ${state.quality === "lossless" ? "无损优先" : state.quality === "standard" ? "标准音质" : "最高音质"}`,
      "success"
    );
    ambientPulse();
    openQueue();
  } catch (error) {
    toast("加入队列失败", error.message, "error");
  }
}

function connectEvents() {
  const events = new EventSource("/api/events");
  events.onmessage = (event) => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    if (payload.type === "snapshot") {
      state.queue = payload.data;
      renderQueue();
      return;
    }
    if (payload.type === "job") {
      applyJob(payload.job);
      return;
    }
    if (payload.type === "library") {
      refreshLibraryStats();
      if (state.view === "library") loadLibrary();
    }
  };
}

function applyJob(job) {
  const wasDone = state.queue.recent.some((item) => item.id === job.id && item.status === job.status);
  state.queue.active = state.queue.active.filter((item) => item.id !== job.id);
  state.queue.recent = state.queue.recent.filter((item) => item.id !== job.id);
  if (ACTIVE_STATES.has(job.status)) {
    state.queue.active.unshift(job);
  } else {
    state.queue.recent.unshift(job);
    state.queue.recent = state.queue.recent.slice(0, 30);
    if (!wasDone && job.status === "done") {
      toast("下载完成", job.note || `${job.track.title} · ${job.quality_label}`, "success", 5200);
      refreshLibraryStats();
      if (state.view === "library") loadLibrary();
    }
    if (!wasDone && job.status === "failed") {
      toast("下载失败", `${job.track.title}：${job.error}`, "error", 6200);
    }
  }
  renderQueue();
}

function renderQueue() {
  const activeContainer = $("#queueActive");
  const recentContainer = $("#queueRecent");
  activeContainer.replaceChildren();
  recentContainer.replaceChildren();
  const activeCount = state.queue.active.length;
  $("#queueCount").hidden = activeCount === 0;
  $("#queueCount").textContent = String(activeCount);
  $("#queueSummary").textContent = activeCount
    ? `${activeCount} 个任务进行中`
    : state.queue.recent.length
      ? "队列空闲"
      : "还没有任务";

  if (!activeCount) {
    activeContainer.append(el("p", { class: "queue-empty", text: "队列空闲。搜索后点下载即可。" }));
  } else {
    for (const job of state.queue.active) activeContainer.append(queueItem(job, true));
  }

  if (!state.queue.recent.length) {
    recentContainer.append(el("p", { class: "queue-empty", text: "还没有完成的任务。" }));
  } else {
    for (const job of state.queue.recent.slice(0, 8)) recentContainer.append(queueItem(job, false));
  }
}

function queueItem(job, active) {
  const percent = Math.max(0, Math.min(100, Number(job.percent) || 0));
  const subtitle = active
    ? job.status === "downloading"
      ? `${fmtBytes(job.bytes_done)} / ${fmtBytes(job.bytes_total)} · ${fmtSpeed(job.speed) || "连接中"}`
      : job.status_text
    : job.status === "done"
      ? `${job.quality_label || ""} · ${fmtBytes(job.bytes_done)}`
      : job.error || job.status_text;

  const item = el(
    "div",
    { class: "queue-item" },
    coverNode(job.track, "cover"),
    el(
      "div",
      { style: "min-width:0" },
      el("div", { class: "q-title", text: job.track.title, title: job.track.title }),
      el("div", { class: "q-sub", text: `${job.track.artist_text} · ${subtitle}` }),
      active
        ? el(
            "div",
            {},
            el("div", { class: "q-progress" }, el("span", { style: `width:${percent}%` })),
            el(
              "div",
              { class: "q-meta" },
              el("span", { text: job.status === "downloading" ? `${percent.toFixed(1)}%` : job.status_text }),
              el("span", { text: job.note || job.quality_label || "" })
            )
          )
        : null
    ),
    active
      ? el(
          "button",
          {
            type: "button",
            class: "icon-btn q-cancel",
            title: "取消",
            "aria-label": "取消下载",
            onclick: () => cancelJob(job.id),
          },
          icon("close")
        )
      : el("span", { title: job.path || "", style: "align-self:center;color:var(--faint);font-size:10px;text-align:right" }, job.status === "done" ? "完成" : "失败")
  );
  return item;
}

async function cancelJob(jobId) {
  try {
    await api(`/api/downloads/${jobId}`, { method: "DELETE" });
  } catch (error) {
    toast("取消失败", error.message, "error");
  }
}

function openQueue() {
  $("#queueDrawer").classList.add("is-open");
  $("#queueDrawer").setAttribute("aria-hidden", "false");
  $("#overlay").hidden = false;
  document.body.classList.add("drawer-open");
  renderQueue();
}

function closeQueue() {
  $("#queueDrawer").classList.remove("is-open");
  $("#queueDrawer").setAttribute("aria-hidden", "true");
  $("#overlay").hidden = true;
  document.body.classList.remove("drawer-open");
}

async function openMusicFolder() {
  try {
    await api("/api/open-folder", { method: "POST", body: "{}" });
  } catch (error) {
    toast("无法打开目录", error.message, "error");
  }
}

/* ---------- 曲库 ---------- */

async function loadLibrary() {
  const container = $("#libraryList");
  if (!state.library.length) {
    container.replaceChildren(
      ...Array.from({ length: 4 }, () => skeletonRow(0))
    );
  }
  try {
    const payload = await api("/api/library?limit=500");
    state.library = payload.items;
    const stats = payload.stats || { count: 0, size: 0 };
    $("#libraryStats").textContent = stats.count
      ? `${stats.count} 首 · ${fmtBytes(stats.size)}${state.settings ? ` · ${state.settings.save_dir}` : ""}`
      : "还没有下载记录。";
    renderLibrary();
  } catch (error) {
    container.replaceChildren(el("p", { class: "queue-empty", text: `曲库加载失败：${error.message}` }));
  }
}

function renderLibrary() {
  const container = $("#libraryList");
  container.replaceChildren();
  const keyword = state.libraryFilter.toLowerCase();
  const items = state.library.filter((item) => {
    if (!keyword) return true;
    return `${item.title} ${item.artist_text} ${item.album || ""}`.toLowerCase().includes(keyword);
  });

  if (!items.length) {
    container.append(
      el(
        "div",
        { class: "library-empty" },
        el("h2", { text: state.library.length ? "没有匹配的曲目" : "曲库还是空的" }),
        el("p", {
          text: state.library.length ? "换个筛选词试试。" : "去搜索页找一首歌，下载后会出现在这里。",
        }),
        state.library.length
          ? null
          : el(
              "button",
              { class: "btn btn-primary", type: "button", onclick: () => switchView("search") },
              "去搜索"
            )
      )
    );
    return;
  }

  container.append(
    el(
      "div",
      { class: "lib-head" },
      el("span", { text: "歌曲" }),
      el("span", { text: "音质" }),
      el("span", { text: "音源" }),
      el("span", { text: "大小" }),
      el("span", { text: "下载时间" }),
      el("span", { text: "操作", style: "text-align:right" })
    )
  );

  for (const item of items) {
    const meta = sourceMeta(item.source);
    const row = el("div", { class: "lib-row", dataset: { id: String(item.id) } });
    row.append(
      el(
        "div",
        { class: "track-main" },
        coverNode({ cover_url: item.cover_url }, "cover"),
        el(
          "div",
          { class: "track-text" },
          el("span", { class: "t-title", text: item.title, title: item.title }),
          el(
            "span",
            { class: "t-artist" },
            item.artist_text,
            item.exists === false ? el("span", { class: "lib-missing", text: " · 文件已丢失" }) : null
          )
        )
      ),
      el(
        "div",
        {},
        el("span", {
          class: `badge q-${item.quality || "unknown"}`,
          text: item.quality === "flac" ? "无损" : item.quality === "320k" ? "320K" : item.quality === "128k" ? "128K" : "未知",
        })
      ),
      el(
        "div",
        { class: "lib-source" },
        el(
          "span",
          { class: "source-pill" },
          el("span", { class: "dot", style: `--c:${safeColor(meta.accent)}` }),
          meta.short
        )
      ),
      el("div", { class: "lib-size", text: fmtBytes(item.size) }),
      el("div", { class: "lib-date", text: (item.created_at || "").replace("T", " ").slice(0, 16) }),
      el(
        "div",
        { class: "row-actions" },
        el(
          "button",
          { type: "button", class: "row-btn", dataset: { lib: "play", id: String(item.id) }, title: "播放", "aria-label": "播放" },
          icon("play")
        ),
        el(
          "button",
          { type: "button", class: "row-btn", dataset: { lib: "cover", id: String(item.id) }, title: "下载专辑封面", "aria-label": "下载专辑封面" },
          icon("download")
        ),
        // 手机上「在文件夹中显示」没有对应操作，直接不渲染，别给一个点了报错的按钮
        isMobileLayout()
          ? null
          : el(
              "button",
              { type: "button", class: "row-btn", dataset: { lib: "reveal", id: String(item.id) }, title: state.isWindows ? "在资源管理器中显示" : "在 Finder 中显示", "aria-label": "在文件夹中显示" },
              icon("folder")
            ),
        // 导出到系统曲库只在 Android 有意义；已导出的显示成勾，点一下不会重复写
        state.net?.platform === "android"
          ? el(
              "button",
              {
                type: "button",
                class: `row-btn ${item.exported ? "is-on" : ""}`,
                dataset: { lib: "export", id: String(item.id) },
                title: item.exported ? "已导出到系统曲库" : "导出到系统曲库",
                "aria-label": "导出到系统曲库",
              },
              icon(item.exported ? "check" : "export")
            )
          : null,
        el(
          "button",
          { type: "button", class: "row-btn", dataset: { lib: "delete", id: String(item.id) }, title: "删除", "aria-label": "删除" },
          icon("trash")
        )
      )
    );
    container.append(row);
  }
}

function coverFilename(header, fallback) {
  if (!header) return fallback;
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      return fallback;
    }
  }
  const plain = header.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
}

async function handleLibraryAction(event) {
  const button = event.target.closest("[data-lib]");
  if (!button) return;
  const id = Number(button.dataset.id);
  const item = state.library.find((entry) => entry.id === id);
  if (!item) return;
  if (button.dataset.lib === "play") {
    playLibraryItem(item);
    return;
  }
  if (button.dataset.lib === "cover") {
    try {
      const response = await fetch(`/api/library/${id}/cover`);
      if (!response.ok) {
        let detail = "这首没有可用封面";
        try {
          detail = (await response.json()).detail || detail;
        } catch {}
        throw new Error(detail);
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = coverFilename(
        response.headers.get("Content-Disposition"),
        `${item.artist_text} - ${item.title}.jpg`
      );
      document.body.append(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
      toast("封面已保存", item.title, "success");
    } catch (error) {
      toast("没有取到封面", error.message, "error");
    }
    return;
  }
  if (button.dataset.lib === "reveal") {
    try {
      await api(`/api/library/${id}/reveal`, { method: "POST", body: "{}" });
    } catch (error) {
      toast("无法定位文件", error.message, "error");
    }
    return;
  }
  if (button.dataset.lib === "export") {
    if (item.exported) {
      toast("已经导出过了", "这首歌在系统曲库里已经有一份。", "info");
      return;
    }
    button.disabled = true;
    try {
      const payload = await api(`/api/library/${id}/export`, { method: "POST", body: "{}" });
      Object.assign(item, payload.item || {});
      $("#exportedCount").textContent = String(payload.exported ?? "");
      renderLibrary();
      toast("已导出", `${item.title} 已写入系统音乐库。`, "success");
    } catch (error) {
      toast("导出失败", error.message, "error");
    } finally {
      button.disabled = false;
    }
    return;
  }
  if (button.dataset.lib === "delete") {
    const ok = await confirmDialog(
      "删除这首？",
      `会同时删除本地文件「${item.title}」。这个操作不能撤销。`
    );
    if (!ok) return;
    // Windows 上正在播放的文件被播放器占着，直接删会失败；
    // 先关掉播放器把文件句柄放掉，等一小会儿再发删除请求。
    if (state.playing && state.playing.kind === "library" && state.playing.id === id) {
      closePlayer();
      await new Promise((resolve) => setTimeout(resolve, 150));
    }
    try {
      await api(`/api/library/${id}?delete_file=true`, { method: "DELETE" });
      state.library = state.library.filter((entry) => entry.id !== id);
      renderLibrary();
      refreshLibraryStats();
      toast("已删除", item.title, "success");
    } catch (error) {
      toast("删除失败", error.message, "error");
    }
  }
}

/* ---------- 歌词（顶部单行，可拖动） ---------- */

const LRC_TIME = /\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]/g;
const LYRICS_POS_KEY = "musicdock.lyrics.pos";

function parseLrc(text) {
  const lines = [];
  for (const raw of String(text || "").split(/\r?\n/)) {
    const stamps = [...raw.matchAll(LRC_TIME)];
    const content = raw.replace(/\[[^\]]*\]/g, "").trim();
    if (!stamps.length || !content) continue;
    for (const match of stamps) {
      const fraction = match[3] ? Number(`0.${match[3].padEnd(3, "0")}`) : 0;
      lines.push({
        time: Number(match[1]) * 60 + Number(match[2]) + fraction,
        text: content,
      });
    }
  }
  return lines.sort((a, b) => a.time - b.time);
}

function setLyricText(text) {
  $("#lyricsText").textContent = text;
}

function resetLyrics() {
  state.lyrics.lines = [];
  state.lyrics.active = -1;
  state.lyrics.token += 1;
  if (!$("#lyricsFloat").hidden) setLyricText("正在加载歌词…");
}

async function loadLyrics() {
  const playing = state.playing;
  if (!playing) return;
  const token = ++state.lyrics.token;
  state.lyrics.lines = [];
  state.lyrics.active = -1;
  if (!$("#lyricsFloat").hidden) setLyricText("正在加载歌词…");
  const url =
    playing.kind === "library"
      ? `/api/library/${playing.id}/lyrics`
      : `/api/lyrics/${encodeURIComponent(playing.uid)}`;
  try {
    const payload = await api(url);
    if (token !== state.lyrics.token) return;
    const lines = parseLrc(payload?.lrc);
    state.lyrics.lines = lines;
    if (!lines.length) {
      setLyricText("这首暂时没有歌词");
      return;
    }
    syncLyrics(engine.currentTime || 0, true);
  } catch {
    if (token !== state.lyrics.token) return;
    setLyricText("歌词加载失败");
  }
}

function syncLyrics(current = 0, force = false) {
  const lines = state.lyrics.lines;
  if (!lines.length) return;
  let index = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].time <= current + 0.12) index = i;
    else break;
  }
  if (index === state.lyrics.active && !force) return;
  state.lyrics.active = index;
  if (index >= 0) setLyricText(lines[index].text);
}

function toggleLyrics() {
  const node = $("#lyricsFloat");
  const open = node.hidden;
  node.hidden = !open;
  $("#playerLyrics").classList.toggle("is-on", open);
  if (!open) return;
  if (!state.lyrics.lines.length) loadLyrics();
  else syncLyrics(engine.currentTime || 0, true);
}

function clampLyricsPosition() {
  const node = $("#lyricsFloat");
  if (node.hidden || !node.style.left) return;
  const left = Math.min(
    Math.max(0, parseFloat(node.style.left) || 0),
    Math.max(0, window.innerWidth - node.offsetWidth)
  );
  const top = Math.min(
    Math.max(0, parseFloat(node.style.top) || 0),
    Math.max(0, window.innerHeight - node.offsetHeight)
  );
  node.style.left = `${left}px`;
  node.style.top = `${top}px`;
}

function initLyricsDrag() {
  const node = $("#lyricsFloat");
  try {
    const saved = JSON.parse(localStorage.getItem(LYRICS_POS_KEY) || "null");
    if (saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)) {
      node.style.transform = "none";
      node.style.left = `${saved.left}px`;
      node.style.top = `${saved.top}px`;
      clampLyricsPosition();
    }
  } catch {
    /* 位置记录坏了就用默认的顶部居中 */
  }

  let dragging = false;
  let startX = 0;
  let startY = 0;
  let originLeft = 0;
  let originTop = 0;

  node.addEventListener("pointerdown", (event) => {
    if (event.button !== undefined && event.button !== 0) return;
    const rect = node.getBoundingClientRect();
    dragging = true;
    node.classList.add("is-dragging");
    node.style.transform = "none";
    node.style.left = `${rect.left}px`;
    node.style.top = `${rect.top}px`;
    originLeft = rect.left;
    originTop = rect.top;
    startX = event.clientX;
    startY = event.clientY;
    try {
      node.setPointerCapture(event.pointerId);
    } catch {
      /* 某些浏览器拿不到指针捕获，不影响拖动 */
    }
    event.preventDefault();
  });

  node.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    const left = Math.min(
      Math.max(0, originLeft + event.clientX - startX),
      Math.max(0, window.innerWidth - node.offsetWidth)
    );
    const top = Math.min(
      Math.max(0, originTop + event.clientY - startY),
      Math.max(0, window.innerHeight - node.offsetHeight)
    );
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
  });

  const finish = (event) => {
    if (!dragging) return;
    dragging = false;
    node.classList.remove("is-dragging");
    try {
      node.releasePointerCapture(event.pointerId);
    } catch {
      /* 指针已经释放 */
    }
    localStorage.setItem(
      LYRICS_POS_KEY,
      JSON.stringify({
        left: Math.round(parseFloat(node.style.left) || 0),
        top: Math.round(parseFloat(node.style.top) || 0),
      })
    );
  };
  node.addEventListener("pointerup", finish);
  node.addEventListener("pointercancel", finish);
  window.addEventListener("resize", clampLyricsPosition);
}

/* ---------- 音频引擎 ----------
 *
 * 桌面端用 <audio>，Android 壳里换成原生播放器（ExoPlayer）。两边实现同一组
 * 方法，上层的播放器 UI、歌词同步、进度条都不用关心底层是谁在响。
 *
 * 为什么手机端不能继续用 <audio>：WebView 一退到后台就被系统节流，锁屏控制
 * 和通知栏也做不出来。原生播放器由前台服务托管，熄屏、切后台都能继续放。
 */

function createHtmlAudioEngine(node) {
  return {
    kind: "html",
    async load(url) {
      node.src = url;
      node.load();
    },
    async play() {
      await node.play();
    },
    pause() {
      node.pause();
    },
    seek(seconds) {
      if (Number.isFinite(seconds)) node.currentTime = Math.max(0, seconds);
    },
    stop() {
      node.pause();
      node.removeAttribute("src");
      node.load();
    },
    get currentTime() {
      return Number.isFinite(node.currentTime) ? node.currentTime : 0;
    },
    get duration() {
      return Number.isFinite(node.duration) ? node.duration : 0;
    },
    get paused() {
      return node.paused;
    },
    on(event, handler) {
      node.addEventListener(event, handler);
    },
  };
}

function createNativeAudioEngine(bridge) {
  // Kotlin 侧把播放状态回调到 window.__musicdockAudioPush(payload)
  const listeners = new Map();
  const snapshot = { currentTime: 0, duration: 0, paused: true };

  const emit = (name, detail) => {
    for (const handler of listeners.get(name) || []) {
      try {
        handler(detail);
      } catch {
        /* 单个监听器出错不该拖垮播放 */
      }
    }
  };

  // Kotlin 侧每秒推一次进度，也会在播完/暂停时推事件
  window.__musicdockAudioPush = (payload) => {
    const data = payload || {};
    if (Number.isFinite(data.position)) snapshot.currentTime = data.position;
    if (Number.isFinite(data.duration)) snapshot.duration = data.duration;
    if (typeof data.playing === "boolean") snapshot.paused = !data.playing;
    if (data.event === "ended") snapshot.paused = true;
    emit(data.event || "timeupdate", data);
  };

  return {
    kind: "native",
    async load(url) {
      snapshot.currentTime = 0;
      snapshot.duration = 0;
      await bridge.load(url);
    },
    async play() {
      snapshot.paused = false;
      await bridge.play();
    },
    pause() {
      snapshot.paused = true;
      bridge.pause();
    },
    seek(seconds) {
      snapshot.currentTime = Math.max(0, Number(seconds) || 0);
      bridge.seek(Math.round(snapshot.currentTime * 1000));
    },
    stop() {
      snapshot.paused = true;
      snapshot.currentTime = 0;
      bridge.stop();
    },
    get currentTime() {
      return snapshot.currentTime;
    },
    get duration() {
      return snapshot.duration;
    },
    get paused() {
      return snapshot.paused;
    },
    on(event, handler) {
      if (!listeners.has(event)) listeners.set(event, new Set());
      listeners.get(event).add(handler);
    },
  };
}

/**
 * 判断是不是在原生壳里跑。
 *
 * 不能只看 `window.MusicDockNative` 存不存在：桌面浏览器里如果装了别的
 * 扩展也可能塞个同名对象进来。这里按「关键方法是不是函数」来认，最稳。
 */
const nativeBridge = (() => {
  const candidate = window.MusicDockNative;
  if (!candidate) return null;
  const required = ["load", "play", "pause", "seek", "stop"];
  return required.every((name) => typeof candidate[name] === "function") ? candidate : null;
})();

const engine = nativeBridge
  ? createNativeAudioEngine(nativeBridge)
  : createHtmlAudioEngine($("#audio"));

function syncPlayerChrome(track, badge) {
  const cover = track.cover_url && /^https?:\/\//i.test(track.cover_url) ? track.cover_url : "";
  if (cover) {
    $("#playerCover").src = cover;
    $("#playerCover").hidden = false;
  } else {
    $("#playerCover").removeAttribute("src");
    $("#playerCover").hidden = true;
  }
  $("#playerTitle").textContent = track.title;
  $("#playerArtist").textContent = track.artist_text;
  $("#playerBadge").textContent = badge;

  // 手机端迷你播放器与全屏播放器共用同一份信息
  if (cover) {
    $("#miniCover").src = cover;
    $("#miniCover").hidden = false;
  } else {
    $("#miniCover").removeAttribute("src");
    $("#miniCover").hidden = true;
  }
  $("#miniTitle").textContent = track.title;
  $("#miniArtist").textContent = track.artist_text;
  $("#miniPlayer").hidden = false;
  // 手机上先只露迷你条，用户想看大图/歌词再点开；桌面端一直是底部横条
  if (!isMobileLayout()) {
    $("#player").hidden = false;
    document.body.classList.add("player-open");
  }
}

function isMobileLayout() {
  return window.matchMedia("(max-width: 820px)").matches;
}

function openFullPlayer() {
  if (!state.playing) return;
  $("#player").hidden = false;
  document.body.classList.add("player-open");
}

/* ---------- 播放器 ---------- */

async function playTrack(track) {
  if (state.playing?.uid === track.uid) {
    togglePlayback();
    return;
  }
  state.playing = { ...track, kind: "preview" };
  ambientPulse();
  resetLyrics();
  if (!$("#lyricsFloat").hidden) loadLyrics();
  syncPlayerChrome(track, "试听");
  await engine.load(`/api/preview/${encodeURIComponent(track.uid)}`);
  try {
    await engine.play();
  } catch {
    toast("试听加载失败", "这个音源暂时没有可播放地址，先下载再播放也可以。", "error");
  }
  renderResults();
}

function playLibraryItem(item) {
  state.playing = { ...item, uid: `library:${item.id}`, kind: "library" };
  ambientPulse();
  resetLyrics();
  if (!$("#lyricsFloat").hidden) loadLyrics();
  syncPlayerChrome(item, item.quality === "flac" ? "本地无损" : "本地");
  engine
    .load(`/api/library/${item.id}/stream`)
    .then(() => engine.play())
    .catch(() => toast("播放失败", "文件可能已经被移动或删除。", "error"));
}

function togglePlayback() {
  if (engine.paused) {
    engine.play().catch(() => toast("播放失败", "音频源不可用。", "error"));
  } else {
    engine.pause();
  }
}

function updatePlayerProgress() {
  const current = engine.currentTime;
  const duration = engine.duration;
  $("#playerNow").textContent = fmtDuration(current);
  $("#playerTotal").textContent = duration ? fmtDuration(duration) : "--:--";
  if (duration > 0) {
    $("#playerSeek").value = String(Math.round((current / duration) * 1000));
    $("#miniBar").style.width = `${Math.min(100, (current / duration) * 100)}%`;
  }
  syncLyrics(current);
}

function closePlayer() {
  // 手机上是「收起」而不是「停止」：播放继续，回到迷你条
  if (isMobileLayout() && state.playing) {
    $("#player").hidden = true;
    document.body.classList.remove("player-open");
    return;
  }
  engine.stop();
  state.playing = null;
  $("#player").hidden = true;
  $("#miniPlayer").hidden = true;
  $("#lyricsFloat").hidden = true;
  $("#playerLyrics").classList.remove("is-on");
  resetLyrics();
  document.body.classList.remove("player-open", "is-playing");
  renderResults();
}



/* ---------- 设置 ---------- */

async function saveSettings(event) {
  event.preventDefault();
  try {
    const payload = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({
        save_dir: $("#saveDir").value.trim(),
        concurrency: Number($("#concurrency").value),
        mirror_enabled: $("#mirrorToggle").checked,
        quality_pref: $("#defaultQuality").value,
      }),
    });
    state.settings = { ...(state.settings || {}), ...payload };
    $("#qualitySelect").value = $("#defaultQuality").value;
    state.quality = $("#defaultQuality").value;
    localStorage.setItem("musicdock.quality", state.quality);
    toast("设置已保存", payload.restart_required ? "并发数会在重启服务后生效。" : "已立即生效。", "success");
    refreshLibraryStats();
  } catch (error) {
    toast("保存失败", error.message, "error");
  }
}

/* ---------- 歌单 ---------- */

function openPlaylistModal() {
  const form = el(
    "form",
    { class: "playlist-form" },
    el("input", {
      type: "url",
      id: "playlistUrl",
      placeholder: "粘贴网易云 / 酷我 / QQ 音乐歌单链接",
      autocomplete: "off",
      spellcheck: "false",
    }),
    el("button", { class: "btn btn-primary", type: "submit" }, "解析")
  );
  const status = el("p", { class: "fine", text: "支持 music.163.com、kuwo.cn、y.qq.com 的公开歌单。" });
  const result = el("div");

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = $("#playlistUrl").value.trim();
    if (!url) return;
    status.textContent = "正在解析歌单…";
    result.replaceChildren();
    try {
      const payload = await api("/api/playlist", {
        method: "POST",
        body: JSON.stringify({ url }),
      });
      status.textContent = `${payload.title} · ${payload.count} 首`;
      renderPlaylistResult(result, payload, status);
    } catch (error) {
      status.textContent = `解析失败：${error.message}`;
    }
  });

  openModal({ title: "导入歌单", body: el("div", {}, form, status, result) });
  setTimeout(() => $("#playlistUrl")?.focus(), 50);
}

function renderPlaylistResult(container, payload, status) {
  if (!payload.tracks.length) {
    container.append(el("p", { class: "fine", text: "这个歌单没有可下载的曲目。" }));
    return;
  }
  const selected = new Set(payload.tracks.map((track) => track.uid));
  const head = el(
    "div",
    { class: "playlist-result-head" },
    el("span", { text: `${payload.count} 首` }),
    el(
      "label",
      { class: "check", style: "gap:8px;color:var(--muted)" },
      el("input", {
        type: "checkbox",
        checked: true,
        "aria-label": "全选歌单曲目",
        onchange: (event) => {
          selected.clear();
          if (event.target.checked) payload.tracks.forEach((track) => selected.add(track.uid));
          $$(".pl-check", container).forEach((input) => {
            input.checked = event.target.checked;
          });
          $("#modalDownload").textContent = `下载 ${selected.size} 首`;
        },
      }),
      "全选"
    )
  );
  const list = el("div", { class: "playlist-list" });
  for (const track of payload.tracks) {
    const checkbox = el("input", {
      type: "checkbox",
      class: "pl-check",
      checked: true,
      "aria-label": `选择 ${track.title}`,
      onchange: (event) => {
        if (event.target.checked) selected.add(track.uid);
        else selected.delete(track.uid);
        $("#modalDownload").textContent = `下载 ${selected.size} 首`;
      },
    });
    list.append(
      el(
        "div",
        { class: "playlist-item" },
        el("label", { class: "check" }, checkbox),
        el("span", { class: "pl-title", text: track.title, title: track.title }),
        el("span", { class: "pl-artist", text: track.artist_text })
      )
    );
  }

  container.replaceChildren(head, list);
  const foot = $("#modalFoot");
  foot.replaceChildren(
    el("button", { class: "btn btn-ghost", type: "button", onclick: closeModal }, "取消"),
    el(
      "button",
      { class: "btn btn-primary", id: "modalDownload", type: "button" },
      `下载 ${selected.size} 首`,
      el("span", { style: "display:none" })
    )
  );
  $("#modalDownload").addEventListener("click", async () => {
    const tracks = payload.tracks.filter((track) => selected.has(track.uid));
    if (!tracks.length) {
      status.textContent = "至少选一首。";
      return;
    }
    await enqueueTracks(tracks);
    closeModal();
  });
}

/* ---------- 通用弹窗 ---------- */

function openModal({ title, body, footer = null, onClose = null }) {
  $("#modalTitle").textContent = title;
  $("#modalBody").replaceChildren(body);
  const foot = $("#modalFoot");
  foot.replaceChildren();
  if (footer) foot.append(...(Array.isArray(footer) ? footer : [footer]));
  $("#modalLayer").hidden = false;
  document.body.classList.add("modal-open");
  $("#modalLayer").dataset.onClose = "";
  state.modalOnClose = onClose;
}

function closeModal() {
  $("#modalLayer").hidden = true;
  document.body.classList.remove("modal-open");
  const callback = state.modalOnClose;
  state.modalOnClose = null;
  if (typeof callback === "function") callback();
}

function confirmDialog(title, message) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      closeModal();
      resolve(value);
    };
    openModal({
      title,
      body: el("p", { style: "margin:0;color:var(--text-2);font-size:13px;line-height:1.8", text: message }),
      footer: [
        el("button", { class: "btn btn-ghost", type: "button", onclick: () => finish(false) }, "取消"),
        el("button", { class: "btn btn-danger", type: "button", onclick: () => finish(true) }, "确认删除"),
      ],
      onClose: () => finish(false),
    });
  });
}

/* ---------- 视图切换 ---------- */

function switchView(view) {
  if (!["search", "library", "settings"].includes(view)) view = "search";
  state.view = view;
  $$(".view").forEach((section) => {
    section.hidden = section.id !== `view-${view}`;
  });
  const activeView = $(`#view-${view}`);
  if (activeView) {
    activeView.classList.remove("view-enter");
    void activeView.offsetWidth;
    activeView.classList.add("view-enter");
  }
  $$(".tab, .bnav-item").forEach((tab) => {
    tab.classList.toggle("is-active", tab.dataset.view === view);
  });
  if (location.hash !== `#${view}`) {
    const url = new URL(location.href);
    url.hash = view;
    history.replaceState(null, "", url);
  }
  if (view === "library") loadLibrary();
  if (view === "settings") loadSettings();
  window.scrollTo(0, 0);
}

function routeFromHash() {
  const view = location.hash.replace("#", "");
  switchView(["search", "library", "settings"].includes(view) ? view : "search");
}

/* ---------- 动态背景 ---------- */

let ambientPulse = () => {};

function initAmbient() {
  const canvas = $("#ambient");
  if (!canvas) return;
  const ctx = canvas.getContext("2d", { alpha: true });
  if (!ctx) return;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const blobs = [
    { color: "198,122,76", x: 0.16, y: 0.2, r: 0.34, ax: 0.05, ay: 0.05, sx: 0.000085, sy: 0.000065, phase: 0.0, alpha: 0.6 },
    { color: "234,176,118", x: 0.5, y: 0.04, r: 0.2, ax: 0.06, ay: 0.05, sx: 0.00007, sy: 0.00011, phase: 2.1, alpha: 0.35 },
    { color: "110,158,136", x: 0.84, y: 0.42, r: 0.42, ax: 0.05, ay: 0.06, sx: 0.00006, sy: 0.00008, phase: 4.0, alpha: 0.5 },
    { color: "132,68,42", x: 0.2, y: 0.86, r: 0.34, ax: 0.04, ay: 0.05, sx: 0.000045, sy: 0.00006, phase: 1.2, alpha: 0.4 },
    { color: "50,88,82", x: 0.74, y: 0.82, r: 0.38, ax: 0.06, ay: 0.04, sx: 0.00008, sy: 0.00005, phase: 5.4, alpha: 0.42 },
    { color: "243,219,186", x: 0.66, y: 0.5, r: 0.12, ax: 0.04, ay: 0.03, sx: 0.00009, sy: 0.00007, phase: 3.2, alpha: 0.18 },
  ];
  const erasers = [
    { x: 0.42, y: 0.54, r: 0.3, ax: 0.04, ay: 0.05, sx: 0.00006, phase: 2.4, alpha: 0.55 },
    { x: 0.6, y: 0.16, r: 0.2, ax: 0.05, ay: 0.03, sx: 0.00008, phase: 5.0, alpha: 0.35 },
    { x: 0.13, y: 0.64, r: 0.16, ax: 0.04, ay: 0.04, sx: 0.00007, phase: 1.1, alpha: 0.3 },
  ];
  let width = 0;
  let height = 0;
  let energy = 0;
  let pointerTargetX = 0;
  let pointerTargetY = 0;
  let pointerX = 0;
  let pointerY = 0;
  let lastFrame = 0;

  const resize = () => {
    width = window.innerWidth;
    height = window.innerHeight;
    const scale = 0.52;
    canvas.width = Math.max(1, Math.floor(width * scale));
    canvas.height = Math.max(1, Math.floor(height * scale));
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    draw(9000, true);
  };

  const draw = (time, force = false) => {
    if (!force && time - lastFrame < 34) {
      requestAnimationFrame(draw);
      return;
    }
    lastFrame = time;
    pointerX += (pointerTargetX - pointerX) * 0.035;
    pointerY += (pointerTargetY - pointerY) * 0.035;
    energy *= 0.985;
    // 画布铺一层不透明墨底，再叠加光雾，避免透明度合成把颜色压暗
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "#070908";
    ctx.fillRect(0, 0, width, height);
    ctx.globalCompositeOperation = "lighter";
    for (const blob of blobs) {
      const baseX = (blob.x + Math.sin(time * blob.sx + blob.phase) * blob.ax + pointerX * 0.032) * width;
      const baseY = (blob.y + Math.cos(time * blob.sy + blob.phase) * blob.ay + pointerY * 0.028) * height;
      const baseRadius = blob.r * Math.min(width, height) * (1 + Math.sin(time * blob.sx * 0.7 + blob.phase) * 0.12 + energy * 0.06);
      const lobes = [
        { dx: 0, dy: 0, scale: 1, opacity: 1 },
        { dx: Math.sin(time * blob.sx * 1.6 + blob.phase) * 0.55, dy: Math.cos(time * blob.sy * 1.3 + blob.phase) * 0.45, scale: 0.58, opacity: 0.58 },
        { dx: Math.cos(time * blob.sx * 1.1 + blob.phase + 1.4) * 0.68, dy: Math.sin(time * blob.sy * 1.5 + blob.phase + 0.8) * 0.52, scale: 0.44, opacity: 0.44 },
      ];
      for (const lobe of lobes) {
        const x = baseX + lobe.dx * baseRadius;
        const y = baseY + lobe.dy * baseRadius;
        const radius = baseRadius * lobe.scale * (1 + Math.sin(time * blob.sx + lobe.dx) * 0.08);
        const gradient = ctx.createRadialGradient(x, y, 0, x, y, radius);
        const alpha = blob.alpha * lobe.opacity * (1 + energy * 0.22);
        gradient.addColorStop(0, `rgba(${blob.color},${alpha})`);
        gradient.addColorStop(0.42, `rgba(${blob.color},${alpha * 0.38})`);
        gradient.addColorStop(1, `rgba(${blob.color},0)`);
        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    // 用深墨色块压出留白，形成泼墨的“空洞”
    ctx.globalCompositeOperation = "source-over";
    for (const eraser of erasers) {
      const x = (eraser.x + Math.sin(time * eraser.sx + eraser.phase) * eraser.ax) * width;
      const y = (eraser.y + Math.cos(time * eraser.sx * 0.8 + eraser.phase) * eraser.ay) * height;
      const radius = eraser.r * Math.min(width, height) * (1 + Math.sin(time * eraser.sx + eraser.phase) * 0.08);
      const gradient = ctx.createRadialGradient(x, y, 0, x, y, radius);
      gradient.addColorStop(0, `rgba(5,7,6,${eraser.alpha})`);
      gradient.addColorStop(0.6, `rgba(5,7,6,${eraser.alpha * 0.55})`);
      gradient.addColorStop(1, "rgba(5,7,6,0)");
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    if (!reduced) requestAnimationFrame(draw);
  };

  ambientPulse = () => {
    energy = 1;
  };

  window.addEventListener("resize", resize, { passive: true });
  window.addEventListener(
    "pointermove",
    (event) => {
      pointerTargetX = event.clientX / window.innerWidth - 0.5;
      pointerTargetY = event.clientY / window.innerHeight - 0.5;
    },
    { passive: true }
  );
  resize();
  if (!reduced) requestAnimationFrame(draw);
}

function initPlaceholder() {
  const input = $("#searchInput");
  if (!input) return;
  const phrases = ["搜歌名、歌手、专辑…", "试试「晴天 周杰伦」", "试试「lo-fi」", "也可以粘贴歌单链接"];
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  let index = 0;
  let position = phrases[0].length;
  let deleting = true;

  const tick = () => {
    if (document.activeElement === input || input.value.trim()) {
      setTimeout(tick, 1400);
      return;
    }
    const phrase = phrases[index];
    if (deleting) {
      position -= 1;
      input.placeholder = phrase.slice(0, Math.max(0, position)) || " ";
      if (position <= 0) {
        deleting = false;
        index = (index + 1) % phrases.length;
        setTimeout(tick, 420);
        return;
      }
      setTimeout(tick, 26);
    } else {
      position += 1;
      input.placeholder = phrase.slice(0, position);
      if (position >= phrase.length) {
        deleting = true;
        setTimeout(tick, 2100);
        return;
      }
      setTimeout(tick, 62);
    }
  };
  setTimeout(tick, 5200);
}

init();
