// Every file on the Mac is a block. The same blocks play every part of the page.
// Plain WebGL 2, no libraries, nothing loaded from anywhere else.
{
const $ = s => document.querySelector(s), canvas = $('#scene');
const gl = canvas.getContext('webgl2', {antialias: true, alpha: false, powerPreference: 'low-power'});
const calm = matchMedia('(prefers-reduced-motion: reduce)');
if (!gl) document.documentElement.classList.add('flat');
else {

// ---------- Numbers
let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), mix = (a, b, t) => a + (b - a) * t;
const ease = t => t * t * (3 - 2 * t);
const hex = h => [h >> 16 & 255, h >> 8 & 255, h & 255].map(v => v / 255);
const C = {data: hex(0x1fb79c), dev: hex(0xe8673a), docs: hex(0xeab04a), media: hex(0xe25b8c), apps: hex(0x3f82ea),
  mac: hex(0x8d929c), down: hex(0x6cb95a), paper: hex(0xf1f1ee), folder: hex(0x3f8fe0), wire: hex(0x8f96a3), steel: hex(0xd4d7dc), stone: hex(0x767b85)};
const kinds = [['App Data', 96, C.data], ['Developer', 88, C.dev], ['Documents', 61, C.docs], ['Media', 54, C.media],
  ['Applications', 42, C.apps], ['macOS', 26, C.mac], ['Downloads', 23, C.down]];
const N = 360, X = 18, ALL = N + X, F = 16; // blocks, extra parts, floats for each: place, half size, turn, colour, metal, printed face, roundness, light
const blocks = [];
kinds.forEach(([, gb], k) => { const n = Math.round(N * gb / 390); for (let i = 0; i < n; i++) blocks.push({k, w: .5 + rnd() ** 5 * 9}); });
while (blocks.length < N) blocks.push({k: 0, w: 1});
blocks.length = N;
const order = Float32Array.from({length: ALL}, rnd), toss = Float32Array.from({length: ALL}, () => rnd() * 2 - 1);

// ---------- Layouts: where every block is in each part of the story
const blank = () => { const a = new Float32Array(ALL * F); for (let i = 0; i < ALL; i++) { a[i * F] = toss[i] * 3; a[i * F + 1] = .2; a[i * F + 2] = (order[i] - .5) * 4; a.set(C.wire, i * F + 9); a[i * F + 12] = 1; } return a; };
const put = (a, i, p, h, r, c) => { a.set(p, i * F); a.set(h, i * F + 3); a.set(r || [0, 0, 0], i * F + 6); if (c) a.set(c, i * F + 9); };
const shadeOf = (c, i) => c.map(v => v * (.9 + order[i] * .16)); // no two pieces of metal come out quite alike
const paper = (a, i, face) => { a[i * F + 12] = 0; a[i * F + 13] = face === undefined ? 0 : face * 2 + 1; };
const glide = t => t < .5 ? 8 * t ** 4 : 1 - (2 - 2 * t) ** 4 / 2, bump = t => Math.sin(clamp(t) * Math.PI);
const copy = a => new Float32Array(a);
const gone = (a, i, y = 0) => { a[i * F + 1] += y; a[i * F + 3] = a[i * F + 4] = a[i * F + 5] = 0; };
const W = 6.2, H = 4, D = 1.7;

function pack(a, ids, box) { // one box cut in two again and again until each block has its own
  if (ids.length === 1) {
    const b = blocks[ids[0]], g = .014;
    return put(a, ids[0], [0, 1, 2].map(d => (box[d] + box[d + 3]) / 2), [0, 1, 2].map(d => Math.max(.03, (box[d + 3] - box[d]) / 2 - g)), null, shadeOf(kinds[b.k][2], ids[0]));
  }
  const all = ids.reduce((s, i) => s + blocks[i].w, 0);
  let cut = 1, sum = blocks[ids[0]].w;
  while (cut < ids.length - 1 && sum + blocks[ids[cut]].w / 2 < all / 2) sum += blocks[ids[cut++]].w;
  const size = [0, 1, 2].map(d => box[d + 3] - box[d]), d = size.indexOf(Math.max(...size)), at = box[d] + size[d] * sum / all;
  const one = [...box], two = [...box]; one[d + 3] = at; two[d] = at;
  pack(a, ids.slice(0, cut), one); pack(a, ids.slice(cut), two);
}
const ids = blocks.map((_, i) => i), scenes = [];

const relief = a => { for (const i of ids) { // the outside is uneven, like something packed until it bulges
  const o = i * F, face = a[o + 2] + a[o + 5] > D / 2 - .05, r = (Math.abs(toss[i]) ** 1.6) * Math.min(.34, Math.min(a[o + 3], a[o + 4]) * 1.5);
  if (face) { a[o + 2] += r / 2; a[o + 5] += r / 2; } } };
// 0. A full disk
{ const a = blank(); pack(a, ids, [-7.4, .02, -D / 2, 7.4, H, D / 2]); relief(a); scenes.push({a}); }
// 1. The map
const sectors = [];
{ const a = blank(), rs = [1.35, 2.15, 2.95, 3.75], total = rs.reduce((s, r) => s + r); let from = 0;
  kinds.forEach(([name, gb, color], k) => {
    const mine = ids.filter(i => blocks[i].k === k).sort((p, q) => blocks[q].w - blocks[p].w), span = gb / 390 * 2 * Math.PI; let used = 0;
    rs.forEach((r, j) => {
      const n = j === 3 ? mine.length - used : Math.max(1, Math.round(mine.length * r / total));
      for (let q = 0; q < n && used < mine.length; q++) {
        const i = mine[used++], f = from + span * (q + .5) / n, h = .1 + Math.min(.9, blocks[i].w * .24) * (1.15 - j * .13);
        put(a, i, [r * Math.cos(f), h, r * Math.sin(f)], [.375, h, Math.max(.02, r * span / n / 2 - .016)], [0, -f, 0], color.map(v => v * (1 - j * .035)));
      }
    });
    sectors.push([name, gb, from + span / 2]); from += span;
  });
  scenes.push({a}); }
// 2. Safe, check first, not touched
{ const a = blank(), b = blank(), s = .195, step = .41; let i = 0;
  for (const [n, x, c, cols] of [[150, -2.75, C.data, 5], [90, 0, C.docs, 5], [120, 2.75, C.stone, 5]])
    for (let q = 0; q < n; q++, i++) {
      const l = Math.floor(q / 25), u = q % 5 - 2, v = Math.floor(q % 25 / 5) - 2;
      put(a, i, [x + u * step, s + l * step, v * step], [s, s, s], [0, 0, 0], shadeOf(c, i));
    }
  b.set(a);
  const when = new Float32Array(ALL).fill(9);
  for (let q = 0; q < 150; q++) { when[q] = 1 - (q + 1) / 150; gone(b, q, 2.6 + rnd()); b[q * F + 6] = toss[q] * 2; }
  scenes.push({a, b, when, width: .07}); }
// 3. Downloads: loose files, then four neat rows of them
const trays = [], cards = [], PLATE = 41; // a plain face with round corners
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), types = [['Documents', [0, 3, 7, 0, 3, 7]], ['Pictures', [8, 10, 12, 9, 14, 11]], ['Videos', [5, 5, 5, 5, 5, 5]], ['Installers', [6, 6, 6, 6, 6, 6]]], deck = [];
  for (let q = 0; q < 6; q++) for (const t of [[0, 1, 2, 3], [2, 0, 3, 1], [1, 3, 0, 2], [3, 2, 1, 0], [0, 3, 1, 2], [2, 1, 3, 0]][q]) deck.push([t, q]);
  types.forEach(([name], t) => { const x = (t - 1.5) * 1.62; trays.push([name, x]); for (const m of [a, b]) { put(m, N + t, [x, .07, -.12], [.7, .07, .92], null, hex(0x3b404c)); m[(N + t) * F + 12] = .8; m[(N + t) * F + 14] = .8; } });
  deck.forEach(([t, q], i) => { const x = trays[t][1], face = types[t][1][q], f = q / 5 - .5;
    put(a, i, [(i % 6 - 2.5) * 1.08 + toss[i] * .12, 1.12 + Math.floor(i / 6) * 1.06 + toss[i + 40] * .1, .3 + toss[i + 80] * .45], [.36, .478, .012], [toss[i + 60] * .12, toss[i + 30] * .32, toss[i + 90] * .17], C.paper);
    put(b, i, [x, .15 + .744 + q * .15, .5 - q * .235], [.56, .744, .014], [-.07, 0, 0], t === 2 ? hex(0x4a37b8) : C.paper); if (t === 2) a.set(hex(0x4a37b8), i * F + 9); paper(a, i, face); paper(b, i, face); a[i * F + 15] = b[i * F + 15] = .42;
    cards.push([x + f * .42, 3.05 - f * f * .3, .5 - q * .06, -.05, .04, -f * .3, (5 - q) / 6, i / 24]);
  });
  scenes.push({a, b, when, width: .34}); }
// 4. One model, three apps: a model is a stack of layers, and the copies slide into the one they're copies of
const LAYERS = 14, homes = [0, -3.2, 3.2];
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), hues = [hex(0x4b57ee), hex(0x9a4ff0), hex(0xee559f), hex(0xff9a55)];
  for (let i = 0; i < LAYERS * 3; i++) {
    const l = i % LAYERS, x = homes[Math.floor(i / LAYERS)], g = l / (LAYERS - 1) * 2.999, e = Math.floor(g), y = .3 + l * .172;
    for (const [m, X_] of [[a, x], [b, 0]]) { put(m, i, [X_, y, 0], [.84, .062, .84], null, hues[e].map((v, d) => mix(v, hues[e + 1][d], g - e))); m[i * F + 12] = 1; m[i * F + 14] = .8; }
    when[i] = (1 - l / (LAYERS - 1)) * .72;
  }
  for (const m of [a, b]) {
    homes.forEach((x, e) => { put(m, N + e, [x, .09, 0], [1.06, .09, 1.06], null, hex(0x3b404c)); m[(N + e) * F + 12] = .8; m[(N + e) * F + 14] = .8; });
    for (let e = 3; e < 9; e++) { put(m, N + e, [e % 2 ? -1.06 : 1.06, .1, 0], [.0005, .0005, .0005], null, hex(e < 5 ? 0x9b5cf5 : 0xffc3a0)); m[(N + e) * F + 14] = .4; m[(N + e) * F + 15] = 1; }
  }
  scenes.push({a, b, when, width: .28}); }
// 5. Compress: the opening's own blocks between two plates; the top one comes down, and every block is still there
const SMALL = .56, FLOOR = .2, TALL_ = 3.3, squeeze = part => { // how high the pile stands, 0 to 1, and how far the plate is above it
  const near = glide(clamp(part / .24)), q = clamp((part - .22) / .6), down = q < 1 ? ease(q) * 1.035 : 1.035 - ease(clamp((part - .82) / .18)) * .035; return [1 - (1 - SMALL) * down, .62 * (1 - near), bump(q)]; };
{ const a = blank(); pack(a, ids.filter(i => i % 3 === 0), [-1.75, FLOOR, -1.05, 1.75, FLOOR + TALL_, 1.05]);
  for (const [e, y] of [[0, .09], [1, FLOOR + TALL_ + .71]]) { put(a, N + e, [0, y, 0], [2.05, .09, 1.35], null, hex(0x3b404c)); a[(N + e) * F + 12] = .8; a[(N + e) * F + 14] = .8; }
  const b = copy(a); ids.forEach(i => { const o = i * F; b[o + 1] = FLOOR + (a[o + 1] - FLOOR) * SMALL; b[o + 4] *= SMALL; }); b[(N + 1) * F + 1] = FLOOR + TALL_ * SMALL + .09;
  scenes.push({a, b}); }
