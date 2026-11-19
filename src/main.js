import "./style.css";
import { PRESETS, render, analyze, cutoffHz, fingerprintFit, REF, BANDS } from "./measure.js";

const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (s, r = document) => r.querySelector(s);
const fmt = (v, d = 1) => (Number.isFinite(v) ? v.toFixed(d).replace("-", "−") : "−∞");
const khz = (f) => (f >= 1000 ? `${(f / 1000).toFixed(2)} kHz` : `${Math.round(f)} Hz`);

/* ---------- hero: what the composer gets instead of sound ---------- */
{
  const cv = $("#hero-canvas");
  const ctx = cv.getContext("2d");
  const cols = [];
  let w = 0, h = 0, t = 0, last = 0;
  const resize = () => {
    const r = cv.getBoundingClientRect();
    const dpr = Math.min(2, devicePixelRatio || 1);
    w = cv.width = Math.round(r.width * dpr);
    h = cv.height = Math.round(r.height * dpr);
  };
  const ROWS = 40;
  const column = (k) => {
    // a made-up "song" whose spectrum the composer only ever sees as numbers
    const beat = Math.max(0, Math.sin(k * 0.39)) ** 6;
    const swell = 0.5 + 0.5 * Math.sin(k * 0.013);
    return Array.from({ length: ROWS }, (_, r) => {
      const fr = r / ROWS;
      const body = Math.exp(-((fr - 0.25 - 0.2 * swell) ** 2) / 0.03) * (0.4 + 0.6 * swell);
      const hat = beat * Math.exp(-((fr - 0.8) ** 2) / 0.01);
      const n = 0.5 + 0.5 * Math.sin(k * 1.7 + r * 2.3) * Math.sin(k * 0.21 + r);
      return Math.min(1, body * 0.9 + hat + 0.12 * n);
    });
  };
  const CW = 9;
  const draw = () => {
    ctx.clearRect(0, 0, w, h);
    const n = Math.ceil(w / CW) + 1;
    while (cols.length < n) cols.push(column(t + cols.length));
    const rh = h / ROWS;
    cols.forEach((c, i) => {
      c.forEach((v, r) => {
        if (v < 0.06) return;
        ctx.fillStyle = `oklch(${0.35 + v * 0.45} ${0.06 + v * 0.14} 290 / ${0.15 + v * 0.7})`;
        ctx.fillRect(w - (i + 1) * CW, h - (r + 1) * rh, CW - 2, rh - 2);
      });
    });
  };
  const readout = $("#hero-readout");
  const tickReadout = () => {
    const c = cols[0] || column(t);
    const e = c.reduce((a, b) => a + b, 0) / c.length;
    const cent = c.reduce((a, v, r) => a + v * r, 0) / Math.max(1e-6, c.reduce((a, b) => a + b, 0));
    const set = (k, v) => { readout.querySelector(`[data-k="${k}"]`).textContent = v; };
    set("lufs", `${fmt(-30 + e * 40)} LUFS`);
    set("peak", `${fmt(Math.min(-0.3, -12 + e * 30))} dBTP`);
    set("cent", khz(150 * Math.pow(2, cent / 4.5)));
    set("crest", `${fmt(6 + (1 - e) * 12)} dB`);
    set("clap", (0.55 + e * 0.4).toFixed(2));
  };
  resize();
  addEventListener("resize", () => { resize(); draw(); });
  draw();
  if (!reduced) {
    let visible = true;
    new IntersectionObserver(([e]) => (visible = e.isIntersecting)).observe(cv);
    const loop = (now) => {
      if (visible && !document.hidden && now - last > 70) {
        last = now;
        t++;
        cols.pop();
        cols.unshift(column(t + 400));
        draw();
        if (t % 6 === 0) tickReadout();
      }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }
}

/* ---------- 01: blind leaf ---------- */
const CRITERIA = [
  { k: "lufs", label: "integrated loudness", lo: -18, hi: -12, show: (v) => `${fmt(v)} LUFS`, range: [-60, 0] },
  { k: "peak", label: "sample peak", lo: -Infinity, hi: -1, show: (v) => `${v > 0 ? "+" : ""}${fmt(v)} dBFS`, range: [-40, 6] },
  { k: "centroid", label: "spectral centroid", lo: 2000, hi: 7000, show: khz, range: [100, 12000], log: true },
  { k: "crest", label: "crest factor", lo: 12, hi: Infinity, show: (v) => `${fmt(v)} dB`, range: [0, 30] },
  { k: "fit", label: "fingerprint fit", lo: 0.7, hi: Infinity, show: (v) => `${Math.round(v * 100)}%`, range: [0, 1] },
];
const bound = (c) =>
  c.lo === -Infinity ? `≤ ${c.show(c.hi)}` : c.hi === Infinity ? `≥ ${c.show(c.lo)}` : `${c.show(c.lo)} … ${c.show(c.hi)}`;

$("#criteria").innerHTML = CRITERIA.map(
  (c) => `<li data-k="${c.k}"><span>${c.label}</span><span>${bound(c)}</span></li>`
).join("");

const form = $("#controls");
const ui = {
  oct: $("#oct"), len: $("#len"), cut: $("#cut"), gain: $("#gain"),
  render: $("#render-btn"), listen: $("#listen-btn"), why: $("#listen-why"),
  meters: $("#meters"), log: $("#log"), fp: $("#fp"),
};
const params = () => ({
  preset: form.querySelector("input[name=preset]:checked").value,
  oct: +ui.oct.value, lenMs: +ui.len.value, cut: +ui.cut.value, gainDb: +ui.gain.value,
});
const syncOutputs = () => {
  const p = params();
  $("#o-oct").textContent = `C${p.oct}`;
  $("#o-len").textContent = `${p.lenMs} ms`;
  $("#o-cut").textContent = khz(cutoffHz(p.cut));
  $("#o-gain").textContent = `${p.gainDb >= 0 ? "+" : "−"}${Math.abs(p.gainDb).toFixed(1)} dB${p.gainDb >= 18 ? " (ceiling)" : ""}`;
};
form.addEventListener("input", syncOutputs);
syncOutputs();

let attempt = 0, failStreak = 0, lastBuf = null, unlocked = false;

const pos = (c, v) => {
  const [a, b] = c.range;
  const f = c.log ? Math.log(Math.max(v, a) / a) / Math.log(b / a) : (v - a) / (b - a);
  return Math.max(0, Math.min(1, Number.isFinite(f) ? f : 0)) * 100;
};

function drawFp(shape) {
  const g = ui.fp.getContext("2d");
  const W = ui.fp.width, H = ui.fp.height, bw = W / BANDS;
  const y = (db) => H - 6 - ((db + 60) / 60) * (H - 12);
  g.clearRect(0, 0, W, H);
  g.fillStyle = "rgba(120, 220, 160, 0.16)";
  REF.forEach(([lo, hi], i) => g.fillRect(i * bw, y(hi), bw, y(lo) - y(hi)));
  if (shape) {
    shape.forEach((v, i) => {
      const ok = v >= REF[i][0] - 0.5 && v <= REF[i][1] + 0.5;
      g.fillStyle = ok ? "#a99cf0" : "#e7816f";
      const top = y(v);
      g.fillRect(i * bw + bw * 0.22, top, bw * 0.56, H - 6 - top);
    });
  }
  g.fillStyle = "#9a93ad";
  g.font = "11px ui-monospace, monospace";
  g.textAlign = "left";
  g.fillText("40 Hz", 4, 12);
  g.textAlign = "right";
  g.fillText("20 kHz", W - 4, 12);
}
drawFp(null);

function unlock(reason) {
  if (unlocked) return;
  unlocked = true;
  ui.listen.disabled = false;
  ui.listen.classList.add("unlocked");
  ui.why.textContent = reason;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  ui.render.disabled = true;
  ui.render.textContent = "Rendering…";
  const p = params();
  try {
    const buf = await render(p);
    lastBuf = buf;
    const m = analyze(buf.getChannelData(0));
    m.fit = fingerprintFit(m.shape);
    window.__lastMeasure = m;
    attempt++;
    const fails = [];
    ui.meters.innerHTML = CRITERIA.map((c) => {
      const v = m[c.k];
      const ok = v >= c.lo && v <= c.hi;
      if (!ok) fails.push(c);
      $(`#criteria li[data-k="${c.k}"]`).dataset.state = ok ? "pass" : "fail";
      const lo = c.lo === -Infinity ? 0 : pos(c, c.lo), hi = c.hi === Infinity ? 100 : pos(c, c.hi);
      return `<div class="meter" data-state="${ok ? "pass" : "fail"}">
        <div class="k">${c.label}</div><div class="v">${c.show(v)}</div>
        <div class="bar"><span class="band" style="left:${lo}%;width:${hi - lo}%"></span><span class="tick" style="left:${pos(c, v)}%"></span></div>
      </div>`;
    }).join("");
    drawFp(m.shape);

    const li = document.createElement("li");
    const pr = PRESETS[p.preset];
    const hints = [];
    if (pr.attack * 1000 > p.lenMs) hints.push(`preset attack ${Math.round(pr.attack * 1000)} ms is longer than the ${p.lenMs} ms notes, so they never reach full level`);
    if (fails.some((c) => c.k === "lufs") && m.lufs < -18 && p.gainDb >= 18) hints.push("the fader is at its +18 dB ceiling, so the fix has to be in the patch, not the volume");
    if (m.peak > -1 && m.lufs < -12 && m.crest > 18) hints.push(`peaks clip before it gets loud: crest is ${fmt(m.crest)} dB, so the sound is too spiky; something with more body gets loud without peaking`);
    if (fails.length === 0) {
      failStreak = 0;
      li.className = "pass";
      li.innerHTML = `<b>#${attempt} PASS</b> <span>${pr.label}, C${p.oct}, ${p.lenMs} ms · all ${CRITERIA.length} checks in range. Folded up into the section.</span>`;
      unlock("Unlocked: the leaf passed. You're the taste gate now: listen, then decide.");
    } else {
      failStreak++;
      li.className = "fail";
      const why = fails.map((c) => `${c.label} ${c.show(m[c.k])} (want ${bound(c)})`).join("; ");
      li.innerHTML = `<b>#${attempt} FAIL</b> <span>${why}.${hints.length ? ` Fed back: ${hints.join("; ")}.` : ""}</span>`;
    }
    ui.log.prepend(li);
    if (failStreak === 3 && !unlocked) {
      const esc = document.createElement("li");
      esc.className = "esc";
      esc.innerHTML = `<b>ESCALATED</b> <span>Failed its own criteria 3 times in a row. Brought to the human, who can listen.</span>`;
      ui.log.prepend(esc);
      unlock("Unlocked by escalation: the human can listen and decide.");
    }
  } catch (err) {
    console.warn(err);
    const li = document.createElement("li");
    li.className = "fail";
    li.textContent = "This browser couldn't render audio offline.";
    ui.log.prepend(li);
  } finally {
    ui.render.disabled = false;
    ui.render.textContent = "Render & measure";
  }
});

