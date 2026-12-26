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
const N = 360, X = 18, ALL = N + X, F = 14; // blocks, extra parts, floats for each: place, half size, turn, colour, metal, printed face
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
const trays = [];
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
    when[i] = i / 120;
  });
  scenes.push({a, b, when, width: .34}); }
// 4. One model, three apps: three identical things slide into the same place and are one
{ const a = blank(), b = blank(), stops_ = [hex(0x6d62f2), hex(0xd957b0), hex(0xf28a4b)]; let i = 0;
  for (const x of [0, -3.15, 3.15]) for (let q = 0; q < 120; q++, i++) {
    const u = q % 5 - 2, v = Math.floor(q / 5) % 4 - 1.5, l = Math.floor(q / 20), w = .5 + .5 * Math.sin(u * 1.7 + l * 1.1 + Math.sin(v * 2.1 + l) * 1.6), h = .075 + w * .1, g = clamp(l / 5 * .75 + w * .25) * 2, c = stops_[Math.min(1, Math.floor(g))].map((t, d) => mix(t, stops_[Math.min(1, Math.floor(g)) + 1][d], g - Math.min(1, Math.floor(g))));
    put(a, i, [x + u * .37, .26 + l * .37, v * .37], [h, h, h], null, c); put(b, i, [u * .37, .26 + l * .37, v * .37], [h, h, h], null, c);
  }
  scenes.push({a, b}); }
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
const shape = `in vec3 corner,normal,place,half_,turn,color;in vec2 stuff;uniform mat4 view,sun;uniform float day;
mat3 rot(vec3 r){vec3 c=cos(r),s=sin(r);return mat3(c.y,0,-s.y,0,1,0,s.y,0,c.y)*mat3(1,0,0,0,c.x,s.x,0,-s.x,c.x)*mat3(c.z,s.z,0,-s.z,c.z,0,0,0,1);}
vec3 world(out vec3 n){mat3 m=rot(turn);float r=min(.03,min(half_.x,min(half_.y,half_.z))*.5);n=m*normalize(normal+corner*mix(.055,.12,day)*step(.03,min(half_.x,min(half_.y,half_.z))));return m*(corner*(half_-r)+normal*r)+place;}`;
const noise = `uniform float tick;float hash(vec2 p){p+=5.588238*tick;return fract(52.9829189*fract(dot(p,vec2(.06711056,.00583715))));}`; // evenly spread, and different every frame
const shade = noise + `uniform sampler2DShadow map;
float lit(vec4 s,float bias){vec3 q=s.xyz/s.w*.5+.5;if(any(greaterThan(abs(q-.5),vec3(.5))))return 1.;float a=hash(gl_FragCoord.xy)*6.283,o=0.;
for(int i=0;i<20;i++){float r=sqrt((float(i)+.5)/20.)*.0062,f=a+float(i)*2.4;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias-r*.12));}return o/20.;}`;
// The room the blocks stand in: a dark or white studio with three soft lights. Metal is only as good as what it reflects.
const studio = `uniform float day;
float lamp(vec3 r,vec3 d,vec3 u,vec2 s,float a){float z=dot(r,d);if(z<=0.)return 0.;vec3 v=cross(d,u);vec2 q=abs(vec2(dot(r,v),dot(r,cross(v,d))))/z;q=1.-smoothstep(s-a,s+a,q);return q.x*q.y*smoothstep(0.,.25,z);}
vec3 env(vec3 r,float rough){float a=.06+rough*.95,g=1./(1.+rough*1.1);
vec3 c=mix(mix(vec3(.018,.02,.024),vec3(.13,.145,.175),smoothstep(-.35-rough*.4,.95,r.y)),mix(vec3(.30,.31,.33),vec3(.70,.72,.75),smoothstep(-.7,.7,r.y)),day);
c+=vec3(1.,.955,.89)*(2.7-day*.3)*g*lamp(r,normalize(vec3(-.62,.7,.42)),vec3(0,1,0),vec2(.62,.34),a);
c+=vec3(.80,.89,1.)*(1.7-day*.2)*g*lamp(r,normalize(vec3(.93,.28,.25)),vec3(0,1,0),vec2(.13,1.05),a*.7);
c+=vec3(1.,.97,.93)*(1.*1.)*g*lamp(r,normalize(vec3(.62,.06,.8)),vec3(0,1,0),vec2(.2,.3),a*1.1);
c+=vec3(.86,.92,1.)*(.7)*g*lamp(r,normalize(vec3(-.35,.42,.85)),vec3(0,1,0),vec2(.7,.07),a*.8);return c;}
vec3 film(vec3 x){x*=.92;return pow(clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.),vec3(1./2.2));}`;
const solid = program(shape + `out vec3 n,w,c,ln,cn;out vec2 m2;out vec4 s,e;void main(){w=world(n);c=color;m2=stuff;ln=normal;cn=corner;s=sun*vec4(w,1);gl_Position=view*vec4(w,1);e=gl_Position;}`,
  shade + studio + `in vec3 n,w,c,ln,cn;in vec2 m2;in vec4 s,e;uniform sampler2D faces;uniform vec3 eye,light,ground;uniform mat3 cam;uniform vec4 lens;uniform float mirror;uniform sampler2D near;out vec4 o;
vec3 back(vec2 ndc){float d=textureLod(near,ndc*.5+.5,0.).r*2.-1.,z=-2.02/(1.02-d);return vec3((ndc.x-lens.z)*-z/lens.x,(ndc.y-lens.w)*-z/lens.y,z);}
float open_(vec3 N,vec3 P){float a=hash(gl_FragCoord.xy+17.)*6.283,b=hash(gl_FragCoord.yx+5.),k=0.;vec2 c=e.xy/e.w,r=.5*lens.xy/-P.z;
for(int i=0;i<18;i++){float q=(float(i)+.25+b*.75)/18.;q=q*(.35+.65*q);float f=a+float(i)*2.4;vec3 v=back(c+r*q*vec2(cos(f),sin(f)))-P;float d=dot(v,v);k+=max(0.,dot(v,N)-.01-.004*-P.z*.1)/(sqrt(d)+.05)*smoothstep(.55,.02,d);}k/=18.;return mix(1.,.08,smoothstep(0.,.36,k));}
void main(){if(mirror>.5&&w.y<.0)discard;vec3 N=normalize(n),V=normalize(eye-w),H=normalize(light+V);float nv=max(dot(N,V),.001),nl=dot(N,light),k=lit(s,.0014)*smoothstep(.02,.3,nl);nl=max(nl,0.);float m=m2.x*mix(.32,1.,day);
vec3 a=pow(c,vec3(2.2+day*.5));float id=floor(m2.y*.5+.0005),amt=m2.y-id*2.;vec2 q=cn.xy*.5+.5;if(ln.z<0.)q.x=1.-q.x;vec3 print=texture(faces,(vec2(mod(id,4.),floor(id/4.))+vec2(q.x,1.-q.y)*.984+.008)/vec2(4.,2.)).rgb;a=mix(a,pow(print,vec3(2.2)),clamp(amt,0.,1.)*step(.7,abs(ln.z)));float ao=mirror>.5?.8:open_(cam*N,vec3(cam*(w-eye)));ao*=mix(.6,1.,smoothstep(-.02,.5,w.y+max(N.y,0.)*.3));
float rough=mix(.8,mix(.44,.27,day),m2.x);vec3 F0=mix(vec3(.035),pow(a,vec3(.86))*1.05+.02,m),F=F0+(max(vec3(1.-rough),F0)-F0)*pow(1.-nv,5.);
vec3 hemi=mix(mix(vec3(.10,.105,.12),vec3(.58,.605,.66),N.y*.5+.5),mix(vec3(.40),vec3(.74,.76,.80),N.y*.5+.5),day);
float r2=rough*rough;r2*=r2;float d=max(dot(N,H),0.);d=d*d*(r2-1.)+1.;float G=r2/(3.1416*d*d)/(4.*max(.1,pow(max(dot(light,H),0.),2.))*(rough+.5));
vec3 key=vec3(3.1,2.95,2.7)*mix(1.,.62,day)*k*nl;
vec3 x=a*mix(1.,mix(.55,.42,day),m)*(hemi*ao+key*.5)+env(reflect(-V,N),rough)*F*mix(ao,1.,.12)*mix(.65,1.,.35+.65*k)*mix(.5,1.,m)+F*min(G,6.)*key*.5;
x=film(x)+(hash(gl_FragCoord.xy)-.5)/220.;if(mirror>.5)x=mix(x,ground,smoothstep(.0,2.6,w.y));o=vec4(x,1);}`);
const depth = program(shape + `void main(){vec3 n;gl_Position=sun*vec4(world(n),1);}`, `void main(){}`);
const plate = `in vec3 corner;`;
const backdrop = program(plate + `out vec2 p;void main(){p=corner.xy;gl_Position=vec4(corner.xy,1,1);}`,
  noise + `in vec2 p;uniform vec3 ground;uniform float day;uniform vec2 at;out vec4 o;void main(){float d=length((p-at)*vec2(.8,1.));vec3 g=ground*mix(mix(1.75,.62,smoothstep(0.,1.5,d)),mix(1.035,.965,smoothstep(.1,1.6,d)),day);o=vec4(g+(hash(gl_FragCoord.xy)-.5)/200.,1);}`);
