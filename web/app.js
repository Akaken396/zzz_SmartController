/* ZZZ Smart Controller - スマホ側タッチコントローラー */
(() => {
  "use strict";

  // ------------------------------------------------------------------ 定義
  // 位置は「画面の端からの距離」を vmin (画面の短辺の 1/100) で持つ。
  //   ax: "l" | "r" … 左端 / 右端からの距離 x
  //   ay: "t" | "b" … 上端 / 下端からの距離 y
  // こうすると 16:9 でも 21:9 でもボタン同士の位置関係 (形) が崩れない。
  // 初期配置はスマホ版の画面 (約 19.5:9) を元にしている。
  const I = {
    attack:   '<path d="M5 19 19 5M9 21 21 9M3 15 15 3"/>',
    dodge:    '<path d="M5 13l7-6 7 6M5 19l7-6 7 6"/>',
    special:  '<path d="M12 2l2.6 7.4L22 12l-7.4 2.6L12 22l-2.6-7.4L2 12l7.4-2.6z"/>',
    ultimate: '<circle cx="12" cy="12" r="9"/><path d="M12 6l1.8 4.2L18 12l-4.2 1.8L12 18l-1.8-4.2L6 12l4.2-1.8z"/>',
    swap:     '<path d="M4 9h13l-3-3M20 15H7l3 3"/>',
    lock:     '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="1.5"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    menu:     '<path d="M4 6h16M4 12h16M4 18h16"/>',
    map:      '<path d="M12 21s-6-6.2-6-11a6 6 0 0 1 12 0c0 4.8-6 11-6 11z"/><circle cx="12" cy="10" r="2"/>',
    next:     '<path d="M5 12h12M13 7l5 5-5 5"/>',
    prev:     '<path d="M19 12H7M11 7l-5 5 5 5"/>',
  };
  const svg = (k) => `<svg viewBox="0 0 24 24">${I[k]}</svg>`;
  const BUTTONS = [
    { id: "attack",   ic: svg("attack"),   lb: "通常攻撃", ax: "r", x: 42.0, ay: "b", y: 24.6, s: 16.5, cls: "big" },
    { id: "switch",   ic: svg("swap"),     lb: "交代",     ax: "r", x: 25.6, ay: "b", y: 34.3, s: 13.2, cls: "swap", flick: true },
    { id: "dodge",    ic: svg("dodge"),    lb: "回避",     ax: "r", x: 25.6, ay: "b", y: 15.4, s: 13.2 },
    { id: "special",  ic: svg("special"),  lb: "特殊",     ax: "r", x: 58.1, ay: "b", y: 15.4, s: 13.2, cls: "special" },
    { id: "ultimate", ic: svg("ultimate"), lb: "終結",     ax: "r", x: 25.6, ay: "b", y: 53.2, s: 13.2, cls: "ult" },
    { id: "lock_on",  ic: svg("lock"),     lb: "ロック",   ax: "r", x: 63.0, ay: "b", y: 38.0, s: 9 },
    { id: "interact", ic: "F",             lb: "調べる",   ax: "r", x: 52.0, ay: "b", y: 56.0, s: 10 },
    { id: "menu",     ic: svg("menu"),     lb: "メニュー", ax: "r", x: 7,    ay: "t", y: 7,    s: 8, cls: "small" },
    { id: "map",      ic: svg("map"),      lb: "マップ",   ax: "r", x: 17,   ay: "t", y: 7,    s: 8, cls: "small" },
    { id: "switch_prev", ic: svg("prev"),  lb: "前へ交代", ax: "r", x: 39,   ay: "b", y: 44,   s: 9, hidden: true },
    { id: "switch_next", ic: svg("next"),  lb: "次へ交代", ax: "r", x: 12,   ay: "b", y: 44,   s: 9, hidden: true },
    { id: "walk",     ic: "W",             lb: "歩く",     ax: "r", x: 27,   ay: "t", y: 7,    s: 8, cls: "small", hidden: true },
    { id: "extra1",   ic: "1",             lb: "追加1",    ax: "r", x: 37,   ay: "t", y: 7,    s: 8, cls: "small", hidden: true },
    { id: "extra2",   ic: "2",             lb: "追加2",    ax: "r", x: 47,   ay: "t", y: 7,    s: 8, cls: "small", hidden: true },
  ];
  const DEFAULT_SETTINGS = {
    opacity: 0.9, camSens: 1.0, stickR: 9.5, floating: false, haptics: true,
    labels: false, switchInstant: false, doubleTapCancel: true,
    video: true, videoQuality: "mid", videoFit: "contain", videoCodec: "auto",
    stick: { ax: "l", x: 42.2, ay: "b", y: 27.7 },
    layout: {},
  };
  const STORAGE_KEY = "zzz-smart-controller-v2";
  // 交代ボタン: この距離 (vmin) 以上横にはじいたら前/次を判定
  const FLICK_VMIN = 2.5;
  // 指を離した瞬間の判定はこれだけ動いていれば十分 (すばやいフリックは途中の移動が届かないことがある)
  const FLICK_RELEASE_VMIN = 1.5;
  // 交代ボタン: 動かさずにこの時間押し続けたら「次へ」で確定 (ms)
  const FLICK_HOLD_MS = 400;
  // キーを押している最短時間 (ms). 短すぎるとゲームが入力を取りこぼす
  const MIN_HOLD_MS = 80;

  const $ = (q) => document.querySelector(q);
  const params = new URLSearchParams(location.search);
  // URL の token をスマホに覚えておく (ホーム画面から開いた時など token が無くても繋がるように)
  const TOKEN_KEY = "zzz-smart-controller-token";
  let token = params.get("token") || "";
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else token = localStorage.getItem(TOKEN_KEY) || "";
  } catch (_) {}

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
      } else if (m.t === "st") {
        showPcStatus(m);
      } else if (m.t === "hello") {
        console.log("server backend:", m.backend, m.actions);
        serverHasStream = !!m.stream;
        serverStreamError = m.stream_error || "";
        updateVideo();
      }
    };
    ws.onclose = (ev) => {
      connected = false;
      $("#pc-warn").classList.add("hidden");
      updateVideo();
      queue = [];
      const delay = Math.min(5000, 500 * 2 ** retry++);
      setStatus("off", `切断されました。${(delay / 1000).toFixed(1)} 秒後に再接続します…`);
      // トークン違いで拒否されたのか確認する
      fetch("/api/check?token=" + encodeURIComponent(token), { cache: "no-store" })
        .then((r) => {
          if (r.status === 403) {
            setStatus("off", "接続を拒否されました (トークンが違います)。\n" +
              "PC のサーバー画面に表示されている最新の URL を開き直してください。");
          }
        })
        .catch(() => {});
      setTimeout(connect, delay);
    };
    ws.onerror = () => {};
  }

  function showPcStatus(m) {
    const msgs = [];
    if (!m.admin) msgs.push("⚠ PC のサーバーが管理者として実行されていません (操作がゲームに届きません)");
    else if (!m.game) msgs.push("⚠ PC でゲームのウィンドウが見つかりません");
    else if (!m.focus) msgs.push("⚠ ゲームが前面にありません。ボタンを押すと自動で前面に出します");
    const el = $("#pc-warn");
    el.textContent = msgs.join("\n");
    el.classList.toggle("hidden", msgs.length === 0);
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

  // ------------------------------------------------------------------ 座標変換
  const vm = () => Math.min(innerWidth, innerHeight) / 100;
  function toPx(l) {
    const v = vm();
    return {
      x: l.ax === "l" ? l.x * v : innerWidth - l.x * v,
      y: l.ay === "t" ? l.y * v : innerHeight - l.y * v,
    };
  }
  function fromPx(px, py) {
    const v = vm();
    const ax = px < innerWidth / 2 ? "l" : "r";
    const ay = py < innerHeight / 2 ? "t" : "b";
    return {
      ax, x: (ax === "l" ? px : innerWidth - px) / v,
      ay, y: (ay === "t" ? py : innerHeight - py) / v,
    };
  }

  // ------------------------------------------------------------------ ボタン
  const btnEls = new Map();
  // pointerId -> { id: ボタン, action: 送信中のアクション (交代ボタンの判定前は null), sx, sy, timer }
  const presses = new Map();

  function buildButtons() {
    const root = $("#buttons");
    root.innerHTML = "";
    btnEls.clear();
    for (const def of BUTTONS) {
      const el = document.createElement("div");
      el.className = "btn " + (def.cls || "");
      el.dataset.id = def.id;
      el.innerHTML = `<span class="ic">${def.ic}</span><span class="lb">${def.lb}</span>` +
        (def.flick ? '<span class="fl fl-l">‹</span><span class="fl fl-r">›</span>' : "");
      root.appendChild(el);
      btnEls.set(def.id, el);
      el.addEventListener("pointerdown", (e) => onButtonDown(e, def));
      el.addEventListener("pointermove", (e) => onButtonMove(e, def));
      el.addEventListener("pointerup", (e) => onButtonUp(e, def));
      el.addEventListener("pointercancel", (e) => onButtonUp(e, def));
      el.addEventListener("lostpointercapture", (e) => onButtonUp(e, def));
    }
    applyLayout();
  }

  function layoutOf(id) {
    const def = BUTTONS.find((b) => b.id === id);
    const o = settings.layout[id] || {};
    return {
      ax: o.ax ?? def.ax, x: o.x ?? def.x, ay: o.ay ?? def.ay, y: o.y ?? def.y,
      s: o.s ?? def.s, hidden: o.hidden ?? !!def.hidden,
    };
  }

  function applyLayout() {
    for (const [id, el] of btnEls) {
      const l = layoutOf(id);
      const p = toPx(l);
      el.style.left = p.x + "px";
      el.style.top = p.y + "px";
      el.style.width = el.style.height = l.s + "vmin";
      el.style.fontSize = l.s + "vmin";
      el.classList.toggle("hidden-btn", l.hidden);
    }
    const root = document.documentElement.style;
    root.setProperty("--btn-opacity", settings.opacity);
    root.setProperty("--stick-r", settings.stickR + "vmin");
    document.body.classList.toggle("no-labels", !settings.labels);
    resetStick();
  }

  const isHeld = (action) => [...presses.values()].some((p) => p.action === action);

  function startAction(p, action) {
    clearTimeout(p.timer);
    p.timer = null;
    if (!isHeld(action)) sendNow({ t: "d", a: action });
    p.action = action;
    p.downAt = performance.now();
    haptic(action === "ultimate" ? 25 : 12);
  }

  function setFlickHint(id, dir) {
    const el = btnEls.get(id);
    el.classList.toggle("flick-l", dir === "l");
    el.classList.toggle("flick-r", dir === "r");
  }

  let editDrag = null;

  function onButtonDown(e, def) {
    e.preventDefault();
    e.stopPropagation();
    const el = btnEls.get(def.id);
    el.setPointerCapture(e.pointerId);
    if (editing) {
      selectButton(def.id);
      const c = toPx(layoutOf(def.id));
      editDrag = { id: def.id, pid: e.pointerId, sx: e.clientX, sy: e.clientY, cx: c.x, cy: c.y };
      return;
    }
    const p = { id: def.id, action: null, sx: e.clientX, sy: e.clientY, timer: null };
    presses.set(e.pointerId, p);
    el.classList.add("pressed");
    if (def.flick && !settings.switchInstant) {
      // 左右にはじくのを少しだけ待つ。動かさなければ「次へ」で確定
      p.timer = setTimeout(() => { if (p.action === null) startAction(p, "switch_next"); }, FLICK_HOLD_MS);
    } else {
      startAction(p, def.flick ? "switch_next" : def.id);
    }
  }

  function onButtonMove(e, def) {
    if (editing) {
      if (!editDrag || editDrag.pid !== e.pointerId) return;
      const x = clamp(editDrag.cx + e.clientX - editDrag.sx, 0, innerWidth);
      const y = clamp(editDrag.cy + e.clientY - editDrag.sy, 0, innerHeight);
      settings.layout[def.id] = { ...(settings.layout[def.id] || {}), ...fromPx(x, y) };
      applyLayout();
      return;
    }
    const p = presses.get(e.pointerId);
    if (!p || !def.flick || p.action !== null) return;
    const dx = e.clientX - p.sx;
    const dy = e.clientY - p.sy;
    if (Math.abs(dx) >= FLICK_VMIN * vm() && Math.abs(dx) > Math.abs(dy)) {
      setFlickHint(def.id, dx < 0 ? "l" : "r");
      startAction(p, dx < 0 ? "switch_prev" : "switch_next");
    }
  }

  function onButtonUp(e, def) {
    if (editing) {
      if (editDrag && editDrag.pid === e.pointerId) { editDrag = null; saveSettings(); }
      return;
    }
    const p = presses.get(e.pointerId);
    if (!p || p.id !== def.id) return;
    presses.delete(e.pointerId);
    clearTimeout(p.timer);
    if (![...presses.values()].some((q) => q.id === def.id)) {
      btnEls.get(def.id).classList.remove("pressed");
      if (def.flick) setFlickHint(def.id, null);
    }
    if (p.action === null) {
      if (e.type !== "pointerup") return; // キャンセルされたタッチは何もしない
      // 離した位置で方向を判定: 左にはじいた = 前へ, それ以外 (右・タップ) = 次へ
      const dx = e.clientX - p.sx;
      const dy = e.clientY - p.sy;
      const flick = Math.abs(dx) >= FLICK_RELEASE_VMIN * vm() && Math.abs(dx) > Math.abs(dy);
      const a = flick && dx < 0 ? "switch_prev" : "switch_next";
      if (flick) {
        setFlickHint(def.id, dx < 0 ? "l" : "r");
        setTimeout(() => setFlickHint(def.id, null), 150);
      }
      // 「次へ / 前へ」を短く押して離す
      if (isHeld(a)) return;
      sendNow({ t: "d", a });
      haptic(12);
      setTimeout(() => { if (!isHeld(a)) sendNow({ t: "u", a }); }, MIN_HOLD_MS);
      return;
    }
    releaseLater(p.action, p.downAt);
  }

  // 押してからの時間が短すぎる場合は少し待ってから離す
  function releaseLater(action, downAt) {
    const wait = MIN_HOLD_MS - (performance.now() - (downAt || 0));
    const up = () => { if (!isHeld(action)) sendNow({ t: "u", a: action }); };
    if (wait > 0) setTimeout(up, wait); else up();
  }

  function releaseAllButtons() {
    const actions = new Set();
    for (const p of presses.values()) {
      clearTimeout(p.timer);
      if (p.action) actions.add(p.action);
    }
    presses.clear();
    for (const a of actions) sendNow({ t: "u", a });
    for (const el of btnEls.values()) el.classList.remove("pressed", "flick-l", "flick-r");
  }

  // ------------------------------------------------------------------ スティック
  const stick = $("#stick");
  const knob = stick.querySelector(".stick-knob");
  let stickPointer = null;
  let stickCenter = { x: 0, y: 0 };

  const stickHome = () => toPx(settings.stick);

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

  function editStick(e) {
    const x = clamp(e.clientX, 0, innerWidth * 0.45);
    const y = clamp(e.clientY, innerHeight * 0.15, innerHeight);
    settings.stick = fromPx(x, y);
    resetStick();
  }

  const moveZone = $("#move-zone");
  moveZone.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (stickPointer !== null) return;
    moveZone.setPointerCapture(e.pointerId);
    stickPointer = e.pointerId;
    if (editing) { editStick(e); return; }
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
    if (editing) { editStick(e); return; }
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
    camPointers.set(e.pointerId, { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, t0: performance.now() });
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
  // ダブルタップ = 連携スキルのキャンセル (スマホ版と同じ操作)
  let lastTap = null; // { t, x, y }
  const endCam = (e) => {
    const p = camPointers.get(e.pointerId);
    camPointers.delete(e.pointerId);
    if (!p || e.type !== "pointerup" || !settings.doubleTapCancel) return;
    const now = performance.now();
    const isTap = now - p.t0 < 250 && Math.hypot(e.clientX - p.sx, e.clientY - p.sy) < 2.5 * vm();
    if (!isTap) { lastTap = null; return; }
    if (lastTap && now - lastTap.t < 350 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 10 * vm()) {
      lastTap = null;
      sendNow({ t: "d", a: "chain_cancel" });
      setTimeout(() => sendNow({ t: "u", a: "chain_cancel" }), 60);
      haptic(20);
      return;
    }
    lastTap = { t: now, x: e.clientX, y: e.clientY };
  };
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
  window.addEventListener("resize", () => applyLayout());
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
      $("#ed-labels").checked = settings.labels;
      $("#ed-switch-instant").checked = settings.switchInstant;
      $("#ed-dbltap").checked = settings.doubleTapCancel;
      $("#ed-vq").value = settings.videoQuality;
      $("#ed-vfit").value = settings.videoFit;
      $("#ed-vcodec").value = settings.videoCodec;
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
    editor.classList.toggle("right", l.ax === "l");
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
  $("#ed-labels").addEventListener("change", (e) => { settings.labels = e.target.checked; applyLayout(); });
  $("#ed-switch-instant").addEventListener("change", (e) => { settings.switchInstant = e.target.checked; });
  $("#ed-dbltap").addEventListener("change", (e) => { settings.doubleTapCancel = e.target.checked; });
  $("#ed-vq").addEventListener("change", (e) => { settings.videoQuality = e.target.value; sendVideoQuality(); });
  $("#ed-vfit").addEventListener("change", (e) => { settings.videoFit = e.target.value; updateVideo(); });
  $("#ed-vcodec").addEventListener("change", (e) => { settings.videoCodec = e.target.value; sendVideoQuality(); });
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
      return { ...structuredClone(DEFAULT_SETTINGS), ...s, layout: s.layout || {},
        stick: s.stick || structuredClone(DEFAULT_SETTINGS.stick) };
    } catch (_) {
      return structuredClone(DEFAULT_SETTINGS);
    }
  }
  function saveSettings() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(settings)); } catch (_) {}
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }


  // ------------------------------------------------------------------ 映像
  const VQ = {
    low:  { height: 540,  quality: 60 },
    mid:  { height: 720,  quality: 70 },
    high: { height: 1080, quality: 80 },
  };
  const canvas = $("#video");
  const ctx2d = canvas.getContext("2d", { alpha: false, desynchronized: true });
  let serverHasStream = false;
  let serverStreamError = "";
  let vws = null;
  let vRetry = 0;
  let vTimer = null;
  let decoding = false;
  let pending = null;        // { id, blob } 次に描画するフレーム
  let frames = 0;
  let fpsT = performance.now();

  function videoWanted() {
    return settings.video && serverHasStream && !document.hidden && connected;
  }

  function updateVideo() {
    $("#btn-video").classList.toggle("on", settings.video);
    canvas.className = settings.video ? "fit-" + settings.videoFit : "hidden";
    document.body.classList.toggle("video-on", settings.video && serverHasStream);
    if (videoWanted()) {
      if (!vws) openVideo();
    } else {
      closeVideo();
      $("#vstat").textContent = settings.video && connected && !serverHasStream ? "映像なし" : "";
    }
  }

  function openVideo() {
    clearTimeout(vTimer);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${location.host}/video` + (token ? `?token=${encodeURIComponent(token)}` : "");
    const sock = new WebSocket(url);
    sock.binaryType = "arraybuffer";
    vws = sock;
    sock.onopen = () => { vRetry = 0; sendVideoQuality(); };
    // 映像が来ない間もサーバーに切断されないよう定期的に知らせる
    const keep = setInterval(() => {
      if (sock.readyState === 1) sock.send('{"t":"k"}'); else clearInterval(keep);
    }, 2000);
    sock.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        const m = JSON.parse(ev.data);
        if (m.t === "err") { serverStreamError = m.msg; console.warn("video:", m.msg); }
        if (m.t === "info") { console.log("video:", m.desc); serverH264 = !!m.h264; }
        if (m.t === "codec") { activeCodec = m.codec; activeEncoder = m.encoder; }
        if (m.t === "stats") serverStats = m;
        return;
      }
      const dv = new DataView(ev.data);
      const id = dv.getUint32(0);
      const flags = dv.getUint8(4);
      const payload = new Uint8Array(ev.data, 5);
      if (flags & 2) { decodeH264(id, !!(flags & 1), payload); return; }
      const blob = new Blob([payload], { type: "image/jpeg" });
      if (pending) ackFrame(pending.id); // 描画が追いつかない: 古い方は捨てる
      pending = { id, blob };
      if (!decoding) drawNext();
    };
    sock.onclose = () => {
      if (vws === sock) vws = null;
      pending = null;
      resetDecoder();
      if (videoWanted()) {
        vTimer = setTimeout(updateVideo, Math.min(5000, 500 * 2 ** vRetry++));
      }
    };
  }

  function closeVideo() {
    clearTimeout(vTimer);
    if (vws) { const s = vws; vws = null; s.close(); }
    pending = null;
  }

  function ackFrame(id) {
    if (vws && vws.readyState === 1) vws.send(JSON.stringify({ t: "a", n: id }));
  }

  function sendVideoQuality() {
    const q = VQ[settings.videoQuality] || VQ.mid;
    const codec = settings.videoCodec !== "jpeg" && h264Supported && !h264Broken ? "h264" : "jpeg";
    resetDecoder();
    if (vws && vws.readyState === 1) {
      vws.send(JSON.stringify({ t: "q", quality: q.quality, height: q.height, codec }));
    }
  }

  // ---- H.264 (WebCodecs). https か localhost (USB 接続) のときだけ使える
  let h264Supported = false;
  let serverH264 = false;
  let activeCodec = "jpeg";
  let activeEncoder = "";
  let serverStats = null;
  let decoder = null;
  let decoderReady = false;
  let h264Broken = false;   // この端末で H.264 が実際には再生できなかった
  let h264Shown = 0;        // H.264 で表示できたフレーム数
  let h264Errors = 0;
  (async () => {
    if (!window.isSecureContext || !("VideoDecoder" in window)) return;
    try {
      const r = await VideoDecoder.isConfigSupported({ codec: "avc1.42E02A", optimizeForLatency: true });
      h264Supported = !!r.supported;
    } catch (_) {}
    if (h264Supported && vws) sendVideoQuality();
  })();

  function resetDecoder() {
    if (decoder && decoder.state !== "closed") { try { decoder.close(); } catch (_) {} }
    decoder = null;
    decoderReady = false;
  }

  // SPS (NAL type 7) から avc1.PPCCLL のコーデック文字列を作る
  function codecFromSps(data) {
    for (let i = 0; i + 7 < data.length; i++) {
      if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1 && (data[i + 3] & 0x1f) === 7) {
        const hex = (b) => b.toString(16).padStart(2, "0");
        return "avc1." + hex(data[i + 4]) + hex(data[i + 5]) + hex(data[i + 6]);
      }
    }
    return null;
  }

  function decodeH264(id, key, data) {
    if (!decoderReady) {
      if (!key) { ackFrame(id); requestKey(); return; } // キーフレーム待ち
      const codec = codecFromSps(data) || "avc1.42E02A";
      decoder = new VideoDecoder({
        output: (frame) => {
          if (canvas.width !== frame.displayWidth || canvas.height !== frame.displayHeight) {
            canvas.width = frame.displayWidth;
            canvas.height = frame.displayHeight;
          }
          ctx2d.drawImage(frame, 0, 0);
          ackFrame(frame.timestamp);
          frame.close();
          frames++;
          h264Shown++;
        },
        error: (e) => { console.warn("decoder error", e); onDecoderError(); },
      });
      decoder.configure({ codec, optimizeForLatency: true });
      decoderReady = true;
    }
    try {
      decoder.decode(new EncodedVideoChunk({ type: key ? "key" : "delta", timestamp: id, data }));
    } catch (e) {
      console.warn("decode failed", e);
      ackFrame(id);
      onDecoderError();
    }
  }

  function onDecoderError() {
    resetDecoder();
    // 一度も表示できないまま失敗が続く端末では JPEG に切り替える
    if (++h264Errors >= 3 && h264Shown === 0) {
      console.warn("H.264 を再生できないため JPEG に切り替えます");
      h264Broken = true;
      sendVideoQuality();
      return;
    }
    requestKey();
  }

  let lastKeyReq = 0;
  function requestKey() {
    const now = performance.now();
    if (now - lastKeyReq < 300) return;
    lastKeyReq = now;
    if (vws && vws.readyState === 1) vws.send('{"t":"key"}');
  }

  async function drawNext() {
    decoding = true;
    while (pending) {
      const { id, blob } = pending;
      pending = null;
      try {
        const bmp = await createImageBitmap(blob);
        if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
          canvas.width = bmp.width;
          canvas.height = bmp.height;
        }
        ctx2d.drawImage(bmp, 0, 0);
        bmp.close();
        frames++;
      } catch (e) {
        console.warn("frame decode failed", e);
      }
      ackFrame(id);
    }
    decoding = false;
  }

  setInterval(() => {
    const now = performance.now();
    const fps = (frames * 1000) / (now - fpsT);
    frames = 0; fpsT = now;
    if (vws && vws.readyState === 1) {
      const c = activeCodec === "h264" ? "H.264" : "JPEG";
      const mb = serverStats ? ` ${(serverStats.kbps / 1000).toFixed(1)}Mbps` : "";
      $("#vstat").textContent = `${c} ${fps.toFixed(0)}fps${mb}`;
    }
  }, 1000);

  $("#btn-video").addEventListener("click", () => {
    settings.video = !settings.video;
    saveSettings();
    if (settings.video && !serverHasStream && connected) {
      alert("PC 側で映像配信が使えません。\n" + (serverStreamError || "") +
            "\n\nPC で install_stream.bat を実行してからサーバーを起動し直してください。");
    }
    updateVideo();
  });
  document.addEventListener("visibilitychange", updateVideo);

  // ------------------------------------------------------------------ 起動
  buildButtons();
  connect();
  requestWakeLock();
})();
