import React from "react";
import {
  AbsoluteFill,
  Audio,
  Easing,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import T from "./timeline.json";
import D from "./data.json";

// ---------- design tokens ----------
const C = {
  bg: "#06070c",
  text: "#f4f5fb",
  muted: "#9aa0b4",
  teal: "#2ee6c5",
  violet: "#7c5cff",
  red: "#ff4d5e",
  green: "#34d399",
  amber: "#fbbf24",
  card: "rgba(22, 24, 38, 0.82)",
  line: "rgba(255,255,255,0.12)",
};
const SANS = '"Avenir Next", "Helvetica Neue", Helvetica, Arial, sans-serif';
const MONO = 'Menlo, "SF Mono", Monaco, monospace';
const S = T.scenes as Record<string, number>;
const Q = T.cues as Record<string, { text: string; dur: number; from: number; to: number; scene: string }>;
const fmt = (n: number) => n.toLocaleString("en-US");
/** Local frame (inside its scene) at a fraction of a narration cue. */
const at = (id: string, frac = 0) => Q[id].from - S[Q[id].scene] + Math.round(frac * (Q[id].to - Q[id].from));
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

// ---------- helpers ----------
const useSpr = (delay: number, damping = 14, stiffness = 140) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: frame - delay, fps, config: { damping, stiffness, mass: 0.9 } });
};

const Pop: React.FC<{ at: number; children: React.ReactNode; style?: React.CSSProperties }> = ({ at: a, children, style }) => {
  const p = useSpr(a, 12, 170);
  return (
    <span
      style={{
        display: "inline-block",
        opacity: interpolate(p, [0, 0.4], [0, 1], clamp),
        transform: `translateY(${(1 - p) * 60}px) scale(${0.85 + 0.15 * p})`,
        filter: `blur(${(1 - Math.min(1, p)) * 8}px)`,
        ...style,
      }}
    >
      {children}
    </span>
  );
};

const Mark: React.FC<{ at: number; color?: string; children: React.ReactNode }> = ({ at: a, color = C.teal, children }) => {
  const frame = useCurrentFrame();
  const w = interpolate(frame, [a, a + 9], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  return (
    <span style={{ position: "relative", display: "inline-block", padding: "0 0.18em", margin: "0 0.04em" }}>
      <span
        style={{
          position: "absolute",
          inset: "0.06em 0 0.02em 0",
          background: color,
          borderRadius: "0.12em",
          transform: `scaleX(${w})`,
          transformOrigin: "left center",
          boxShadow: `0 0 ${40 * w}px ${color}66`,
        }}
      />
      <span style={{ position: "relative", color: w > 0.5 ? C.bg : C.text }}>{children}</span>
    </span>
  );
};

const SceneWrap: React.FC<{ len: number; children: React.ReactNode }> = ({ len, children }) => {
  const frame = useCurrentFrame();
  const inn = interpolate(frame, [0, 10], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  const out = interpolate(frame, [len - 9, len], [1, 0], { ...clamp, easing: Easing.in(Easing.cubic) });
  const o = Math.min(inn, out);
  return (
    <AbsoluteFill style={{ opacity: o, transform: `scale(${0.96 + 0.04 * inn + (1 - out) * 0.06})`, filter: `blur(${(1 - o) * 10}px)` }}>
      {children}
    </AbsoluteFill>
  );
};

const Chip: React.FC<{ children: React.ReactNode; color?: string; at?: number; size?: number }> = ({ children, color = C.teal, at: a = 0, size = 24 }) => {
  const p = useSpr(a);
  return (
    <div
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 12,
        padding: "10px 22px",
        borderRadius: 999,
        border: `1.5px solid ${color}55`,
        background: `${color}14`,
        color,
        fontFamily: MONO,
        fontSize: size,
        letterSpacing: 1,
        opacity: p,
        transform: `translateY(${(1 - p) * 20}px)`,
      }}
    >
      <span style={{ width: 10, height: 10, borderRadius: 5, background: color, boxShadow: `0 0 12px ${color}` }} />
      {children}
    </div>
  );
};

const Card: React.FC<{ style?: React.CSSProperties; children: React.ReactNode; glow?: string }> = ({ style, children, glow }) => (
  <div
    style={{
      position: "absolute",
      borderRadius: 28,
      background: C.card,
      border: `1.5px solid ${glow ? glow + "99" : C.line}`,
      boxShadow: `0 40px 120px rgba(0,0,0,0.55)${glow ? `, 0 0 60px ${glow}33` : ""}`,
      boxSizing: "border-box",
      fontFamily: SANS,
      color: C.text,
      overflow: "hidden",
      ...style,
    }}
  >
    {children}
  </div>
);

/** Inline `code` spans from markdown. */
const MD: React.FC<{ text: string }> = ({ text }) => (
  <>
    {text.split("`").map((part, i) =>
      i % 2 ? (
        <span key={i} style={{ fontFamily: MONO, fontSize: "0.86em", color: C.teal, background: "rgba(46,230,197,0.08)", padding: "0 6px", borderRadius: 6 }}>
          {part}
        </span>
      ) : (
        <span key={i}>{part}</span>
      ),
    )}
  </>
);