const floor_ = program(plate + `uniform mat4 view,sun;out vec4 s;out vec3 w;void main(){w=vec3(corner.x*30.,0,corner.y*30.);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + `in vec4 s;in vec3 w;uniform vec3 ground,eye;uniform float day;out vec4 o;void main(){float d=length(w.xz),k=(1.-lit(s,.004))*(1.-smoothstep(6.,9.,d)),f=pow(1.-normalize(eye-w).y,3.);
vec3 g=ground*mix(1.5,1.02,day);float a=mix(.86,.8,day)-f*.22;a*=1.-smoothstep(5.,11.,d);float q=k*mix(.78,.3,day);o=vec4(g*(1.-q),max(a,q*(1.-smoothstep(6.,10.,d)))+hash(gl_FragCoord.xy)/255.);}`);
const glass = program(shape + `out vec3 n,w,l,h;out float show;void main(){show=stuff.x;w=world(n);l=corner*half_;h=half_;gl_Position=view*vec4(w,1);}`,
  noise + studio + `in vec3 n,w,l,h;in float show;uniform vec3 eye;out vec4 o;void main(){vec3 N=normalize(n),V=normalize(eye-w);if(!gl_FrontFacing)N=-N;float nv=max(dot(N,V),0.),f=.045+.955*pow(1.-nv,4.);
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
  for (let i = 0; i < 5; i++) { gl.enableVertexAttribArray(2 + i); gl.vertexAttribPointer(2 + i, i < 4 ? 3 : 2, gl.FLOAT, false, F * 4, i * 12); gl.vertexAttribDivisor(2 + i, 1); }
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

let tick = 0;
function paint(eye, L, lens, ground, day) {
  const P = [lens[0], 0, 0, 0, 0, lens[1], 0, 0, -lens[2], -lens[3], -1.02, -1, 0, 0, -2.02, 0], view = mul(P, L), under = mul(view, [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  const W = canvas.width, H = canvas.height, w = W >> 1, h = H >> 1; if (!front || front.w !== w || front.h !== h) { front?.drop(); front = room(w, h); }
  tick = (tick + 1) % 64; all(0); gl.useProgram(depth.p); gl.uniform1f(depth.day, day); gl.disable(gl.BLEND);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, null); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, null);
  for (const [r, m] of [[shadow, sun], [front, view]]) { gl.bindFramebuffer(gl.FRAMEBUFFER, r.fbo); gl.viewport(0, 0, r.w, r.h); gl.clear(gl.DEPTH_BUFFER_BIT); gl.uniformMatrix4fv(depth.sun, false, m); all(ALL); }
  gl.bindTexture(gl.TEXTURE_2D, front.tex); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, shadow.tex);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(...ground, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const use = p => { gl.useProgram(p.p); gl.uniform1i(p.map, 0); gl.uniform1i(p.near, 1); gl.uniform1i(p.faces, 2); gl.uniform1f(p.tick, calm.matches ? 0 : tick); gl.uniform1f(p.day, day); gl.uniform3fv(p.ground, ground); gl.uniform3fv(p.eye, eye); gl.uniform3fv(p.light, light); gl.uniformMatrix4fv(p.sun, false, sun); gl.uniformMatrix4fv(p.view, false, view); };
  use(backdrop); gl.uniform2f(backdrop.at, lens[2], lens[3] - .1); gl.depthMask(false); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.depthMask(true);
  use(solid); gl.uniformMatrix3fv(solid.cam, false, [L[0], L[1], L[2], L[4], L[5], L[6], L[8], L[9], L[10]]); gl.uniform4fv(solid.lens, lens); gl.uniform1f(solid.mirror, 0); all(ALL);
  gl.uniform1f(solid.mirror, 1); gl.uniformMatrix4fv(solid.view, false, under); gl.frontFace(gl.CW); all(ALL); gl.frontFace(gl.CCW);
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); use(floor_); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.CULL_FACE);
  if (cases.length) { use(glass); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); pane.fill(0); cases.forEach((c, i) => pane.set([...c.at, ...c.half, 0, 0, 0, 1, 1, 1, c.show, 0], i * F)); panes(0); for (const s of [gl.FRONT, gl.BACK]) { gl.cullFace(s); panes(cases.length); } gl.cullFace(gl.BACK); }
  gl.depthMask(true); return view;
}

