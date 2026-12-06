// Speaks every cue of script.json (Kokoro neural TTS, or a macOS voice), cleans each clip, and builds
// src/timeline.json from the clip lengths: scenes start where the narration needs them,
// and every visual event (stamp, card flip, pipeline step) sits on the cue that names it.
// Usage: node build_timeline.js            (picks the best installed Premium/Enhanced voice)
//        TTS_VOICE=am_michael node build_timeline.js   (Kokoro voice)
//        ENGINE=say VOICE="Ava (Premium)" node build_timeline.js
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const FPS = 30;
const dir = __dirname;
const script = JSON.parse(fs.readFileSync(path.join(dir, "script.json"), "utf8"));
const data = JSON.parse(fs.readFileSync(path.join(dir, "src/data.json"), "utf8"));

// ---------- voice ----------
// Default: Kokoro (open-source neural TTS, local) if installed in .tts/, voice TTS_VOICE
// (default af_heart). Otherwise the best macOS Premium voice, else a placeholder.
const kokoro = fs.existsSync(path.join(dir, ".tts/bin/python")) && fs.existsSync(path.join(dir, "tts-models/voices-v1.0.bin"))
  && process.env.ENGINE !== "say";
let voice, placeholder = false;
if (kokoro) {
  voice = process.env.TTS_VOICE || "af_heart";
} else {
  const voices = execFileSync("say", ["-v", "?"], { encoding: "utf8" })
    .split("\n").map((l) => l.split(/\s{2,}/)[0].trim()).filter(Boolean);
  const prefer = ["Ava (Premium)", "Zoe (Premium)", "Evan (Premium)", "Nathan (Premium)", "Joelle (Premium)", "Noelle (Premium)", "Tom (Premium)"];
  voice = process.env.VOICE || prefer.find((v) => voices.includes(v))
    || voices.find((v) => /\(Premium\)/.test(v)) || voices.find((v) => /\(Enhanced\)/.test(v));
  placeholder = !voice;
  if (!voice) voice = "Samantha";
}
console.log(`voice: ${kokoro ? "Kokoro " : "macOS "}${voice}${placeholder ? "  (PLACEHOLDER)" : ""}`);

const fill = (s) => s.replace(/\{(\w+)\}/g, (_, k) => {
  const v = { f2p: data.example_f2p, existing: data.existing_tests.toLocaleString("en-US"), mmin: data.mutation_min,
    mmax: data.mutation_max, audit: data.audit_checks, total: data.tasks_total }[k] ?? data[k];
  if (v === undefined) throw new Error(`unknown placeholder {${k}}`);
  return String(v);
});

// ---------- speak + clean each cue ----------
const vdir = path.join(dir, "public/voice");
fs.rmSync(vdir, { recursive: true, force: true });
fs.mkdirSync(vdir, { recursive: true });
const tmp = fs.mkdtempSync(path.join(require("os").tmpdir(), "tf-vo-"));
const rate = process.env.RATE || (placeholder ? "185" : "178");
// Clip clean-up in plain JS (the bundled ffmpeg has no audio effects): trim silence,
// high-pass at 80 Hz, gentle compression, normalise to -3 dBFS, write mono 16-bit WAV.
function readWav(file) {
  const b = fs.readFileSync(file);
  let o = 12, fmt, data;
  while (o < b.length) {
    const id = b.toString("ascii", o, o + 4), n = b.readUInt32LE(o + 4);
    if (id === "fmt ") fmt = { ch: b.readUInt16LE(o + 10), sr: b.readUInt32LE(o + 12) };
    if (id === "data") data = b.subarray(o + 8, o + 8 + n);
    o += 8 + n + (n % 2);
  }
  const n = data.length / 2 / fmt.ch, x = new Float32Array(n);
  for (let i = 0; i < n; i++) x[i] = data.readInt16LE(i * 2 * fmt.ch) / 32768;
  return { x, sr: fmt.sr };
}
function writeWav(file, x, sr) {
  const out = Buffer.alloc(44 + x.length * 2);
  out.write("RIFF", 0); out.writeUInt32LE(36 + x.length * 2, 4); out.write("WAVE", 8);
  out.write("fmt ", 12); out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20); out.writeUInt16LE(1, 22);
  out.writeUInt32LE(sr, 24); out.writeUInt32LE(sr * 2, 28); out.writeUInt16LE(2, 32); out.writeUInt16LE(16, 34);
  out.write("data", 36); out.writeUInt32LE(x.length * 2, 40);
  for (let i = 0; i < x.length; i++) out.writeInt16LE(Math.round(Math.max(-1, Math.min(1, x[i])) * 32767), 44 + i * 2);
  fs.writeFileSync(file, out);
}
function clean(x, sr) {
  const th = 0.006, pad = Math.round(0.03 * sr);
  let a = 0, z = x.length - 1;
  while (a < x.length && Math.abs(x[a]) < th) a++;
  while (z > a && Math.abs(x[z]) < th) z--;
  const y = x.slice(Math.max(0, a - pad), Math.min(x.length, z + pad));
  // high-pass (one pole) at 80 Hz
  const rc = 1 / (2 * Math.PI * 80), dt = 1 / sr, al = rc / (rc + dt);
  let px = 0, py = 0;
  for (let i = 0; i < y.length; i++) { const v = al * (py + y[i] - px); px = y[i]; py = v; y[i] = v; }
  // compressor: 3:1 above -22 dB, 5 ms attack, 120 ms release
  const T = Math.pow(10, -22 / 20), at = Math.exp(-1 / (0.005 * sr)), rl = Math.exp(-1 / (0.12 * sr));
  let env = 0, pk = 1e-9;
  for (let i = 0; i < y.length; i++) {
    const v = Math.abs(y[i]);
    env = v > env ? at * env + (1 - at) * v : rl * env + (1 - rl) * v;
    const g = env > T ? Math.pow(env / T, 1 / 3 - 1) : 1;
    y[i] *= g; pk = Math.max(pk, Math.abs(y[i]));
  }
  // short fades so clips never click
  const f = Math.round(0.01 * sr);
  for (let i = 0; i < f && i < y.length; i++) { y[i] *= i / f; y[y.length - 1 - i] *= i / f; }
  const norm = 0.708 / pk;
  for (let i = 0; i < y.length; i++) y[i] *= norm;
  return y;
}