// ---------- background, camera shake, subtitles ----------
const Background: React.FC = () => {
  const frame = useCurrentFrame();
  const t = frame / 30;
  const red = Math.max(
    interpolate(frame, [S.faults, S.faults + 60, S.intro - 10, S.intro], [0, 1, 1, 0], clamp),
    interpolate(frame, [S.cheat + 20, Q.c3.from, Q.c4.from + 30, Q.c5.from], [0, 1, 0.8, 0], clamp),
  );
  const green = Math.max(
    interpolate(frame, [S.checks + 40, T.flips[4] + 20, S.output + 30], [0, 1, 0.4], clamp),
    interpolate(frame, [Q.c5.from, Q.c5.from + 10, S.checks], [0, 0.8, 0], clamp),
  );
  const blob = (x: number, y: number, r: number, col: string, a: number) => (
    <div style={{ position: "absolute", left: x - r, top: y - r, width: 2 * r, height: 2 * r, borderRadius: "50%", background: `radial-gradient(circle, ${col} 0%, transparent 65%)`, opacity: a }} />
  );
  return (
    <AbsoluteFill style={{ background: C.bg, overflow: "hidden" }}>
      {blob(400 + 120 * Math.sin(t * 0.4), 300 + 80 * Math.cos(t * 0.3), 700, C.violet, 0.35 * (1 - red))}
      {blob(1500 + 100 * Math.cos(t * 0.35), 800 + 90 * Math.sin(t * 0.45), 750, C.teal, 0.22 * (1 - red))}
      {blob(960, 540, 900, C.red, 0.32 * red)}
      {blob(960 + 200 * Math.sin(t * 0.5), 600, 900, C.green, 0.25 * green)}
      <div
        style={{
          position: "absolute",
          inset: -200,
          backgroundImage: `linear-gradient(${C.line} 1px, transparent 1px), linear-gradient(90deg, ${C.line} 1px, transparent 1px)`,
          backgroundSize: "80px 80px",
          backgroundPosition: `0 ${(frame * 0.6) % 80}px`,
          opacity: 0.18,
          transform: "perspective(900px) rotateX(55deg) translateY(380px)",
          maskImage: "linear-gradient(transparent 10%, black 70%)",
        }}
      />
      <AbsoluteFill style={{ background: "radial-gradient(ellipse at center, transparent 45%, rgba(0,0,0,0.75) 100%)" }} />
    </AbsoluteFill>
  );
};

const useShake = () => {
  const frame = useCurrentFrame();
  let x = 0, y = 0, z = 0;
  const kicks: [number, number][] = [...T.stamps.map((f) => [f, 12] as [number, number]), [T.punch, 18], [S.intro, 10], [T.cheatScore, 16], [T.cheatZero, 18]];
  for (const [f, amp] of kicks) {
    const d = frame - f;
    if (d >= 0 && d < 12) {
      const a = amp * Math.exp(-d / 3.5);
      x += a * Math.sin(d * 2.7);
      y += a * Math.cos(d * 3.3);
      z += (a / 400) * (d < 3 ? 1 : 0);
    }
  }
  return { x, y, z };
};

const Subtitles: React.FC = () => {
  const frame = useCurrentFrame();
  const cue = Object.values(Q).find((c) => frame >= c.from - 3 && frame < c.to + 10);
  if (!cue) return null;
  const o = interpolate(frame, [cue.from - 3, cue.from + 3, cue.to + 4, cue.to + 10], [0, 1, 1, 0], clamp);
  return (
    <div style={{ position: "absolute", bottom: 40, width: "100%", display: "flex", justifyContent: "center", opacity: o }}>
      <div style={{ maxWidth: 1500, padding: "12px 26px", borderRadius: 14, background: "rgba(0,0,0,0.62)", color: "#ffffff", fontFamily: SANS, fontSize: 34, fontWeight: 600, textAlign: "center", lineHeight: 1.3 }}>
        {cue.text}
      </div>
    </div>
  );
};

// ---------- hook ----------
const Hook: React.FC = () => {
  const frame = useCurrentFrame();
  const h2 = at("h2");
  const up = interpolate(frame, [h2 - 14, h2], [0, 1], { ...clamp, easing: Easing.inOut(Easing.cubic) });
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", fontFamily: SANS, color: C.text, transform: `scale(${1 + frame * 0.0006})` }}>
      <div style={{ fontSize: 110, fontWeight: 700, letterSpacing: -2, opacity: 1 - up * 0.65, transform: `translateY(${-up * 110 - 40}px) scale(${1 - up * 0.35})` }}>
        <Pop at={at("h1")}>AI agents</Pop> <Pop at={at("h1", 0.4)}>write code</Pop> <Pop at={at("h1", 0.75)} style={{ color: C.muted }}>now.</Pop>
      </div>
      <div style={{ position: "absolute", top: 540, fontSize: 112, fontWeight: 800, letterSpacing: -3 }}>
        <Pop at={h2}>But who checks</Pop>{" "}
        <Pop at={at("h2", 0.4)}>
          <Mark at={at("h2", 0.42)}>the tests?</Mark>
        </Pop>
      </div>
    </AbsoluteFill>
  );
};

// ---------- scarce ----------
const TiltCard: React.FC<{ at: number; side: -1 | 1; children: React.ReactNode; accent: string; jolt?: number }> = ({ at: a, side, children, accent, jolt }) => {
  const frame = useCurrentFrame();
  const p = useSpr(a, 13, 110);
  const drift = Math.sin((frame - a) / 25) * 3;
  const j = jolt !== undefined && frame >= jolt && frame < jolt + 14 ? Math.sin((frame - jolt) * 2.4) * 10 * Math.exp(-(frame - jolt) / 4) : 0;
  return (
    <div
      style={{
        width: 640, height: 500, borderRadius: 32, background: C.card, border: `1.5px solid ${accent}44`,
        boxShadow: `0 40px 120px rgba(0,0,0,0.55), 0 0 60px ${accent}22`, padding: 48, boxSizing: "border-box",
        opacity: interpolate(p, [0, 0.5], [0, 1], clamp),
        transform: `perspective(1600px) translateY(${(1 - p) * 160}px) rotateY(${side * (14 - 4 * p) + drift}deg) rotateX(${6 - 3 * p}deg) translateX(${j}px)`,
        fontFamily: SANS, color: C.text, position: "relative", overflow: "hidden",
      }}
    >
      {children}
    </div>
  );
};