let actx = null, playing = null;
ui.listen.addEventListener("click", async () => {
  if (!lastBuf) return;
  actx ||= new AudioContext();
  await actx.resume();
  playing?.stop();
  const src = actx.createBufferSource();
  src.buffer = lastBuf;
  const g = actx.createGain();
  g.gain.value = 0.8;
  src.connect(g).connect(actx.destination);
  src.start();
  playing = src;
  ui.listen.textContent = "Playing the last render…";
  src.onended = () => { if (playing === src) { playing = null; ui.listen.textContent = "Listen (taste gate)"; } };
});

/* ---------- 02: tree ---------- */
{
  const svg = $("#tree-svg");
  const NS = "http://www.w3.org/2000/svg";
  const el = (n, a, p = svg) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); p.appendChild(e); return e; };
  const song = { x: 450, y: 44, label: "song" };
  const secs = [170, 450, 730].map((x, i) => ({ x, y: 150, label: `section_${i}` }));
  const leaves = secs.flatMap((s, i) => [-90, 0, 90].map((dx, j) => ({ x: s.x + dx, y: 250, label: `child_${j}`, parent: i })));
  const edges = [];
  secs.forEach((s) => edges.push(el("path", { class: "edge", d: `M${song.x},${song.y + 18} C${song.x},${s.y - 40} ${s.x},${song.y + 50} ${s.x},${s.y - 16}` })));
  leaves.forEach((l) => { const s = secs[l.parent]; edges.push(el("path", { class: "edge", d: `M${s.x},${s.y + 16} C${s.x},${l.y - 40} ${l.x},${s.y + 40} ${l.x},${l.y - 12}` })); });
  const node = (n, r) => {
    n.c = el("circle", { class: "node", cx: n.x, cy: n.y, r });
    el("text", { x: n.x, y: n.y + r + 16, "text-anchor": "middle" }).textContent = n.label;
  };
  node(song, 18); secs.forEach((s) => node(s, 16)); leaves.forEach((l) => node(l, 12));

  const steps = [...document.querySelectorAll("#tree-steps li")];
  const all = [song, ...secs, ...leaves];
  const reset = () => {
    all.forEach((n) => n.c.setAttribute("class", "node"));
    edges.forEach((e) => e.setAttribute("class", "edge"));
    steps.forEach((s) => s.classList.remove("on"));
  };
  const setN = (n, c) => n.c.setAttribute("class", `node ${c}`);
  const plan = [
    [0, () => setN(song, "on")],
    [1, () => { edges.slice(0, 3).forEach((e) => e.classList.add("on")); secs.forEach((s) => setN(s, "on")); }],
    [1, () => { edges.slice(3).forEach((e) => e.classList.add("on")); leaves.forEach((l) => setN(l, "on")); }],
    [2, () => {}],
    [3, () => leaves.forEach((l, i) => setN(l, i === 4 ? "fail" : "pass"))],
    [5, () => setN(leaves[4], "esc")],
    [5, () => setN(leaves[4], "pass")],
    [4, () => { edges.slice(3).forEach((e) => e.setAttribute("class", "edge up")); secs.forEach((s) => setN(s, "pass")); }],
    [4, () => { edges.slice(0, 3).forEach((e) => e.setAttribute("class", "edge up")); setN(song, "pass"); }],
  ];
  let timer = null;
  const btn = $("#tree-play");
  btn.addEventListener("click", () => {
    clearTimeout(timer);
    reset();
    if (reduced) {
      plan.forEach(([, f]) => f());
      steps.forEach((s) => s.classList.add("on"));
      return;
    }
    let i = 0;
    btn.disabled = true;
    const next = () => {
      if (i >= plan.length) { btn.disabled = false; btn.textContent = "Run it again"; btn.focus(); return; }
      const [st, f] = plan[i++];
      steps.forEach((s, k) => s.classList.toggle("on", k === st));
      f();
      timer = setTimeout(next, 850);
    };
    next();
  });
}