// 6. Off limits: a wall of photos in a glass case. Loose blocks throw themselves at it, and only the glass feels it
const CASE = [4.86, 1.86, .4], shots = []; let WALL = 0;
{ const a = blank(), sx = .95, sy = 1.19, big = [[1, 0], [6, 1]], taken_ = new Set(), at = (c, l) => [(c - 4.5) * sx, .1 + (2.5 - l) * sy]; let n = 0;
  const hang = (x, y, hx, hy, face) => { put(a, WALL, [x, y + .05, 0], [hx, hy, .03], null, C.paper); paper(a, WALL, face); WALL++; };
  for (const [c, l] of big) { const [x, y] = at(c, l); hang(x + sx / 2, y - sy / 2, sx - .035, sy - .035, c === 1 ? 8 : 12); for (const d of [0, 1]) for (const e of [0, 1]) taken_.add(c + d + ',' + (l + e)); }
  for (let l = 0; l < 3; l++) for (let c = 0; c < 10; c++) { if (taken_.has(c + ',' + l)) continue; const [x, y] = at(c, l); hang(x, y, sx / 2 - .035, sy / 2 - .035, c === 9 ? 17 + l : 8 + (n++ * 4 + l) % 9); }
  for (let q = 0; q < 46; q++) { const i = WALL + q, h = .1 + rnd() * .13, x = (q % 23 / 22 - .5) * 9.4 + toss[q] * .2;
    put(a, i, [x, h, 1.75 + rnd() * 2], [h, h, h], [0, rnd() * 3, 0], C[['data', 'dev', 'docs', 'media', 'apps', 'down'][q % 6]]); a[i * F + 14] = .18;
    shots.push({x: clamp(x * .8 + toss[q + 50] * 1.3, -4.4, 4.4), y: .5 + (q * 7 % 11) / 10 * 2.6, when: (q * 17 % 46) / 46, side: toss[q + 90]}); }
  const b = copy(a); for (let q = 0; q < 46; q++) gone(b, WALL + q, .2);
  scenes.push({a, b}); }
const thrown = (q, part) => clamp((part * 1.36 - shots[q].when) / .36), HIT = .34;
// 7. Room: the full disk again, in glass, until what isn't needed lifts out
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), stay = i => (i * 7919) % 100 < 46, box = [-W / 2, .06, -D / 2, W / 2, H - .02, D / 2];
  pack(a, ids, box); pack(b, ids.filter(stay), [box[0], box[1], box[2], box[3], H * .38, box[5]]);
  ids.forEach(i => { const o = i * F; if (stay(i)) { when[i] = .42 + (a[o + 1] / H) * .4; return; } for (let d = 0; d < F; d++) b[o + d] = a[o + d]; b[o] += toss[i] * 1.2; b[o + 1] = H + 2.6 + order[i] * 2.4; b[o + 2] += toss[(i * 3) % N] * 1.4; b[o + 6] = toss[i] * 1.5; b[o + 7] = toss[(i * 5) % N] * 2; b[o + 3] = b[o + 4] = b[o + 5] = 0; when[i] = (1 - a[o + 1] / H) * .55 + order[i] * .1; });
  scenes.push({a, b, when, width: .42}); }
// 8. Projects: a little code on top of a lot that can be made again
const piles = [['node_modules', '1.9 GB', 6, 0x55b85c], ['.venv', '3.4 GB', 5, 0x3f82ea], ['target', '2.2 GB', 4, 0xe8673a], ['DerivedData', '6.1 GB', 5, 0x8b6cf0]];
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0); let i = 0;
  piles.forEach(([, , tall_, c], p) => { const x = (p - 1.5) * 1.68; piles[p].push(x);
    for (let l = 0; l < tall_; l++) for (let q = 0; q < 9; q++, i++) { const at = [x + (q % 3 - 1) * .43, .205 + l * .43, (Math.floor(q / 3) - 1) * .43]; put(a, i, at, [.203, .203, .203], null, shadeOf(hex(c), i)); put(b, i, at, [0, 0, 0], null, shadeOf(hex(c), i)); a[i * F + 14] = .16; } });
  piles.forEach(([, , tall_], p) => { const x = (p - 1.5) * 1.68; put(a, i, [x, tall_ * .43 + .66, 0], [.48, .637, .03], [0, 0, 0], C.paper); put(b, i, [x, .66, 0], [.48, .637, .03], [0, 0, 0], C.paper); for (const m of [a, b]) { paper(m, i, 4); m[i * F + 15] = .4; } i++; });
  scenes.push({a, b, when, width: .3}); }
const story = [0, 1, 2, 3, 8, 4, 5, 6, 7], place = n => story.indexOf(n), KINDS = story.length;
// Who goes where: the top of one shape leaves first and lays the bottom of the next, staying on its own side
const used = scenes.map(({a, b}) => Uint8Array.from({length: ALL}, (_, i) => a[i * F + 3] > 0 || (b ? b[i * F + 3] > 0 : 0)));
scenes.forEach((s, n) => { for (let i = 0; i < ALL; i++) { const o = i * F; if (Math.abs(s.a[o + 3] - .0) < 1e-6) used[n][i] = 0; } });
const seat = scenes.map(() => Int32Array.from({length: ALL}, (_, i) => i));
for (let g = 2; g < KINDS; g++) {
  const n = story[g], before = story[g - 1], was = scenes[before].b || scenes[before].a, is = scenes[n].a, row = (a, o) => Math.round(a[o + 1] / .45);
  const out = ids.slice().sort((p, q) => { const x = seat[before][p], y = seat[before][q]; return used[before][y] - used[before][x] || row(was, y * F) - row(was, x * F) || was[x * F] - was[y * F]; });
  const into = ids.slice().sort((x, y) => used[n][y] - used[n][x] || row(is, x * F) - row(is, y * F) || is[x * F] - is[y * F]);
  if (n === 2) { const side = [0, 2, 3, 5, 6, 4, 1], third = x => Math.round(is[x * F] / 2.75); // from the map, each colour heads for one stack
    out.sort((p, q) => side[blocks[p].k] - side[blocks[q].k] || was[q * F + 1] - was[p * F + 1]); into.sort((x, y) => third(x) - third(y) || row(is, x * F) - row(is, y * F)); }
  out.forEach((block, q) => { seat[n][block] = into[q]; });
}
const wait = scenes.map(({a}, n) => Float32Array.from({length: ALL}, (_, i) => { // when each one sets off, 0 to 1
  const x = a[i * F], y = a[i * F + 1], z = a[i * F + 2];
  if (i >= N) return .1 + clamp((x + 4) / 8) * .3;
  if (n === 1) return clamp((Math.atan2(z, x) / 6.283 + 1) % 1);
  if (n === 2) return clamp((x + 3.6) / 7.2) * .7 + clamp(y / 2.5) * .3;
  return clamp(clamp(y / 4) * .68 + clamp((x + 4) / 8) * .32);
}));
// Camera: turn, tilt, distance, target height, shift right, shift up; then the ground colour
const night = hex(0x111215), day = hex(0xeceef1);
const views = [[-.2, .1, 12.6, 2, 0, -.5, night], [.35, .82, 22, .2, -.44, 0, night], [-.24, .3, 18, 1.15, .37, -.04, night], [.26, .17, 17.4, 2.35, -.4, 0, night],
  [-.3, .25, 17.8, 1.1, 0, -.1, night], [-.42, .19, 15.2, 1.75, .4, 0, night], [-.24, .13, 15.6, 1.72, 0, -.3, day], [-.5, .22, 19.5, 1.95, 0, -.36, day], [-.34, .2, 16.6, 1.85, .38, 0, night]];
const tall = [[0, 1.2, -.42], [0, 1.72, .36], [0, 1.95, .5], [0, 1.62, .36], [0, 2.0, .3], [0, 1.6, .34], [0, 1.75, .3], [0, 1.85, -.42], [0, 1.6, .34]]; // phones: shift right, distance, shift up

