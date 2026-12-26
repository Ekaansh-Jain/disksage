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
{ const a = blank(); pack(a, ids, [-W / 2, .02, -D / 2, W / 2, H, D / 2]); relief(a); scenes.push({a}); }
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
// 3. Downloads: loose files in the air, and six folders waiting for them
const trays = [], cards = [];
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), types = [['PDFs', 28, [0]], ['Images', 26, [1, 2]], ['Documents', 22, [3, 7]], ['Code', 18, [4]], ['Videos', 14, [5]], ['Installers', 12, [6]]];
  const list = []; types.forEach(([, n, faces], t) => { for (let q = 0; q < n; q++) list.push([t, q, faces[q % faces.length]]); });
  const deck = list.map((v, i) => [order[i], v]).sort((p, q) => p[0] - q[0]).map(v => v[1]), wide = .86, plate = C.folder, lid = hex(0x5ba6ee);
  types.forEach(([name, n], t) => {
    const x = (t % 3 - 1) * 2.12, z = t < 3 ? -1.75 : 1.45; trays.push([name, n, x, z]);
    for (const [m, open] of [[a, .34], [b, .16]]) {
      put(m, N + t, [x, .78, z - .3], [wide, .72, .022], [-.08, 0, 0], plate);
      put(m, N + 6 + t, [x - .5, 1.5, z - .357], [.3, .1, .022], [-.08, 0, 0], plate);
      put(m, N + 12 + t, [x, .52 * Math.cos(open), z + .26 + .5 * Math.sin(open)], [wide, .5, .024], [open, 0, 0], lid);
    }
    for (const m of [a, b]) for (const e of [t, 6 + t, 12 + t]) m[(N + e) * F + 12] = .35;
  });
  deck.forEach(([t, q, face], i) => {
    const [, n, x, z] = trays[t], put_ = (m, at, turn) => { put(m, i, at, [.35, .465, .006], turn, C.paper); paper(m, i, face); };
    put_(a, [(i % 12 - 5.5) * .56 + toss[i] * .2, 2.35 + Math.floor(i / 12) % 5 * .56 + toss[i + 120] * .2, (Math.floor(i / 60) - .5) * 1.5 + toss[i + 240] * .5], [toss[i + 60] * .4, toss[i + 30] * .75, toss[i + 90] * .5]);
    put_(b, [x + toss[i] * .2, .66 + (1 - q / n) * .2 + Math.abs(toss[i + 9]) * .07, z - .2 + q / n * .38], [-.06 + q / n * .2, 0, toss[i + 5] * .035]);
    const f = n > 1 ? q / (n - 1) - .5 : 0; cards.push([x + f * 1.16, (t < 3 ? 3.62 : 2.98) - f * f * .5, z + f * .25 + q * .004, -.04, .12, -f * .62, q / n, i / 120]);
  });
  scenes.push({a, b, when, width: .34}); }
// 4. One model, three apps: the outer two come apart, piece by piece, into the one they're copies of
const orb = [], CY = 1.72, R = 1.08, homes = [0, -3.15, 3.15];
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), hues = [hex(0x5b5bf0), hex(0xb04df0), hex(0xf0559c), hex(0xff9350)];
  for (let i = 0; i < 360; i++) {
    const q = i % 120, x = homes[Math.floor(i / 120)], y = 1 - 2 * (q + .5) / 120, w = Math.sqrt(1 - y * y), f = q * 2.39996, d = [Math.cos(f) * w, y, Math.sin(f) * w], g = clamp(.5 + y * .5 + Math.sin(f) * .06) * 2.999, l = Math.floor(g);
    if (i < 120) orb.push([...d, -Math.asin(y), Math.atan2(d[0], d[2])]);
    for (const [m, X_] of [[a, x], [b, 0]]) { put(m, i, [X_ + d[0] * R, CY + y * R, d[2] * R], [.167, .167, .085], orb[q].slice(3).concat(0), hues[l].map((v, e) => mix(v, hues[l + 1][e], g - l))); m[i * F + 12] = 1; m[i * F + 14] = 1; }
    when[i] = q / 120 * .72;
  }
  for (const m of [a, b]) {
    homes.forEach((x, e) => { put(m, N + e, [x, .09, 0], [1.02, .09, .8], null, hex(0x3b404c)); m[(N + e) * F + 12] = .8; m[(N + e) * F + 14] = .8;
      put(m, N + 9 + e, [x, CY, 0], [.84, .84, .84], null, hex(0xff6b3a)); m[(N + 9 + e) * F + 14] = m[(N + 9 + e) * F + 15] = 1; });
    for (let e = 3; e < 9; e++) { put(m, N + e, [e % 2 ? -1.02 : 1.02, .1, 0], [.0005, .0005, .0005], null, hex(e < 5 ? 0x9b5cf5 : 0xffb08a)); m[(N + e) * F + 14] = m[(N + e) * F + 15] = 1; }
  }
  scenes.push({a, b, when, width: .28}); }
// 5. Compress: every block is still there, only the air between them goes
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), tint = [C.apps, C.data, C.docs, C.dev, C.media];
  for (let i = 0; i < 216; i++) {
    const at = [i % 6 - 2.5, Math.floor(i / 36), Math.floor(i / 6) % 6 - 2.5], g = (at[0] + 2.5 + at[1] + at[2] + 2.5) / 15 * 3.999, c = tint[Math.floor(g)].map((v, d) => mix(v, tint[Math.floor(g) + 1][d], g % 1));
    put(a, i, [at[0] * .6, .3 + at[1] * .6, at[2] * .6], [.19, .19, .19], null, c); put(b, i, [at[0] * .325, .17 + at[1] * .325, at[2] * .325], [.158, .158, .158], null, c);
    when[i] = 1 - Math.hypot(at[0], at[1] - 2.5, at[2]) / 4.4;
  }
  scenes.push({a, b, when, width: .8}); }
