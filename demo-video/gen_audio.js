// Synthesizes the soundtrack (music bed + sound effects) from src/timeline.json,
// so every hit lands exactly on a visual cut. No samples, no licensed music.
// Usage: node gen_audio.js  -> public/soundtrack.wav
const fs = require("fs");
const path = require("path");
const T = require("./src/timeline.json");

const SR = 44100;
const DUR = T.total / T.fps;
const N = Math.ceil(DUR * SR);
const L = new Float32Array(N);
const R = new Float32Array(N);
const sec = (f) => f / T.fps;
const BEAT = sec(T.beat); // 0.5 s at 120 bpm
const S = T.scenes;

// Deterministic noise so renders are reproducible.
let seed = 12345;
const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296) * 2 - 1;
const midi = (m) => 440 * Math.pow(2, (m - 69) / 12);

function add(t0, len, fn, gain = 1, pan = 0) {
  const s0 = Math.floor(t0 * SR);
  const n = Math.floor(len * SR);
  const gl = gain * Math.min(1, 1 - pan), gr = gain * Math.min(1, 1 + pan);
  for (let i = 0; i < n; i++) {
    const k = s0 + i;
    if (k < 0 || k >= N) continue;
    const v = fn(i / SR, i);
    L[k] += v * gl;
    R[k] += v * gr;
  }
}

// ---------- instruments ----------
const kick = (t0, g = 1) =>
  add(t0, 0.45, (t) => {
    const f = 45 + 110 * Math.exp(-t * 28);
    const ph = 2 * Math.PI * (45 * t + (110 / 28) * (1 - Math.exp(-t * 28)));
    return Math.sin(ph) * Math.exp(-t * 7) * 0.9 + (t < 0.004 ? rnd() * 0.3 : 0) + 0 * f;
  }, g);

const clap = (t0, g = 1) => {
  let lp = 0;
  add(t0, 0.25, (t) => {
    const env = (t < 0.03 ? Math.exp(-((t * 1000) % 10) / 3) : 1) * Math.exp(-t * 18);
    const n = rnd();
    lp += 0.45 * (n - lp);
    return (n - lp) * env * 0.55;
  }, g);
};

const hat = (t0, g = 1, pan = 0.3) => {
  let prev = 0;
  add(t0, 0.06, (t) => {
    const n = rnd();
    const hp = n - prev;
    prev = n;
    return hp * Math.exp(-t * 70) * 0.25;
  }, g, pan);
};

const bassNote = (t0, len, m, g = 1) => {
  const f = midi(m);
  add(t0, len, (t) => {
    const env = Math.min(1, t * 80) * Math.exp(-t * 2.2) * (t > len - 0.02 ? (len - t) / 0.02 : 1);
    const x = Math.sin(2 * Math.PI * f * t) + 0.35 * Math.sin(4 * Math.PI * f * t);
    return Math.tanh(x * 1.6) * env * 0.42;
  }, g);
};

const padChord = (t0, len, notes, g = 1) => {
  notes.forEach((m, j) => {
    const f = midi(m);
    [-1, 1].forEach((side) => {
      const det = f * (1 + side * 0.004);
      let lp = 0;
      add(t0, len, (t) => {
        const env = Math.min(1, t / 0.35) * Math.min(1, (len - t) / 0.4);
        // soft saw from a few harmonics, then a gentle low-pass
        let x = 0;
        for (let h = 1; h <= 6; h++) x += Math.sin(2 * Math.PI * det * h * t) / h;
        lp += 0.08 * (x - lp);
        return lp * env * 0.05;
      }, g, side * 0.6);
    });
  });
};

const pluck = (t0, m, g = 1, pan = 0) => {
  const f = midi(m);
  add(t0, 0.6, (t) => {
    const env = Math.exp(-t * 7);
    return (Math.sin(2 * Math.PI * f * t) + 0.5 * Math.sin(4 * Math.PI * f * t) * Math.exp(-t * 14)) * env * 0.16;
  }, g, pan);
};