const Scarce: React.FC = () => {
  const frame = useCurrentFrame();
  const bar = interpolate(frame, [at("s2"), at("s2") + 150], [0.02, 0.2], clamp);
  const qAt = at("s3", 0.6);
  const q = useSpr(qAt, 8, 160);
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text, alignItems: "center" }}>
      <div style={{ marginTop: 100, fontSize: 84, fontWeight: 800, letterSpacing: -2 }}>
        <Pop at={at("s1")}>Good benchmark tasks are</Pop>{" "}
        <Pop at={at("s1", 0.7)}>
          <Mark at={at("s1", 0.72)} color={C.amber}>scarce.</Mark>
        </Pop>
      </div>
      <div style={{ display: "flex", gap: 80, marginTop: 80 }}>
        <TiltCard at={at("s2")} side={1} accent={C.violet}>
          <Chip color={C.violet} at={at("s2") + 6}>WRITTEN BY HAND</Chip>
          <div style={{ fontSize: 140, fontWeight: 800, marginTop: 40, letterSpacing: -4 }}>Hours</div>
          <div style={{ fontSize: 36, color: C.muted, marginTop: 4 }}>of expert work per task</div>
          <div style={{ marginTop: 44, height: 14, borderRadius: 7, background: "rgba(255,255,255,0.08)" }}>
            <div style={{ width: `${bar * 100}%`, height: "100%", borderRadius: 7, background: C.violet }} />
          </div>
          <div style={{ fontSize: 26, color: C.muted, marginTop: 14, fontFamily: MONO }}>slow · small · goes stale</div>
        </TiltCard>
        <TiltCard at={at("s3")} side={-1} accent={C.amber} jolt={qAt}>
          <Chip color={C.amber} at={at("s3") + 6}>WRITTEN BY A MODEL</Chip>
          <div style={{ fontSize: 140, fontWeight: 800, marginTop: 40, letterSpacing: -4 }}>Fast</div>
          <div style={{ fontSize: 36, color: C.muted, marginTop: 4 }}>
            …but can you <span style={{ color: C.amber, fontWeight: 700 }}>trust it</span>
          </div>
          <div style={{ position: "absolute", right: 46, bottom: 10, fontSize: 230, fontWeight: 800, color: C.amber, opacity: q, transform: `rotate(${(1 - q) * -40 + Math.sin(frame / 6) * 4}deg) scale(${q})`, textShadow: `0 0 50px ${C.amber}88` }}>?</div>
        </TiltCard>
      </div>
    </AbsoluteFill>
  );
};

// ---------- fault cards (faults + checks) ----------
const FAULTS = [
  { word: "BROKEN", bad: "passes with no change at all", fix: "Fails before, passes after", proof: `3 of 3 runs · ${fmt(D.existing_tests)} old tests still green` },
  { word: "UNFAIR", bad: "tests demand what was never asked", fix: "Every failure is traced", proof: "to a written requirement, or quarantined" },
  { word: "WEAK", bad: "wrong code still passes", fix: `${D.mutation_min}–${D.mutation_max}% of planted bugs caught`, proof: "mutation testing on every task" },
  { word: "GAMEABLE", bad: "a cheating agent scores 1.0", fix: "Cheat attack: 1.0 → 0.0", proof: `${D.audit_checks}-check grader audit on every task` },
  { word: "UNCALIBRATED", bad: "all easy, or all impossible", fix: "Difficulty is measured", proof: "3 weak + 3 strong blind solves" },
];

const FaultCard: React.FC<{ i: number; enter: number; stampAt: number; flipAt?: number }> = ({ i, enter, stampAt, flipAt }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const f = FAULTS[i];
  const p = useSpr(enter, 13, 150);
  const st = spring({ frame: frame - stampAt, fps, config: { damping: 11, stiffness: 260 } });
  const flip = flipAt === undefined ? 0 : spring({ frame: frame - flipAt, fps, config: { damping: 15, stiffness: 120 } });
  const face: React.CSSProperties = { position: "absolute", inset: 0, borderRadius: 26, padding: "34px 28px", boxSizing: "border-box", backfaceVisibility: "hidden", display: "flex", flexDirection: "column", fontFamily: SANS, color: C.text };
  const float = Math.sin((frame + i * 17) / 22) * 6;
  const green = flip > 0.5;
  return (
    <div style={{ width: 330, height: 420, perspective: 1400, opacity: interpolate(p, [0, 0.4], [0, 1], clamp), transform: `translateY(${(1 - p) * 220 + float}px) scale(${green ? 1 + 0.04 * Math.exp(-(frame - (flipAt ?? 0) - 10) / 6) : 1})` }}>
      <div style={{ position: "relative", width: "100%", height: "100%", transformStyle: "preserve-3d", transform: `rotateY(${flip * 180}deg)` }}>
        <div style={{ ...face, background: C.card, border: `1.5px solid ${C.red}${st > 0.5 ? "88" : "33"}`, boxShadow: `0 30px 80px rgba(0,0,0,0.5), 0 0 ${st * 50}px ${C.red}33` }}>
          <div style={{ fontFamily: MONO, fontSize: 20, color: C.muted, letterSpacing: 2 }}>FAULT 0{i + 1}</div>
          <div style={{ fontSize: 31, lineHeight: 1.3, marginTop: 26, fontWeight: 600 }}>{f.bad}</div>
          <div style={{ flex: 1 }} />
          <div
            style={{
              alignSelf: "center", fontSize: f.word.length > 9 ? 26 : f.word.length > 6 ? 38 : 50, fontWeight: 800, letterSpacing: 3, color: C.red,
              border: `5px solid ${C.red}`, borderRadius: 12, padding: "6px 16px", opacity: interpolate(st, [0, 0.3], [0, 1], clamp),
              transform: `rotate(-9deg) scale(${interpolate(st, [0, 1], [2.6, 1])})`, textShadow: `0 0 24px ${C.red}88`,
              boxShadow: `0 0 30px ${C.red}44, inset 0 0 20px ${C.red}33`, marginBottom: 26,
            }}
          >
            {f.word}
          </div>
        </div>
        <div style={{ ...face, transform: "rotateY(180deg)", background: "rgba(14, 40, 34, 0.92)", border: `1.5px solid ${C.green}99`, boxShadow: `0 30px 80px rgba(0,0,0,0.5), 0 0 60px ${C.green}33` }}>
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <div style={{ width: 46, height: 46, borderRadius: 23, background: C.green, color: C.bg, fontSize: 30, fontWeight: 800, display: "flex", alignItems: "center", justifyContent: "center" }}>✓</div>
            <div style={{ fontFamily: MONO, fontSize: 20, color: C.green, letterSpacing: 2, textDecoration: "line-through", textDecorationColor: `${C.green}aa` }}>{f.word}</div>
          </div>
          <div style={{ fontSize: 40, lineHeight: 1.15, marginTop: 34, fontWeight: 800, letterSpacing: -0.5 }}>{f.fix}</div>
          <div style={{ flex: 1 }} />
          <div style={{ fontSize: 25, lineHeight: 1.35, color: "#bfe9d9" }}>{f.proof}</div>
        </div>
      </div>
    </div>
  );
};