// 6. Off limits
const vault = [['Photos', C.media], ['Mail', C.apps], ['Messages', C.down], ['Passwords', C.docs]];
{ const a = blank(), s = .24, step = .5;
  for (let i = 0; i < 108; i++) { const g = Math.floor(i / 27), q = i % 27; put(a, i, [(g - 1.5) * 1.78 + (q % 3 - 1) * step, s + Math.floor(q / 9) * step, (Math.floor(q / 3) % 3 - 1) * step], [s, s, s], null, shadeOf(vault[g][1], i)); }
  for (let i = 108; i < N; i++) { const f = rnd() * 6.283, r = 1 + rnd() * .75, h = .07 + rnd() * .13; put(a, i, [Math.cos(f) * 4.6 * r, h, Math.sin(f) * 2.5 * r], [h, h, h], [0, rnd() * 3, 0], C.steel); }
  const b = copy(a), when = new Float32Array(ALL).fill(9);
  for (let i = 108; i < N; i++) { when[i] = (a[i * F] + 8.2) / 16.4; b[i * F] += 3.5; b[i * F + 7] += 4; gone(b, i, .8); }
  scenes.push({a, b, when, width: .3}); }
// 7. Room: the full disk again, in glass, until what isn't needed lifts out
{ const a = blank(), b = blank(), when = new Float32Array(ALL).fill(0), stay = i => (i * 7919) % 100 < 46, box = [-W / 2, .06, -D / 2, W / 2, H - .02, D / 2];
  pack(a, ids, box); pack(b, ids.filter(stay), [box[0], box[1], box[2], box[3], H * .38, box[5]]);
  ids.forEach(i => { const o = i * F; if (stay(i)) { when[i] = .42 + (a[o + 1] / H) * .4; return; } for (let d = 0; d < F; d++) b[o + d] = a[o + d]; b[o] += toss[i] * 1.2; b[o + 1] = H + 2.6 + order[i] * 2.4; b[o + 2] += toss[(i * 3) % N] * 1.4; b[o + 6] = toss[i] * 1.5; b[o + 7] = toss[(i * 5) % N] * 2; b[o + 3] = b[o + 4] = b[o + 5] = 0; when[i] = (1 - a[o + 1] / H) * .55 + order[i] * .1; });
  scenes.push({a, b, when, width: .42}); }
// Who goes where: the top of one shape leaves first and lays the bottom of the next, staying on its own side
const used = scenes.map(({a, b}) => Uint8Array.from({length: ALL}, (_, i) => a[i * F + 3] > 0 || (b ? b[i * F + 3] > 0 : 0)));
scenes.forEach((s, n) => { for (let i = 0; i < ALL; i++) { const o = i * F; if (Math.abs(s.a[o + 3] - .0) < 1e-6) used[n][i] = 0; } });
const seat = scenes.map(() => Int32Array.from({length: ALL}, (_, i) => i));
for (let n = 2; n < 8; n++) {
  const was = scenes[n - 1].b || scenes[n - 1].a, is = scenes[n].a, row = (a, o) => Math.round(a[o + 1] / .45);
  const out = ids.slice().sort((p, q) => { const x = seat[n - 1][p], y = seat[n - 1][q]; return used[n - 1][y] - used[n - 1][x] || row(was, y * F) - row(was, x * F) || was[x * F] - was[y * F]; });
  const into = ids.slice().sort((x, y) => used[n][y] - used[n][x] || row(is, x * F) - row(is, y * F) || is[x * F] - is[y * F]);
  if (n === 2) { const side = [0, 2, 3, 5, 6, 4, 1], third = x => Math.round(is[x * F] / 2.75); // from the map, each colour heads for one stack
    out.sort((p, q) => side[blocks[p].k] - side[blocks[q].k] || was[q * F + 1] - was[p * F + 1]); into.sort((x, y) => third(x) - third(y) || row(is, x * F) - row(is, y * F)); }
  out.forEach((block, q) => { seat[n][block] = into[q]; });
}
const wait = scenes.map(({a}, n) => Float32Array.from({length: ALL}, (_, i) => { // when each one sets off, 0 to 1
  const x = a[i * F], y = a[i * F + 1], z = a[i * F + 2];
  if (n === 4 && i >= N + 9) return .95;
  if (i >= N) return .1 + clamp((x + 4) / 8) * .3;
  if (n === 1) return clamp((Math.atan2(z, x) / 6.283 + 1) % 1);
  if (n === 2) return clamp((x + 3.6) / 7.2) * .7 + clamp(y / 2.5) * .3;
  return clamp(clamp(y / 4) * .68 + clamp((x + 4) / 8) * .32);
}));
// Camera: turn, tilt, distance, target height, shift right, shift up; then the ground colour
const night = hex(0x111215), day = hex(0xeceef1);
const views = [[-.5, .22, 13.6, 1.95, .53, -.02, night], [.35, .82, 22, .2, -.44, 0, night], [-.24, .3, 18, 1.15, .37, -.04, night], [.2, .33, 18.6, 2.05, -.42, 0, night],
  [-.3, .24, 17.5, 1.1, 0, -.12, night], [.62, .3, 15.4, 1.65, .4, 0, night], [-.2, .34, 19.5, .8, 0, -.3, day], [-.5, .22, 19.5, 1.95, 0, -.36, day]];
const tall = [[.02, 1.9, .36], [0, 1.72, .36], [0, 1.75, .34], [0, 1.62, .36], [0, 2.0, .3], [0, 1.6, .34], [0, 2.1, .3], [0, 1.85, -.42]]; // phones: shift right, distance, shift up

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
for(int i=0;i<20;i++){float r=sqrt((float(i)+.5)/20.)*.0062,f=a+float(i)*2.4;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias-r*.12));}return o/20.;}`;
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
const solid = program(shape + `out vec3 n,w,c,ln,cn;out vec4 m2;out vec4 s,e;void main(){w=world(n);c=color;m2=stuff;ln=normal;cn=corner;s=sun*vec4(w,1);gl_Position=view*vec4(w,1);e=gl_Position;}`,
  shade + studio + `in vec3 n,w,c,ln,cn;in vec4 m2,s,e;uniform sampler2D faces;uniform vec3 eye,light;uniform mat3 cam;uniform vec4 lens;uniform float mirror;uniform sampler2D near;out vec4 o;