const cues = {};
const all = script.scenes.flatMap((sc) => sc.cues.map((c) => ({
  id: c.id, text: fill(c.text), spoken: fill(c.say ?? c.text).replace(/…/g, "..."),
  lang: voice.startsWith("b") && kokoro ? "en-gb" : "en-us",
})));
if (kokoro) {
  const list = path.join(tmp, "cues.json");
  fs.writeFileSync(list, JSON.stringify(all.map((c) => ({ id: c.id, text: c.spoken, lang: c.lang }))));
  execFileSync(path.join(dir, ".tts/bin/python"), [path.join(dir, "tts_kokoro.py"), voice, process.env.TTS_SPEED || "1.05", list, tmp],
    { stdio: ["ignore", "ignore", "inherit"] });
} else {
  for (const c of all)
    execFileSync("say", ["-v", voice, "-r", rate, "--file-format=WAVE", "--data-format=LEI16@44100", "-o", path.join(tmp, `${c.id}.raw.wav`), c.spoken]);
}
for (const c of all) {
  const { x, sr } = readWav(path.join(tmp, `${c.id}.raw.wav`));
  const y = clean(x, sr);
  writeWav(path.join(vdir, `${c.id}.wav`), y, sr);
  cues[c.id] = { text: c.text, dur: y.length / sr };
}
fs.rmSync(tmp, { recursive: true, force: true });

// ---------- schedule ----------
const scenes = {};
let t = 0;
for (const sc of script.scenes) {
  const start = t;
  scenes[sc.id] = Math.round(start * FPS);
  let cur = start + sc.lead;
  sc.cues.forEach((c, i) => {
    cur += i === 0 ? 0 : (c.gap ?? 0.25);
    cues[c.id].from = Math.round(cur * FPS);
    cues[c.id].scene = sc.id;
    cur += cues[c.id].dur;
    cues[c.id].to = Math.round(cur * FPS);
  });
  t = Math.max(cur + sc.tail, start + sc.min);
}
const total = Math.round(t * FPS);
const at = (id) => cues[id].from;
const order = script.scenes.map((s) => s.id);
const timeline = {
  fps: FPS,
  beat: 15,
  total,
  voice,
  placeholderVoice: placeholder,
  scenes,
  cues,
  stamps: ["f1", "f2", "f3", "f4", "f5"].map(at),
  flips: ["k1", "k2", "k3", "k4", "k5"].map(at),
  nodes: ["p1", "p2", "p3", "p4", "p5", "p6"].map(at),
  punch: at("i3"),
  cheatScore: at("c3"),
  cheatZero: at("c5"),
  hits: [scenes.faults, scenes.intro, at("i3"), scenes.pipeline, at("c3"), at("c5"), scenes.checks, scenes.close],
  whooshes: order.slice(1).map((k) => scenes[k] - 10),
  riser: [scenes.intro - 60, scenes.intro],
  drumsOff: [scenes.intro, scenes.pipeline],
};
fs.writeFileSync(path.join(dir, "src/timeline.json"), JSON.stringify(timeline, null, 1) + "\n");
const words = Object.values(cues).reduce((n, c) => n + c.text.split(/\s+/).length, 0);
const voiced = Object.values(cues).reduce((n, c) => n + c.dur, 0);
console.log(`${Object.keys(cues).length} cues, ${words} words, ${voiced.toFixed(1)} s of voice, video ${(total / FPS).toFixed(1)} s`);
for (const k of order) console.log(`  ${k.padEnd(9)} ${(scenes[k] / FPS).toFixed(1).padStart(6)} s`);