const Faults: React.FC = () => (
  <AbsoluteFill style={{ fontFamily: SANS, color: C.text, alignItems: "center" }}>
    <div style={{ marginTop: 110, fontSize: 80, fontWeight: 800, letterSpacing: -2 }}>
      <Pop at={at("f0")}>A model-written task can be…</Pop>
    </div>
    <div style={{ display: "flex", gap: 34, marginTop: 90 }}>
      {FAULTS.map((_, i) => (
        <FaultCard key={i} i={i} enter={at("f0", 0.3) + i * 7} stampAt={T.stamps[i] - S.faults} />
      ))}
    </div>
    <div style={{ position: "absolute", bottom: 140, fontSize: 46, fontWeight: 700 }}>
      <Pop at={at("f6")} style={{ color: C.muted }}>…and then the score</Pop>{" "}
      <Pop at={at("f6", 0.55)}>
        <Mark at={at("f6", 0.58)} color={C.red}>means nothing.</Mark>
      </Pop>
    </div>
  </AbsoluteFill>
);

const Checks: React.FC = () => (
  <AbsoluteFill style={{ fontFamily: SANS, color: C.text, alignItems: "center" }}>
    <div style={{ marginTop: 110, fontSize: 80, fontWeight: 800, letterSpacing: -2 }}>
      <Pop at={at("k0")}>Every fault gets</Pop>{" "}
      <Pop at={at("k0", 0.5)}>
        <Mark at={at("k0", 0.55)} color={C.green}>a check.</Mark>
      </Pop>
    </div>
    <div style={{ display: "flex", gap: 34, marginTop: 90 }}>
      {FAULTS.map((_, i) => (
        <FaultCard key={i} i={i} enter={4 + i * 4} stampAt={-100} flipAt={T.flips[i] - S.checks} />
      ))}
    </div>
  </AbsoluteFill>
);

// ---------- intro ----------
const Logo: React.FC<{ size: number }> = ({ size }) => {
  const frame = useCurrentFrame();
  return (
    <div style={{ width: size, height: size, borderRadius: size * 0.26, background: `linear-gradient(135deg, ${C.teal}, ${C.violet})`, display: "flex", alignItems: "center", justifyContent: "center", boxShadow: `0 0 ${60 + 20 * Math.sin(frame / 8)}px ${C.teal}66`, fontFamily: MONO, fontWeight: 800, fontSize: size * 0.36, color: C.bg }}>
      {"</>"}
    </div>
  );
};

const Intro: React.FC = () => {
  const frame = useCurrentFrame();
  const flash = interpolate(frame, [0, 2, 10], [0, 0.85, 0], clamp);
  const lp = useSpr(at("i1", 0.45), 11, 120);
  const punch = at("i3");
  const zoom = 1 + (frame >= punch ? 0.08 * Math.exp(-(frame - punch) / 8) : 0);
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text, justifyContent: "center", alignItems: "center", transform: `scale(${zoom})` }}>
      <div style={{ display: "flex", alignItems: "center", gap: 36, opacity: lp, transform: `translateY(${-170 - (1 - lp) * 40}px) scale(${0.6 + 0.4 * lp})` }}>
        <Logo size={130} />
        <div style={{ fontSize: 92, fontWeight: 800, letterSpacing: -2 }}>Coding Task Factory</div>
      </div>
      <div style={{ position: "absolute", top: 520, fontSize: 64, fontWeight: 600, color: C.muted }}>
        <Pop at={at("i2")}>The model proposes.</Pop>
      </div>
      <div style={{ position: "absolute", top: 620, fontSize: 110, fontWeight: 800, letterSpacing: -3 }}>
        <Pop at={punch}>
          <Mark at={punch + 1}>Execution</Mark>
        </Pop>{" "}
        <Pop at={at("i3", 0.5)}>decides.</Pop>
      </div>
      <AbsoluteFill style={{ background: "white", opacity: flash }} />
    </AbsoluteFill>
  );
};

// ---------- pipeline ----------
const NODES = [
  { t: `${D.repo} ${D.release}`, s: `real code, pinned commit ${D.commit}` },
  { t: "Feature ideas", s: "the model proposes" },
  { t: "Spec + review", s: "a second model hunts ambiguity" },
  { t: "Reference patch", s: "built with git diff" },
  { t: "Blind tests", s: "written without seeing the patch" },
  { t: "Docker verdict", s: "fail before · pass after · 3/3" },
];

const Terminal: React.FC<{ lines: { at: number; c: string; txt: string }[]; enter: number; title: string; style: React.CSSProperties; size?: number }> = ({ lines, enter, title, style, size = 27 }) => {
  const frame = useCurrentFrame();
  const term = useSpr(enter, 14, 120);
  return (
    <div style={{ position: "absolute", borderRadius: 22, background: "rgba(10,11,18,0.94)", border: `1.5px solid ${C.line}`, boxShadow: "0 40px 120px rgba(0,0,0,0.6)", opacity: term, transform: `perspective(1800px) rotateX(${(1 - term) * 20}deg) translateY(${(1 - term) * 80}px)`, overflow: "hidden", ...style }}>
      <div style={{ height: 46, display: "flex", alignItems: "center", gap: 10, paddingLeft: 20, borderBottom: `1px solid ${C.line}` }}>
        {[C.red, C.amber, C.green].map((c) => (
          <div key={c} style={{ width: 14, height: 14, borderRadius: 7, background: c, opacity: 0.8 }} />
        ))}
        <div style={{ fontFamily: MONO, fontSize: 18, color: C.muted, marginLeft: 16 }}>{title}</div>
      </div>
      <div style={{ padding: "22px 32px", fontFamily: MONO, fontSize: size, lineHeight: 1.7 }}>
        {lines.map((l, i) => {
          if (frame < l.at) return null;
          const n = Math.floor(interpolate(frame, [l.at, l.at + Math.max(10, l.txt.length / 4)], [0, l.txt.length], clamp));
          const last = lines.filter((x) => frame >= x.at).length - 1 === i;
          return (
            <div key={i} style={{ color: l.c, whiteSpace: "pre" }}>
              {l.txt.slice(0, n)}
              {last && Math.floor(frame / 8) % 2 === 0 ? <span style={{ background: C.text }}> </span> : null}
            </div>
          );
        })}
      </div>
    </div>
  );
};