vec3 back(vec2 ndc){float d=textureLod(near,ndc*.5+.5,0.).r*2.-1.,z=-2.02/(1.02-d);return vec3((ndc.x-lens.z)*-z/lens.x,(ndc.y-lens.w)*-z/lens.y,z);}
float open_(vec3 N,vec3 P){float a=hash(gl_FragCoord.xy+17.)*6.283,b=hash(gl_FragCoord.yx+5.),k=0.;vec2 c=e.xy/e.w,r=.5*lens.xy/-P.z;
for(int i=0;i<18;i++){float q=(float(i)+.25+b*.75)/18.;q=q*(.35+.65*q);float f=a+float(i)*2.4;vec3 v=back(c+r*q*vec2(cos(f),sin(f)))-P;float d=dot(v,v);k+=max(0.,dot(v,N)-.01-.004*-P.z*.1)/(sqrt(d)+.05)*smoothstep(.55,.02,d);}k/=18.;return mix(1.,.08,smoothstep(0.,.36,k));}
void main(){stage();if(mirror>.5&&w.y<.0)discard;vec3 N=normalize(n),V=normalize(eye-w),H=normalize(light+V);float nv=max(dot(N,V),.001),nl=dot(N,light),k=lit(s,.0014)*smoothstep(.02,.3,nl);nl=max(nl,0.);float m=m2.x*mix(.32,1.,day);
vec3 a=pow(c,vec3(2.2+day*.5));float id=floor(m2.y*.5+.0005),amt=m2.y-id*2.;vec2 q=cn.xy*.5+.5;if(ln.z<0.)q.x=1.-q.x;vec3 print=texture(faces,(vec2(mod(id,4.),floor(id/4.))+vec2(q.x,1.-q.y)*.984+.008)/vec2(4.,2.)).rgb;a=mix(a,pow(print,vec3(2.2)),clamp(amt,0.,1.)*step(.7,abs(ln.z)));float ao=mirror>.5?.8:open_(cam*N,vec3(cam*(w-eye)));ao*=mix(.6,1.,smoothstep(-.02,.5,w.y+max(N.y,0.)*.3));
float rough=mix(.8,mix(.44,.27,day),m2.x);vec3 F0=mix(vec3(.035),pow(a,vec3(.86))*1.05+.02,m),F=F0+(max(vec3(1.-rough),F0)-F0)*pow(1.-nv,5.);
vec3 hemi=mix(mix(vec3(.10,.105,.12),vec3(.58,.605,.66),N.y*.5+.5),mix(vec3(.40),vec3(.74,.76,.80),N.y*.5+.5),day);
float r2=rough*rough;r2*=r2;float d=max(dot(N,H),0.);d=d*d*(r2-1.)+1.;float G=r2/(3.1416*d*d)/(4.*max(.1,pow(max(dot(light,H),0.),2.))*(rough+.5));
vec3 key=vec3(3.1,2.95,2.7)*mix(1.,.62,day)*k*nl;
vec3 x=a*mix(1.,mix(.55,.42,day),m)*(hemi*ao+key*.5)+env(reflect(-V,N),rough)*F*mix(ao,1.,.12)*mix(.65,1.,.35+.65*k)*mix(.5,1.,m)+F*min(G,6.)*key*.5;
x=mix(x,pow(c,vec3(2.2))*(.75+1.1*nv*nv),clamp(m2.w,0.,1.));x=film(x)+(hash(gl_FragCoord.xy)-.5)/220.;if(mirror>.5)x=mix(x,ground,smoothstep(.0,2.6,w.y));o=vec4(x,1);}`);
const depth = program(shape + `void main(){vec3 n;gl_Position=sun*vec4(world(n),1);}`, `void main(){}`);
const plate = `in vec3 corner;`;
const backdrop = program(plate + `out vec2 p;void main(){p=corner.xy;gl_Position=vec4(corner.xy,1,1);}`,
  noise + sky_ + `in vec2 p;uniform vec2 at;out vec4 o;void main(){stage();float d=length((p-at)*vec2(.8,1.));vec3 g=ground*mix(mix(1.5,.8,smoothstep(0.,1.5,d)),1.,day);o=vec4(g+(hash(gl_FragCoord.xy)-.5)/200.,1);}`);
const floor_ = program(plate + `uniform mat4 view,sun;out vec4 s;out vec3 w;void main(){w=vec3(corner.x*30.,0,corner.y*30.);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + sky_ + `in vec4 s;in vec3 w;uniform vec3 eye,tint;uniform vec4 pool;out vec4 o;void main(){stage();float d=length(w.xz),k=(1.-lit(s,.004))*(1.-smoothstep(6.,9.,d)),f=pow(1.-normalize(eye-w).y,3.);
vec3 g=ground*mix(1.5,1.02,day);float a=mix(.86,.8,day)-f*.22;a*=1.-smoothstep(5.,11.,d);float q=k*mix(.78,.3,day);g=g*(1.-q);for(int i=0;i<3;i++){vec2 v=w.xz-vec2(float(i-1)*3.15,.1);g+=tint*pool[i]*exp(-dot(v,v)*.42);}o=vec4(g,max(a,q*(1.-smoothstep(6.,10.,d)))+hash(gl_FragCoord.xy)/255.);}`);
const glass = program(shape + `out vec3 n,w,l,h;out float show;void main(){show=stuff.x;w=world(n);l=corner*half_;h=half_;gl_Position=view*vec4(w,1);}`,
  noise + studio + `in vec3 n,w,l,h;in float show;uniform vec3 eye;out vec4 o;void main(){stage();vec3 N=normalize(n),V=normalize(eye-w);if(!gl_FrontFacing)N=-N;float nv=max(dot(N,V),0.),f=.045+.955*pow(1.-nv,4.);
vec3 q=h-abs(l),e=vec3(max(q.x,q.y),max(q.y,q.z),max(q.x,q.z));vec3 t=vec3(q.x+q.y,q.y+q.z,q.x+q.z);float z=min(max(q.x,q.y),min(max(q.y,q.z),max(q.x,q.z))),edge=exp(-z*95.),wide=exp(-z*9.);
vec3 r=env(reflect(-V,N),.05)*f;vec3 x=r*.8+vec3(.55,.66,.82)*edge*.16+vec3(.10,.14,.2)*wide*.06;
float a=mix(.015+f*.2+edge*.22+wide*.03,.05+f*.3+edge*.5+wide*.1,day);vec3 lit_=mix(vec3(.52,.62,.74),vec3(1.),clamp(f*2.+.35-edge*.7,0.,1.))*a;o=vec4(mix(film(x)*.85,lit_,day),a)*show;}`);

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
{ // what's printed on the files: report, two photos, letter, code, film, installer, table
  const c = document.createElement('canvas'), g = c.getContext('2d'), w = 256, h = 340; c.width = w * 4; c.height = h * 2;
  const box = (x, y, a, b, r, f) => { g.fillStyle = f; g.beginPath(); g.roundRect(x, y, a, b, r); g.fill(); }, lines = (y, n, f = '#c9cdd4') => { for (let i = 0; i < n; i++) box(28, y + i * 21, i % 4 === 3 ? 110 : 200 - (i * 37) % 34, 8, 4, f); };
  const sky = (a, b, sun, one, two) => { const f = g.createLinearGradient(0, 0, 0, h); f.addColorStop(0, a); f.addColorStop(.7, b); g.fillStyle = f; g.fillRect(0, 0, w, h); g.fillStyle = sun; g.beginPath(); g.arc(176, 118, 30, 0, 7); g.fill(); for (const [y, col, k] of [[190, one, 1], [240, two, 2]]) { g.fillStyle = col; g.beginPath(); g.moveTo(0, h); g.lineTo(0, y); g.bezierCurveTo(60, y - 70 / k, 110, y + 40, 160, y - 10); g.bezierCurveTo(200, y - 50 / k, 230, y + 10, w, y - 20); g.lineTo(w, h); g.fill(); } g.strokeStyle = '#fff'; g.lineWidth = 18; g.strokeRect(0, 0, w, h); };
  const draw = [
    () => { box(28, 30, 78, 32, 7, '#e5483b'); g.fillStyle = '#fff'; g.font = '700 20px -apple-system,sans-serif'; g.fillText('PDF', 47, 53); lines(92, 4); box(28, 186, 200, 78, 8, '#eceef2'); [30, 52, 40, 66, 48].forEach((v, i) => box(46 + i * 36, 256 - v, 20, v, 4, i === 3 ? '#e5483b' : '#c3c8d1')); lines(284, 2); },
    () => sky('#ffb27a', '#ffe3bd', '#fff6df', '#c65f7c', '#6e3f74'), () => sky('#6fb7f5', '#d8f0ff', '#ffffff', '#4f9c86', '#235e63'),
    () => { box(28, 32, 124, 16, 5, '#2f6fe0'); lines(74, 11); },
    () => { box(0, 0, w, h, 0, '#1b1f2a'); ['#ff7ab2', '#7fd6ff', '#a9e57f', '#ffd479', '#b49cff'].forEach((f, i, all) => { for (let y = i; y < 13; y += 5) { box(26 + (y * 29) % 3 * 20, 32 + y * 22, 46 + (y * 31) % 40, 8, 4, f); box(96 + (y * 29) % 3 * 20 + 26, 32 + y * 22, 40 + (y * 47) % 50, 8, 4, '#59627a'); } }); },
    () => { const f = g.createLinearGradient(0, 0, w, h); f.addColorStop(0, '#5a45d6'); f.addColorStop(1, '#241a55'); g.fillStyle = f; g.fillRect(0, 0, w, h); for (let y = 14; y < h; y += 34) { box(10, y, 16, 20, 4, 'rgb(255 255 255/.75)'); box(230, y, 16, 20, 4, 'rgb(255 255 255/.75)'); } g.fillStyle = '#fff'; g.beginPath(); g.moveTo(104, 128); g.lineTo(168, 170); g.lineTo(104, 212); g.fill(); },
    () => { box(0, 0, w, h, 0, '#f7f1e6'); box(58, 92, 140, 120, 16, '#e0a24a'); box(58, 92, 140, 34, 16, '#f0bd6c'); box(116, 92, 24, 120, 0, '#c9872f'); box(78, 246, 100, 12, 6, '#d8c9ae'); box(98, 270, 60, 10, 5, '#e3d8c4'); },
    () => { box(28, 32, 100, 16, 5, '#1f9d63'); for (let y = 0; y < 9; y++) for (let x = 0; x < 4; x++) box(28 + x * 51, 68 + y * 27, 47, 23, 3, y ? (x === 2 && y % 3 === 1 ? '#bfe8d2' : '#eceef2') : '#cfd4dc'); }];
  draw.forEach((d, i) => { g.save(); g.translate(i % 4 * w, Math.floor(i / 4) * h); g.beginPath(); g.rect(0, 0, w, h); g.clip(); box(0, 0, w, h, 0, '#fbfbfa'); d(); g.restore(); });
  gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); const sharp = gl.getExtension('EXT_texture_filter_anisotropic'); if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8); gl.activeTexture(gl.TEXTURE0);
}
gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE);