/* ---------- 03: arc ---------- */
{
  const SECS = [
    { n: "intro", d: 40 },
    { n: "build", d: 80, grid: true, note: "Locked grid: an 80 s hypnotic core, with a stated justification" },
    { n: "build · chord turn", d: 40 },
    { n: "drop", d: 40 },
    { n: "breakdown", d: 40 },
    { n: "drop", d: 40 },
    { n: "outro", d: 40 },
  ];
  const SEAMS = {
    120: { ok: false, text: "<b>120 s · build → drop</b>: <span class='bad'>FAIL</span>, spectral centroid ratio <b>2.51</b> across the boundary, an abrupt arrival. Flagged, not auto-fixed: whether a drop should land like that is the human's call." },
    160: { ok: false, text: "<b>160 s · drop → breakdown</b>: <span class='bad'>FAIL</span>, centroid ratio <b>19.57</b>, a near-total spectral collapse. Flagged for the human: an intended vacuum, or something that needs a bridge?" },
  };
  const strip = $("#arc-strip");
  const detail = $("#arc-detail");
  let at = 0;
  const btns = [];
  SECS.forEach((s, i) => {
    const d = document.createElement("div");
    d.className = `sec${s.grid ? " grid" : ""}`;
    d.style.flex = `${s.d} 1 0`;
    d.innerHTML = `<span class="nm">${s.n}</span><span class="du">${s.d} s${s.grid ? " · locked grid" : ""}</span>`;
    if (s.note) d.title = s.note;
    strip.appendChild(d);
    at += s.d;
    if (i < SECS.length - 1) {
      const info = SEAMS[at] || { ok: true, text: `<b>${at} s · ${s.n} → ${SECS[i + 1].n}</b>: <span class='ok'>PASS</span>. <code>review_seam</code> found no excessive jump across the boundary.` };
      const b = document.createElement("button");
      b.type = "button";
      b.className = "seam";
      b.dataset.ok = info.ok ? "1" : "0";
      b.textContent = info.ok ? "·" : "!";
      b.setAttribute("aria-pressed", "false");
      b.setAttribute("aria-label", `Seam at ${at} seconds, ${info.ok ? "pass" : "fail"}`);
      b.addEventListener("click", () => {
        btns.forEach((x) => x.setAttribute("aria-pressed", "false"));
        b.setAttribute("aria-pressed", "true");
        detail.innerHTML = info.text;
      });
      btns.push(b);
      strip.appendChild(b);
    }
  });
  btns[2].click();
}