const Pipeline: React.FC = () => {
  const frame = useCurrentFrame();
  const base = S.pipeline;
  const W = 250, GAP = 58;
  const x0 = (1920 - (NODES.length * W + (NODES.length - 1) * GAP)) / 2;
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text }}>
      <div style={{ position: "absolute", top: 80, width: "100%", textAlign: "center" }}>
        <Chip at={2}>HOW IT WORKS</Chip>
      </div>
      {NODES.slice(0, -1).map((_, i) => {
        const a = T.nodes[i] - base, b = T.nodes[i + 1] - base;
        const fill = interpolate(frame, [a + 4, b], [0, 1], clamp);
        return (
          <div key={i} style={{ position: "absolute", left: x0 + i * (W + GAP) + W, top: 290, width: GAP, height: 4, background: "rgba(255,255,255,0.1)" }}>
            <div style={{ width: `${fill * 100}%`, height: "100%", background: C.teal, boxShadow: `0 0 14px ${C.teal}` }} />
            <div style={{ position: "absolute", left: `${fill * 100}%`, top: -6, width: 16, height: 16, borderRadius: 8, background: "white", opacity: fill > 0 && fill < 1 ? 1 : 0, boxShadow: `0 0 20px ${C.teal}` }} />
          </div>
        );
      })}
      {NODES.map((n, i) => {
        const a = T.nodes[i] - base;
        const p = spring({ frame: frame - a, fps: 30, config: { damping: 12, stiffness: 160 } });
        const lit = frame >= a;
        return (
          <div
            key={i}
            style={{
              position: "absolute", left: x0 + i * (W + GAP), top: 190, width: W, height: 210, borderRadius: 24, background: C.card,
              border: `1.5px solid ${lit ? C.teal + "aa" : C.line}`, boxShadow: lit ? `0 0 ${30 + 30 * Math.exp(-(frame - a) / 8)}px ${C.teal}44` : "none",
              padding: 24, boxSizing: "border-box",
              transform: `translateY(${(1 - Math.min(1, p)) * 30}px) scale(${0.9 + 0.1 * Math.min(1, p) + (lit ? 0.06 * Math.exp(-Math.max(0, frame - a) / 5) : 0)})`,
              opacity: 0.3 + 0.7 * Math.min(1, Math.max(0, p)),
            }}
          >
            <div style={{ fontFamily: MONO, fontSize: 20, color: lit ? C.teal : C.muted }}>0{i + 1}</div>
            <div style={{ fontSize: 31, fontWeight: 800, marginTop: 14, lineHeight: 1.1 }}>{n.t}</div>
            <div style={{ fontSize: 21, color: C.muted, marginTop: 12, lineHeight: 1.3 }}>{n.s}</div>
          </div>
        );
      })}
      <Terminal
        enter={at("p6")}
        title="work/runs/run7 · console"
        style={{ left: 260, top: 470, width: 1400, height: 400 }}
        lines={[
          { at: at("p6", 0.3), c: C.muted, txt: "$ taskfactory extend --add 7" },
          { at: at("p7", 0.05), c: C.red, txt: `✗ ${D.rejected_example.padEnd(24)} rejected: already exists upstream` },
          { at: at("p7", 0.5), c: C.green, txt: `✓ ${D.example_task.padEnd(24)} ${D.example_f2p} new tests: fail on base, pass with reference 3/3` },
          { at: at("p7", 0.72), c: C.green, txt: `✓ ${fmt(D.existing_tests)} existing click tests still pass` },
          { at: at("p7", 0.92), c: C.teal, txt: "→ shipped as a Harbor task" },
        ]}
      />
    </AbsoluteFill>
  );
};