const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[r + 4] * b[c * 4 + 1] + a[r + 8] * b[c * 4 + 2] + a[r + 12] * b[c * 4 + 3]; return o; };
const norm = v => { const l = Math.hypot(...v); return v.map(x => x / l); }, cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const look = (e, t) => { const z = norm(e.map((v, i) => v - t[i])), x = norm(cross([0, 1, 0], z)), y = cross(z, x); return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1]; };
const light = norm([-.55, .98, .58]), sun = mul([1 / 9.5, 0, 0, 0, 0, 1 / 9.5, 0, 0, 0, 0, -2 / 40, 0, 0, 0, -1, 1], look(light.map(v => v * 20), [0, 0, 0]));

let tick = 0, pools = [0, 0, 0];
function paint(eye, L, lens, ground, day) {
  const P = [lens[0], 0, 0, 0, 0, lens[1], 0, 0, -lens[2], -lens[3], -1.02, -1, 0, 0, -2.02, 0], view = mul(P, L), under = mul(view, [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  const W = canvas.width, H = canvas.height, w = W >> 1, h = H >> 1; if (!front || front.w !== w || front.h !== h) { front?.drop(); front = room(w, h); }
  tick = (tick + 1) % 64; all(0); gl.useProgram(depth.p); gl.uniform1f(depth.day, day); gl.disable(gl.BLEND);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, null); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, null);
  for (const [r, m] of [[shadow, sun], [front, view]]) { gl.bindFramebuffer(gl.FRAMEBUFFER, r.fbo); gl.viewport(0, 0, r.w, r.h); gl.clear(gl.DEPTH_BUFFER_BIT); gl.uniformMatrix4fv(depth.sun, false, m); all(ALL); }
  gl.bindTexture(gl.TEXTURE_2D, front.tex); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, shadow.tex);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(...ground, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const use = p => { gl.useProgram(p.p); gl.uniform1i(p.map, 0); gl.uniform1i(p.near, 1); gl.uniform1i(p.faces, 2); gl.uniform1f(p.tick, calm.matches ? 0 : tick); gl.uniform1f(p.day, day); gl.uniform4f(p.frame, (.5 + lens[2] / 2) * W, .42 * H, Math.hypot(W * (.5 + Math.abs(lens[2]) / 2), H * .6), day); gl.uniform3fv(p.eye, eye); gl.uniform3fv(p.light, light); gl.uniformMatrix4fv(p.sun, false, sun); gl.uniformMatrix4fv(p.view, false, view); };
  use(backdrop); gl.uniform2f(backdrop.at, lens[2], lens[3] - .1); gl.disable(gl.DEPTH_TEST); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.DEPTH_TEST);
  use(solid); gl.uniformMatrix3fv(solid.cam, false, [L[0], L[1], L[2], L[4], L[5], L[6], L[8], L[9], L[10]]); gl.uniform4fv(solid.lens, lens); gl.uniform1f(solid.mirror, 0); all(ALL);
  gl.uniform1f(solid.mirror, 1); gl.uniformMatrix4fv(solid.view, false, under); gl.frontFace(gl.CW); all(ALL); gl.frontFace(gl.CCW);
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); use(floor_); gl.uniform3f(floor_.tint, .30, .10, .26); gl.uniform4f(floor_.pool, ...pools, 0); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.CULL_FACE);
  if (cases.length) { use(glass); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); pane.fill(0); cases.forEach((c, i) => pane.set([...c.at, ...c.half, 0, 0, 0, 1, 1, 1, c.show, 0, 0, 0], i * F)); panes(0); for (const s of [gl.FRONT, gl.BACK]) { gl.cullFace(s); panes(cases.length); } gl.cullFace(gl.BACK); }
  gl.depthMask(true); return view;
}

