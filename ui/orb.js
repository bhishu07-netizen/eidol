// EIDOL's presence: a raymarched liquid-chrome orb with thin-film colour and a warm core.
// No library, no network. It reacts to EIDOL's state (window.EIDOL_STATE, set by app.js):
//   listening -> the surface ripples with your microphone level
//   thinking / working -> the warm core glows and the surface churns
//   speaking -> a soft violet pulse
// It renders at a reduced resolution, pauses when the tab is hidden, and falls back to a CSS orb without WebGL.

const FRAG = `
uniform float uTime;
uniform vec2 uRes;
uniform float uLevel;   // voice level 0..1
uniform vec2 uPtr;      // pointer -1..1
uniform float uThink;   // 0..1 while thinking
uniform float uSpeak;   // 0..1 while speaking
uniform float uZoom;    // >1 leaves room around the orb in small frames

float smin(float a, float b, float k){ float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0); return mix(b, a, h) - k * h * (1.0 - h); }
float hash(vec3 p){ p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float noise(vec3 x){ vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z); }

float map(vec3 p){
  float t = uTime * 0.45;
  float lv = uLevel;
  vec3 a = vec3(sin(t * 1.1) * 0.32, cos(t * 0.9) * 0.22, sin(t * 0.7) * 0.18);
  vec3 b = vec3(cos(t * 0.8 + 1.0) * 0.38, sin(t * 1.3) * 0.26, cos(t) * 0.2);
  vec3 c = vec3(sin(t * 0.6 + 2.0) * 0.26, sin(t * 0.95 + 1.0) * 0.34, cos(t * 1.2) * 0.22);
  float r = 0.62 + lv * 0.08 + uSpeak * 0.03;
  float d = length(p) - r;
  d = smin(d, length(p - a * (1.0 + lv)) - 0.36, 0.42);
  d = smin(d, length(p - b * (1.0 + lv)) - 0.30, 0.38);
  d = smin(d, length(p - c * (1.0 + lv * 1.4)) - 0.27, 0.36);
  d += (noise(p * 3.2 + vec3(0.0, t * (0.8 + uThink * 1.6), 0.0)) - 0.5) * (0.035 + lv * 0.12 + uThink * 0.05);
  return d;
}
vec3 normal(vec3 p){ const vec2 k = vec2(1.0, -1.0); float e = 0.0015;
  return normalize(k.xyy * map(p + k.xyy * e) + k.yyx * map(p + k.yyx * e) + k.yxy * map(p + k.yxy * e) + k.xxx * map(p + k.xxx * e)); }

// soft lilac studio with two softboxes and a warm key
vec3 env(vec3 d){
  vec3 col = mix(vec3(0.96, 0.9, 0.95), vec3(0.8, 0.76, 0.93), smoothstep(0.0, 0.9, d.y));
  col = mix(col, vec3(0.22, 0.18, 0.3), smoothstep(0.02, -0.12, d.y));
  col = mix(col, vec3(0.5, 0.42, 0.55), smoothstep(-0.3, -0.9, d.y) * 0.6);
  float box1 = smoothstep(0.08, 0.0, abs(d.x + 0.55)) * smoothstep(0.55, 0.2, abs(d.y - 0.25)) * step(0.0, -d.z + 0.6);
  float box2 = smoothstep(0.25, 0.0, abs(d.y - 0.75)) * smoothstep(0.7, 0.1, abs(d.x - 0.2));
  col += vec3(1.0) * box1 * 1.6 + vec3(1.0, 0.97, 1.0) * box2 * 0.9;
  col += vec3(1.0, 0.62, 0.38) * pow(max(dot(d, normalize(vec3(0.8, -0.2, 0.5))), 0.0), 12.0) * 1.2;
  return col;
}

void main(){
  vec2 uv = (gl_FragCoord.xy - 0.5 * uRes) / min(uRes.x, uRes.y) * uZoom;
  vec3 ro = vec3(uPtr.x * 0.25, uPtr.y * 0.18, 2.6);
  vec3 ww = normalize(-ro), uu = normalize(cross(ww, vec3(0, 1, 0))), vv = cross(uu, ww);
  vec3 rd = normalize(uv.x * uu + uv.y * vv + 1.55 * ww);

  float bb = dot(ro, rd); float cc = dot(ro, ro) - 1.45 * 1.45; float disc = bb * bb - cc;
  if (disc < 0.0) { gl_FragColor = vec4(0.0); return; }
  float t = max(0.0, -bb - sqrt(disc)); float tmax = -bb + sqrt(disc);
  float d = 1.0; bool hit = false; float md = 1e9; float tc = t;
  for (int i = 0; i < 80; i++) {
    vec3 p = ro + rd * t; d = map(p);
    if (d < md) { md = d; tc = t; }
    if (d < 0.0012) { hit = true; break; }
    t += d * 0.85; if (t > tmax) break;
  }
  float px = 2.2 * uZoom / min(uRes.x, uRes.y) * tc;
  float edgeA = 1.0;
  if (!hit && md < px) { hit = true; t = tc; edgeA = 1.0 - md / px; }
  if (!hit) {
    float halo = exp(-max(0.0, length(uv) - 0.33) * 9.0) * (0.12 + uLevel * 0.3 + uThink * 0.18 + uSpeak * 0.15);
    vec3 hc = mix(vec3(1.0, 0.72, 0.55), vec3(0.62, 0.55, 1.0), uSpeak);
    gl_FragColor = vec4(hc, halo * 0.6); return;
  }
  vec3 p = ro + rd * t; vec3 n = normal(p);
  vec3 r = reflect(rd, n);
  float fres = pow(1.0 - max(dot(n, -rd), 0.0), 3.0);
  vec3 refl = env(r);
  float film = (1.0 - max(dot(n, -rd), 0.0)) * 1.6 + noise(p * 2.0 + uTime * 0.1) * 0.5;
  vec3 irid = 0.5 + 0.5 * cos(6.2831 * (film + vec3(0.0, 0.33, 0.67)));
  irid = mix(vec3(dot(irid, vec3(0.333))), irid, 0.65);
  vec3 col = refl * mix(vec3(0.86, 0.84, 0.92), irid * 1.1, 0.16 + fres * 0.34);
  float core = pow(max(dot(n, -rd), 0.0), 2.5);
  float glow = (0.08 + uLevel * 0.9 + uThink * 0.45) * (0.6 + 0.4 * sin(uTime * 3.0 + p.y * 6.0));
  col += vec3(1.0, 0.52, 0.22) * core * glow;
  col += vec3(0.48, 0.4, 1.0) * core * uSpeak * (0.25 + 0.25 * sin(uTime * 7.0));
  col = mix(col, refl, fres * 0.55);
  col *= 0.82 + 0.18 * smoothstep(-0.8, 0.4, n.y);
  col = col / (1.0 + col * 0.25);
  gl_FragColor = vec4(pow(col, vec3(0.95)), edgeA);
}`;

