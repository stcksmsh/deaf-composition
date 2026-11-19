// Toy render + real-ish measurement. The synth is a stand-in for a Surge XT
// leaf; the analysis follows what the project's return channel measures:
// BS.1770 K-weighted, gated integrated loudness, sample peak, crest factor,
// spectral centroid, plus a coarse band fingerprint (a stand-in for CLAP).

export const SR = 48000;
export const DUR = 4;

export const PRESETS = {
  pad: { label: "Pad", attack: 1.6, release: 0.9, wave: "sawtooth", detune: 9 },
  pluck: { label: "Pluck", attack: 0.002, decay: 0.16, release: 0.04, wave: "sawtooth", detune: 0 },
  bass: { label: "Bass", attack: 0.006, release: 0.05, wave: "square", detune: 0 },
  noise: { label: "Noise", attack: 0.001, decay: 0.045, release: 0.02, wave: "noise" },
};

export const cutoffHz = (t) => 80 * Math.pow(2, (t / 100) * 8);

// 16ths at 120 bpm, a fixed accent pattern (deterministic, so re-renders of
// the same params measure the same).
const STEP = 0.125;
const HITS = [1, 0, 1, 1, 0.6, 0, 1, 0.5, 1, 0, 0.7, 1, 0.6, 1, 0, 0.8];
const NOTES = [0, 3, 7, 10, 7, 3, 0, 12];

export async function render({ preset, oct, lenMs, cut, gainDb }) {
  const p = PRESETS[preset];
  const ctx = new OfflineAudioContext(1, SR * DUR, SR);
  const fader = ctx.createGain();
  fader.gain.value = Math.pow(10, gainDb / 20);
  fader.connect(ctx.destination);
  const len = lenMs / 1000;
  const fc = cutoffHz(cut);
  let noiseBuf = null;
  if (p.wave === "noise") {
    noiseBuf = ctx.createBuffer(1, SR, SR);
    const d = noiseBuf.getChannelData(0);
    let seed = 7;
    for (let i = 0; i < d.length; i++) {
      seed = (seed * 16807) % 2147483647;
      d[i] = (seed / 2147483647) * 2 - 1;
    }
  }
  const steps = Math.floor(DUR / STEP);
  for (let s = 0; s < steps; s++) {
    const vel = HITS[s % HITS.length];
    if (!vel) continue;
    const t = s * STEP;
    const amp = 0.32 * vel;
    const env = ctx.createGain();
    const g = env.gain;
    g.setValueAtTime(0, t);
    // Attack can't finish if the note is shorter than it: that's the bug.
    const atkEnd = Math.min(p.attack, len);
    const peak = amp * Math.min(1, len / p.attack);
    g.linearRampToValueAtTime(peak, t + atkEnd);
    let offLevel = peak;
    if (p.decay) {
      // exponential-ish decay toward zero while the note is held
      const holdEnd = t + len;
      g.setTargetAtTime(0, t + atkEnd, p.decay / 3);
      offLevel = peak * Math.exp((-3 * Math.max(0, len - atkEnd)) / p.decay);
      g.setValueAtTime(Math.max(offLevel, 1e-6), holdEnd);
    } else {
      g.setValueAtTime(peak, t + len);
    }
    g.linearRampToValueAtTime(0, t + len + p.release);

    const filt = ctx.createBiquadFilter();
    filt.type = "lowpass";
    filt.Q.value = 0.9;
    filt.frequency.value = fc;
    filt.connect(env);
    env.connect(fader);

    const stop = t + len + p.release + 0.02;
    if (p.wave === "noise") {
      const src = ctx.createBufferSource();
      src.buffer = noiseBuf;
      const hp = ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 900;
      src.connect(hp).connect(filt);
      src.start(t, (s * 0.137) % 0.5);
      src.stop(stop);
    } else {
      const f = 32.703 * Math.pow(2, oct - 1) * Math.pow(2, NOTES[s % NOTES.length] / 12);
      for (const dt of p.detune ? [-p.detune, p.detune] : [0]) {
        const o = ctx.createOscillator();
        o.type = p.wave;
        o.frequency.value = f;
        o.detune.value = dt;
        const half = ctx.createGain();
        half.gain.value = p.detune ? 0.6 : 1;
        o.connect(half).connect(filt);
        o.start(t);
        o.stop(stop);
      }
    }
  }
  const buf = await ctx.startRendering();
  return buf;
}

function biquad(x, b, a) {
  const y = new Float32Array(x.length);
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < x.length; i++) {
    const v = b[0] * x[i] + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2;
    x2 = x1; x1 = x[i]; y2 = y1; y1 = v; y[i] = v;
  }
  return y;
}