// ---------- Labels that stay on their things
const tags = [], holder = $('#tags');
const tag = (scene, at, name, note, show = () => 1, raise = 0) => { const el = holder.appendChild(document.createElement('div')); el.append(name); if (note) { const i = document.createElement('i'); i.textContent = note; el.append(i); } tags.push({scene, at, el, show, raise}); };
sectors.forEach(([n, gb, f]) => tag(1, [4.75 * Math.cos(f), .1, 4.75 * Math.sin(f)], n, gb + ' GB'));
[['Safe to remove', -2.75], ['Check first', 0], ['Not touched', 2.75]].forEach(([n, x]) => tag(2, [x, 0, 1.75], n));
trays.forEach(([n, c, x, z]) => tag(3, [x, .42, z + .62], n));
[['Ollama', -3.15, -1.2], ['LM Studio', 0, 0], ['Hugging Face', 3.15, 1.36]].forEach(([n, x, to], i) => tag(4, k => [mix(x, wide ? to : 0, glide(k)), 2.95 + (wide ? 0 : glide(k) * (2 - i) * .62), 0], n));
for (const x of [-3.15, 3.15]) tag(4, [x, 1.2, 0], '4.7 GB back', '', k => clamp(k * 5 - 4));
tag(5, [0, 2.85, 0], 'Space you get back', '', k => clamp(k * 5 - 4));
vault.forEach(([n], g) => tag(6, [(g - 1.5) * 1.78, 2.55, 0], n, '', () => 1, g % 2));

