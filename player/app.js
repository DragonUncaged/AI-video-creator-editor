(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const video = $("video");
  const viewer = $("viewer");
  const hit = $("hit");
  const boxesEl = $("boxes");
  const composer = $("composer");
  const textarea = $("composer-text");
  const timeline = $("timeline");

  const S = {
    state: null,
    version: undefined, // undefined = never loaded, null = no preview yet
    comments: [],
    commentsKey: "",
    timelineKey: "",
    filter: "open",
    selected: null,
    composing: null, // { t, box }
    drag: null,
    drafts: {}, // reply drafts by comment id
    scrubbing: false,
    offline: false,
  };

  // ---------------------------------------------------------------- helpers

  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const fps = () => (S.state && S.state.fps) || 30;

  function duration() {
    if (isFinite(video.duration) && video.duration > 0) return video.duration;
    return (S.state && S.state.duration) || 0;
  }

  function fmt(t, tenths = true) {
    if (!isFinite(t) || t < 0) t = 0;
    const whole = tenths ? Math.floor(t * 10) / 10 : Math.floor(t);
    const h = Math.floor(whole / 3600);
    const m = Math.floor((whole % 3600) / 60);
    const s = whole % 60;
    const ss = tenths ? s.toFixed(1).padStart(4, "0") : String(Math.floor(s)).padStart(2, "0");
    const mm = String(m).padStart(2, "0");
    return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      cache: "no-store",
      headers: opts.body ? { "Content-Type": "application/json" } : {},
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  let toastTimer = 0;
  function toast(msg, isError = false) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.toggle("error", isError);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), isError ? 4000 : 2200);
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  // Where the frame actually sits inside the viewer (object-fit: contain letterboxing).
  function contentRect() {
    const cw = viewer.clientWidth;
    const ch = viewer.clientHeight;
    const vw = video.videoWidth || (S.state && S.state.width) || 16;
    const vh = video.videoHeight || (S.state && S.state.height) || 9;
    const scale = Math.min(cw / vw, ch / vh);
    const w = vw * scale;
    const h = vh * scale;
    return { x: (cw - w) / 2, y: (ch - h) / 2, w, h };
  }

  function capture(node, id) {
    try {
      node.setPointerCapture(id);
    } catch (_) {
      /* synthetic or finished pointer */
    }
  }

  function release(node, id) {
    try {
      if (node.hasPointerCapture(id)) node.releasePointerCapture(id);
    } catch (_) {
      /* already released */
    }
  }

  function localPoint(e) {
    const b = viewer.getBoundingClientRect();
    return { x: e.clientX - b.left, y: e.clientY - b.top };
  }

  // ---------------------------------------------------------------- state & polling

  async function poll() {
    try {
      const st = await api("/api/state");
      if (S.offline) toast("Reconnected");
      S.offline = false;
      applyState(st);
    } catch (err) {
      if (!S.offline) toast("Lost connection to vedit review", true);
      S.offline = true;
    } finally {
      setTimeout(poll, 2000);
    }
  }

  function applyState(st) {
    S.state = st;
    renderHeader(st);

    if (st.version !== S.version) {
      const isUpdate = S.version !== undefined && S.version !== null && st.version;
      S.version = st.version;
      loadVideo(st.version, isUpdate);
    }

    const tKey = JSON.stringify([st.segments, st.chapters, st.duration]);
    if (tKey !== S.timelineKey) {
      S.timelineKey = tKey;
      renderTimeline();
    }

    const cKey = JSON.stringify(st.comments);
    if (cKey !== S.commentsKey) {
      S.commentsKey = cKey;
      S.comments = st.comments || [];
      renderComments();
      renderPins();
      renderBoxes();
    }
  }

  function loadVideo(version, isUpdate) {
    $("empty").hidden = !!version;
    if (!version) {
      video.removeAttribute("src");
      video.load();
      renderTimeline();
      renderPins();
      updateTime();
      return;
    }
    const t = video.currentTime || 0;
    const wasPlaying = !video.paused && !video.ended;
    video.src = `/media/preview.mp4?v=${encodeURIComponent(version)}`;
    video.addEventListener(
      "loadedmetadata",
      () => {
        if (isUpdate) {
          video.currentTime = clamp(t, 0, Math.max(0, video.duration - 0.01));
          if (wasPlaying) video.play().catch(() => {});
          toast("New preview loaded");
        }
        renderTimeline();
        renderPins();
        updateTime();
        renderBoxes();
      },
      { once: true }
    );
  }

  // ---------------------------------------------------------------- header

  function chip(node, label, st) {
    node.className = "chip";
    node.title = "";
    if (!st) {
      node.textContent = `${label}: not started`;
      return;
    }
    if (st.updated) node.title = `Updated ${new Date(st.updated * 1000).toLocaleTimeString()}`;
    if (st.state === "done") {
      node.classList.add("ready");
      node.textContent = `${label} ready`;
    } else if (st.state === "failed") {
      node.classList.add("failed");
      node.textContent = `${label} failed`;
      if (st.errors && st.errors.length) node.title = st.errors.map((e) => `${e.id}: ${e.error.split("\n").pop()}`).join("\n");
    } else {
      node.classList.add("busy");
      node.textContent = `${label}: ${st.done ?? 0}/${st.total ?? "?"} chunks`;
    }
  }

  function renderHeader(st) {
    const title = st.title || st.slug || "Review";
    $("title").textContent = title;
    document.title = `Review · ${title}`;
    const fmtLabel = st.format === "short" ? "Short 9:16" : "Long 16:9";
    const cuts = Math.max(0, (st.segments || []).length - 1);
    $("meta").textContent = [st.slug, fmtLabel, st.version ? `${cuts} cuts` : null].filter(Boolean).join("  ·  ");
    const r = st.render || {};
    chip($("chip-preview"), "Preview", r.preview);
    chip($("chip-final"), st.format === "short" ? "Final" : "4K", r.final);
  }

  // ---------------------------------------------------------------- transport & timeline

  function updateTime() {
    const d = duration();
    const t = video.currentTime || 0;
    $("cur").textContent = fmt(t);
    $("dur").textContent = fmt(d);
    const pct = d ? clamp(t / d, 0, 1) * 100 : 0;
    $("playhead").style.left = `${pct}%`;
    $("progress").style.width = `${pct}%`;
  }

  let raf = 0;
  function tick() {
    updateTime();
    if (!video.paused) raf = requestAnimationFrame(tick);
  }

  function cuts() {
    return (S.state && S.state.segments ? S.state.segments : [])
      .map((s) => s.out_start)
      .filter((t) => t > 0.001)
      .sort((a, b) => a - b);
  }

  function renderTimeline() {
    const d = duration();
    const ticks = $("ticks");
    ticks.replaceChildren();
    const chapters = $("chapters");
    chapters.replaceChildren();
    if (!d || !S.version) return;
    for (const t of cuts()) {
      const n = el("div", "tick");
      n.style.left = `${(t / d) * 100}%`;
      ticks.appendChild(n);
    }
    for (const c of (S.state && S.state.chapters) || []) {
      const n = el("div", "chapter");
      n.style.left = `${(c.t / d) * 100}%`;
      chapters.appendChild(n);
    }
    updateTime();
  }

  function renderPins() {
    const pins = $("pins");
    pins.replaceChildren();
    const d = duration();
    if (!d || !S.version) return;
    for (const c of S.comments) {
      const n = el("div", `pin ${c.status}${c.id === S.selected ? " selected" : ""}`);
      n.style.left = `${clamp(c.t / d, 0, 1) * 100}%`;
      n.title = `${fmt(c.t)}  ${c.text}`;
      n.addEventListener("pointerdown", (e) => e.stopPropagation());
      n.addEventListener("click", (e) => {
        e.stopPropagation();
        selectComment(c.id);
      });
      pins.appendChild(n);
    }
  }

  function chapterAt(t) {
    let name = "";
    for (const c of (S.state && S.state.chapters) || []) if (c.t <= t + 1e-3) name = c.title;
    return name;
  }

  function timelineTime(e) {
    const b = timeline.getBoundingClientRect();
    return clamp((e.clientX - b.left) / b.width, 0, 1) * duration();
  }

  timeline.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !duration()) return;
    S.scrubbing = true;
    capture(timeline, e.pointerId);
    video.currentTime = timelineTime(e);
    updateTime();
  });
  timeline.addEventListener("pointermove", (e) => {
    const d = duration();
    if (!d) return;
    const t = timelineTime(e);
    if (S.scrubbing) {
      video.currentTime = t;
      updateTime();
    }
    const hover = $("hover");
    hover.hidden = false;
    hover.style.left = `${(t / d) * 100}%`;
    $("hover-time").textContent = fmt(t);
    $("hover-label").textContent = chapterAt(t);
  });
  timeline.addEventListener("pointerup", (e) => {
    S.scrubbing = false;
    release(timeline, e.pointerId);
  });
  timeline.addEventListener("pointerleave", () => {
    if (!S.scrubbing) $("hover").hidden = true;
  });

  function togglePlay() {
    if (!S.version) return;
    if (video.paused || video.ended) {
      if (S.composing && !textarea.value.trim()) closeComposer();
      video.play().catch(() => {});
    } else {
      video.pause();
    }
  }

  function seekTo(t) {
    video.currentTime = clamp(t, 0, Math.max(0, duration() - 0.001));
    updateTime();
  }

  function seekBy(dt) {
    seekTo((video.currentTime || 0) + dt);
  }

  function step(frames) {
    video.pause();
    seekBy(frames / fps());
  }

  function jumpCut(dir) {
    const t = video.currentTime || 0;
    const points = [0, ...cuts()];
    if (dir > 0) {
      const next = points.find((p) => p > t + 0.02);
      if (next !== undefined) seekTo(next);
    } else {
      const prev = points.filter((p) => p < t - 0.05).pop();
      seekTo(prev !== undefined ? prev : 0);
    }
  }

  $("play").addEventListener("click", togglePlay);
  $("note-btn").addEventListener("click", () => {
    if (!S.version) return;
    video.pause();
    openComposer(video.currentTime, null);
  });

  video.addEventListener("play", () => {
    $("play").classList.add("playing");
    $("play").setAttribute("aria-label", "Pause");
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(tick);
    renderBoxes();
  });
  video.addEventListener("pause", () => {
    $("play").classList.remove("playing");
    $("play").setAttribute("aria-label", "Play");
    updateTime();
    renderBoxes();
  });
  video.addEventListener("timeupdate", updateTime);
  video.addEventListener("seeked", () => {
    updateTime();
    renderBoxes();
  });
  video.addEventListener("durationchange", () => {
    renderTimeline();
    renderPins();
  });

  // ---------------------------------------------------------------- boxes on the frame

  function addBox(rect, box, cls, label) {
    const n = el("div", `box ${cls}`);
    const x = rect.x + box[0] * rect.w;
    const y = rect.y + box[1] * rect.h;
    n.style.left = `${x}px`;
    n.style.top = `${y}px`;
    n.style.width = `${Math.max(2, box[2] * rect.w)}px`;
    n.style.height = `${Math.max(2, box[3] * rect.h)}px`;
    if (y < 22) n.classList.add("below");
    if (label) n.appendChild(el("span", "box-label", label));
    boxesEl.appendChild(n);
  }

  function renderBoxes() {
    boxesEl.replaceChildren();
    if (!S.version) return;
    const rect = contentRect();
    if (S.drag && S.drag.moved) {
      addBox(rect, dragBox(), "draft");
      return;
    }
    if (S.composing && S.composing.box) {
      addBox(rect, S.composing.box, "draft");
      return;
    }
    if (!video.paused) return;
    const t = video.currentTime || 0;
    const near = Math.max(1.5 / fps(), 0.08);
    for (const c of S.comments) {
      if (!c.box) continue;
      const selected = c.id === S.selected;
      if (Math.abs(c.t - t) <= near || (selected && Math.abs(c.t - t) <= 0.6)) {
        addBox(rect, c.box, `${c.status}${selected ? " selected" : ""}`, `${c.id}  ${fmt(c.t)}`);
      }
    }
  }

  window.addEventListener("resize", () => {
    renderBoxes();
    if (S.composing) positionComposer();
  });

  // ---------------------------------------------------------------- drawing a note

  function dragBox() {
    const r = contentRect();
    const d = S.drag;
    const x0 = (Math.min(d.x0, d.x1) - r.x) / r.w;
    const y0 = (Math.min(d.y0, d.y1) - r.y) / r.h;
    const x1 = (Math.max(d.x0, d.x1) - r.x) / r.w;
    const y1 = (Math.max(d.y0, d.y1) - r.y) / r.h;
    const round = (v) => Math.round(clamp(v, 0, 1) * 10000) / 10000;
    const bx = round(x0);
    const by = round(y0);
    return [bx, by, round(x1 - bx), round(y1 - by)];
  }

  function clampToFrame(p) {
    const r = contentRect();
    return { x: clamp(p.x, r.x, r.x + r.w), y: clamp(p.y, r.y, r.y + r.h) };
  }

  hit.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !S.version) return;
    e.preventDefault();
    video.pause();
    const p = clampToFrame(localPoint(e));
    S.drag = { x0: p.x, y0: p.y, x1: p.x, y1: p.y, moved: false };
    capture(hit, e.pointerId);
  });

  hit.addEventListener("pointermove", (e) => {
    if (!S.drag) return;
    const p = clampToFrame(localPoint(e));
    S.drag.x1 = p.x;
    S.drag.y1 = p.y;
    if (Math.hypot(p.x - S.drag.x0, p.y - S.drag.y0) > 5) S.drag.moved = true;
    if (S.drag.moved) renderBoxes();
  });

  function endDrag(e) {
    if (!S.drag) return;
    release(hit, e.pointerId);
    if (e.type === "pointerup") {
      const p = clampToFrame(localPoint(e));
      S.drag.x1 = p.x;
      S.drag.y1 = p.y;
      if (Math.hypot(p.x - S.drag.x0, p.y - S.drag.y0) > 5) S.drag.moved = true;
    }
    let box = S.drag.moved ? dragBox() : null;
    if (box && (box[2] < 0.005 || box[3] < 0.005)) box = null;
    const moved = S.drag.moved;
    S.drag = null;
    if (S.composing) {
      // While writing a note, a new drag re-targets the box; a plain click outside cancels an empty note.
      if (moved && box) {
        S.composing.box = box;
        $("composer-hint").textContent = "Marked region";
        renderBoxes();
        positionComposer();
        textarea.focus();
      } else if (!textarea.value.trim()) {
        closeComposer();
      } else {
        textarea.focus();
      }
      return;
    }
    openComposer(video.currentTime || 0, box);
  }
  hit.addEventListener("pointerup", endDrag);
  hit.addEventListener("pointercancel", () => {
    S.drag = null;
    renderBoxes();
  });

  function openComposer(t, box) {
    if (!S.version) return;
    S.composing = { t, box };
    S.selected = null;
    $("composer-time").textContent = fmt(t);
    $("composer-hint").textContent = box ? "Marked region" : "Whole frame";
    textarea.value = "";
    composer.hidden = false;
    $("composer-save").disabled = false;
    positionComposer();
    renderBoxes();
    renderComments();
    renderPins();
    requestAnimationFrame(() => textarea.focus());
  }

  function closeComposer() {
    stopMic();
    S.composing = null;
    composer.hidden = true;
    textarea.blur();
    renderBoxes();
  }

  function positionComposer() {
    if (!S.composing) return;
    const r = contentRect();
    const cw = viewer.clientWidth;
    const ch = viewer.clientHeight;
    const W = composer.offsetWidth;
    const H = composer.offsetHeight;
    const gap = 12;
    let x;
    let y;
    const box = S.composing.box;
    if (box) {
      const bx = r.x + box[0] * r.w;
      const by = r.y + box[1] * r.h;
      const bw = box[2] * r.w;
      const bh = box[3] * r.h;
      if (bx + bw + gap + W <= cw - 8) {
        x = bx + bw + gap;
        y = by;
      } else if (bx - gap - W >= 8) {
        x = bx - gap - W;
        y = by;
      } else {
        x = bx;
        y = by + bh + gap;
        if (y + H > ch - 8) y = by - H - gap;
      }
    } else {
      x = r.x + r.w / 2 - W / 2;
      y = r.y + r.h - H - 28;
    }
    composer.style.left = `${clamp(x, 8, Math.max(8, cw - W - 8))}px`;
    composer.style.top = `${clamp(y, 8, Math.max(8, ch - H - 8))}px`;
  }

  async function submitComposer() {
    if (!S.composing) return;
    const text = textarea.value.trim();
    if (!text) {
      textarea.focus();
      return;
    }
    const { t, box } = S.composing;
    $("composer-save").disabled = true;
    stopMic();
    try {
      const c = await api("/api/comments", { method: "POST", body: JSON.stringify({ t, box, text }) });
      S.comments = [...S.comments.filter((x) => x.id !== c.id), c];
      S.commentsKey = "";
      closeComposer();
      S.selected = c.id;
      renderComments();
      renderPins();
      renderBoxes();
      toast(`Saved ${c.id} at ${fmt(c.t)}`);
    } catch (err) {
      $("composer-save").disabled = false;
      toast(`Could not save: ${err.message}`, true);
    }
  }

  composer.addEventListener("submit", (e) => {
    e.preventDefault();
    submitComposer();
  });
  $("composer-cancel").addEventListener("click", closeComposer);
  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      submitComposer();
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeComposer();
    }
    e.stopPropagation();
  });

  // ---------------------------------------------------------------- dictation

  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  if (SR) $("mic").hidden = false;

  function startMic() {
    if (!SR || rec) return;
    rec = new SR();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = navigator.language || "en-US";
    const base = textarea.value.trim() ? textarea.value.replace(/\s*$/, " ") : "";
    rec.onresult = (ev) => {
      let text = "";
      for (let i = 0; i < ev.results.length; i++) text += ev.results[i][0].transcript;
      textarea.value = base + text.trimStart();
    };
    rec.onerror = (ev) => {
      if (ev.error !== "aborted" && ev.error !== "no-speech") toast(`Dictation stopped: ${ev.error}`, true);
    };
    rec.onend = () => {
      rec = null;
      $("mic").classList.remove("live");
    };
    try {
      rec.start();
      $("mic").classList.add("live");
      textarea.focus();
    } catch (err) {
      rec = null;
      toast("Dictation is not available here", true);
    }
  }

  function stopMic() {
    if (rec) rec.stop();
  }

  $("mic").addEventListener("click", () => (rec ? stopMic() : startMic()));

  // ---------------------------------------------------------------- sidebar

  function selectComment(id) {
    const c = S.comments.find((x) => x.id === id);
    if (!c) return;
    if (S.composing && !textarea.value.trim()) closeComposer();
    S.selected = id;
    video.pause();
    seekTo(c.t);
    renderComments();
    renderPins();
    renderBoxes();
    const card = document.querySelector(`.card[data-id="${id}"]`);
    if (card) card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function setStatus(id, status) {
    try {
      const c = await api(`/api/comments/${id}`, { method: "PATCH", body: JSON.stringify({ status }) });
      S.comments = S.comments.map((x) => (x.id === id ? c : x));
      S.commentsKey = "";
      renderComments();
      renderPins();
      renderBoxes();
      const label = { fixed: "Marked fixed", wontfix: "Marked won't fix", open: "Reopened" }[status];
      toast(`${label}: ${id}`);
    } catch (err) {
      toast(`Could not update ${id}: ${err.message}`, true);
    }
  }

  async function sendReply(id, text) {
    try {
      const c = await api(`/api/comments/${id}/reply`, { method: "POST", body: JSON.stringify({ text }) });
      S.comments = S.comments.map((x) => (x.id === id ? c : x));
      delete S.drafts[id];
      S.commentsKey = "";
      renderComments();
    } catch (err) {
      toast(`Could not reply: ${err.message}`, true);
    }
  }

  function card(c) {
    const li = el("li", `card ${c.status}${c.id === S.selected ? " selected" : ""}`);
    li.dataset.id = c.id;
    li.addEventListener("click", (e) => {
      if (e.target.closest("button, input, form, a")) return;
      if (S.selected !== c.id) selectComment(c.id);
    });

    const head = el("div", "card-head");
    const ts = el("button", "ts", fmt(c.t, false));
    ts.title = `Go to ${fmt(c.t)}`;
    ts.addEventListener("click", () => selectComment(c.id));
    head.appendChild(ts);
    const idText = [c.id, c.segment].filter(Boolean).join(" · ");
    const stale = c.preview_version && S.version && c.preview_version !== S.version;
    const cid = el("span", "cid", stale ? `${idText} · earlier preview` : idText);
    if (stale) cid.title = "Left on an earlier preview. The frame may have changed since.";
    head.appendChild(cid);
    const pillText = { open: "Open", fixed: "Fixed", wontfix: "Won't fix" }[c.status] || c.status;
    head.appendChild(el("span", `pill ${c.status}`, pillText));
    li.appendChild(head);

    const body = el("div", "card-body");
    body.appendChild(el("div", "card-text", c.text));
    if (c.frame) {
      const img = el("img", "thumb");
      img.src = `${c.frame}?v=${Math.round(c.created || 0)}`;
      img.alt = `Frame for ${c.id}`;
      img.loading = "lazy";
      img.addEventListener("click", () => selectComment(c.id));
      body.appendChild(img);
    }
    li.appendChild(body);

    if (c.replies && c.replies.length) {
      const ul = el("ul", "replies");
      for (const r of c.replies) {
        const fromAgent = r.by !== "you";  // older comments store "claude", newer ones "agent"
        const item = el("li", `reply ${fromAgent ? "agent" : "you"}`);
        item.appendChild(el("span", "by", fromAgent ? "Editor" : "You"));
        item.appendChild(document.createTextNode(r.text));
        ul.appendChild(item);
      }
      li.appendChild(ul);
    }

    const actions = el("div", "card-actions");
    if (c.status === "open") {
      const fix = el("button", "btn ghost", "Mark fixed");
      fix.addEventListener("click", () => setStatus(c.id, "fixed"));
      const wont = el("button", "btn ghost", "Won't fix");
      wont.addEventListener("click", () => setStatus(c.id, "wontfix"));
      actions.append(fix, wont);
    } else {
      const reopen = el("button", "btn ghost", "Reopen");
      reopen.addEventListener("click", () => setStatus(c.id, "open"));
      actions.append(reopen);
    }
    li.appendChild(actions);

    if (c.id === S.selected) {
      const form = el("form", "reply-form");
      const input = el("input");
      input.placeholder = "Reply";
      input.dataset.reply = c.id;
      input.value = S.drafts[c.id] || "";
      input.addEventListener("input", () => (S.drafts[c.id] = input.value));
      input.addEventListener("keydown", (e) => {
        if (e.key === "Escape") input.blur();
        e.stopPropagation();
      });
      const send = el("button", "btn small", "Reply");
      send.type = "submit";
      form.append(input, send);
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (text) sendReply(c.id, text);
      });
      li.appendChild(form);
    }
    return li;
  }

  function renderComments() {
    const list = [...S.comments].sort((a, b) => a.t - b.t || a.id.localeCompare(b.id));
    const open = list.filter((c) => c.status === "open");
    $("count-open").textContent = open.length;
    $("count-all").textContent = list.length;
    const shown = S.filter === "open" ? open : list;

    // Keep focus and caret in a reply box across re-renders.
    const active = document.activeElement;
    const focusId = active && active.dataset ? active.dataset.reply : null;
    const caret = focusId ? [active.selectionStart, active.selectionEnd] : null;

    const ol = $("comments");
    ol.replaceChildren(...shown.map(card));
    const empty = $("no-comments");
    empty.hidden = shown.length > 0;
    if (!shown.length) {
      empty.textContent =
        list.length && S.filter === "open"
          ? "Nothing open. Every note is fixed or set aside."
          : "Click the video to leave a note. Drag to mark the part of the frame you mean.";
    }

    if (focusId) {
      const input = ol.querySelector(`input[data-reply="${focusId}"]`);
      if (input) {
        input.focus();
        if (caret) input.setSelectionRange(caret[0], caret[1]);
      }
    }
  }

  document.querySelectorAll(".tab").forEach((tab) =>
    tab.addEventListener("click", () => {
      S.filter = tab.dataset.filter;
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
      renderComments();
    })
  );

  function nextOpen() {
    const open = S.comments.filter((c) => c.status === "open").sort((a, b) => a.t - b.t || a.id.localeCompare(b.id));
    if (!open.length) {
      toast("No open notes");
      return;
    }
    const t = video.currentTime || 0;
    const cur = open.findIndex((c) => c.id === S.selected);
    let next = open.find((c) => c.t > t + 0.05);
    if (cur >= 0 && open[cur + 1] && Math.abs(open[cur].t - t) < 0.1) next = open[cur + 1];
    selectComment((next || open[0]).id);
  }

  // ---------------------------------------------------------------- keyboard

  // Mouse clicks shouldn't leave buttons focused, or Space would press them instead of playing.
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b && e.detail > 0) b.blur();
  });

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    switch (e.key) {
      case " ":
        e.preventDefault();
        togglePlay();
        break;
      case "ArrowLeft":
        e.preventDefault();
        seekBy(e.shiftKey ? -10 : -2);
        break;
      case "ArrowRight":
        e.preventDefault();
        seekBy(e.shiftKey ? 10 : 2);
        break;
      case ",":
        e.preventDefault();
        step(-1);
        break;
      case ".":
        e.preventDefault();
        step(1);
        break;
      case "c":
      case "C":
        if (!S.version) return;
        e.preventDefault();
        video.pause();
        openComposer(video.currentTime || 0, null);
        break;
      case "[":
        e.preventDefault();
        jumpCut(-1);
        break;
      case "]":
        e.preventDefault();
        jumpCut(1);
        break;
      case "n":
      case "N":
        e.preventDefault();
        nextOpen();
        break;
      case "Escape":
        if (S.composing) closeComposer();
        else if (S.selected) {
          S.selected = null;
          renderComments();
          renderPins();
          renderBoxes();
        }
        break;
      default:
        break;
    }
  });

  // ---------------------------------------------------------------- start

  renderComments();
  updateTime();
  poll();
})();