// ITU-R BS.1770-4 K-weighting coefficients at 48 kHz.
const SHELF_B = [1.53512485958697, -2.69169618940638, 1.19839281085285];
const SHELF_A = [1, -1.69065929318241, 0.73248077421585];
const HP_B = [1, -2, 1];
const HP_A = [1, -1.99004745483398, 0.99007225036621];

export function integratedLufs(x) {
  const k = biquad(biquad(x, SHELF_B, SHELF_A), HP_B, HP_A);
  const block = Math.round(0.4 * SR), hop = Math.round(0.1 * SR);
  const zs = [];
  for (let s = 0; s + block <= k.length; s += hop) {
    let acc = 0;
    for (let i = s; i < s + block; i++) acc += k[i] * k[i];
    zs.push(acc / block);
  }
  const L = (z) => -0.691 + 10 * Math.log10(z);
  const abs = zs.filter((z) => z > 0 && L(z) > -70);
  if (!abs.length) return -Infinity;
  const rel = L(abs.reduce((a, b) => a + b, 0) / abs.length) - 10;
  const gated = abs.filter((z) => L(z) > rel);
  return L(gated.reduce((a, b) => a + b, 0) / gated.length);
}

function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let j = 0; j < len / 2; j++) {
        const ar = re[i + j + len / 2] * cr - im[i + j + len / 2] * ci;
        const ai = re[i + j + len / 2] * ci + im[i + j + len / 2] * cr;
        re[i + j + len / 2] = re[i + j] - ar; im[i + j + len / 2] = im[i + j] - ai;
        re[i + j] += ar; im[i + j] += ai;
        const t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
      }
    }
  }
}

export const BANDS = 24;
const F_LO = 40, F_HI = 20000;
export const bandEdges = Array.from({ length: BANDS + 1 }, (_, i) => F_LO * Math.pow(F_HI / F_LO, i / BANDS));

export function analyze(x) {
  let peak = 0, sq = 0;
  for (let i = 0; i < x.length; i++) { const a = Math.abs(x[i]); if (a > peak) peak = a; sq += x[i] * x[i]; }
  const rms = Math.sqrt(sq / x.length);
  const N = 2048, hop = 1024;
  const win = Float32Array.from({ length: N }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (N - 1)));
  const bands = new Float64Array(BANDS);
  let cNum = 0, cDen = 0;
  const re = new Float64Array(N), im = new Float64Array(N);
  for (let s = 0; s + N <= x.length; s += hop) {
    let e = 0;
    for (let i = 0; i < N; i++) { re[i] = x[s + i] * win[i]; im[i] = 0; e += x[s + i] * x[s + i]; }
    if (e / N < 1e-7) continue; // gate near-silence, like the real return channel
    fft(re, im);
    let fn = 0, fd = 0;
    for (let k = 1; k < N / 2; k++) {
      const f = (k * SR) / N;
      const mag = Math.hypot(re[k], im[k]);
      fn += f * mag; fd += mag;
      if (f >= F_LO && f < F_HI) {
        const b = Math.min(BANDS - 1, Math.floor((Math.log(f / F_LO) / Math.log(F_HI / F_LO)) * BANDS));
        bands[b] += mag * mag;
      }
    }
    if (fd > 0) { cNum += (fn / fd) * e; cDen += e; }
  }
  // per-Hz density so wide high bands don't win by width alone
  const dens = Array.from(bands, (p, i) => p / (bandEdges[i + 1] - bandEdges[i]));
  const maxD = Math.max(...dens, 1e-30);
  const shape = dens.map((d) => Math.max(-60, 10 * Math.log10(d / maxD + 1e-12)));
  const db = (v) => (v > 0 ? 20 * Math.log10(v) : -Infinity);
  return {
    lufs: integratedLufs(x),
    peak: db(peak),
    crest: peak > 0 && rms > 0 ? db(peak) - db(rms) : 0,
    centroid: cDen > 0 ? cNum / cDen : 0,
    shape,
  };
}

// Reference envelope for "bright foreground percussion" (relative dB per band,
// [lo, hi]); a toy stand-in for the reference library's CLAP neighbourhood.
export const REF = bandEdges.slice(0, BANDS).map((f0, i) => {
  const fc = Math.sqrt(f0 * bandEdges[i + 1]);
  if (fc < 150) return [-60, -30];
  if (fc < 600) return [-60, -16];
  if (fc < 1500) return [-40, -4];
  if (fc < 9000) return [-22, 0];
  return [-40, 0];
});

export function fingerprintFit(shape) {
  let inside = 0;
  shape.forEach((v, i) => { if (v >= REF[i][0] - 0.5 && v <= REF[i][1] + 0.5) inside++; });
  return inside / shape.length;
}