// ---------- Following the page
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
  for (const {el, i} of parts) { const p = parts[i], t = (c - p.top) / p.h, last = i === 7, a = calm.matches ? 1 : (i ? last ? ease(clamp((k[7] - .5) / .3)) : ease(clamp((t - .1) / .13)) : 1) * (last ? 1 : ease(clamp(((i ? .92 : 1.02) - t) / .13))); p.text = p.text || el.querySelector('.say'); p.text.style.opacity = a; p.text.style.visibility = a < .01 ? 'hidden' : ''; p.text.style.transform = a === 1 ? '' : `translateY(${(t < .5 ? 1 : -1) * (1 - a) * 34}px)`; }
  const over = solids.some(e => { const b = e.getBoundingClientRect(); return b.top < 40 && b.bottom > 40; }); document.documentElement.classList.toggle('lit', over || T > 5);
  shown = parts.some(p => scrollY + innerHeight > p.top && scrollY < p.top + p.h);
}
const sort = $('#sort'), amount = $('#amount'), back = $('#back'), what = $('#what');
function set(on) { aim[3] = on ? 1 : 0; sort.textContent = on ? 'Undo' : 'Sort 120 Files'; }
sort.onclick = () => { sort.touched = true; set(!aim[3]); };
const slide = () => { const v = +amount.value; back.textContent = v; aim[2] = v / 31; amount.style.setProperty('--at', v / 31 * 100 + '%');
  what.textContent = v === 0 ? 'Nothing yet' : ['Caches', 'extra copies', 'old build files', 'old tool versions'].slice(0, v <= 21 ? 1 : v <= 23 ? 2 : v <= 29 ? 3 : 4).join(', '); };
amount.oninput = slide; slide(); set(false);
for (const li of document.querySelectorAll('.more li')) li.onpointermove = e => { const b = li.getBoundingClientRect(); li.style.setProperty('--x', e.clientX - b.left + 'px'); li.style.setProperty('--y', e.clientY - b.top + 'px'); };
addEventListener('scroll', follow, {passive: true}); addEventListener('resize', () => { measure(); follow(); });
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') mouse = [e.clientX / innerWidth - .5, e.clientY / innerHeight - .5]; }, {passive: true});
new ResizeObserver(() => { measure(); follow(); }).observe(document.body);