// ---------- Drawing
const program = (v, f) => {
  const p = gl.createProgram();
  for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
    const o = gl.createShader(t); gl.shaderSource(o, '#version 300 es\nprecision highp float;precision highp int;precision highp sampler2D;precision highp sampler2DShadow;\n' + s); gl.compileShader(o);
    if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o));
    gl.attachShader(p, o);
  }
  ['corner', 'normal', 'place', 'half_', 'turn', 'color', 'stuff'].forEach((n, i) => gl.bindAttribLocation(p, i, n));
  gl.linkProgram(p); return new Proxy({p}, {get: (o, k) => k in o ? o[k] : o[k] = gl.getUniformLocation(p, k)});
};
const shape = `in vec3 corner,normal,place,half_,turn,color;in vec4 stuff;uniform mat4 view,sun;uniform float day;
mat3 rot(vec3 r){vec3 c=cos(r),s=sin(r);return mat3(c.y,0,-s.y,0,1,0,s.y,0,c.y)*mat3(1,0,0,0,c.x,s.x,0,-s.x,c.x)*mat3(c.z,s.z,0,-s.z,c.z,0,0,0,1);}
vec3 world(out vec3 n){mat3 m=rot(turn);float s_=min(half_.x,min(half_.y,half_.z)),r=mix(min(.03,s_*.5),s_,stuff.z);n=m*normalize(normal+corner*mix(.055,.12,day)*step(.03,s_)*(1.-stuff.z));return m*(corner*(half_-r)+normal*r)+place;}`;
const sky_ = `uniform vec4 frame;float day;vec3 ground;void stage(){float d=length(gl_FragCoord.xy-frame.xy)/frame.z;day=smoothstep(0.,.3,frame.w*1.3-d);ground=mix(vec3(.0667,.0706,.0824),vec3(.9255,.9333,.9451),day);}`;
const noise = `uniform float tick;float hash(vec2 p){p+=5.588238*tick;return fract(52.9829189*fract(dot(p,vec2(.06711056,.00583715))));}`; // evenly spread, and different every frame
const shade = noise + `uniform sampler2DShadow map;
float lit(vec4 s,float bias){vec3 q=s.xyz/s.w*.5+.5;if(any(greaterThan(abs(q-.5),vec3(.5))))return 1.;float a=hash(gl_FragCoord.xy)*6.283,o=0.;
for(int i=0;i<5;i++){float r=i==4?0.:.0058,f=a+float(i)*1.5708;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias-r*.12));}if(o<.001||o>4.999)return o*.2;
o=0.;for(int i=0;i<16;i++){float r=sqrt((float(i)+.5)/16.)*.0062,f=a+float(i)*2.4;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias-r*.12));}return o/16.;}`;
// The room the blocks stand in: a dark or white studio with three soft lights. Metal is only as good as what it reflects.
const studio = sky_ + `
float lamp(vec3 r,vec3 d,vec3 u,vec2 s,float a){float z=dot(r,d);if(z<=0.)return 0.;vec3 v=cross(d,u);vec2 q=abs(vec2(dot(r,v),dot(r,cross(v,d))))/z;q=1.-smoothstep(s-a,s+a,q);return q.x*q.y*smoothstep(0.,.25,z);}
vec3 env(vec3 r,float rough){float a=.06+rough*.95,g=1./(1.+rough*1.1);
vec3 c=mix(mix(vec3(.018,.02,.024),vec3(.13,.145,.175),smoothstep(-.35-rough*.4,.95,r.y)),mix(vec3(.30,.31,.33),vec3(.70,.72,.75),smoothstep(-.7,.7,r.y)),day);
c+=vec3(1.,.955,.89)*(2.7-day*.3)*g*lamp(r,normalize(vec3(-.62,.7,.42)),vec3(0,1,0),vec2(.62,.34),a);
c+=vec3(.80,.89,1.)*(1.7-day*.2)*g*lamp(r,normalize(vec3(.93,.28,.25)),vec3(0,1,0),vec2(.13,1.05),a*.7);
c+=vec3(1.,.97,.93)*(1.*1.)*g*lamp(r,normalize(vec3(.62,.06,.8)),vec3(0,1,0),vec2(.2,.3),a*1.1);
c+=vec3(.86,.92,1.)*(.7)*g*lamp(r,normalize(vec3(-.35,.42,.85)),vec3(0,1,0),vec2(.7,.07),a*.8);return c;}
vec3 film(vec3 x){x*=.92;return pow(clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.),vec3(1./2.2));}`;
const solid = program(shape + `out vec3 n,w,c,ln,cn,hv,lp;out vec4 m2;out vec4 s,e;void main(){w=world(n);c=color;m2=stuff;hv=half_;ln=normal;cn=corner;lp=(w-place)*rot(turn);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);e=gl_Position;}`,
  shade + studio + `in vec3 n,w,c,ln,cn,hv,lp;in vec4 m2,s,e;uniform sampler2D faces;uniform vec3 eye,light;uniform mat3 cam;uniform vec4 lens;uniform float mirror;uniform sampler2D near,soft;uniform vec2 px;out vec4 o;
float open_(float z){vec2 u=gl_FragCoord.xy*px*vec2(textureSize(soft,0))-.5,f=fract(u);ivec2 b=ivec2(floor(u)),m=textureSize(soft,0)-1;float sum=0.,all=0.;
for(int i=0;i<4;i++){ivec2 q=ivec2(i&1,i>>1),at=clamp(b+q,ivec2(0),m);float d=texelFetch(near,at,0).r*2.-1.,k=(q.x==1?f.x:1.-f.x)*(q.y==1?f.y:1.-f.y)*max(0.,1.-abs(2.02/(1.02-d)-z)*4.)+.0005;sum+=k*texelFetch(soft,at,0).r;all+=k;}return sum/all;}
void main(){stage();if(mirror>.5&&w.y<.0)discard;float cover=1.;if(m2.y>.001){float r=(m2.y>40.?.13:.055)*clamp(m2.y-floor(m2.y*.5+.0005)*2.,0.,1.);vec2 k=abs(lp.xy)-hv.xy+r;float d=length(max(k,0.))-r,e=max(fwidth(d),1e-5);if(min(k.x,k.y)>0.)cover=clamp(.5-d/e,0.,1.);if(cover<.02)discard;}vec3 N=normalize(n),V=normalize(eye-w),H=normalize(light+V);float nv=max(dot(N,V),.001),nl=dot(N,light),k=nl<.02?0.:lit(s,.0014)*smoothstep(.02,.3,nl);nl=max(nl,0.);float m=m2.x*mix(.32,1.,day);
vec3 a=pow(c,vec3(2.2+day*.5));float id=floor(m2.y*.5+.0005),amt=m2.y-id*2.;vec2 q=cn.xy*.5+.5;if(ln.z<0.)q.x=1.-q.x;vec3 print=texture(faces,(vec2(mod(id,4.),floor(id/4.))+vec2(q.x,1.-q.y)*.984+.008)/vec2(4.,5.)).rgb;a=mix(a,pow(print,vec3(2.2)),clamp(amt,0.,1.)*step(.7,abs(ln.z))*step(id,19.5));float ao=mirror>.5?.8:open_(-(cam*(w-eye)).z);ao*=mix(.6,1.,smoothstep(-.02,.5,w.y+max(N.y,0.)*.3));
float rough=mix(.8,mix(.44,.27,day),m2.x);vec3 F0=mix(vec3(.035),pow(a,vec3(.86))*1.05+.02,m),F=F0+(max(vec3(1.-rough),F0)-F0)*pow(1.-nv,5.);
vec3 hemi=mix(mix(vec3(.10,.105,.12),vec3(.58,.605,.66),N.y*.5+.5),mix(vec3(.40),vec3(.74,.76,.80),N.y*.5+.5),day);
float r2=rough*rough;r2*=r2;float d=max(dot(N,H),0.);d=d*d*(r2-1.)+1.;float G=r2/(3.1416*d*d)/(4.*max(.1,pow(max(dot(light,H),0.),2.))*(rough+.5));
vec3 key=vec3(3.1,2.95,2.7)*mix(1.,.62,day)*k*nl;
vec3 x=a*mix(1.,mix(.55,.42,day),m)*(hemi*ao+key*.5)+env(reflect(-V,N),rough)*F*mix(ao,1.,.12)*mix(.65,1.,.35+.65*k)*mix(.5,1.,m)+F*min(G,6.)*key*.5;
x=mix(x,(m2.y>.001?a:pow(c,vec3(2.2)))*(m2.y>.001?.95:.75+1.1*nv*nv),clamp(m2.w,0.,1.));x=film(x)+(hash(gl_FragCoord.xy)-.5)/220.;if(mirror>.5)x=mix(x,ground,smoothstep(.0,2.6,w.y));o=vec4(x,cover);}`);
const depth = program(shape + `uniform float skip;void main(){vec3 n;gl_Position=sun*vec4(world(n),1);if(skip>.5&&stuff.y>.001)gl_Position=vec4(2,2,2,1);}`, `void main(){}`);
const facing = program(shape + `uniform mat3 cam;out vec3 v;void main(){vec3 n;gl_Position=sun*vec4(world(n),1);v=cam*n;}`, `in vec3 v;out vec4 o;void main(){o=vec4(normalize(v)*.5+.5,1);}`);
const flat_ = `in vec3 corner;out vec2 p;void main(){p=corner.xy;gl_Position=vec4(corner.xy,0,1);}`, seen_ = `in vec2 p;uniform sampler2D near,normals;out vec4 o;float far_(vec2 u){return 2.02/(1.02-(textureLod(near,u,0.).r*2.-1.));}vec3 way(vec2 u){return normalize(textureLod(normals,u,0.).xyz*2.-1.);}`;
const contact = program(flat_, noise + seen_ + `uniform vec4 lens;vec3 back(vec2 c){float z=far_(c*.5+.5);return vec3((c-lens.zw)*z/lens.xy,-z);}
void main(){if(textureLod(near,p*.5+.5,0.).r>.9999){o=vec4(1);return;}vec3 P=back(p),N=way(p*.5+.5);float a=hash(gl_FragCoord.xy+17.)*6.283,b=hash(gl_FragCoord.yx+5.),k=0.;vec2 r=.5*lens.xy/-P.z;
for(int i=0;i<16;i++){float q=(float(i)+.25+b*.75)/16.;q=q*(.35+.65*q);float f=a+float(i)*2.4;vec3 v=back(p+r*q*vec2(cos(f),sin(f)))-P;float d=dot(v,v);k+=max(0.,dot(v,N)-.01+.004*P.z*.1)/(sqrt(d)+.05)*smoothstep(.55,.02,d);}k/=16.;o=vec4(mix(1.,.08,smoothstep(0.,.36,k)));}`);
const smooth_ = program(flat_, seen_ + `uniform sampler2D soft;uniform vec2 dir;void main(){vec2 u=p*.5+.5;float z=far_(u),sum=0.,all=0.;vec3 N=way(u);for(int i=-3;i<=3;i++){vec2 q=u+dir*float(i);float k=exp(-float(i*i)*.14)*max(0.,1.-abs(far_(q)-z)*5.)*pow(max(dot(way(q),N),0.),6.)+.0001;sum+=k*textureLod(soft,q,0.).r;all+=k;}o=vec4(sum/all);}`);
const plate = `in vec3 corner;`;
const backdrop = program(plate + `out vec2 p;void main(){p=corner.xy;gl_Position=vec4(corner.xy,1,1);}`,
  noise + sky_ + `in vec2 p;uniform vec2 at;out vec4 o;void main(){stage();float d=length((p-at)*vec2(.8,1.));vec3 g=ground*mix(mix(1.5,.8,smoothstep(0.,1.5,d)),1.,day);o=vec4(g+(hash(gl_FragCoord.xy)-.5)/200.,1);}`);