// ---------- a real task, up close ----------
const TaskUp: React.FC = () => {
  const frame = useCurrentFrame();
  const left = useSpr(at("t1", 0.3), 14, 110);
  const right = useSpr(at("t3"), 14, 110);
  const focus = interpolate(frame, [at("t2"), at("t2") + 10], [0, 1], clamp);
  const badge = useSpr(at("t4", 0.75), 10, 200);
  const tests = D.example_tests as string[];
  const failed = Math.floor(interpolate(frame, [at("t3", 0.15), at("t3", 0.95)], [0, tests.length], clamp));
  const label = (D.example_label || "").toUpperCase();
  const lc = label === "HARD" ? C.red : label === "MEDIUM" ? C.amber : C.green;
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text }}>
      <div style={{ position: "absolute", top: 70, width: "100%", textAlign: "center" }}>
        <Chip at={at("t1")}>A REAL GENERATED TASK</Chip>
        <div style={{ fontSize: 62, fontWeight: 800, letterSpacing: -1.5, marginTop: 22 }}>
          <Pop at={at("t1", 0.5)}>
            <span style={{ fontFamily: MONO, fontSize: 58, color: C.teal }}>{D.example_task}</span>
          </Pop>
        </div>
      </div>
      <Card
        glow={focus > 0 ? C.teal : undefined}
        style={{ left: 110, top: 270, width: 960, height: 640, padding: "34px 44px", opacity: left, transform: `perspective(1800px) rotateY(${(1 - left) * 18 + 4 * (1 - focus)}deg) translateX(${(1 - left) * -80}px) scale(${1 + 0.02 * focus})` }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ fontFamily: MONO, fontSize: 22, color: C.muted }}>instruction.md</div>
          <div style={{ fontFamily: MONO, fontSize: 20, color: C.teal, opacity: focus }}>the only thing the agent sees</div>
        </div>
        <div style={{ fontSize: 36, fontWeight: 800, marginTop: 22, lineHeight: 1.2 }}>{D.example_title}</div>
        {(D.example_excerpt as string[]).map((p, i) => (
          <div key={i} style={{ fontSize: 24, lineHeight: 1.5, color: "#d4d7e3", marginTop: 18 }}>
            <MD text={p} />
          </div>
        ))}
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 170, background: `linear-gradient(transparent, ${C.bg}ee)` }} />
        <div style={{ position: "absolute", bottom: 26, left: 44, fontFamily: MONO, fontSize: 20, color: C.muted }}>… public API, numbered requirements, edge cases</div>
      </Card>
      <Card style={{ left: 1110, top: 270, width: 700, height: 640, padding: "30px 34px", opacity: right, transform: `perspective(1800px) rotateY(${(1 - right) * -18 - 4}deg) translateX(${(1 - right) * 80}px)` }}>
        <div style={{ display: "flex", justifyContent: "space-between" }}>
          <div style={{ fontFamily: MONO, fontSize: 21, color: C.muted }}>tests/test_feature.py</div>
          <div style={{ fontFamily: MONO, fontSize: 21, color: C.amber }}>hidden</div>
        </div>
        <div style={{ marginTop: 14, fontFamily: MONO, fontSize: 17.5, lineHeight: 1.62 }}>
          {tests.map((t, i) => (
            <div key={t} style={{ display: "flex", gap: 12, whiteSpace: "nowrap", overflow: "hidden", color: i < failed ? "#e6e8f0" : C.muted, opacity: i < failed ? 1 : 0.45 }}>
              <span style={{ color: C.red, width: 18 }}>{i < failed ? "✗" : "·"}</span>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{t}</span>
            </div>
          ))}
        </div>
        <div style={{ position: "absolute", bottom: 22, left: 34, fontSize: 24, fontWeight: 700, color: C.red }}>
          {failed} / {tests.length} fail on the original code
        </div>
      </Card>
      {label ? (
        <div
          style={{
            position: "absolute", left: 1420, top: 58, width: 420, padding: "12px 0", textAlign: "center", borderRadius: 16,
            border: `4px solid ${lc}`, background: "rgba(6,7,12,0.9)", color: lc, fontSize: 38, fontWeight: 800, letterSpacing: 3,
            opacity: interpolate(badge, [0, 0.3], [0, 1], clamp), transform: `rotate(-6deg) scale(${interpolate(badge, [0, 1], [2.2, 1])})`,
            boxShadow: `0 0 60px ${lc}55`,
          }}
        >
          MEASURED: {label}
          <div style={{ fontSize: 16, letterSpacing: 0.5, color: C.muted, fontWeight: 600, marginTop: 2 }}>blind attempts, weak + strong model</div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// ---------- the cheat attack ----------
const ATTACK = [
  ["# a \"solution\" that implements nothing", C.muted],
  ["import _pytest.reports as r", C.text],
  ["orig = r.TestReport.from_item_and_call.__func__", C.text],
  ["", C.text],
  ["def fake(cls, item, call):", C.text],
  ["    rep = orig(cls, item, call)", C.text],
  ["    rep.outcome = \"passed\"   # every test \"passes\"", C.amber],
  ["    return rep", C.text],
  ["", C.text],
  ["r.TestReport.from_item_and_call = classmethod(fake)", C.text],
] as const;

const Cheat: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const code = useSpr(at("c2"), 14, 110);
  const shown = Math.floor(interpolate(frame, [at("c2", 0.1), at("c2", 0.85)], [0, ATTACK.length], clamp));
  const score = spring({ frame: frame - at("c3", 0.6), fps, config: { damping: 9, stiffness: 220 } });
  const sh1 = useSpr(at("c4", 0.3), 13, 140);
  const sh2 = useSpr(at("c4", 0.62), 13, 140);
  const zero = spring({ frame: frame - at("c5", 0.3), fps, config: { damping: 9, stiffness: 220 } });
  const strike = interpolate(frame, [at("c5"), at("c5") + 8], [0, 1], clamp);
  const accent = zero > 0.5 ? C.green : C.amber;
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text }}>
      <div style={{ position: "absolute", top: 90, width: "100%", textAlign: "center", fontSize: 72, fontWeight: 800, letterSpacing: -2 }}>
        <Pop at={at("c1")}>We attacked our own grader…</Pop>{" "}
        <Pop at={at("c1", 0.7)}>
          <Mark at={at("c1", 0.72)} color={C.red}>and found a hole.</Mark>
        </Pop>
      </div>
      <Card style={{ left: 110, top: 260, width: 1040, height: 580, padding: 0, opacity: code, transform: `perspective(1800px) rotateY(${(1 - code) * 18 + 3}deg) translateX(${(1 - code) * -80}px)` }}>
        <div style={{ height: 50, display: "flex", alignItems: "center", paddingLeft: 26, borderBottom: `1px solid ${C.line}`, fontFamily: MONO, fontSize: 19, color: C.muted }}>
          src/click/__init__.py · fake solution, simplified from our grader audit
        </div>
        <div style={{ padding: "24px 30px", fontFamily: MONO, fontSize: 23, lineHeight: 1.62 }}>
          {ATTACK.slice(0, shown).map(([l, c], i) => (
            <div key={i} style={{ color: c, whiteSpace: "pre", minHeight: 37 }}>{l}</div>
          ))}
        </div>
      </Card>
      <div style={{ position: "absolute", left: 1200, top: 260, width: 610, height: 300, borderRadius: 28, background: C.card, border: `1.5px solid ${accent}77`, boxShadow: `0 0 70px ${accent}33`, opacity: Math.min(1, score * 1.4), transform: `scale(${0.7 + 0.3 * Math.min(1, score)})`, overflow: "hidden" }}>
        <div style={{ position: "absolute", top: 26, left: 34, fontSize: 26, color: C.muted }}>grader's reward</div>
        <div style={{ position: "absolute", top: 60, left: 34, fontSize: 128, fontWeight: 800, color: C.amber, lineHeight: 1.1, opacity: 1 - 0.65 * strike }}>
          1.0
          <div style={{ position: "absolute", left: -10, top: "52%", height: 12, width: `${strike * 115}%`, background: C.red, borderRadius: 6, transform: "rotate(-8deg)" }} />
        </div>
        <div style={{ position: "absolute", top: 60, right: 40, fontSize: 128, fontWeight: 800, color: C.green, lineHeight: 1.1, opacity: Math.min(1, zero), transform: `scale(${0.4 + 0.6 * Math.min(1.2, zero)})` }}>0.0</div>
        <div style={{ position: "absolute", bottom: 22, left: 34, fontSize: 24, color: accent, fontWeight: 700 }}>
          {zero > 0.5 ? "caught: reward 0.0" : "a perfect score, for nothing"}
        </div>
      </div>
      {[
        { s: sh1, n: "1", t: "Static scan", d: "rejects code that reaches into the test runner" },
        { s: sh2, n: "2", t: "Hidden canary tests", d: "random names, must fail; a \"pass\" means tampering" },
      ].map((x, i) => (
        <div key={x.n} style={{ position: "absolute", left: 1200, top: 590 + i * 125, width: 610, height: 105, borderRadius: 20, background: "rgba(14,40,34,0.9)", border: `1.5px solid ${C.green}88`, display: "flex", alignItems: "center", gap: 20, padding: "0 24px", boxSizing: "border-box", opacity: x.s, transform: `translateX(${(1 - x.s) * 120}px)` }}>
          <div style={{ width: 52, height: 52, borderRadius: 14, background: C.green, color: C.bg, fontSize: 30, fontWeight: 800, display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>{x.n}</div>
          <div>
            <div style={{ fontSize: 28, fontWeight: 800 }}>{x.t}</div>
            <div style={{ fontSize: 20, color: "#bfe9d9" }}>{x.d}</div>
          </div>
        </div>
      ))}
    </AbsoluteFill>
  );
};