function spot(s, i, part, out, time) { // where a seat is inside one scene
  const {a, b, when, width} = scenes[s], o = i * F; let t = 0;
  if (b) t = glide(clamp(when ? (part * (1 + width) - when[i]) / width : part));
  if (s === 7 && b) t = ease(clamp((part * (1 + width) - when[i]) / width));
  for (let d = 0; d < F; d++) out[d] = t ? mix(a[o + d], b[o + d], t) : a[o + d];
  if (i >= N) return;
  if (s === 3 && i < 120) { // drift, then a clean arc in from above
    const free = 1 - t; out[1] += Math.sin(time / 1100 + i) * .045 * free; out[6] += Math.sin(time / 1500 + i * 1.7) * .05 * free; out[7] += Math.sin(time / 1900 + i * 2.3) * .09 * free;
    if (t > 0 && t < 1) { const over = Math.max(a[o + 1], 2.5) + .35, q = 1 - t; for (let d = 0; d < 3; d++) out[d] = q * q * q * a[o + d] + 3 * q * q * t * (d === 1 ? over : mix(a[o + d], b[o + d], .55)) + 3 * q * t * t * (d === 1 ? over : b[o + d]) + t * t * t * b[o + d]; }
  }
  if (s === 4) { const g = 1 + bump((part - .78) / .22) * .16; out[3] *= g; out[4] *= g; out[5] *= g; }
  if (s === 5 && t < 1) { const g = 1 + Math.sin(time / 900) * .012 * (1 - t); for (const d of [0, 1, 2]) out[d] *= g; }
  if (s === 5 && t > .5) { const g = 1 - bump((t - .5) * 2) * .035; for (const d of [0, 1, 2]) out[d] *= g; }
}
const P = new Float32Array(F), pace = [0, 0, 0, 1 / 3, 1 / 2.1, 1 / 2.1, 1 / 2.4, 0];
function draw(time) {
  requestAnimationFrame(draw);
  const dt = Math.min(.05, (time - last) / 1000); last = time;
  if (!shown) { moved = -1e9; return; }
  slow = mix(slow, dt, .04); if (slow > .026 && quality > .5 && time - born > 3500) { quality *= .8; slow = 0; size = [0, 0]; measure(); } // slower machines get fewer pixels, not fewer frames
  const p = clamp(rested()), still = rested() * span;
  if (still > span + .3 && T > 2 && T < 7 && T !== 3) aim[T] = 1;
  if (still > span + .9 && T === 3 && !sort.touched && !aim[3]) set(true);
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
    const x = from[o + 13], y = P[13], had = x % 2, has = y % 2; now[o + 13] = has && !newborn ? y - 1 + e * .999 : has ? y : had ? x - Math.min(1, had) + (1 - e) * .999 * Math.min(1, had) : 0;
  }
  const aimed = viewOf(T), g = p >= 1 ? 1 : lift ? (p < .5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2) : 1; for (let i = 0; i < 9; i++) camera[i] = mix(left[i], aimed[i], g);
  const sway = calm.matches ? 0 : Math.sin(time / 6000) * .08, ground = [camera[6], camera[7], camera[8]]; let [yaw, tilt, far, high, right, up] = camera;
  yaw += sway + at[0] * .22; tilt += at[1] * .08;
  const six = parts[6].top + parts[6].h - scrollY, seven = parts[7].top - scrollY, tallness = innerHeight; if (six > 0 && six < tallness) up += (1 - six / tallness) * 2; else if (seven > 0 && seven < tallness) up -= seven / tallness * 2;
  const z = 1 / Math.tan(.26), lens = [z * size[1] / size[0], z, right, up], eye = [Math.sin(yaw) * Math.cos(tilt) * far, high + Math.sin(tilt) * far, Math.cos(yaw) * Math.cos(tilt) * far], L = look(eye, [0, high, 0]);
  if (wide && !calm.matches && p >= 1 && T === 0) { // blocks under the pointer lean out
    const dx = (at[0] * 2 - right) / lens[0], dy = (-at[1] * 2 - up) / z, ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), t = (D / 2 + .2 - eye[2]) / ray[2], px = eye[0] + ray[0] * t, py = eye[1] + ray[1] * t;
    for (let i = 0; i < N; i++) { const o = i * F, near = Math.hypot(now[o] - px, now[o + 1] - py); if (near < 1.3 && now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += (1 - near / 1.3) ** 2 * .75; }
  }
  const m = glide(k[4]), join = 1 - clamp((k[4] - .75) * 4);
  cases = glow[4] > .004 ? [...[-1, 1].map(d => ({at: [d * 3.15 * (1 - m), 1.22, 0], half: [1.06, 1.22, .86], show: glow[4] * join})), {at: [0, 1.22, 0], half: [1.06, 1.22, .86], show: glow[4]}, ...[-1, 1].map(d => ({at: [d * 3.15, 1.22, 0], half: [1.06, 1.22, .86], show: glow[4] * clamp(k[4] * 2.5 - .8) * .55}))]
    : glow[5] > .004 ? [{at: [0, 1.82, 0], half: [1.82, 1.82, 1.82], show: glow[5]}] : glow[6] > .004 ? [{at: [0, 1.06, 0], half: [3.74, 1.06, 1.06], show: glow[6]}] : glow[7] > .004 ? [{at: [0, H / 2 + .03, 0], half: [W / 2 + .07, H / 2 + .03, D / 2 + .07], show: glow[7]}] : [];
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