// ---------- sound effects ----------
const stamp = (t0) => {
  // a heavy rubber-stamp thud: low boom + short noise crack
  add(t0, 0.5, (t) => Math.sin(2 * Math.PI * (38 + 60 * Math.exp(-t * 30)) * t) * Math.exp(-t * 9) * 0.9);
  let lp = 0;
  add(t0, 0.12, (t) => { const n = rnd(); lp += 0.3 * (n - lp); return lp * Math.exp(-t * 40) * 0.9; });
};

const chime = (t0, g = 1) => {
  [88, 95, 100].forEach((m, j) =>
    add(t0 + j * 0.06, 1.2, (t) => Math.sin(2 * Math.PI * midi(m) * t) * Math.exp(-t * 4) * 0.12, g, (j - 1) * 0.4));
};

const whoosh = (t0, len = 0.45) => {
  let lp = 0;
  add(t0 - len * 0.7, len, (t) => {
    const p = t / len;
    const a = 0.02 + 0.5 * Math.sin(Math.PI * p);
    const n = rnd();
    lp += a * (n - lp);
    return lp * Math.sin(Math.PI * p) * 0.5;
  }, 1, 0);
};

const impact = (t0, g = 1) => {
  add(t0, 1.8, (t) => Math.sin(2 * Math.PI * (32 + 50 * Math.exp(-t * 12)) * t) * Math.exp(-t * 2.2) * 0.9, g);
  let lp = 0;
  add(t0, 1.5, (t) => { const n = rnd(); lp += 0.05 * (n - lp); return lp * Math.exp(-t * 3) * 0.8; }, g);
};

const riser = (t0, t1) => {
  let lp = 0;
  const len = t1 - t0;
  add(t0, len, (t) => {
    const p = t / len;
    const n = rnd();
    lp += (0.01 + 0.3 * p * p) * (n - lp);
    const tone = Math.sin(2 * Math.PI * (200 + 900 * p * p) * t) * 0.05 * p;
    return (lp * 0.6 + tone) * p * p;
  });
};

// ---------- arrangement ----------
// A minor: Am - F - C - G, one chord per bar (4 beats = 2 s)
const prog = [
  { root: 45, pad: [57, 60, 64, 69] },
  { root: 41, pad: [53, 57, 60, 65] },
  { root: 48, pad: [55, 60, 64, 67] },
  { root: 43, pad: [55, 59, 62, 67] },
];
const darkProg = [prog[0], prog[1], prog[0], prog[1]];
const BAR = 4 * BEAT;
const nBars = Math.ceil(DUR / BAR);
const inRange = (t, a, b) => t >= sec(a) && t < sec(b);

for (let b = 0; b < nBars; b++) {
  const t = b * BAR;
  const tf = t * T.fps;
  const faults = inRange(t, S.faults, S.intro) || inRange(t, S.cheat, S.checks);
  const ch = (faults ? darkProg : prog)[b % 4];
  const end = sec(T.total);
  if (t >= end - 0.01) break;
  const len = Math.min(BAR, end - t);
  const closing = t >= sec(S.close);
  padChord(t, len + 0.3, ch.pad, closing ? 1.3 : 1);

  for (let q = 0; q < 4; q++) {
    const tb = t + q * BEAT;
    const f = tb * T.fps;
    if (tb >= end) break;
    const drumsOff = f >= T.drumsOff[0] && f < T.drumsOff[1];
    const full = (f >= S.pipeline && f < S.cheat) || (f >= S.checks && f < S.close);
    if (f < S.scarce) {
      if (q === 0) kick(tb, 0.55); // heartbeat in the hook
    } else if (!drumsOff && f < S.close) {
      kick(tb, 1);
      if (full && (q === 1 || q === 3)) clap(tb, 0.9);
    }
    // hats: offbeat eighths when the track is full
    if (full) {
      hat(tb + BEAT / 2, 0.9, 0.35);
      hat(tb, 0.45, -0.35);
    }
    // bass pumps on eighths after the hook, except in the breakdown and the outro
    if (f >= S.scarce && !drumsOff && f < S.close) {
      bassNote(tb + BEAT / 2, BEAT / 2 - 0.02, ch.root, faults ? 1.1 : 1);
      bassNote(tb, BEAT / 2 - 0.02, ch.root, 0.8);
    }
    // pluck arpeggio in the main sections
    if (full) {
      const arp = ch.pad.map((m) => m + 12);
      pluck(tb, arp[(q * 2) % 4], 1, -0.25);
      pluck(tb + BEAT / 2, arp[(q * 2 + 1) % 4], 0.8, 0.25);
    }
  }
  void tf;
}