// ---------- Labels that stay on their things
const tags = [], holder = $('#tags');
const tag = (scene, at, name, note, show = () => 1, raise = 0) => { const el = holder.appendChild(document.createElement('div')); el.append(name); if (note) { const i = document.createElement('i'); i.textContent = note; el.append(i); } tags.push({scene, at, el, show, raise}); };
sectors.forEach(([n, gb, f]) => tag(1, [4.75 * Math.cos(f), .1, 4.75 * Math.sin(f)], n, gb + ' GB'));
[['Safe to remove', -2.75], ['Check first', 0], ['Not touched', 2.75]].forEach(([n, x]) => tag(2, [x, 0, 1.75], n));
trays.forEach(([n, c, x, z]) => tag(3, [x, .42, z + .62], n));
[['Ollama', -3.15], ['LM Studio', 0], ['Hugging Face', 3.15]].forEach(([n, x]) => tag(4, [x, .02, .84], n));
for (const x of [-3.15, 3.15]) tag(4, k => [x, .72 + .3 * glide(clamp(k * 5 - 4)), 0], '4.7 GB back', '', k => clamp(k * 5 - 4));
tag(5, [0, 2.85, 0], 'Space you get back', '', k => clamp(k * 5 - 4));
vault.forEach(([n], g) => tag(6, [(g - 1.5) * 1.78, 2.55, 0], n, '', () => 1, g % 2));

// ---------- Following the page
// ---------- Words
for (const h of document.querySelectorAll('h1,h2')) { let n = 0; // each word waits below its own line
  const walk = node => { for (const c of [...node.childNodes]) {
    if (c.nodeType === 1) { if (c.className === 'swap') c.style.setProperty('--n', n++); else walk(c); continue; }
    const out = document.createDocumentFragment(); c.data.split(/([ \n]+)/).forEach(w => { if (!w.trim() && !w.includes('\u00a0')) { if (w) out.append(' '); return; } const a = document.createElement('span'), b = document.createElement('span'); a.className = 'w'; b.textContent = w; a.style.setProperty('--n', n++); a.append(b); out.append(a); }); c.replaceWith(out); } };
  walk(h); }
for (const say of document.querySelectorAll('.say')) [...say.children].slice(1).forEach((e, i) => e.style.setProperty('--n', i));
document.documentElement.classList.add('live');
const seen = new IntersectionObserver(list => { for (const e of list) if (e.isIntersecting) { e.target.classList.add('on'); seen.unobserve(e.target); } }, {rootMargin: '0px 0px -12% 0px'});
for (const h of document.querySelectorAll('.solid>h2')) seen.observe(h);
const words = [...document.querySelectorAll('#words i')], wordKind = [0, 1, 4, 3, 2], heat = new Float32Array(7); let word = 0, turned = 0;
function nextWord() { const was = words[word]; word = (word + 1) % words.length; for (const w of words) w.className = ''; was.className = 'out'; words[word].className = 'in'; }