const floor_ = program(plate + `uniform mat4 view,sun;out vec4 s;out vec3 w;void main(){w=vec3(corner.x*30.,0,corner.y*30.);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + sky_ + `in vec4 s;in vec3 w;uniform vec3 eye,tint;uniform vec4 pool;out vec4 o;void main(){stage();float d=length(w.xz),k=(1.-lit(s,.004))*(1.-smoothstep(6.,9.,d)),f=pow(1.-normalize(eye-w).y,3.);
vec3 g=ground*mix(1.5,1.02,day);float a=mix(.86,.8,day)-f*.22;a*=1.-smoothstep(5.,11.,d);float q=k*mix(.78,.3,day);g=g*(1.-q);for(int i=0;i<3;i++){vec2 v=w.xz-vec2(float(i-1)*3.15,.1);g+=tint*pool[i]*exp(-dot(v,v)*.42);}o=vec4(g,max(a,q*(1.-smoothstep(6.,10.,d)))+hash(gl_FragCoord.xy)/255.);}`);
// Glass: it bends what's behind it towards its edges, blurs it when frosted, and catches the studio lights
const glass = program(shape + `out vec3 n,w,l,h,tint,push;out vec4 m;uniform mat3 cam;void main(){m=stuff;tint=color;w=world(n);mat3 t=rot(turn);l=(w-place)*t;h=half_;vec3 nl=n*t;push=(1.-nl*nl);gl_Position=view*vec4(w,1);}`,
  noise + studio + `in vec3 n,w,l,h,tint,push;in vec4 m;uniform vec3 eye;uniform mat3 cam;uniform sampler2D behind;uniform vec2 px;uniform float front;uniform vec4 hits[8];out vec4 o;
vec3 see(vec2 u,float lod){return textureLod(behind,clamp(u,px,1.-px),lod).rgb;}
void main(){stage();vec3 N=normalize(n),V=normalize(eye-w);float cover=1.;if(m.w>0.){float d=length(max(abs(l.xy)-h.xy+m.w,0.))-m.w;cover=clamp(.5-d/max(fwidth(d),1e-5),0.,1.);}if(front<.5)N=-N;
float nv=clamp(dot(N,V),0.,1.),f=.035+.965*pow(1.-nv,5.);vec3 R=film(env(reflect(-V,N),.12+m.y*.4));if(front<.5){o=vec4(R*(f+.03)*m.x*(1.-m.y)*(.55-day*.4),0);return;}
vec3 q=h-abs(l);float lo=min(q.x,min(q.y,q.z)),hi=max(q.x,max(q.y,q.z)),mid=q.x+q.y+q.z-lo-hi;vec3 k=(1.-smoothstep(vec3(0.),min(vec3(.3),h*.5),q))*push;k*=k;float rim=clamp(length(k),0.,1.);
vec2 u=gl_FragCoord.xy*px,b=(cam*(-sign(l)*k)).xy*.032*vec2(px.x/px.y,1.);vec3 raw=see(u,0.),c;float wave=0.;if(l.z>0.)for(int i=0;i<8;i++){if(hits[i].w<=0.)continue;vec2 v=l.xy-hits[i].xy;float d=length(v),t=hits[i].z,x=(d-t*1.5)/(.07+t*.12),g=exp(-x*x)*(1.-t)*(1.-t)*hits[i].w;wave+=g+exp(-d*d*60.)*max(0.,1.-t*5.)*hits[i].w;b-=v/(d+.05)*g*x*.022*vec2(px.x/px.y,1.);}
if(m.y>.01){float a=hash(gl_FragCoord.xy)*6.283;c=vec3(0);for(int i=0;i<12;i++){float r=sqrt((float(i)+.5)/12.),z=a+float(i)*2.4;c+=see(u+b+r*vec2(cos(z),sin(z))*px*26.*m.y,2.6*m.y+.6);}c/=12.;c=mix(c,tint*(.62+.38*(l.y/h.y*.5+.5)),.56);}
else{c=vec3(see(u+b,rim*1.2).r,see(u+b*1.12,rim*1.2).g,see(u+b*1.24,rim*1.2).b);c=mix(c,c*tint,.6)+vec3(.012,.016,.022)*(1.-day);}
c=mix(c,mix(vec3(.75,.88,1.),vec3(.16,.47,1.),day),min(wave*.5,.6));float up=clamp(l.y/h.y*.5+.5,0.,1.),line=smoothstep(.12,.48,min(push.x,min(push.y,push.z)))*(1.-.6*step(.01,m.y));c*=1.-day*(.10*rim+.10*line);c=mix(c,R,clamp(f*(.85-day*.25),0.,1.));c+=vec3(.9,.95,1.)*(line*(.10+.40*up*up)+rim*rim*.05)*(1.-day*.55);
o=vec4(mix(raw,c,clamp(m.x,0.,1.)),cover);}`);

const verts = [], index = [], S = 3, side = 2 * S + 2;
for (let axis = 0; axis < 3; axis++) for (const sign of [-1, 1]) {
  const base = verts.length / 6, line = [];
  for (let i = 0; i < side; i++) line.push(i <= S ? [-1, -Math.tan(Math.PI / 4 * (1 - i / S))] : [1, Math.tan(Math.PI / 4 * (i - S - 1) / S)]);
  for (const [cu, u] of line) for (const [cv, v] of line) {
    const c = [], n = []; c[axis] = n[axis] = sign; c[(axis + 1) % 3] = cu; n[(axis + 1) % 3] = u; c[(axis + 2) % 3] = cv; n[(axis + 2) % 3] = v;
    const l = Math.hypot(...n); verts.push(...c, ...n.map(t => t / l));
  }
  for (let i = 0; i < side - 1; i++) for (let j = 0; j < side - 1; j++) {
    const p = base + i * side + j, q = [p, p + side, p + side + 1, p, p + side + 1, p + 1]; index.push(...(sign > 0 ? q : q.reverse()));
  }
}
const mesh = gl.createBuffer(), faces = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, mesh); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
const bodies = data => { // the block shape, drawn once for every row of data
  const vao = gl.createVertexArray(), buffer = gl.createBuffer(); gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, mesh);
  for (const i of [0, 1]) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 24, i * 12); }
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, faces); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(index), gl.STATIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, data.byteLength, gl.DYNAMIC_DRAW);
  for (let i = 0; i < 5; i++) { gl.enableVertexAttribArray(2 + i); gl.vertexAttribPointer(2 + i, i < 4 ? 3 : 4, gl.FLOAT, false, F * 4, i * 12); gl.vertexAttribDivisor(2 + i, 1); }
  return count => { gl.bindVertexArray(vao); if (count === 0) { gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); } else gl.drawElementsInstanced(gl.TRIANGLES, index.length, gl.UNSIGNED_SHORT, 0, count); };
};
const now = new Float32Array(ALL * F), all = bodies(now), pane = new Float32Array(5 * F), panes = bodies(pane);
const quad = gl.createVertexArray(); gl.bindVertexArray(quad);
gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0]), gl.STATIC_DRAW);
gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
const M = 2048, room = (w, h, compare) => {
  const tex = gl.createTexture(), fbo = gl.createFramebuffer(), f = compare ? gl.LINEAR : gl.NEAREST; gl.bindTexture(gl.TEXTURE_2D, tex); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, w, h);
  for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, f], [gl.TEXTURE_MAG_FILTER, f], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], ...(compare ? [[gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE]] : [])]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, tex, 0); gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  return {tex, fbo, w, h, drop() { gl.deleteTexture(tex); gl.deleteFramebuffer(fbo); }};
};
const shadow = room(M, M, true); let front = null;
const sheet = (w, h, format, target) => { // a picture to draw into, with or without its own depth
  const tex = gl.createTexture(), fbo = target || gl.createFramebuffer(); gl.bindTexture(gl.TEXTURE_2D, tex); gl.texStorage2D(gl.TEXTURE_2D, 1, format, w, h);
  for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST); for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0); gl.drawBuffers([gl.COLOR_ATTACHMENT0]); gl.bindFramebuffer(gl.FRAMEBUFFER, null); return {tex, fbo};
};
const unit = (i, tex) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tex); };
{ // what's printed on the files: report, two photos, letter, code, film, installer, table
  const c = document.createElement('canvas'), g = c.getContext('2d'), w = 256, h = 340, Z = matchMedia('(max-width:700px)').matches ? 1 : 1.75; c.width = w * 4 * Z; c.height = h * 5 * Z; g.scale(Z, Z);
  const box = (x, y, a, b, r, f) => { g.fillStyle = f; g.beginPath(); g.roundRect(x, y, a, b, r); g.fill(); }, lines = (y, n, f = '#c9cdd4') => { for (let i = 0; i < n; i++) box(28, y + i * 21, i % 4 === 3 ? 110 : 200 - (i * 37) % 34, 8, 4, f); };
  const sky = (a, b, sun, one, two) => { const f = g.createLinearGradient(0, 0, 0, h); f.addColorStop(0, a); f.addColorStop(.7, b); g.fillStyle = f; g.fillRect(0, 0, w, h); g.fillStyle = sun; g.beginPath(); g.arc(176, 118, 30, 0, 7); g.fill(); for (const [y, col, k] of [[190, one, 1], [240, two, 2]]) { g.fillStyle = col; g.beginPath(); g.moveTo(0, h); g.lineTo(0, y); g.bezierCurveTo(60, y - 70 / k, 110, y + 40, 160, y - 10); g.bezierCurveTo(200, y - 50 / k, 230, y + 10, w, y - 20); g.lineTo(w, h); g.fill(); } g.strokeStyle = '#fff'; g.lineWidth = 18; g.strokeRect(0, 0, w, h); };
  const draw = [
    () => { box(28, 30, 78, 32, 7, '#e5483b'); g.fillStyle = '#fff'; g.font = '700 20px -apple-system,sans-serif'; g.fillText('PDF', 47, 53); lines(92, 4); box(28, 186, 200, 78, 8, '#eceef2'); [30, 52, 40, 66, 48].forEach((v, i) => box(46 + i * 36, 256 - v, 20, v, 4, i === 3 ? '#e5483b' : '#c3c8d1')); lines(284, 2); },
    () => sky('#ffb27a', '#ffe3bd', '#fff6df', '#c65f7c', '#6e3f74'), () => sky('#6fb7f5', '#d8f0ff', '#ffffff', '#4f9c86', '#235e63'),
    () => { box(28, 32, 124, 16, 5, '#2f6fe0'); lines(74, 11); },
    () => { box(0, 0, w, h, 0, '#fcfcfd'); box(0, 0, w, 40, 0, '#e6e9ee'); ['#ff5f57', '#febc2e', '#28c840'].forEach((f, i) => box(18 + i * 21, 14, 12, 12, 6, f)); const ink = ['#d6336c', '#1c7ed6', '#2b8a3e', '#e8590c', '#7048e8']; for (let y = 0; y < 13; y++) { const x = 20 + [0, 1, 1, 2, 2, 1, 0, 0, 1, 2, 2, 1, 0][y] * 20, one = 30 + (y * 31) % 38; if (y === 6) continue; box(x, 62 + y * 21, one, 8, 4, ink[y % 5]); box(x + one + 9, 62 + y * 21, 40 + (y * 47) % 62, 8, 4, '#c3c9d3'); } },
    () => { const f = g.createLinearGradient(0, 0, w, h); f.addColorStop(0, '#5a45d6'); f.addColorStop(1, '#241a55'); g.fillStyle = f; g.fillRect(0, 0, w, h); for (let y = 14; y < h; y += 34) { box(10, y, 16, 20, 4, 'rgb(255 255 255/.75)'); box(230, y, 16, 20, 4, 'rgb(255 255 255/.75)'); } g.fillStyle = '#fff'; g.beginPath(); g.moveTo(104, 128); g.lineTo(168, 170); g.lineTo(104, 212); g.fill(); },
    () => { box(0, 0, w, h, 0, '#f7f1e6'); box(58, 92, 140, 120, 16, '#e0a24a'); box(58, 92, 140, 34, 16, '#f0bd6c'); box(116, 92, 24, 120, 0, '#c9872f'); box(78, 246, 100, 12, 6, '#d8c9ae'); box(98, 270, 60, 10, 5, '#e3d8c4'); },
    () => { box(28, 32, 100, 16, 5, '#1f9d63'); for (let y = 0; y < 9; y++) for (let x = 0; x < 4; x++) box(28 + x * 51, 68 + y * 27, 47, 23, 3, y ? (x === 2 && y % 3 === 1 ? '#bfe8d2' : '#eceef2') : '#cfd4dc'); },
    ...[['#1d3f8f', '#f59a6b', '#ffe1a8', 176, ['#7d4a86', '#4d2f66', '#241a45']], ['#8fd0f7', '#eaf7ff', '#ffffff', 84, ['#9cc4d8', '#4f8aa3', '#1f4f68']], ['#0b1036', '#4b3a8c', '#f4f0ff', 188, ['#39306f', '#231d52', '#100d2e']],
      ['#f7b267', '#f9e2b8', '#fff5dc', 70, ['#e59a4f', '#c96f34', '#8d3f22']], ['#5fc4c0', '#d9f3e6', '#fffbe8', 150, ['#8cc9a1', '#3f9273', '#175647']], ['#e86a8a', '#ffd0b8', '#fff0dc', 128, ['#c14e80', '#7b2f66', '#3c1a47']],
      ['#3b8fe0', '#bfe4ff', '#ffffff', 196, ['#f3d9a0', '#e3b86c', '#c78f45']], ['#101c2e', '#2f6f78', '#d7ffe9', 100, ['#1f5a5e', '#143d47', '#0a232d']], ['#b9c7d6', '#f1f3f4', '#ffffff', 60, ['#c2ccd6', '#8898a8', '#4c5d70']]].map(([one, two, sun, x, hills], n) => () => {
      const f = g.createLinearGradient(0, 0, 0, h * .72); f.addColorStop(0, one); f.addColorStop(1, two); g.fillStyle = f; g.fillRect(0, 0, w, h);
      const shine = g.createRadialGradient(x, 104, 4, x, 104, 130); shine.addColorStop(0, sun); shine.addColorStop(.17, sun); shine.addColorStop(.2, sun + '66'); shine.addColorStop(1, sun + '00'); g.fillStyle = shine; g.fillRect(0, 0, w, h);
      if (n === 2 || n === 7) { g.fillStyle = '#ffffffcc'; for (let i = 0; i < 40; i++) g.fillRect(i * 67 % w, i * 41 % 150, 1.4, 1.4); }
      hills.forEach((col, l) => { const base = 178 + l * 44, sharp = n % 3 !== 0; g.beginPath(); g.moveTo(0, h); for (let X = 0; X <= w; X += 4) { const v = X / w * 6.283, y = sharp ? Math.abs(Math.sin(v * (.9 + l * .5) + n * 1.7 + l)) * 58 + Math.abs(Math.sin(v * 3.1 + n + l * 2)) * 15 : (Math.sin(v * (.6 + l * .3) + n + l * 1.9) + 1) * 30; g.lineTo(X, base - y); } g.lineTo(w, h); const t = g.createLinearGradient(0, base - 70, 0, h); t.addColorStop(0, col); t.addColorStop(1, hills[Math.min(2, l + 1)]); g.fillStyle = t; g.fill(); });
      if (n === 1 || n === 6) { const t = g.createLinearGradient(0, 262, 0, h); t.addColorStop(0, '#3f9fc4'); t.addColorStop(1, '#165a86'); g.fillStyle = t; g.fillRect(0, 262, w, h); g.fillStyle = '#ffffff44'; for (let i = 0; i < 12; i++) g.fillRect(x - 40 + i * 37 % 80, 268 + i * 6, 34 - i, 1.6); }
    }),
    ...[['#4aa8ff', '#1769e8', () => { g.beginPath(); g.roundRect(54, 118, 148, 104, 16); g.fill(); g.strokeStyle = '#2f7ff0'; g.lineWidth = 9; g.lineJoin = 'round'; g.beginPath(); g.moveTo(62, 130); g.lineTo(128, 180); g.lineTo(194, 130); g.stroke(); }],
      ['#6fe07a', '#22ab46', () => { g.beginPath(); g.ellipse(128, 164, 76, 60, 0, 0, 7); g.fill(); g.beginPath(); g.moveTo(74, 194); g.quadraticCurveTo(76, 226, 54, 238); g.quadraticCurveTo(92, 238, 112, 218); g.fill(); }],
      ['#ffc94f', '#f0930f', () => { g.lineWidth = 19; g.lineCap = 'round'; g.lineJoin = 'round'; g.strokeStyle = '#fff'; g.beginPath(); g.arc(128, 128, 32, 0, 7); g.stroke(); g.beginPath(); g.moveTo(128, 162); g.lineTo(128, 238); g.moveTo(128, 206); g.lineTo(154, 206); g.moveTo(128, 234); g.lineTo(148, 234); g.stroke(); }]].map(([one, two, icon]) => () => { const f = g.createLinearGradient(0, 0, 0, h); f.addColorStop(0, one); f.addColorStop(1, two); g.fillStyle = f; g.fillRect(0, 0, w, h); g.fillStyle = '#fff'; icon(); })];
  draw.forEach((d, i) => { g.save(); g.translate(i % 4 * w, Math.floor(i / 4) * h); g.beginPath(); g.rect(0, 0, w, h); g.clip(); box(0, 0, w, h, 0, '#fbfbfa'); d(); g.restore(); });
  gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); const sharp = gl.getExtension('EXT_texture_filter_anisotropic'); if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8); gl.activeTexture(gl.TEXTURE0);
}
gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.enable(gl.CULL_FACE);

const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[r + 4] * b[c * 4 + 1] + a[r + 8] * b[c * 4 + 2] + a[r + 12] * b[c * 4 + 3]; return o; };
const norm = v => { const l = Math.hypot(...v); return v.map(x => x / l); }, cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const look = (e, t) => { const z = norm(e.map((v, i) => v - t[i])), x = norm(cross([0, 1, 0], z)), y = cross(z, x); return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1]; };
const light = norm([-.55, .98, .58]), sun = mul([1 / 9.5, 0, 0, 0, 0, 1 / 9.5, 0, 0, 0, 0, -2 / 40, 0, 0, 0, -1, 1], look(light.map(v => v * 20), [0, 0, 0]));

let warm = false; const hits = new Float32Array(32), touches = []; let touched = 0, tip = [0, 0];
let tick = 0, pools = [0, 0, 0], copy_of = null;
const clear_ = [1, 1, 1];
function paint(eye, L, lens, ground, day) {
  const P = [lens[0], 0, 0, 0, 0, lens[1], 0, 0, -lens[2], -lens[3], -1.02, -1, 0, 0, -2.02, 0], view = mul(P, L), under = mul(view, [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  const W = canvas.width, H = canvas.height, w = W >> 1, h = H >> 1; if (!front || front.w !== w || front.h !== h) { if (front) { for (const t of front.extra) { gl.deleteTexture(t.tex); if (t.fbo !== front.fbo) gl.deleteFramebuffer(t.fbo); } front.drop(); } front = room(w, h); front.extra = [sheet(w, h, gl.RGBA8, front.fbo), sheet(w, h, gl.R8), sheet(w, h, gl.R8)]; }
  tick = (tick + 1) % 64; all(0); gl.disable(gl.BLEND); for (const i of [0, 1, 4, 5]) unit(i, null);
  const cam = [L[0], L[1], L[2], L[4], L[5], L[6], L[8], L[9], L[10]], [facing_, soft, soft2] = front.extra;
  gl.useProgram(depth.p); gl.uniform1f(depth.day, day); gl.uniform1f(depth.skip, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, shadow.fbo); gl.viewport(0, 0, M, M); gl.clear(gl.DEPTH_BUFFER_BIT); gl.uniformMatrix4fv(depth.sun, false, sun); all(ALL);
  gl.useProgram(facing.p); gl.uniform1f(facing.day, day); gl.uniformMatrix3fv(facing.cam, false, cam); gl.uniformMatrix4fv(facing.sun, false, view); gl.bindFramebuffer(gl.FRAMEBUFFER, front.fbo); gl.viewport(0, 0, w, h); gl.clearColor(.5, .5, 1, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); all(ALL);
  gl.disable(gl.DEPTH_TEST); gl.bindVertexArray(quad); unit(1, front.tex); unit(5, facing_.tex);
  gl.useProgram(contact.p); gl.uniform1i(contact.near, 1); gl.uniform1i(contact.normals, 5); gl.uniform4fv(contact.lens, lens); gl.uniform1f(contact.tick, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, soft.fbo); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  gl.useProgram(smooth_.p); gl.uniform1i(smooth_.near, 1); gl.uniform1i(smooth_.normals, 5); gl.uniform1i(smooth_.soft, 4);
  for (const [a, b, x, y] of [[soft, soft2, 1 / w, 0], [soft2, soft, 0, 1 / h]]) { unit(4, a.tex); gl.uniform2f(smooth_.dir, x, y); gl.bindFramebuffer(gl.FRAMEBUFFER, b.fbo); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); }
  unit(4, soft.tex); unit(0, shadow.tex); gl.enable(gl.DEPTH_TEST);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(...ground, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const use = p => { gl.useProgram(p.p); gl.uniform1i(p.map, 0); gl.uniform1i(p.near, 1); gl.uniform1i(p.faces, 2); gl.uniform1f(p.tick, calm.matches ? 0 : tick); gl.uniform1f(p.day, day); gl.uniform4f(p.frame, (.5 + lens[2] / 2) * W, .42 * H, Math.hypot(W * (.5 + Math.abs(lens[2]) / 2), H * .6), day); gl.uniform3fv(p.eye, eye); gl.uniform3fv(p.light, light); gl.uniformMatrix4fv(p.sun, false, sun); gl.uniformMatrix4fv(p.view, false, view); };
  use(backdrop); gl.uniform2f(backdrop.at, lens[2], lens[3] - .1); gl.disable(gl.DEPTH_TEST); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.DEPTH_TEST);
  gl.useProgram(depth.p); gl.uniform1f(depth.skip, 1); gl.uniformMatrix4fv(depth.sun, false, view); gl.colorMask(false, false, false, false); gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 2); all(ALL); gl.disable(gl.POLYGON_OFFSET_FILL); gl.colorMask(true, true, true, true); // what's hidden is never coloured in
  use(solid); gl.uniform1i(solid.soft, 4); gl.uniform2f(solid.px, 1 / W, 1 / H); gl.uniformMatrix3fv(solid.cam, false, cam); gl.uniform4fv(solid.lens, lens); gl.uniform1f(solid.mirror, 0); gl.enable(gl.SAMPLE_ALPHA_TO_COVERAGE); all(ALL);
  gl.uniform1f(solid.mirror, 1); gl.uniformMatrix4fv(solid.view, false, under); gl.frontFace(gl.CW); all(ALL); gl.frontFace(gl.CCW); gl.disable(gl.SAMPLE_ALPHA_TO_COVERAGE);
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); use(floor_); gl.uniform3f(floor_.tint, .30, .10, .26); gl.uniform4f(floor_.pool, ...pools, 0); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.CULL_FACE);
  if (cases.length) {
    if (!copy_of || copy_of.w !== W || copy_of.h !== H) { if (copy_of) gl.deleteTexture(copy_of.tex); copy_of = {tex: gl.createTexture(), w: W, h: H}; gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, copy_of.tex); gl.texStorage2D(gl.TEXTURE_2D, 6, gl.RGB8, W, H); for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v); }
    pane.fill(0); cases.forEach((c, i) => { const s_ = Math.min(...c.half); pane.set([...c.at, ...c.half, ...(c.turn || [0, 0, 0]), ...(c.tint || clear_), c.show, c.frost || 0, clamp(((c.round || .2) - .03) / Math.max(.001, s_ - .03)), c.cut || 0], i * F); }); panes(0);
    use(glass); gl.uniform1i(glass.behind, 3); gl.uniformMatrix3fv(glass.cam, false, cam); gl.uniform4fv(glass.hits, hits); gl.uniform2f(glass.px, 1 / W, 1 / H); gl.blendFunc(gl.ONE, gl.ONE); gl.uniform1f(glass.front, 0); gl.cullFace(gl.FRONT); panes(cases.length); gl.cullFace(gl.BACK);
    gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, copy_of.tex); gl.copyTexSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 0, 0, W, H); gl.generateMipmap(gl.TEXTURE_2D); gl.activeTexture(gl.TEXTURE0);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.uniform1f(glass.front, 1); panes(cases.length); }
  gl.depthMask(true); return view;
}

// ---------- Labels that stay on their things
const tags = [], holder = $('#tags');
const tag = (scene, at, name, note, show = () => 1, raise = 0) => { const el = holder.appendChild(document.createElement('div')); el.append(name); if (note) { const i = document.createElement('i'); i.textContent = note; el.append(i); } tags.push({scene, at, el, show, raise}); return el; };
sectors.forEach(([n, gb, f]) => tag(1, [4.75 * Math.cos(f), .1, 4.75 * Math.sin(f)], n, gb + ' GB'));
[['Safe to remove', -2.75], ['Check first', 0], ['Not touched', 2.75]].forEach(([n, x]) => tag(2, [x, 0, 1.75], n));
trays.forEach(([n, x]) => tag(3, [x, .0, .98], n));
{ const names = kinds.map(([n, gb], g) => { const at = [0, 0], w = ids.filter(i => blocks[i].k === g); let sum = 0; for (const i of w) { const o = i * F, v = scenes[0].a[o + 3] * scenes[0].a[o + 4]; sum += v; at[0] += scenes[0].a[o] * v; at[1] += scenes[0].a[o + 1] * v; } return [n, gb, at[0] / sum, at[1] / sum]; });
  for (const g of [0, 1, 2, 3, 4]) { const [n, gb, x, y] = names[g]; tag(0, () => [x, y, D / 2 + .5], n, gb + ' GB', () => clamp(heat[g] * 1.4 - .4)).className = 'big'; } }
[['Ollama', -3.2], ['LM Studio', 0], ['Hugging Face', 3.2]].forEach(([n, x]) => tag(4, [x, .0, 1.12], n));
for (const x of [-3.2, 3.2]) tag(4, k => [x, .62 + .3 * glide(clamp(k * 5 - 4)), 0], '13 GB back', '', k => clamp(k * 5 - 4));
piles.forEach(([n, size_, , , x]) => tag(8, [x, .0, .74], n, size_, k => 1 - clamp(k * 6 - .3)));
tag(8, [0, 1.72, 0], 'Your code, untouched', '', k => clamp(k * 6 - 5));
const weight = tag(5, k => { const [h_, gap] = squeeze(k); return [0, FLOOR + TALL_ * h_ + gap + .09, 1.45]; }, '18 GB'); weight.className = 'big';
tag(5, [0, .02, 1.5], 'Every file still there', '', k => clamp(k * 6 - 5));


// ---------- Following the page
// ---------- Words
for (const h of document.querySelectorAll('h1,h2')) { let n = 0; // each word waits below its own line
  const walk = node => { for (const c of [...node.childNodes]) {
    if (c.nodeType === 1) { walk(c); continue; }
    const out = document.createDocumentFragment(); c.data.split(/([ \n]+)/).forEach(w => { if (!w.trim() && !w.includes('\u00a0')) { if (w) out.append(' '); return; } const a = document.createElement('span'), b = document.createElement('span'); a.className = 'w'; b.textContent = w; a.style.setProperty('--n', n++); a.append(b); out.append(a); }); c.replaceWith(out); } };
  walk(h); }
for (const say of document.querySelectorAll('.say')) [...say.children].forEach((e, i) => e.style.setProperty('--n', i));
document.documentElement.classList.add('live');
const seen = new IntersectionObserver(list => { for (const e of list) if (e.isIntersecting) { e.target.classList.add('on'); seen.unobserve(e.target); } }, {rootMargin: '0px 0px -12% 0px'});
for (const h of document.querySelectorAll('.solid>h2,.cards article')) seen.observe(h);
const heat = new Float32Array(7), wordKind = [0, 1, 4, 3, 2]; let word = 4, turned = 0;

const model = $('#model'); let lit_ = null; const solids = [...document.querySelectorAll('.solid')].map(el => ({el})), parts = [...document.querySelectorAll('[data-scene]')].map(el => ({el, i: +el.dataset.scene})).sort((p, q) => p.i - q.i), k = new Float32Array(KINDS), aim = new Float32Array(KINDS);
let edge = '', slow = 0, quality = 1, cases = [], T = -1, S0 = 0, moved = -1e9, span = 1, lift = 1, born = performance.now(), wide = true, mouse = [0, 0], at = [0, 0], last = 0, size = [0, 0], shown = true;
function measure() {
  const y = scrollY; for (const p of [...parts, ...solids]) { const r = p.el.getBoundingClientRect(); p.top = r.top + y; p.h = r.height; } for (const t of tags) t.half = t.el.offsetWidth / 2 + 6;
  const w = canvas.clientWidth, h = canvas.clientHeight, q = Math.min(devicePixelRatio, 1.75, Math.sqrt(3.1e6 / (w * h))); wide = w / h > 1.05;
  if (size[0] !== w || size[1] !== h) { size = [w, h]; canvas.width = w * q * quality; canvas.height = h * q * quality; }
}
const from = new Float32Array(ALL * F), camera = new Float32Array(9), left = new Float32Array(9), glow = new Float32Array(KINDS), rested = () => (last - moved) / 1000 / span;
const viewOf = n => { const v = views[n], out = v.slice(0, 6), shape = size[0] / size[1]; if (wide) out[2] *= clamp(1.6 / shape, 1, 1.35); else { out[4] = tall[n][0]; out[2] *= tall[n][1] * clamp(.62 / shape, .75, 1.25); out[5] = tall[n][2]; } if (n === 3) { const t = ease(clamp(k[3] * 1.3 - .3)); out[1] += t * .15; out[2] *= 1 - t * .18; out[3] -= t * 1.05; } if (n === 8) { const t = ease(clamp(k[8] * 1.5 - .5)); out[2] *= 1 - t * .14; out[3] -= t * .85; if (wide) out[4] += t * .05; } return [...out, ...v[6]]; };
function enter(n) { // a scene always plays to its end, however the page is scrolled
  const back_ = place(n) < place(T), first = T < 0; S0 = T; T = n; moved = last || performance.now(); span = calm.matches ? .001 : first ? 2.6 : n === 7 || S0 === 7 ? .01 : 1.75; lift = first ? 0 : 1;
  rest = 0; if (n === 2 && !calm.matches) { taken = false; goal = value = 0; leave.fill(0); pick.fill(0); clear(false); }
  if (n > 2 && n !== 7) { k[n] = back_ ? 1 : 0; if (n === 3) { sort.touched = false; set(back_); } else aim[n] = k[n]; }
  if (first) { from.set(scenes[n].a); camera.set(viewOf(n)); if (n) span = .001; else { const dark = hex(0x20242d); for (let i = 0; i < N; i++) { const o = i * F; from[o + 2] = D / 2 - .75 - from[o + 5]; from.set(dark, o + 9); } camera[0] = 0; camera[1] = .02; camera[2] *= 1.08; canvas.animate([{opacity: 0}, {opacity: 1}], {duration: 600, easing: 'ease'}); } } else from.set(now);
  left.set(camera);
}
function bend(el, reach = 15, pull = 34) { // liquid glass for page elements, where the browser can do it; plain frosted glass elsewhere
  if (!/Chrome\//.test(navigator.userAgent) || calm.matches) return;
  const w = el.offsetWidth, h = el.offsetHeight, round = Math.min(parseFloat(getComputedStyle(el).borderRadius) || 0, h / 2), c = document.createElement('canvas'), g = c.getContext('2d'); if (!w) return; c.width = w; c.height = h; const px = g.createImageData(w, h);
  const far = (x, y) => { const a = Math.abs(x - w / 2) - w / 2 + round, b = Math.abs(y - h / 2) - h / 2 + round; return Math.hypot(Math.max(a, 0), Math.max(b, 0)) + Math.min(Math.max(a, b), 0) - round; };
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const X = x + .5, Y = y + .5, d = -far(X, Y), t = Math.max(0, 1 - d / reach) ** 2, a = far(X + .5, Y) - far(X - .5, Y), b = far(X, Y + .5) - far(X, Y - .5), o = (y * w + x) * 4; px.data.set([128 - a * t * 127, 128 - b * t * 127, 128, 255], o); }
  g.putImageData(px, 0, 0); const id = 'bend' + (bend.n = (bend.n || 0) + 1), holder = document.createElement('div'); holder.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';
  holder.innerHTML = `<svg width="0" height="0"><filter id="${id}" x="0" y="0" width="${w}" height="${h}" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feImage href="${c.toDataURL()}" x="0" y="0" width="${w}" height="${h}" result="m"/><feDisplacementMap in="SourceGraphic" in2="m" scale="${pull}" xChannelSelector="R" yChannelSelector="G"/></filter></svg>`;
  document.body.append(holder); el.style.backdropFilter = `blur(2.5px) url(#${id}) saturate(1.5)`;
}
function follow() {
  const c = scrollY + innerHeight / 2;
  let to = 0; for (const g of story) if (c >= parts[g].top - (g === 7 ? innerHeight : 0)) to = g;
  if (to !== T) enter(to);
  const seven = parts[7].top - scrollY; aim[7] = seven < innerHeight * .3 ? 1 : 0;
  for (const {el, i} of parts) { // the page only picks the scene; the words come by themselves when the blocks have settled
    const p = parts[i]; p.say = p.say || el.querySelector('.say'); const on = i === T && (i === 7 ? k[7] > .62 : rested() > (lift ? .66 : .02));
    if (p.on !== on) p.say.classList.toggle('on', p.on = on);
  }
  const over = solids.some(e => e.top - scrollY < 40 && e.top + e.h - scrollY > 40), light_ = over || camera[6] > .55; if (light_ !== lit_) document.documentElement.classList.toggle('lit', lit_ = light_);
  shown = parts.some(p => scrollY + innerHeight > p.top && scrollY < p.top + p.h);
}
const sort = $('#sort'), amount = $('#amount'), back = $('#back'), what = $('#what'), free = $('#free'), freeing = $('#freeing'), ruler = $('#ruler'), target = $('#target'), leave = new Float32Array(150), pick = new Float32Array(150), STEP = 17;
let taken = false, rest = 0, pressed = -1e9, goal = 20, shown_ = -1, value = 0, go = false, turn_ = 0, flow = 0;
const handOf = b => b.parentNode.querySelector('.hand');
function set(on) { aim[3] = on ? 1 : 0; sort.classList.toggle('flip', !!on); sort.setAttribute('aria-label', on ? 'Undo' : 'Sort 24 Files'); }
sort.onclick = () => { sort.touched = true; handOf(sort).classList.remove('near'); set(!aim[3]); };
const ticks = Array.from({length: 32}, (_, j) => { const el = ruler.appendChild(document.createElement('i')); if (j % 5 === 0) { el.className = 'five'; el.appendChild(document.createElement('b')).append(j); } return el; });
function dial(v) { // the ruler turns like a wheel under the mark
  if (Math.abs(v - shown_) < .002) return; shown_ = v; const half = ruler.clientWidth / 2;
  ticks.forEach((el, j) => { const d = (j - v) * STEP, t = clamp(Math.abs(d) / half); el.style.transform = `translateX(${half + half * Math.sin(clamp(d / half, -1, 1) * 1.45) / Math.sin(1.45)}px) scaleY(${1 - t * t * .35})`; el.style.opacity = t >= 1 ? 0 : 1 - t * t * .85; el.classList.toggle('in', j <= v + .3); });
  const n = Math.round(v); if (back.textContent !== String(n)) { back.textContent = n; freeing.textContent = `Free Up ${n} GB`; what.textContent = n === 0 ? 'nothing yet' : ['caches', 'extra copies', 'old build files', 'old tool versions'].slice(0, n <= 21 ? 1 : n <= 23 ? 2 : n <= 29 ? 3 : 4).join(', ').replace(/, ([^,]*)$/, ' and $1'); if (!go) free.setAttribute('aria-label', `Free Up ${n} GB`); }
}
function clear(on) { go = on; free.classList.toggle('flip', on); free.setAttribute('aria-label', on ? 'Start Over' : freeing.textContent); }
const take = () => { taken = true; handOf(free).classList.remove('near'); }, aimAt = v => { goal = clamp(v, 0, 31); amount.value = Math.round(goal); if (go) clear(false); };
free.onclick = () => { take(); goal = Math.round(goal); clear(!go); };
amount.oninput = () => { take(); aimAt(+amount.value); };
{ let x = null, speed = 0, when = 0; const end = () => { if (x === null) return; x = null; target.classList.remove('held'); aimAt(Math.round(goal - clamp(speed * 9, -9, 9))); };
  target.addEventListener('pointerdown', e => { take(); x = e.clientX; speed = 0; goal = value; target.classList.add('held'); target.setPointerCapture(e.pointerId); });
  target.addEventListener('pointermove', e => { if (x === null) return; const d = (e.clientX - x) / STEP, dt = Math.max(1, e.timeStamp - when); speed = mix(speed, d / dt * 16, .4); when = e.timeStamp; x = e.clientX; aimAt(goal - d); value = goal; });
  for (const e of ['pointerup', 'pointercancel']) target.addEventListener(e, end);
  let settle; target.addEventListener('wheel', e => { if (Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return; e.preventDefault(); take(); aimAt(goal + e.deltaX / 34); clearTimeout(settle); settle = setTimeout(() => aimAt(Math.round(goal)), 140); }, {passive: false}); }
const press = b => { pressed = last; b.classList.add('down'); setTimeout(() => b.classList.remove('down'), 200); };
function show(dt, settled) { // until someone takes over, the page works its own controls
  if (T === 2 && !taken && settled >= 0) { // choose an amount, free it, start over with another
    rest += dt; const near = rest > 1.9 && rest < 3.3 || rest > 6.4 && rest < 7.8; handOf(free).classList.toggle('near', near);
    if (rest > .3 && !go && rest < 1) goal = [20, 28, 12][turn_ % 3]; if (rest > 2.9 && rest < 6 && !go) { press(free); clear(true); } if (rest > 7.4 && go) { press(free); clear(false); } if (rest > 9) { rest = 0; turn_++; }
  } else if (T === 3 && !sort.touched && settled >= 0) {
    rest = Math.abs(k[3] - aim[3]) < .001 ? rest + dt : 0; const until = aim[3] ? 3 : 1.7; handOf(sort).classList.toggle('near', rest > until - 1.05 || last - pressed < 420);
    if (rest > until) { rest = 0; press(sort); set(!aim[3]); }
  } else rest = 0;
}
dial(20); set(false);
for (const b of document.querySelectorAll('.get')) { b.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse' || calm.matches) return; const q = b.getBoundingClientRect(); b.style.translate = `${(e.clientX - q.left - q.width / 2) * .06}px ${(e.clientY - q.top - q.height / 2) * .12}px`; b.style.setProperty('--mx', e.clientX - q.left + 'px'); b.style.setProperty('--my', e.clientY - q.top + 'px'); }); b.addEventListener('pointerleave', () => b.style.translate = ''); }
addEventListener('resize', () => { measure(); follow(); });
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') mouse = [e.clientX / innerWidth - .5, e.clientY / innerHeight - .5]; }, {passive: true});
new ResizeObserver(() => { measure(); follow(); }).observe(document.body);

function spot(s, i, part, out, time) { // where a seat is inside one scene
  const {a, b, when, width} = scenes[s], o = i * F; let t = 0;
  if (b) t = glide(clamp(when ? (part * (1 + width) - when[i]) / width : part));
  if (s === 7 && b) t = ease(clamp((part * (1 + width) - when[i]) / width));
  for (let d = 0; d < F; d++) out[d] = t ? mix(a[o + d], b[o + d], t) : a[o + d];
  if (s === 2 && i < 150) { // lift off, wind upwards, and go out like sparks
    const g = leave[i]; out[15] = pick[i] * .28; if (g <= 0) return; if (g >= 1) { out[3] = out[4] = out[5] = 0; return; }
    const x = a[o] + 2.75, z = a[o + 2], r0 = Math.hypot(x, z), up = ease(clamp(g / .3)), wind = ease(clamp((g - .12) / .88)), f = Math.atan2(z, x) + wind * 5.2, r = mix(r0, .55 + .75 * Math.sin(wind * 2.6), ease(clamp(g * 1.6))), size_ = 1 - ease(clamp((g - .35) / .65)) * .97;
    out[0] = -2.75 + Math.cos(f) * r; out[1] = a[o + 1] + up * .35 + wind ** 1.4 * 2.9; out[2] = Math.sin(f) * r; out[6] = wind * 1.4; out[7] = -wind * 5.2; for (const d of [3, 4, 5]) out[d] = a[o + 3] * size_; out[14] = wind; out[15] = .28 + ease(clamp(g * 1.5 - .3)) * .6; return;
  }
  if (s === 5) { const [high_, gap, push] = squeeze(part), wide_ = 1 + push * .02, idle = Math.sin(time / 1100) * .035 * (1 - clamp(part * 6));
    for (let d = 0; d < F; d++) out[d] = a[o + d]; if (i === N + 1) out[1] = FLOOR + TALL_ * high_ + gap + .09 + idle;
    if (i < N) { out[1] = FLOOR + (a[o + 1] - FLOOR) * high_; out[4] = a[o + 4] * high_; for (const d of [0, 2, 3, 5]) out[d] *= wide_; out[15] = push * .1; } return; }
  if (s === 4) { const beat = time / 520;
    if (i < N) { const l = i % LAYERS, g = Math.floor(i / LAYERS), wave = Math.max(0, Math.sin(l * .42 - beat)) ** 10, slide_ = glide(clamp((part * 1.28 - when[i]) / .28)), land = !g ? bump((part * 1.28 - when[i] - .16) / .24) : 0;
      if (g) { out[0] = homes[g] * (1 - slide_); if (slide_ >= 1) out[3] = out[4] = out[5] = 0; } out[1] = a[o + 1]; out[15] = .05 + wave * .4 * (g ? 1 - slide_ : 1) + land * .5; for (const d of [3, 5]) out[d] *= 1 + land * .05; return; }
    const e = i - N, lit_ = ease(clamp((part - .84) / .16));
    if (e === 3 || e === 4) { const side = e === 3 ? -1 : 1, l = 1.08 * lit_; out[0] = side * (1.06 + l / 2); out[1] = .1; out[3] = Math.max(.0005, l / 2); out[4] = out[5] = .024 * lit_; }
    else if (e > 4 && e < 9) { const side = e % 2 ? -1 : 1, way = (time / 1300 + (e > 6 ? .5 : 0)) % 1; out[0] = side * (1.06 + 1.08 * way); out[1] = .1; out[3] = .1 * bump(way) * lit_; out[4] = out[5] = .045 * bump(way) * lit_; }
    return;
  }
  if (s === 8 && i < 184) { // the piles go from the bottom, and what's on top comes down gently
    let p = 0, first = 0; if (i < 180) while (i >= first + piles[p][2] * 9) first += piles[p++][2] * 9; else p = i - 180;
    const tall_ = piles[p][2], l = i < 180 ? Math.floor((i - first) / 9) : tall_, gone_ = j => clamp((part * 1.32 - p * .07 - j / tall_ * .72) / .3); let down = 0; for (let j = 0; j < l; j++) down += glide(clamp((gone_(j) - .25) / .75));
    out[1] = a[o + 1] - down * .43; if (i >= 180) { out[7] = Math.sin(time / 1700 + p) * .06; for (const d of [3, 4, 5]) out[d] = a[o + d]; return; }
    const t = gone_(l), x = a[o] - piles[p][4], z = a[o + 2], far = ease(t), size_ = .203 * (1 - ease(clamp((t - .3) / .7))); out[0] = piles[p][4] + x * (1 + far * 1.5) + (x ? 0 : toss[i] * .4 * far); out[2] = z * (1 + far * 1.5) + far * .9; out[1] = Math.max(size_, out[1] - far * .1); out[7] = far * toss[i] * 1.6; for (const d of [3, 4, 5]) out[d] = size_; out[14] = .16; return;
  }
  if (s === 6 && i >= WALL && i < WALL + 46) { // up, against the glass, and down again
    const c = shots[i - WALL], t_ = thrown(i - WALL, part), h = a[o + 3], face = CASE[2] + h; for (let d = 0; d < F; d++) out[d] = a[o + d];
    if (t_ <= 0) return; const u = clamp(t_ / HIT), v = clamp((t_ - HIT) / (1 - HIT)), fall = clamp(v / .62), z = mix(a[o + 2], face, u ** 1.5);
    out[0] = mix(a[o], c.x, u) + c.side * .5 * v; out[1] = mix(a[o + 1], c.y, u) + bump(u) * .5; out[2] = z + ease(v) * 1.15; if (v > 0) out[1] = Math.max(h, mix(c.y, h, fall * fall)) + (v > .62 ? Math.abs(Math.sin((v - .62) / .38 * 6.283)) * .16 * (1 - v) : 0);
    out[6] = u * 6.283 + v * 4.71 * c.side; out[7] = a[o + 7] * (1 - u) + v * 3 * c.side; const squash = v > 0 ? Math.max(0, 1 - v * 9) : 0, size_ = 1 - ease(clamp((v - .7) / .3));
    for (const d of [3, 4, 5]) out[d] = h * size_ * (d === 5 ? 1 - squash * .45 : 1 + squash * .2); return;
  }
  if (i >= N) return;
  if (s === 3 && i < 24) { // drift; then gather by kind, like a hand of cards; then drop in, one behind another
    const c = cards[i], g = glide(clamp((part - c[7] * .14) / .32)), free = 1 - g, w = clamp((part - .5 - c[6] * .26) / .24), into = ease(clamp(w * 1.8)), fall = w < .22 ? -Math.sin(w / .22 * Math.PI) * .035 : ((w - .22) / .78) ** 1.9;
    const grow = g * .35 + into * .65; for (const d of [3, 4, 5]) out[d] = mix(a[o + d], b[o + d], grow);
    for (let d = 0; d < 3; d++) { const e = d === 1 ? fall : into; out[d] = mix(mix(a[o + d], c[d], g), b[o + d], e); out[6 + d] = mix(mix(a[o + 6 + d], c[3 + d], g), b[o + 6 + d], into); }
    out[1] += bump(g) * .3 + Math.sin(time / 1100 + i) * .05 * free + Math.sin(time / 1300 + c[0]) * .02 * (1 - into) * g; out[2] += bump(g) * .7; out[6] += Math.sin(time / 1500 + i * 1.7) * .05 * free; out[7] += Math.sin(time / 1900 + i * 2.3) * .09 * free;
  }
}
const P = new Float32Array(F), pace = [0, 0, 0, 1 / 3.6, 1 / 3, 1 / 2.6, 1 / 5.2, 1 / 2.4, 1 / 3];
function draw(time) {
  requestAnimationFrame(draw);
  const dt = Math.min(.05, (time - last) / 1000); last = time;
  if (!shown) { moved = -1e9; follow(); if (!shown) return; }
  slow = mix(slow, dt, .03); if (slow > .0195 && quality > .6 && time - born > 2500) { quality *= .85; slow = .012; size = [0, 0]; measure(); } // slower machines get fewer pixels, not fewer frames
  const p = clamp(rested()), still = rested() * span;
  if (still > span + .3 && T > 2 && T !== 7 && T !== 3) aim[T] = 1;
  if (calm.matches) { if (T === 3 && !sort.touched) set(true); } else show(dt, still - span);
  value = calm.matches ? goal : value + (goal - value) * (1 - Math.exp(-dt * 7)); dial(value); flow = go ? Math.min(1, flow + dt / 2.1) : 0;
  for (let q = 0; q < 150; q++) { const mine = (149.5 - q) / 150 < Math.round(value) / 31 ? 1 : 0, away = mine && go && (calm.matches || flow * goal / 31 >= (149 - q) / 150) ? 1 : 0; leave[q] = calm.matches ? away : leave[q] + clamp(away - leave[q], -dt / 1, dt / 1.5); pick[q] += (mine - pick[q]) * (1 - Math.exp(-dt * 9)); }
  if (T === 0 && !calm.matches && time - Math.max(turned, born - 700) > 2800) { turned = time; word = (word + 1) % 5; }
  for (let q = 0; q < 7; q++) heat[q] += ((T === 0 && p >= 1 && !calm.matches && wordKind[word] === q ? 1 : 0) - heat[q]) * (1 - Math.exp(-dt * 5));
  for (let i = 0; i < KINDS; i++) k[i] = calm.matches ? aim[i] : pace[i] ? k[i] + clamp(aim[i] - k[i], -dt * pace[i], dt * pace[i]) : k[i] + (aim[i] - k[i]) * (1 - Math.exp(-dt * 8));
  for (let i = 0; i < KINDS; i++) glow[i] += ((i === T && p > .72 ? 1 : 0) - glow[i]) * (calm.matches ? 1 : 1 - Math.exp(-dt * (i === T ? 6 : 14)));
  for (const d of [0, 1]) at[d] += (mouse[d] - at[d]) * (1 - Math.exp(-dt * 3.5));
  for (let i = 0; i < ALL; i++) {
    const o = i * F, j = i < N ? seat[T][i] : i; spot(T, j, k[T], P, time);
    if (p >= 1) { now.set(P, o); if (!used[T][j]) now[o + 3] = now[o + 4] = now[o + 5] = 0; continue; }
    const t = clamp((p - (!lift ? clamp(Math.hypot(P[0], (P[1] - 2.6) * 1.3) / 7.6) : used[T][j] ? wait[T][j] : order[i] * .3) * .5) / .5), e = glide(t);
    if (!used[T][j]) { for (let d = 0; d < F; d++) now[o + d] = from[o + d]; for (const d of [3, 4, 5]) now[o + d] *= 1 - ease(clamp(p * 2.4 - order[i] * .8)); continue; } // not needed next: it bows out where it stands
    const newborn = from[o + 3] < .001, far = newborn ? 0 : Math.hypot(P[0] - from[o], P[2] - from[o + 2]);
    for (let d = 0; d < 13; d++) now[o + d] = newborn && d !== 3 && d !== 4 && d !== 5 ? P[d] : mix(from[o + d], P[d], e);
    if (newborn && lift) now[o + 1] += (1 - e) * .5;
    if (lift && far) { const h = bump(e); now[o + 1] += h * (.18 + far * .13); const slim = 1 - h * .14; for (const d of [3, 4, 5]) now[o + d] *= slim; }
    now[o + 14] = mix(from[o + 14], P[14], e); now[o + 15] = mix(from[o + 15], P[15], e) + (lift ? 0 : bump(t) * .16);
    const x = from[o + 13], y = P[13], had = x % 2, has = y % 2; now[o + 13] = has && !newborn ? y - 1 + e * .999 : has ? y : had ? x - Math.min(1, had) + (1 - e) * .999 * Math.min(1, had) : 0;
  }
  const aimed = viewOf(T), g = p >= 1 ? 1 : lift ? (p < .5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2) : ease(p); for (let i = 0; i < 9; i++) camera[i] = mix(left[i], aimed[i], g);
  const sway = calm.matches ? 0 : Math.sin(time / 6000) * .08, ground = [camera[6], camera[7], camera[8]]; let [yaw, tilt, far, high, right, up] = camera;
  yaw += sway + at[0] * .22; tilt += at[1] * .08;

  const z = 1 / Math.tan(.26), lens = [z * size[1] / size[0], z, right, up], eye = [Math.sin(yaw) * Math.cos(tilt) * far, high + Math.sin(tilt) * far, Math.cos(yaw) * Math.cos(tilt) * far], L = look(eye, [0, high, 0]);
  if (T === 0 && p >= 1) for (let i = 0; i < N; i++) { const o = i * F, h = heat[blocks[i].k]; if (h > .01) { if (now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += h * (.16 + .16 * Math.abs(toss[i])); now[o + 15] = h * .12; } } // the word being said steps forward
  if (wide && !calm.matches && p >= 1 && T === 0) { // blocks under the pointer lean out
    const dx = (at[0] * 2 - right) / lens[0], dy = (-at[1] * 2 - up) / z, ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), t = (D / 2 + .2 - eye[2]) / ray[2], px = eye[0] + ray[0] * t, py = eye[1] + ray[1] * t;
    for (let i = 0; i < N; i++) { const o = i * F, near = Math.hypot(now[o] - px, now[o + 1] - py); if (near < 1.3 && now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += (1 - near / 1.3) ** 2 * .75; }
  }
  const m = clamp((k[4] * 1.28 - .1) / 1.1); pools = [glow[4] * (1 - m), glow[4] * (1 + m * .5), glow[4] * (1 - m)];
  const low = (1 - ease(glow[6])) * 1.3; hits.fill(0);
  if (T === 6 && glow[6] > .5) { let h_ = 0; const add = (x, y, t, w) => { if (h_ < 32) hits.set([x, y - CASE[1] - .02, t, w], h_); h_ += 4; };
    for (const f of touches) add(f.x, f.y, clamp((time - f.t) / 900), f.w); while (touches.length && time - touches[0].t > 900) touches.shift();
    if (k[6] < 1) for (let q = 0; q < 46; q++) { const t = (thrown(q, k[6]) - HIT) / .42; if (t > 0 && t < 1) add(shots[q].x, shots[q].y, t, .9); }
    if (wide && !calm.matches && time - touched > 170 && Math.hypot(mouse[0] - tip[0], mouse[1] - tip[1]) > .012) { // your own pointer can't get in either
      const dx = (mouse[0] * 2 - right) / lens[0], dy = (-mouse[1] * 2 - up) / z, ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), t = (CASE[2] - eye[2]) / ray[2], x = eye[0] + ray[0] * t, y = eye[1] + ray[1] * t;
      tip = [...mouse]; if (Math.abs(x) < CASE[0] && y > 0 && y < CASE[1] * 2) { touched = time; if (touches.length > 3) touches.shift(); touches.push({x, y, t: time, w: .55}); } } }
  cases = glow[6] > .004 ? [{at: [0, CASE[1] + .02 + low, 0], half: CASE, show: glow[6], round: .24}]
    : glow[7] > .004 ? [{at: [0, H / 2 + .1, 0], half: [W / 2 + .16, H / 2 + .1, D / 2 + .16], show: glow[7], round: .2}] : [];
  if (!warm) { warm = true; cases = [{at: [0, 1, 0], half: [1, 1, 1], show: .004, round: .2}]; }
  const view = paint(eye, L, lens, ground, clamp((ground[0] - night[0]) / (day[0] - night[0])));
  for (const t of tags) {
    const near = glow[t.scene] * t.show(k[t.scene]); if (near < .01) { if (t.seen !== false) { t.seen = false; t.el.style.visibility = 'hidden'; } continue; } if (!t.seen) { t.seen = true; t.el.style.visibility = ''; } t.el.style.opacity = near;
    const spot_ = typeof t.at === 'function' ? t.at(k[t.scene]) : t.at, [x, y, q] = [spot_[0], spot_[1] + (wide ? 0 : t.raise * 1.1), spot_[2]], half = t.half, w = view[3] * x + view[7] * y + view[11] * q + view[15];
    if (!t.scene && Math.abs((view[0] * x + view[4] * y + view[8] * q + view[12]) / w) > .8) t.el.style.opacity = 0;
    t.el.style.transform = `translate(${clamp(((view[0] * x + view[4] * y + view[8] * q + view[12]) / w * .5 + .5) * size[0], half, size[0] - half)}px,${(.5 - (view[1] * x + view[5] * y + view[9] * q + view[13]) / w * .5) * size[1]}px) translate(-50%,-50%)`;
  }
  follow(); const paper_ = `rgb(${ground.map(v => Math.round(v * 255))})`; if (paper_ !== edge && p >= 1) document.documentElement.style.backgroundColor = edge = paper_;
  const heavy = Math.round(mix(18, 10, clamp((1 - squeeze(k[5])[0]) / (1 - SMALL)))) + ' GB'; if (glow[5] > .004 && weight.textContent !== heavy) weight.textContent = heavy;
  const saved = String(Math.round(26 * m)); if (model.textContent !== saved) model.textContent = saved;
}
measure(); follow();
for (const {el, i} of parts) el.querySelector('.say').addEventListener('focusin', () => { if (i !== T) scrollTo(0, parts[i].top); }); // Tab brings its own scene along
bend($('.bar')); for (const el of document.querySelectorAll('#tags .big,.hero .get')) bend(el, 16, 38);
requestAnimationFrame(draw);
}
for (const i of document.querySelectorAll('.win img')) i.decode().catch(() => 0);
const copy_ = document.querySelector('#copy'); copy_.onclick = async () => { await navigator.clipboard.writeText(document.querySelector('#line').textContent); copy_.textContent = 'Copied'; setTimeout(() => copy_.textContent = 'Copy', 1600); };
}