// hook: soft plucks under the opening lines
const H = T.cues;
[H.h1.from, H.h1.from + 14, H.h2.from, H.h2.from + 16, H.h2.from + 34].forEach((f, i) => pluck(sec(f), [69, 72, 76, 81, 84][i], 1.2));

T.stamps.forEach((f) => stamp(sec(f)));
T.flips.forEach((f) => chime(sec(f)));
T.nodes.forEach((f, i) => pluck(sec(f), 81 + [0, 3, 7, 10, 12, 15][i], 1.4, 0));
T.whooshes.forEach((f) => whoosh(sec(f) + 0.35));
T.hits.forEach((f) => impact(sec(f), f === T.punch || f === T.cheatZero ? 1.1 : 0.55));
stamp(sec(T.cheatScore));
riser(sec(T.riser[0]), sec(T.riser[1]));

// ---------- voice: load clips, duck the music under them ----------
const V = new Float32Array(N);
const duck = new Float32Array(N);
for (const [id, c] of Object.entries(T.cues)) {
  const b = fs.readFileSync(path.join(__dirname, "public/voice", `${id}.wav`));
  const n = (b.length - 44) / 2, s0 = Math.round(sec(c.from) * SR);
  for (let i = 0; i < n && s0 + i < N; i++) V[s0 + i] += b.readInt16LE(44 + i * 2) / 32768;
  for (let i = Math.max(0, s0 - 0.12 * SR); i < Math.min(N, s0 + n + 0.1 * SR); i++) duck[i] = 1;
}
// smooth the duck control: 60 ms attack, 350 ms release
const atk = Math.exp(-1 / (0.06 * SR)), rel = Math.exp(-1 / (0.35 * SR));
let d = 0;
for (let i = 0; i < N; i++) { const x = duck[i]; d = x > d ? atk * d + (1 - atk) * x : rel * d + (1 - rel) * x; duck[i] = d; }

// ---------- master: music normalised and ducked, voice on top, soft clip, fades ----------
let peak = 0;
for (let i = 0; i < N; i++) peak = Math.max(peak, Math.abs(L[i]), Math.abs(R[i]));
const pre = 0.55 / peak;
const out = Buffer.alloc(44 + N * 4);
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const fade = Math.min(1, t / 0.3) * Math.min(1, (DUR - t) / 1.5);
  const g = pre * (1 - 0.6 * duck[i]);
  const l = Math.tanh(L[i] * g * 2.3 + V[i] * 1.35) * 0.95 * fade;
  const r = Math.tanh(R[i] * g * 2.3 + V[i] * 1.35) * 0.95 * fade;
  out.writeInt16LE(Math.round(l * 32767), 44 + i * 4);
  out.writeInt16LE(Math.round(r * 32767), 46 + i * 4);
}
out.write("RIFF", 0); out.writeUInt32LE(36 + N * 4, 4); out.write("WAVE", 8);
out.write("fmt ", 12); out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20); out.writeUInt16LE(2, 22);
out.writeUInt32LE(SR, 24); out.writeUInt32LE(SR * 4, 28); out.writeUInt16LE(4, 32); out.writeUInt16LE(16, 34);
out.write("data", 36); out.writeUInt32LE(N * 4, 40);
fs.mkdirSync(path.join(__dirname, "public"), { recursive: true });
fs.writeFileSync(path.join(__dirname, "public/soundtrack.wav"), out);
console.log(`soundtrack.wav: ${DUR.toFixed(1)} s, peak before limiter ${peak.toFixed(2)}`);