const solids = [...document.querySelectorAll('.solid')], parts = [...document.querySelectorAll('[data-scene]')].map(el => ({el, i: +el.dataset.scene})), k = new Float32Array(8), aim = new Float32Array(8);
let edge = '', slow = 0, quality = 1, cases = [], T = -1, S0 = 0, moved = -1e9, span = 1, lift = 1, born = performance.now(), wide = true, mouse = [0, 0], at = [0, 0], last = 0, size = [0, 0], shown = true;
k[2] = aim[2] = .4;
function measure() {
  for (const p of parts) { const r = p.el.getBoundingClientRect(); p.top = r.top + scrollY; p.h = r.height; }
  const w = canvas.clientWidth, h = canvas.clientHeight, q = Math.min(devicePixelRatio, 1.75); wide = w / h > 1.05;
  if (size[0] !== w || size[1] !== h) { size = [w, h]; canvas.width = w * q * quality; canvas.height = h * q * quality; }
}
const from = new Float32Array(ALL * F), camera = new Float32Array(9), left = new Float32Array(9), glow = new Float32Array(8), rested = () => (last - moved) / 1000 / span;
const viewOf = n => { const v = views[n], out = v.slice(0, 6), shape = size[0] / size[1]; if (wide) out[2] *= clamp(1.6 / shape, 1, 1.35); else { out[4] = tall[n][0]; out[2] *= tall[n][1] * clamp(.62 / shape, .75, 1.25); out[5] = tall[n][2]; } if (n === 3) { const t = ease(clamp(k[3] * 1.3 - .3)); out[1] += t * .17; out[2] *= 1 - t * .17; out[3] -= t * 1.35; } return [...out, ...v[6]]; };
function enter(n) { // a scene always plays to its end, however the page is scrolled
  const back_ = n < T, first = T < 0; S0 = T; T = n; moved = last || performance.now(); span = calm.matches ? .001 : first ? 2.1 : n === 7 || S0 === 7 ? .01 : 1.75; lift = first ? 0 : 1;
  if (n === 2 && !calm.matches) { taken = false; k[2] = 0; leave.fill(0); amount.step = 'any'; amount.value = 0; level(0); }
  if (n > 2 && n < 7) { k[n] = back_ ? 1 : 0; if (n === 3) { sort.touched = false; set(back_); } else aim[n] = k[n]; }
  if (first) { from.set(scenes[n].a); for (let i = 0; i < ALL; i++) if (n === 0) from[i * F + 1] += 7; if (n) span = .001; camera.set(viewOf(n)); } else from.set(now);
  left.set(camera);
}
function follow() {
  const c = scrollY + innerHeight / 2;
  const through = i => { const p = parts[i]; return (c - p.top) / p.h; };
  let to = 0; for (const p of parts) if (c >= p.top - (p.i === 7 ? innerHeight : 0)) to = p.i;
  if (to !== T) enter(to);
  aim[7] = clamp((through(7) - .3) / .42);
  for (const {el, i} of parts) { // the words of a scene arrive together with it, and leave before it does
    const p = parts[i], t = (c - p.top) / p.h, on = i === T && (i === 7 ? k[7] > .45 : rested() > .3 && (i === 0 || t > .15) && t < (i ? .82 : .95)); p.say = p.say || el.querySelector('.say');
    p.say.classList.toggle('on', on); p.say.classList.toggle('past', !on && t > .5 && i < 7);
  }
  const over = solids.some(e => { const b = e.getBoundingClientRect(); return b.top < 40 && b.bottom > 40; }); document.documentElement.classList.toggle('lit', over || camera[6] > .55);
  shown = parts.some(p => scrollY + innerHeight > p.top && scrollY < p.top + p.h);
}
const sort = $('#sort'), hand = $('#hand'), amount = $('#amount'), back = $('#back'), what = $('#what'), leave = new Float32Array(150);
let taken = false, rest = 0, pressed = -1e9;
function set(on) { aim[3] = on ? 1 : 0; sort.classList.toggle('flip', !!on); sort.setAttribute('aria-label', on ? 'Undo' : 'Sort 120 Files'); }
sort.onclick = () => { sort.touched = true; hand.classList.remove('near'); set(!aim[3]); };
function level(v) { const n = Math.round(v); if (back.textContent !== String(n)) { back.textContent = n; what.textContent = n === 0 ? 'Nothing yet' : ['Caches', 'extra copies', 'old build files', 'old tool versions'].slice(0, n <= 21 ? 1 : n <= 23 ? 2 : n <= 29 ? 3 : 4).join(', '); } aim[2] = v / 31; amount.style.setProperty('--at', v / 31); }
const take = () => { if (!taken) { taken = true; amount.step = 1; level(+amount.value); } };
for (const e of ['pointerdown', 'keydown', 'focus']) amount.addEventListener(e, take);
amount.oninput = () => { take(); level(+amount.value); };
const plan = [[0, 0], [.5, 0], [3.4, 15], [4.9, 15], [6.6, 25], [8, 25], [9.2, 30], [11.4, 30], [13.6, 0], [14.6, 0]]; // seconds, gigabytes
function show(dt, settled) { // until someone takes over, the page works its own controls
  if (T === 2 && !taken && settled >= 0) { const s = settled % 14.6, i = plan.findIndex(q => q[0] > s), [s0, v0] = plan[i - 1], [s1, v1] = plan[i], v = mix(v0, v1, ease((s - s0) / (s1 - s0))); amount.step = 'any'; amount.value = v; level(v); }
  if (T === 3 && !sort.touched && settled >= 0) {
    rest = Math.abs(k[3] - aim[3]) < .001 ? rest + dt : 0; const until = aim[3] ? 2.6 : 1.7, near = rest > until - 1.05 || last - pressed < 420; hand.classList.toggle('near', near);
    if (rest > until) { rest = 0; pressed = last; sort.classList.add('down'); setTimeout(() => sort.classList.remove('down'), 190); set(!aim[3]); }
  } else rest = 0;
}
level(12); set(false);
for (const b of document.querySelectorAll('.get')) { b.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse' || calm.matches) return; const q = b.getBoundingClientRect(); b.style.translate = `${(e.clientX - q.left - q.width / 2) * .07}px ${(e.clientY - q.top - q.height / 2) * .14}px`; }); b.addEventListener('pointerleave', () => b.style.translate = ''); }
for (const li of document.querySelectorAll('.more li')) li.onpointermove = e => { const b = li.getBoundingClientRect(); li.style.setProperty('--x', e.clientX - b.left + 'px'); li.style.setProperty('--y', e.clientY - b.top + 'px'); };
addEventListener('scroll', follow, {passive: true}); addEventListener('resize', () => { measure(); follow(); });
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') mouse = [e.clientX / innerWidth - .5, e.clientY / innerHeight - .5]; }, {passive: true});
new ResizeObserver(() => { measure(); follow(); }).observe(document.body);

function spot(s, i, part, out, time) { // where a seat is inside one scene
  const {a, b, when, width} = scenes[s], o = i * F; let t = 0;
  if (b) t = glide(clamp(when ? (part * (1 + width) - when[i]) / width : part));
  if (s === 7 && b) t = ease(clamp((part * (1 + width) - when[i]) / width));
  for (let d = 0; d < F; d++) out[d] = t ? mix(a[o + d], b[o + d], t) : a[o + d];
  if (s === 2 && i < 150) { // lift off, wind upwards, and go out like sparks
    const g = leave[i]; if (g <= 0) return; if (g >= 1) { out[3] = out[4] = out[5] = 0; return; }
    const x = a[o] + 2.75, z = a[o + 2], r0 = Math.hypot(x, z), up = ease(clamp(g / .3)), wind = ease(clamp((g - .12) / .88)), f = Math.atan2(z, x) + wind * 5.2, r = mix(r0, .55 + .75 * Math.sin(wind * 2.6), ease(clamp(g * 1.6))), size_ = 1 - ease(clamp((g - .35) / .65)) * .97;
    out[0] = -2.75 + Math.cos(f) * r; out[1] = a[o + 1] + up * .35 + wind ** 1.4 * 2.9; out[2] = Math.sin(f) * r; out[6] = wind * 1.4; out[7] = -wind * 5.2; for (const d of [3, 4, 5]) out[d] = a[o + 3] * size_; out[14] = wind; out[15] = ease(clamp(g * 1.5 - .3)) * .85; return;
  }
  if (s === 3 && i >= N + 12) { // lids open wide for the files, then close
    const y = i - N - 12, open_ = .34 + .34 * ease(clamp((part - .4) / .12)) - .52 * ease(clamp((part - .88) / .09)) + bump((part - .95) / .05) * .05; out[1] = .52 * Math.cos(open_); out[2] = trays[y][3] + .26 + .5 * Math.sin(open_); out[6] = open_; return;
  }
  if (s === 4) { const beat = time / 640, bob = Math.sin(time / 1500) * .035;
    if (i < N) {
      const q = i % 120, g = Math.floor(i / 120), d = orb[q], turn = time / 5200, c = Math.cos(turn), n_ = Math.sin(turn), wave = Math.max(0, Math.sin(d[1] * 2.4 + d[0] * 1.1 - beat)) ** 8, fly = g ? bump(t) : 0, rad = R + wave * .035 + fly * .3 + bump((part - .8) / .2) * .13 - (g && t >= 1 ? .03 : 0);
      out[0] = homes[g] * (1 - t) + (d[0] * c + d[2] * n_) * rad; out[1] = CY + bob + d[1] * rad * (1 - fly * .35); out[2] = (d[2] * c - d[0] * n_) * rad; out[6] = d[3] + fly * 1.2; out[7] = d[4] + turn + fly * 2; out[15] = .05 + wave * .4 + fly * .25; return;
    }
    const e = i - N, lit_ = ease(clamp((part - .84) / .16));
    if (e >= 9) { const keep = e === 9 ? 1 + bump((part - .75) / .25) * .1 : 1 - ease(clamp(part * 1.35 - .05)); out[1] = CY + bob; for (const d of [3, 4, 5]) out[d] = .84 * Math.max(0, keep) * (1 + Math.sin(beat) * .012); }
    else if (e === 3 || e === 4) { const side = e === 3 ? -1 : 1, l = 1.12 * lit_; out[0] = side * (1.02 + l / 2); out[1] = .1; out[3] = Math.max(.0005, l / 2); out[4] = out[5] = .026 * lit_; }
    else if (e > 4 && e < 9) { const side = e % 2 ? -1 : 1, way = (time / 1300 + (e > 6 ? .5 : 0)) % 1; out[0] = side * (1.02 + 1.12 * way); out[1] = .1; out[3] = out[4] = out[5] = .075 * bump(way) * lit_; }
    return;
  }
  if (i >= N) return;
  if (s === 3 && i < 120) { // drift; then gather by kind, like a hand of cards; then drop in, one behind another
    const c = cards[i], g = glide(clamp((part - c[7] * .16) / .3)), free = 1 - g, w = clamp((part - .52 - c[6] * .2) / .18), into = ease(clamp(w * 1.8)), fall = w < .22 ? -Math.sin(w / .22 * Math.PI) * .035 : ((w - .22) / .78) ** 1.9;
    for (let d = 0; d < 3; d++) { const e = d === 1 ? fall : into; out[d] = mix(mix(a[o + d], c[d], g), b[o + d], e); out[6 + d] = mix(mix(a[o + 6 + d], c[3 + d], g), b[o + 6 + d], into); }
    out[1] += bump(g) * .3 + Math.sin(time / 1100 + i) * .045 * free + Math.sin(time / 1300 + c[0]) * .02 * (1 - into) * g; out[2] += bump(g) * .7; out[6] += Math.sin(time / 1500 + i * 1.7) * .05 * free; out[7] += Math.sin(time / 1900 + i * 2.3) * .09 * free;
  }
  if (s === 5 && t < 1) { const g = 1 + Math.sin(time / 900) * .012 * (1 - t); for (const d of [0, 1, 2]) out[d] *= g; }
  if (s === 5 && t > .5) { const g = 1 - bump((t - .5) * 2) * .035; for (const d of [0, 1, 2]) out[d] *= g; }
}
const P = new Float32Array(F), pace = [0, 0, 0, 1 / 4.4, 1 / 3, 1 / 2.1, 1 / 2.4, 0];
function draw(time) {
  requestAnimationFrame(draw);
  const dt = Math.min(.05, (time - last) / 1000); last = time;
  if (!shown) { moved = -1e9; return; }
  slow = mix(slow, dt, .04); if (slow > .026 && quality > .5 && time - born > 3500) { quality *= .8; slow = 0; size = [0, 0]; measure(); } // slower machines get fewer pixels, not fewer frames
  const p = clamp(rested()), still = rested() * span;
  if (still > span + .3 && T > 2 && T < 7 && T !== 3) aim[T] = 1;
  if (calm.matches) { if (T === 3 && !sort.touched) set(true); } else show(dt, still - span);
  for (let q = 0; q < 150; q++) { const go = k[2] > 1 - (q + .9) / 150 ? 1 : 0; leave[q] = calm.matches ? go : leave[q] + clamp(go - leave[q], -dt / 1.1, dt / 1.5); }
  if (T === 0 && !calm.matches && time - Math.max(turned, born + 1400) > 2300) { turned = time; nextWord(); }
  for (let q = 0; q < 7; q++) heat[q] += ((T === 0 && p >= 1 && !calm.matches && wordKind[word] === q ? 1 : 0) - heat[q]) * (1 - Math.exp(-dt * 5));
  for (let i = 0; i < 8; i++) k[i] = calm.matches ? aim[i] : pace[i] ? k[i] + clamp(aim[i] - k[i], -dt * pace[i], dt * pace[i]) : k[i] + (aim[i] - k[i]) * (1 - Math.exp(-dt * 8));
  for (let i = 0; i < 8; i++) glow[i] += ((i === T && p > .72 ? 1 : 0) - glow[i]) * (calm.matches ? 1 : 1 - Math.exp(-dt * (i === T ? 6 : 14)));
  for (const d of [0, 1]) at[d] += (mouse[d] - at[d]) * (1 - Math.exp(-dt * 3.5));
  for (let i = 0; i < ALL; i++) {
    const o = i * F, j = i < N ? seat[T][i] : i; spot(T, j, k[T], P, time);
    if (p >= 1) { now.set(P, o); if (!used[T][j]) now[o + 3] = now[o + 4] = now[o + 5] = 0; continue; }
    const t = clamp((p - (used[T][j] ? wait[T][j] : order[i] * .3) * .5) / .5), e = lift ? glide(t) : 1 - (1 - t) ** 4;
    if (!used[T][j]) { for (let d = 0; d < F; d++) now[o + d] = from[o + d]; for (const d of [3, 4, 5]) now[o + d] *= 1 - ease(clamp(p * 2.4 - order[i] * .8)); continue; } // not needed next: it bows out where it stands
    const newborn = from[o + 3] < .001, far = newborn ? 0 : Math.hypot(P[0] - from[o], P[2] - from[o + 2]);
    for (let d = 0; d < 13; d++) now[o + d] = newborn && d !== 3 && d !== 4 && d !== 5 ? P[d] : mix(from[o + d], P[d], e);
    if (newborn && lift) now[o + 1] += (1 - e) * .5;
    if (lift && far) { const h = bump(e); now[o + 1] += h * (.18 + far * .13); const slim = 1 - h * .14; for (const d of [3, 4, 5]) now[o + d] *= slim; }
    now[o + 14] = mix(from[o + 14], P[14], e); now[o + 15] = mix(from[o + 15], P[15], e);
    const x = from[o + 13], y = P[13], had = x % 2, has = y % 2; now[o + 13] = has && !newborn ? y - 1 + e * .999 : has ? y : had ? x - Math.min(1, had) + (1 - e) * .999 * Math.min(1, had) : 0;
  }
  const aimed = viewOf(T), g = p >= 1 ? 1 : lift ? (p < .5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2) : 1; for (let i = 0; i < 9; i++) camera[i] = mix(left[i], aimed[i], g);
  const sway = calm.matches ? 0 : Math.sin(time / 6000) * .08, ground = [camera[6], camera[7], camera[8]]; let [yaw, tilt, far, high, right, up] = camera;
  yaw += sway + at[0] * .22; tilt += at[1] * .08;
  const six = parts[6].top + parts[6].h - scrollY, seven = parts[7].top - scrollY, tallness = innerHeight; if (six > 0 && six < tallness) up += (1 - six / tallness) * 2; else if (seven > 0 && seven < tallness) up -= seven / tallness * 2;
  const z = 1 / Math.tan(.26), lens = [z * size[1] / size[0], z, right, up], eye = [Math.sin(yaw) * Math.cos(tilt) * far, high + Math.sin(tilt) * far, Math.cos(yaw) * Math.cos(tilt) * far], L = look(eye, [0, high, 0]);
  if (T === 0 && p >= 1) for (let i = 0; i < N; i++) { const o = i * F, h = heat[blocks[i].k]; if (h > .01) { if (now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += h * (.16 + .16 * Math.abs(toss[i])); now[o + 15] = h * .12; } } // the word being said steps forward
  if (wide && !calm.matches && p >= 1 && T === 0) { // blocks under the pointer lean out
    const dx = (at[0] * 2 - right) / lens[0], dy = (-at[1] * 2 - up) / z, ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), t = (D / 2 + .2 - eye[2]) / ray[2], px = eye[0] + ray[0] * t, py = eye[1] + ray[1] * t;
    for (let i = 0; i < N; i++) { const o = i * F, near = Math.hypot(now[o] - px, now[o + 1] - py); if (near < 1.3 && now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += (1 - near / 1.3) ** 2 * .75; }
  }
  const m = ease(clamp(k[4] * 1.2 - .1)); pools = [glow[4] * (1 - m), glow[4] * (1 + m * .5), glow[4] * (1 - m)];
  cases = glow[5] > .004 ? [{at: [0, 1.82, 0], half: [1.82, 1.82, 1.82], show: glow[5]}] : glow[6] > .004 ? [{at: [0, 1.06 + (1 - ease(glow[6])) * 1.5, 0], half: [3.74, 1.06, 1.06], show: glow[6]}] : glow[7] > .004 ? [{at: [0, H / 2 + .03, 0], half: [W / 2 + .07, H / 2 + .03, D / 2 + .07], show: glow[7]}] : [];
  const view = paint(eye, L, lens, ground, clamp((ground[0] - night[0]) / (day[0] - night[0])));
  for (const t of tags) {
    const near = glow[t.scene] * t.show(k[t.scene]); t.el.style.opacity = near; if (near < .01) continue;
    const spot_ = typeof t.at === 'function' ? t.at(k[t.scene]) : t.at, [x, y, q] = [spot_[0], spot_[1] + (wide ? 0 : t.raise * 1.1), spot_[2]], half = t.el.offsetWidth / 2 + 6, w = view[3] * x + view[7] * y + view[11] * q + view[15];
    t.el.style.transform = `translate(${clamp(((view[0] * x + view[4] * y + view[8] * q + view[12]) / w * .5 + .5) * size[0], half, size[0] - half)}px,${(.5 - (view[1] * x + view[5] * y + view[9] * q + view[13]) / w * .5) * size[1]}px) translate(-50%,-50%)`;
  }
  follow(); const paper_ = `rgb(${ground.map(v => Math.round(v * 255))})`; if (paper_ !== edge) document.documentElement.style.backgroundColor = edge = paper_;
  $('#model').textContent = mix(14.1, 4.7, m).toFixed(1);
}
measure(); follow();
requestAnimationFrame(draw);
}
const copy_ = document.querySelector('#copy'); copy_.onclick = async () => { await navigator.clipboard.writeText(document.querySelector('#line').textContent); copy_.textContent = 'Copied'; setTimeout(() => copy_.textContent = 'Copy', 1600); };
}
