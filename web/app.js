/* ZZZ Smart Controller - スマホ側タッチコントローラー */
(() => {
  "use strict";

  // ------------------------------------------------------------------ 定義
  // x, y: 画面に対するボタン中心の位置 (%), s: 直径 (vmin)
  const BUTTONS = [
    { id: "attack",      ic: "⚔",  lb: "通常攻撃",  x: 87, y: 72, s: 25, cls: "big" },
    { id: "dodge",       ic: "»",  lb: "回避",      x: 70, y: 84, s: 15 },
    { id: "special",     ic: "✦",  lb: "特殊", x: 73, y: 57, s: 15 },
    { id: "ultimate",    ic: "✸",  lb: "終結", x: 86, y: 40, s: 15, cls: "ult" },
    { id: "switch_next", ic: "⇥",  lb: "次へ交代",  x: 95, y: 19, s: 11 },
    { id: "switch_prev", ic: "⇤",  lb: "前へ交代",  x: 85, y: 19, s: 11 },
    { id: "lock_on",     ic: "◎",  lb: "ロック",    x: 60, y: 88, s: 10 },
    { id: "interact",    ic: "F",  lb: "調べる",    x: 60, y: 45, s: 11 },
    { id: "menu",        ic: "≡",  lb: "メニュー",  x: 5,  y: 10, s: 9, cls: "small" },
    { id: "map",         ic: "⌖",  lb: "マップ",    x: 14, y: 10, s: 9, cls: "small" },
    { id: "walk",        ic: "🚶", lb: "歩く",      x: 23, y: 10, s: 9, cls: "small", hidden: true },
    { id: "extra1",      ic: "1",  lb: "追加1",     x: 32, y: 10, s: 9, cls: "small", hidden: true },
    { id: "extra2",      ic: "2",  lb: "追加2",     x: 41, y: 10, s: 9, cls: "small", hidden: true },
  ];
  const DEFAULT_SETTINGS = {
    opacity: 0.85, camSens: 1.0, stickR: 13, floating: true, haptics: true,
    stickX: 17, stickY: 68, layout: {},
  };
  const STORAGE_KEY = "zzz-smart-controller-v1";

  const $ = (q) => document.querySelector(q);
  const params = new URLSearchParams(location.search);
  const token = params.get("token") || "";

  let settings = loadSettings();

  // ------------------------------------------------------------------ 通信
  let ws = null;
  let connected = false;
  let retry = 0;
  let pingSeq = 0;
  const pingSent = new Map();
  let queue = [];
  let camAcc = { x: 0, y: 0 };
  let moveDirty = false;
  let moveVec = { x: 0, y: 0 };
  let lastSentMove = "";

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${location.host}/ws` + (token ? `?token=${encodeURIComponent(token)}` : "");
    setStatus("wait", retry ? "再接続しています…" : "PC に接続しています…");
    ws = new WebSocket(url);
    ws.onopen = () => {
      connected = true; retry = 0;
      setStatus("on");
      lastSentMove = "";
      moveDirty = true; // 現在のスティック状態を送り直す
    };
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.t === "p" && pingSent.has(m.n)) {
        const rtt = performance.now() - pingSent.get(m.n);
        pingSent.delete(m.n);
        $("#latency").textContent = `${rtt.toFixed(0)} ms`;
      } else if (m.t === "hello") {
        console.log("server backend:", m.backend, m.actions);
      }
    };
    ws.onclose = (ev) => {
      connected = false;
      queue = [];
      const forbidden = ev.code === 1006 && !token;
      const delay = Math.min(5000, 500 * 2 ** retry++);
      setStatus("off", forbidden
        ? "接続できません。PC に表示された URL (token 付き) を開いてください"
        : `切断されました。${(delay / 1000).toFixed(1)} 秒後に再接続します…`);
      setTimeout(connect, delay);
    };
    ws.onerror = () => {};
  }

  function sendNow(msg) {
    if (connected && ws.readyState === 1) ws.send(JSON.stringify(msg));
  }
  function enqueue(msg) { if (connected) queue.push(msg); }

  // 1 フレームにつき 1 回まとめて送信
  function flush() {
    if (moveDirty) {
      const m = { t: "m", x: round3(moveVec.x), y: round3(moveVec.y) };
      const key = m.x + "," + m.y;
      if (key !== lastSentMove && connected) { enqueue(m); lastSentMove = key; }
      moveDirty = false;
    }
    if (camAcc.x || camAcc.y) {
      enqueue({ t: "c", x: round3(camAcc.x), y: round3(camAcc.y) });
      camAcc.x = camAcc.y = 0;
    }
    if (queue.length) {
      sendNow(queue.length === 1 ? queue[0] : queue);
      queue = [];
    }
    requestAnimationFrame(flush);
  }
  requestAnimationFrame(flush);

  setInterval(() => {
    if (!connected) return;
    const n = ++pingSeq;
    pingSent.set(n, performance.now());
    if (pingSent.size > 20) pingSent.delete(pingSent.keys().next().value);
    sendNow({ t: "p", n });
  }, 500);

  function setStatus(state, msg) {
    const dot = $("#status");
    dot.className = "dot " + state;
    const ov = $("#conn-overlay");
    if (state === "on") { ov.classList.add("hidden"); }
    else { ov.classList.remove("hidden"); $("#conn-msg").textContent = msg || ""; $("#latency").textContent = "--"; }
  }

  const round3 = (v) => Math.round(v * 1000) / 1000;

  function haptic(ms = 12) {
    if (settings.haptics && navigator.vibrate) navigator.vibrate(ms);
  }

  // ------------------------------------------------------------------ ボタン
  const btnEls = new Map();
  const buttonPointers = new Map(); // pointerId -> action id

  function buildButtons() {
    const root = $("#buttons");
    root.innerHTML = "";
    btnEls.clear();
    for (const def of BUTTONS) {
      const el = document.createElement("div");
      el.className = "btn " + (def.cls || "");
      el.dataset.id = def.id;
      el.innerHTML = `<span class="ic">${def.ic}</span><span class="lb">${def.lb}</span>`;
      root.appendChild(el);
      btnEls.set(def.id, el);
      el.addEventListener("pointerdown", (e) => onButtonDown(e, def.id));
      el.addEventListener("pointermove", (e) => onButtonMove(e, def.id));
      el.addEventListener("pointerup", (e) => onButtonUp(e, def.id));
      el.addEventListener("pointercancel", (e) => onButtonUp(e, def.id));
      el.addEventListener("lostpointercapture", (e) => onButtonUp(e, def.id));
    }
    applyLayout();
  }

  function layoutOf(id) {
    const def = BUTTONS.find((b) => b.id === id);
    const o = settings.layout[id] || {};
    return {
      x: o.x ?? def.x, y: o.y ?? def.y, s: o.s ?? def.s,
      hidden: o.hidden ?? !!def.hidden,
    };
  }

  function applyLayout() {
    for (const [id, el] of btnEls) {
      const l = layoutOf(id);
      el.style.left = l.x + "%";
      el.style.top = l.y + "%";
      el.style.width = el.style.height = l.s + "vmin";
      el.style.fontSize = l.s + "vmin";
      el.classList.toggle("hidden-btn", l.hidden);
    }
    const root = document.documentElement.style;
    root.setProperty("--btn-opacity", settings.opacity);
    root.setProperty("--stick-r", settings.stickR + "vmin");
    resetStick();
  }

  let editDrag = null;

  function onButtonDown(e, id) {
    e.preventDefault();
    e.stopPropagation();
    const el = btnEls.get(id);
    el.setPointerCapture(e.pointerId);
    if (editing) {
      selectButton(id);
      const l = layoutOf(id);
      editDrag = { id, pid: e.pointerId, sx: e.clientX, sy: e.clientY, ox: l.x, oy: l.y };
      return;
    }
    buttonPointers.set(e.pointerId, id);
    el.classList.add("pressed");
    sendNow({ t: "d", a: id });
    haptic(id === "ultimate" ? 25 : 12);
  }

  function onButtonMove(e, id) {
    if (!editing || !editDrag || editDrag.pid !== e.pointerId) return;
    const dx = ((e.clientX - editDrag.sx) / innerWidth) * 100;
    const dy = ((e.clientY - editDrag.sy) / innerHeight) * 100;
    const o = (settings.layout[id] ||= {});
    o.x = clamp(editDrag.ox + dx, 0, 100);
    o.y = clamp(editDrag.oy + dy, 0, 100);
    applyLayout();
  }

  function onButtonUp(e, id) {
    if (editing) {
      if (editDrag && editDrag.pid === e.pointerId) { editDrag = null; saveSettings(); }
      return;
    }
    if (buttonPointers.get(e.pointerId) !== id) return;
    buttonPointers.delete(e.pointerId);
    // 同じボタンを別の指で押し続けている場合は離さない
    if ([...buttonPointers.values()].includes(id)) return;
    btnEls.get(id).classList.remove("pressed");
    sendNow({ t: "u", a: id });
  }

  function releaseAllButtons() {
    for (const id of new Set(buttonPointers.values())) {
      btnEls.get(id)?.classList.remove("pressed");
      sendNow({ t: "u", a: id });
    }
    buttonPointers.clear();
  }

  // ------------------------------------------------------------------ スティック
  const stick = $("#stick");
  const knob = stick.querySelector(".stick-knob");
  let stickPointer = null;
  let stickCenter = { x: 0, y: 0 };

  function stickHome() {
    return { x: (settings.stickX / 100) * innerWidth, y: (settings.stickY / 100) * innerHeight };
  }

  function placeStick(x, y) {
    stickCenter = { x, y };
    stick.style.left = x + "px";
    stick.style.top = y + "px";
  }

  function resetStick() {
    const h = stickHome();
    placeStick(h.x, h.y);
    knob.style.transform = "translate(0, 0)";
    stick.classList.add("idle");
    stick.classList.remove("sprint");
  }

  const moveZone = $("#move-zone");
  moveZone.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (stickPointer !== null) return;
    moveZone.setPointerCapture(e.pointerId);
    stickPointer = e.pointerId;
    if (editing) {
      settings.stickX = (e.clientX / innerWidth) * 100;
      settings.stickY = (e.clientY / innerHeight) * 100;
      resetStick();
      return;
    }
    const r = stickRadiusPx();
    const home = stickHome();
    // 固定モードでもスティックから遠い位置を触ったらそこへ移動
    if (settings.floating || Math.hypot(e.clientX - home.x, e.clientY - home.y) > r * 1.6) {
      placeStick(e.clientX, e.clientY);
    } else {
      placeStick(home.x, home.y);
    }
    stick.classList.remove("idle");
    updateStick(e.clientX, e.clientY);
  });
  moveZone.addEventListener("pointermove", (e) => {
    if (e.pointerId !== stickPointer) return;
    if (editing) {
      settings.stickX = clamp((e.clientX / innerWidth) * 100, 5, 45);
      settings.stickY = clamp((e.clientY / innerHeight) * 100, 10, 95);
      resetStick();
      return;
    }
    updateStick(e.clientX, e.clientY);
  });
  const endStick = (e) => {
    if (e.pointerId !== stickPointer) return;
    stickPointer = null;
    if (editing) { saveSettings(); return; }
    moveVec = { x: 0, y: 0 };
    moveDirty = true;
    resetStick();
  };
  moveZone.addEventListener("pointerup", endStick);
  moveZone.addEventListener("pointercancel", endStick);
  moveZone.addEventListener("lostpointercapture", endStick);

  function stickRadiusPx() {
    return (settings.stickR / 100) * Math.min(innerWidth, innerHeight);
  }

  function updateStick(px, py) {
    const r = stickRadiusPx();
    let dx = px - stickCenter.x;
    let dy = py - stickCenter.y;
    const dist = Math.hypot(dx, dy);
    // 大きく外れたらスティックの中心を指に追従させる (流れるスティック)
    if (dist > r * 1.35) {
      const k = (dist - r * 1.35) / dist;
      placeStick(stickCenter.x + dx * k, stickCenter.y + dy * k);
      dx = px - stickCenter.x;
      dy = py - stickCenter.y;
    }
    const d = Math.min(Math.hypot(dx, dy), r);
    const ang = Math.atan2(dy, dx);
    const kx = Math.cos(ang) * d;
    const ky = Math.sin(ang) * d;
    knob.style.transform = `translate(${kx}px, ${ky}px)`;
    let mag = d / r;
    const dead = 0.12;
    mag = mag < dead ? 0 : (mag - dead) / (1 - dead);
    moveVec = { x: Math.cos(ang) * mag, y: -Math.sin(ang) * mag };
    stick.classList.toggle("sprint", mag > 0.98);
    moveDirty = true;
  }

  // ------------------------------------------------------------------ カメラ
  const camZone = $("#camera-zone");
  const camPointers = new Map(); // pointerId -> {x, y}
  camZone.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (editing) return;
    camZone.setPointerCapture(e.pointerId);
    camPointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  });
  camZone.addEventListener("pointermove", (e) => {
    const p = camPointers.get(e.pointerId);
    if (!p) return;
    // 複数の指で同時にドラッグしても速くなりすぎないよう最初の指だけ使う
    if (camPointers.keys().next().value !== e.pointerId) { p.x = e.clientX; p.y = e.clientY; return; }
    const events = e.getCoalescedEvents ? e.getCoalescedEvents() : [e];
    const last = events.length ? events[events.length - 1] : e;
    const dx = last.clientX - p.x;
    const dy = last.clientY - p.y;
    p.x = last.clientX; p.y = last.clientY;
    camAcc.x += dx * settings.camSens;
    camAcc.y += dy * settings.camSens;
  });
  const endCam = (e) => camPointers.delete(e.pointerId);
  camZone.addEventListener("pointerup", endCam);
  camZone.addEventListener("pointercancel", endCam);
  camZone.addEventListener("lostpointercapture", endCam);

  // ------------------------------------------------------------------ 安全装置
  function releaseEverything() {
    releaseAllButtons();
    stickPointer = null;
    moveVec = { x: 0, y: 0 };
    moveDirty = true;
    camPointers.clear();
    resetStick();
    sendNow({ t: "r" });
  }
  document.addEventListener("visibilitychange", () => { if (document.hidden) releaseEverything(); });
  window.addEventListener("blur", releaseEverything);
  window.addEventListener("pagehide", releaseEverything);
  window.addEventListener("resize", () => resetStick());
  document.addEventListener("contextmenu", (e) => e.preventDefault());
  document.addEventListener("gesturestart", (e) => e.preventDefault()); // iOS のピンチズーム防止
  document.addEventListener("dblclick", (e) => e.preventDefault());

  // ------------------------------------------------------------------ 全画面 / 画面スリープ防止
  let wakeLock = null;
  async function requestWakeLock() {
    try { if ("wakeLock" in navigator) wakeLock = await navigator.wakeLock.request("screen"); } catch (_) { /* http では使えない場合あり */ }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) requestWakeLock(); });

  $("#btn-fullscreen").addEventListener("click", async () => {
    try {
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen({ navigationUI: "hide" });
        try { await screen.orientation.lock("landscape"); } catch (_) {}
      } else {
        await document.exitFullscreen();
      }
    } catch (_) {
      alert("このブラウザは全画面表示に対応していません。\niPhone の場合は共有メニューから「ホーム画面に追加」して起動してください。");
    }
    requestWakeLock();
  });

  // ------------------------------------------------------------------ レイアウト編集
  let editing = false;
  let selected = null;
  const editor = $("#editor");

  function setEditing(on) {
    editing = on;
    if (on) releaseEverything();
    document.body.classList.toggle("editing", on);
    editor.classList.toggle("hidden", !on);
    stick.classList.toggle("idle", !on);
    if (on) {
      $("#ed-opacity").value = settings.opacity;
      $("#ed-camsens").value = settings.camSens;
      $("#ed-stickr").value = settings.stickR;
      $("#ed-floating").checked = settings.floating;
      $("#ed-haptics").checked = settings.haptics;
      selectButton(null);
    } else {
      for (const el of btnEls.values()) el.classList.remove("selected");
      saveSettings();
    }
  }

  function selectButton(id) {
    selected = id;
    for (const [bid, el] of btnEls) el.classList.toggle("selected", bid === id);
    const sec = $("#ed-selected");
    if (!id) { sec.style.opacity = 0.4; $("#ed-name").textContent = "なし"; return; }
    sec.style.opacity = 1;
    const def = BUTTONS.find((b) => b.id === id);
    const l = layoutOf(id);
    $("#ed-name").textContent = `${def.lb} (${id})`;
    $("#ed-size").value = l.s;
    $("#ed-visible").checked = !l.hidden;
    // 編集パネルが選択中のボタンに重ならないよう左右を入れ替える
    editor.classList.toggle("right", l.x < 50);
  }

  $("#btn-edit").addEventListener("click", () => setEditing(!editing));
  $("#ed-done").addEventListener("click", () => setEditing(false));
  $("#ed-size").addEventListener("input", (e) => {
    if (!selected) return;
    (settings.layout[selected] ||= {}).s = +e.target.value;
    applyLayout();
  });
  $("#ed-visible").addEventListener("change", (e) => {
    if (!selected) return;
    (settings.layout[selected] ||= {}).hidden = !e.target.checked;
    applyLayout();
  });
  $("#ed-opacity").addEventListener("input", (e) => { settings.opacity = +e.target.value; applyLayout(); });
  $("#ed-camsens").addEventListener("input", (e) => { settings.camSens = +e.target.value; });
  $("#ed-stickr").addEventListener("input", (e) => { settings.stickR = +e.target.value; applyLayout(); });
  $("#ed-floating").addEventListener("change", (e) => { settings.floating = e.target.checked; });
  $("#ed-haptics").addEventListener("change", (e) => { settings.haptics = e.target.checked; });
  $("#ed-reset").addEventListener("click", () => {
    if (!confirm("ボタン配置と設定を初期状態に戻しますか？")) return;
    settings = structuredClone(DEFAULT_SETTINGS);
    applyLayout();
    setEditing(true);
  });

  // ------------------------------------------------------------------ 設定の保存
  function loadSettings() {
    try {
      const s = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      return { ...structuredClone(DEFAULT_SETTINGS), ...s, layout: s.layout || {} };
    } catch (_) {
      return structuredClone(DEFAULT_SETTINGS);
    }
  }
  function saveSettings() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(settings)); } catch (_) {}
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  // ------------------------------------------------------------------ 起動
  buildButtons();
  connect();
  requestWakeLock();
})();