/* ---------- 04: failures ---------- */
{
  const C = "https://github.com/stcksmsh/deaf-composition/commit/";
  const cards = [
    { h: "Silence looks like everything", n: [["1.0", "cosine similarity, quiet tail ↔ a reference fade-out"]], p: "A near-silent leaf's tail matched a reference track's fade-to-silence perfectly. CLAP maps near-total silence to an almost universal region, so any quiet tail looks in-envelope. Fix: gate near-silent windows out of scoring on both sides, using RMS from the exact windows that get embedded.", tag: "fixed", c: "493b2aeeb6d1a74a6396e469ebeacc4deeb147f8" },
    { h: "Invented parameter names", n: [["539", "real Surge parameter names, none of them given to the model"]], p: "The model made up plausible names like “Master Volume” and “Filter Cutoff”, because nothing told it the real ones. Fix: inject the valid-name list into the prompt and validate before REAPER, not after a ~2 minute live round trip fails.", tag: "fixed", c: "ea472e95819973bd02eeaef18ab2bc546fb286d1" },
    { h: "A pad playing percussion", n: [["−52.1", "LUFS"], ["→ −16.8", "LUFS after re-emission"]], p: "Only pad presets were on offer for a part that needed a fast attack, so the notes ended before the sound arrived. Escalated, the catalog broadened, the failure reason fed back; the second attempt picked a pluck and passed clean.", tag: "fixed", c: "e9e0f4033ad4cdbf8e50212321700eb690e1fd23" },
    { h: "EQ that only cuts can't converge", n: [["2", "passes, then stopped"]], p: "A mix fix swapped one EQ cut for another, which pushed percussion's centroid further past the bass's instead of away. Cutting at a signal's own median frequency doesn't reliably move that median either way. An architectural finding, not a bug; stopped instead of guessing a third time.", tag: "left", c: "aa2b866b9be138f5c25adbc8dc10d40fd885fb1a" },
    { h: "Quiet and catastrophic scored alike", n: [["−42", "LUFS"], ["=", ""], ["−110", "dB"]], p: "The first live orchestration run found near-total digital silence, and a blind spot in the convergence signal: it counted “one reason” the same whether a part was a bit quiet or had no signal at all. Flagged, not chased the same night.", tag: "left", c: "1d065aa85eb48f14f079e30f0d8baa407f780612" },
    { h: "Loops that stop halfway", n: [["~20", "leaves wrote one cycle of a figure"]], p: "The model defaults to a conventional 8–16 bar loop whatever the section's real length, so parts would go silent partway through. Fixed by re-emission with feedback, and by tiling the model's own pattern at its own period.", tag: "fixed" },
    { h: "Notes: none", n: [["6", "leaves emitted no notes"]], p: "The ops validator checked structure and names but never that the notes array was non-empty, so six leaves were silent by construction. It checks now; the six were re-emitted.", tag: "fixed" },
    { h: "Factory presets that don't sound", n: [["3", "silent percussion presets"]], p: "Snare Tight, Drum One and Synth Tom 1 were numerically valid and silent on short notes, found only by live clean-preset testing. Any untested percussion preset is suspect now; Snare Tight was swapped for a metallic pluck.", tag: "fixed" },
  ];
  $("#cards").innerHTML = cards.map((c) => `<article class="card reveal">
    <span class="tag ${c.tag}">${c.tag === "fixed" ? "fixed" : "flagged, left alone"}</span>
    <h3>${c.h}</h3>
    <div class="num">${c.n.map(([b, s]) => `${b ? `<b>${b}</b>` : ""}${s ? `<span>${s}</span>` : ""}`).join("")}</div>
    <p>${c.p}</p>
    ${c.c ? `<a href="${C}${c.c}">commit ${c.c.slice(0, 7)}</a>` : ""}
  </article>`).join("");
}