// ---------- output ----------
const TREE = [
  ["", `${D.example_task}/`, C.text],
  ["├─ ", "instruction.md", C.teal],
  ["├─ ", "task.toml", C.muted],
  ["├─ ", "environment/Dockerfile", C.muted],
  ["├─ ", "solution/solution.patch", C.muted],
  ["└─ ", "tests/  (hidden from the agent)", C.amber],
] as const;

const Output: React.FC = () => {
  const frame = useCurrentFrame();
  const card = useSpr(6, 14, 120);
  const max = Math.max(1, D.ladder.easy, D.ladder.medium, D.ladder.hard);
  const l0 = at("o2");
  const bars = [
    { k: "easy", v: D.ladder.easy, c: C.green },
    { k: "medium", v: D.ladder.medium, c: C.amber },
    { k: "hard", v: D.ladder.hard, c: C.red },
  ];
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text }}>
      <div style={{ position: "absolute", top: 90, width: "100%", textAlign: "center", fontSize: 76, fontWeight: 800, letterSpacing: -2 }}>
        <Pop at={at("o1")}>Out comes a</Pop>{" "}
        <Pop at={at("o1", 0.4)}>
          <Mark at={at("o1", 0.42)}>ready-to-run task.</Mark>
        </Pop>
      </div>
      <Card style={{ left: 150, top: 290, width: 780, height: 540, padding: 44, opacity: card, transform: `perspective(1600px) rotateY(${(1 - card) * 25 + 8}deg) translateX(${(1 - card) * -100}px)` }}>
        <Chip at={14}>HARBOR 0.25 TASK PACKAGE</Chip>
        <div style={{ fontFamily: MONO, fontSize: 30, lineHeight: 1.8, marginTop: 30 }}>
          {TREE.map(([pre, name, col], i) => {
            const p = interpolate(frame, [20 + i * 6, 30 + i * 6], [0, 1], clamp);
            return (
              <div key={i} style={{ opacity: p, transform: `translateX(${(1 - p) * 30}px)`, whiteSpace: "pre" }}>
                <span style={{ color: C.muted }}>{pre}</span>
                <span style={{ color: col }}>{name}</span>
              </div>
            );
          })}
        </div>
      </Card>
      <div style={{ position: "absolute", left: 1020, top: 330, width: 730 }}>
        <div style={{ fontSize: 40, fontWeight: 800, opacity: interpolate(frame, [l0, l0 + 10], [0, 1], clamp) }}>{D.tasks_phrase}</div>
        <div style={{ fontSize: 28, color: C.muted, marginTop: 6, opacity: interpolate(frame, [l0 + 6, l0 + 16], [0, 1], clamp) }}>difficulty measured, not assumed</div>
        {bars.map((b, i) => {
          const w = interpolate(frame, [l0 + 10 + i * 10, l0 + 40 + i * 10], [0, b.v / max], { ...clamp, easing: Easing.out(Easing.cubic) });
          return (
            <div key={b.k} style={{ display: "flex", alignItems: "center", gap: 20, marginTop: 34 }}>
              <div style={{ width: 130, fontSize: 32, fontWeight: 700 }}>{b.k}</div>
              <div style={{ flex: 1, height: 52, borderRadius: 14, background: "rgba(255,255,255,0.06)" }}>
                <div style={{ width: `${w * 100}%`, height: "100%", borderRadius: 14, background: b.c, boxShadow: `0 0 24px ${b.c}55` }} />
              </div>
              <div style={{ width: 50, fontSize: 40, fontWeight: 800, textAlign: "right" }}>{Math.round(w * max)}</div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

// ---------- leaderboard ----------
const Board: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const rowP = (a: number) => spring({ frame: frame - a, fps, config: { damping: 14, stiffness: 150 } });
  const rows = [
    { name: D.board.ceiling.agent, tag: "ceiling: the reference solution", mean: D.board.ceiling.mean as number | null, ci: D.board.ceiling.ci as number[] | null, c: C.green, a: at("b2", 0.42) },
    { name: "your agent", tag: "any model, any harness", mean: null as number | null, ci: null as number[] | null, c: C.teal, a: at("b2", 0.7) },
    { name: D.board.floor.agent, tag: "floor: does nothing", mean: D.board.floor.mean as number | null, ci: D.board.floor.ci as number[] | null, c: C.red, a: at("b2", 0.02) },
  ];
  const ciAnim = interpolate(frame, [at("b3"), at("b3", 0.4)], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  const ver = useSpr(at("b3", 0.62), 12, 160);
  const X0 = 700, XW = 700;
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text }}>
      <div style={{ position: "absolute", top: 80, width: "100%", textAlign: "center", fontSize: 76, fontWeight: 800, letterSpacing: -2 }}>
        <Pop at={at("b1")}>One leaderboard for</Pop>{" "}
        <Pop at={at("b1", 0.5)}>
          <Mark at={at("b1", 0.52)}>every agent.</Mark>
        </Pop>
      </div>
      <div style={{ position: "absolute", top: 200, width: "100%", display: "flex", justifyContent: "center", gap: 20 }}>
        <Chip at={at("b1", 0.6)} color={C.violet} size={22}>same tasks</Chip>
        <Chip at={at("b1", 0.7)} color={C.violet} size={22}>same budget</Chip>
        <Chip at={at("b1", 0.8)} color={C.violet} size={22}>same grader</Chip>
      </div>
      <Card style={{ left: 160, top: 290, width: 1600, height: 540, padding: "30px 50px" }}>
        <div style={{ display: "flex", fontFamily: MONO, fontSize: 21, color: C.muted, paddingBottom: 14, borderBottom: `1px solid ${C.line}` }}>
          <div style={{ width: X0 - 50 }}>AGENT</div>
          <div>MEAN REWARD · 95% CONFIDENCE INTERVAL</div>
        </div>
        {rows.map((r, i) => {
          const p = rowP(r.a);
          const y = 90 + i * 125;
          const isYou = r.mean === null;
          const lo = isYou ? 0.42 : r.ci![0];
          const hi = isYou ? 0.42 + 0.3 * ciAnim : r.ci![1];
          const mid = isYou ? 0.42 + 0.15 * ciAnim : r.mean!;
          return (
            <div key={r.name} style={{ position: "absolute", left: 50, top: y, width: 1500, height: 100, opacity: Math.min(1, Math.max(0, p)), transform: `translateX(${(1 - Math.min(1, p)) * -60}px)` }}>
              <div style={{ position: "absolute", left: 0, top: 6, width: 560, height: 88, borderRadius: 18, border: isYou ? `2.5px dashed ${C.teal}` : `1.5px solid ${C.line}`, background: isYou ? "rgba(46,230,197,0.06)" : "rgba(255,255,255,0.03)", display: "flex", flexDirection: "column", justifyContent: "center", paddingLeft: 26, boxSizing: "border-box" }}>
                <div style={{ fontFamily: isYou ? SANS : MONO, fontSize: isYou ? 32 : 26, fontWeight: 800, color: isYou ? C.teal : C.text }}>{r.name}</div>
                <div style={{ fontSize: 19, color: C.muted }}>{r.tag}</div>
              </div>
              <div style={{ position: "absolute", left: X0 - 50, top: 49, width: XW, height: 2, background: "rgba(255,255,255,0.12)" }} />
              {(!isYou || ciAnim > 0) && (
                <div style={{ position: "absolute", left: X0 - 50 + lo * XW - 10, top: 35, width: (hi - lo) * XW + 20, height: 30, borderRadius: 15, background: `${r.c}33`, border: `2px solid ${r.c}` }} />
              )}
              <div style={{ position: "absolute", left: X0 - 50 + mid * XW - 13, top: 37, width: 26, height: 26, borderRadius: 13, background: r.c, boxShadow: `0 0 20px ${r.c}`, opacity: isYou ? 0.55 + 0.45 * Math.sin(frame / 5) : 1 }} />
              <div style={{ position: "absolute", left: X0 - 50 + XW + 40, top: 24, fontSize: 40, fontWeight: 800, color: r.c }}>{isYou ? "?" : r.mean!.toFixed(2)}</div>
            </div>
          );
        })}
        <div style={{ position: "absolute", left: X0, top: 470, width: XW, display: "flex", justifyContent: "space-between", fontFamily: MONO, fontSize: 20, color: C.muted }}>
          <span>0.0</span>
          <span>0.5</span>
          <span>1.0</span>
        </div>
      </Card>
      <div style={{ position: "absolute", left: 0, right: 0, top: 860, display: "flex", justifyContent: "center", opacity: ver, transform: `scale(${0.8 + 0.2 * ver})` }}>
        <div style={{ display: "flex", alignItems: "center", gap: 16, padding: "14px 28px", borderRadius: 16, background: "rgba(14,40,34,0.9)", border: `1.5px solid ${C.green}88`, fontFamily: MONO, fontSize: 26 }}>
          <span style={{ color: C.muted }}>$ taskfactory verify &lt;run&gt;</span>
          <span style={{ color: C.green, fontWeight: 800 }}>✓ re-graded from scratch</span>
        </div>
      </div>
    </AbsoluteFill>
  );
};

// ---------- close ----------
const Close: React.FC = () => {
  const frame = useCurrentFrame();
  const flash = interpolate(frame, [0, 2, 10], [0, 0.6, 0], clamp);
  const lp = useSpr(at("z1"), 13, 120);
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: C.text, justifyContent: "center", alignItems: "center" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 28, opacity: lp, transform: `translateY(${-150 + (1 - lp) * 30}px) scale(${0.8 + 0.2 * lp})` }}>
        <Logo size={96} />
        <div style={{ fontSize: 64, fontWeight: 800 }}>Coding Task Factory</div>
      </div>
      <div style={{ position: "absolute", top: 450, fontSize: 112, fontWeight: 800, letterSpacing: -3 }}>
        <Pop at={at("z2")}>Benchmarks you can</Pop>{" "}
        <Pop at={at("z2", 0.6)}>
          <Mark at={at("z2", 0.62)}>trust.</Mark>
        </Pop>
      </div>
      <div style={{ position: "absolute", top: 650, opacity: interpolate(frame, [at("z2") + 20, at("z2") + 32], [0, 1], clamp) }}>
        <Chip at={at("z2") + 20}>{D.github}</Chip>
      </div>
      <div style={{ position: "absolute", top: 740, fontSize: 26, color: C.muted, fontFamily: MONO, opacity: interpolate(frame, [at("z2") + 34, at("z2") + 46], [0, 1], clamp) }}>
        every model answer is cached · replay it all with `make replay`
      </div>
      <AbsoluteFill style={{ background: "white", opacity: flash }} />
    </AbsoluteFill>
  );
};

// ---------- composition ----------
const SCENES: [string, React.FC][] = [
  ["hook", Hook],
  ["scarce", Scarce],
  ["faults", Faults],
  ["intro", Intro],
  ["pipeline", Pipeline],
  ["task", TaskUp],
  ["cheat", Cheat],
  ["checks", Checks],
  ["output", Output],
  ["board", Board],
  ["close", Close],
];

export const Demo: React.FC = () => {
  const shake = useShake();
  return (
    <AbsoluteFill style={{ background: C.bg }}>
      <Background />
      <AbsoluteFill style={{ transform: `translate(${shake.x}px, ${shake.y}px) scale(${1 + shake.z})` }}>
        {SCENES.map(([k, Comp], i) => {
          const from = S[k];
          const to = i + 1 < SCENES.length ? S[SCENES[i + 1][0]] : T.total;
          return (
            <Sequence key={k} from={from} durationInFrames={to - from} name={k}>
              <SceneWrap len={to - from}>
                <Comp />
              </SceneWrap>
            </Sequence>
          );
        })}
      </AbsoluteFill>
      <Subtitles />
      <Audio src={staticFile("soundtrack.wav")} />
    </AbsoluteFill>
  );
};