const S = (window.EIDOL_STATE = window.EIDOL_STATE || { mode: "idle", level: 0 });
const canvas = document.getElementById("orb");
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

function fallback() { canvas.classList.add("fallback"); }

function start() {
  const gl = canvas.getContext("webgl", { antialias: false, alpha: true, premultipliedAlpha: false, powerPreference: "high-performance" });
  if (!gl) return fallback();
  const vs = "attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
  const prog = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, "precision highp float;\n" + FRAG]]) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { console.warn(gl.getShaderInfoLog(s)); return fallback(); }
    gl.attachShader(prog, s);
  }
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return fallback();
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = {}; ["uTime", "uRes", "uLevel", "uPtr", "uThink", "uSpeak", "uZoom"].forEach(k => U[k] = gl.getUniformLocation(prog, k));
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); fallback(); });

  const SCALE = 0.62, MAXDPR = 1.5;
  let zoom = 1.12;
  function resize() {
    const r = canvas.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, MAXDPR) * SCALE;
    zoom = Math.min(r.width, r.height) < 160 ? 1.45 : 1.12;
    canvas.width = Math.max(2, Math.round(r.width * d)); canvas.height = Math.max(2, Math.round(r.height * d));
    gl.viewport(0, 0, canvas.width, canvas.height);
  }
  resize(); new ResizeObserver(resize).observe(canvas);

  const ptr = [0, 0], ptrT = [0, 0];
  addEventListener("pointermove", (e) => { ptrT[0] = (e.clientX / innerWidth) * 2 - 1; ptrT[1] = -((e.clientY / innerHeight) * 2 - 1); }, { passive: true });

  const mic = document.getElementById("pttBtn");
  let time = 0, last = performance.now(), lv = 0, th = 0, sp = 0;
  const loop = () => {
    requestAnimationFrame(loop);
    const now = performance.now();
    if (document.hidden) { last = now; return; }
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const m = S.mode;
    const thinkT = (m === "thinking" || m === "working" || m === "waiting") ? 1 : 0;
    const speakT = m === "speaking" ? 1 : 0;
    const lvT = m === "listening" ? Math.min(1, (S.level || 0) * 1.4) : speakT ? 0.18 + 0.12 * Math.sin(time * 9) : 0;
    const k = 1 - Math.exp(-dt * 6);
    lv += (lvT - lv) * k; th += (thinkT - th) * (1 - Math.exp(-dt * 2.5)); sp += (speakT - sp) * (1 - Math.exp(-dt * 3));
    ptr[0] += (ptrT[0] - ptr[0]) * k * 0.5; ptr[1] += (ptrT[1] - ptr[1]) * k * 0.5;
    time += dt * (reduce ? 0.25 : 1 + th * 0.6);
    if (mic) mic.style.setProperty("--lv", lv.toFixed(3));
    gl.uniform1f(U.uZoom, zoom);
    gl.uniform1f(U.uTime, time); gl.uniform2f(U.uRes, canvas.width, canvas.height);
    gl.uniform1f(U.uLevel, lv); gl.uniform1f(U.uThink, th); gl.uniform1f(U.uSpeak, sp); gl.uniform2f(U.uPtr, ptr[0], ptr[1]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
  requestAnimationFrame(loop);
}

try { start(); } catch (e) { console.warn("orb:", e); fallback(); }