/* ---------- 05: batching bars ---------- */
{
  const data = [[1, 7.89, 7.89], [5, 5 * 7.89, 8.39], [20, 20 * 7.89, 10.64]];
  const max = 20 * 7.89;
  const host = $("#batch-bars");
  host.innerHTML = `<div class="legend"><span><i style="background:#4a4160"></i>N separate invocations</span><span><i style="background:var(--acc2)"></i>one batched invocation</span></div>` +
    data.map(([n, s, b]) => `<div class="row"><span>N=${n}</span><div class="pair">
      <div class="b sep" data-w="${(s / max) * 100}">${s.toFixed(1)} s</div>
      <div class="b bat" data-w="${(b / max) * 100}">${b.toFixed(2)} s</div></div></div>`).join("");
  const grow = () => host.querySelectorAll(".b").forEach((b) => (b.style.width = `max(${b.dataset.w}%, 4.2rem)`));
  if (reduced) grow();
  else new IntersectionObserver(([e], o) => { if (e.isIntersecting) { grow(); o.disconnect(); } }, { threshold: 0.4 }).observe(host);
}

/* ---------- reveal ---------- */
{
  const els = document.querySelectorAll(".reveal");
  if (reduced || !("IntersectionObserver" in window)) els.forEach((e) => e.classList.add("in"));
  else {
    const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: 0.15 });
    els.forEach((e) => io.observe(e));
  }
}
