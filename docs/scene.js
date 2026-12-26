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
const C = {data: hex(0x12b796), dev: hex(0xf0703a), docs: hex(0xf0ac1e), media: hex(0xee5a99), apps: hex(0x3b8ff2),
  mac: hex(0x7d828c), down: hex(0x4cbf4a), paper: hex(0xf4f5f7), folder: hex(0x4fa8ee), wire: hex(0x8f96a3), steel: hex(0xc9ced8), stone: hex(0x5d626c)};
const kinds = [['App Data', 96, C.data], ['Developer', 88, C.dev], ['Documents', 61, C.docs], ['Media', 54, C.media],
  ['Applications', 42, C.apps], ['macOS', 26, C.mac], ['Downloads', 23, C.down]];
const N = 360, X = 24, ALL = N + X, F = 12; // blocks, extra parts, floats for each: place, half size, turn, colour
const blocks = [];
kinds.forEach(([, gb], k) => { const n = Math.round(N * gb / 390); for (let i = 0; i < n; i++) blocks.push({k, w: .22 + rnd() ** 5 * 9}); });
while (blocks.length < N) blocks.push({k: 0, w: 1});
blocks.length = N;
const order = Float32Array.from({length: ALL}, rnd), toss = Float32Array.from({length: ALL}, () => rnd() * 2 - 1);

// ---------- Layouts: where every block is in each part of the story
const blank = () => { const a = new Float32Array(ALL * F); for (let i = 0; i < ALL; i++) { a[i * F] = toss[i] * 3; a[i * F + 1] = .2; a[i * F + 2] = (order[i] - .5) * 4; a.set(C.wire, i * F + 9); } return a; };
const put = (a, i, p, h, r, c) => { a.set(p, i * F); a.set(h, i * F + 3); a.set(r || [0, 0, 0], i * F + 6); if (c) a.set(c, i * F + 9); };
const copy = a => new Float32Array(a);
const gone = (a, i, y = 0) => { a[i * F + 1] += y; a[i * F + 3] = a[i * F + 4] = a[i * F + 5] = 0; };
const W = 6.2, H = 4, D = 1.7;

function pack(a, ids, box) { // one box cut in two again and again until each block has its own
  if (ids.length === 1) {
    const b = blocks[ids[0]], g = .022;
    return put(a, ids[0], [0, 1, 2].map(d => (box[d] + box[d + 3]) / 2), [0, 1, 2].map(d => (box[d + 3] - box[d]) / 2 - g), null, kinds[b.k][2]);
  }
  const all = ids.reduce((s, i) => s + blocks[i].w, 0);
  let cut = 1, sum = blocks[ids[0]].w;
  while (cut < ids.length - 1 && sum + blocks[ids[cut]].w / 2 < all / 2) sum += blocks[ids[cut++]].w;
  const size = [0, 1, 2].map(d => box[d + 3] - box[d]), d = size.indexOf(Math.max(...size)), at = box[d] + size[d] * sum / all;
  const one = [...box], two = [...box]; one[d + 3] = at; two[d] = at;
  pack(a, ids.slice(0, cut), one); pack(a, ids.slice(cut), two);
}
function frame(a, from, [cx, cy, cz], [w, h, d], c, t = .016) { // twelve thin bars
  let i = N + from;
  for (const s of [-1, 1]) for (const q of [-1, 1]) {
    put(a, i++, [cx, cy + s * h, cz + q * d], [w + t, t, t], null, c);
    put(a, i++, [cx + s * w, cy, cz + q * d], [t, h + t, t], null, c);
    put(a, i++, [cx + s * w, cy + q * h, cz], [t, t, d + t], null, c);
  }
}
const ids = blocks.map((_, i) => i), scenes = [];

const relief = a => { for (const i of ids) { // the outside is uneven, like something packed until it bulges
  const o = i * F, face = a[o + 2] + a[o + 5] > D / 2 - .05, r = (Math.abs(toss[i]) ** 1.6) * .34;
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
      put(a, i, [x + u * step, s + l * step, v * step], [s, s, s], [0, 0, 0], c.map(t => t * (.93 + rnd() * .09)));
    }
  b.set(a);
  const when = new Float32Array(ALL).fill(9);
  for (let q = 0; q < 150; q++) { when[q] = 1 - (q + 1) / 150; gone(b, q, 2.6 + rnd()); b[q * F + 6] = toss[q] * 2; }
  scenes.push({a, b, when, width: .07}); }
// 3. Downloads
const trays = [];
{ const a = blank(), b = blank(), types = [['PDFs', 34, 0xe8604c], ['Images', 30, 0xee5a99], ['Documents', 22, 0x3b8ff2], ['Code', 14, 0x12b796], ['Videos', 12, 0x8a6cf0], ['Installers', 8, 0xf0ac1e]];
  const list = []; types.forEach(([, n], t) => { for (let q = 0; q < n; q++) list.push([t, q]); });
  const deck = list.map((v, i) => [order[i], v]).sort((p, q) => p[0] - q[0]).map(v => v[1]);
  types.forEach(([name], t) => {
    const x = (t % 3 - 1) * 2.05, z = (t < 3 ? -1 : 1) * .98; trays.push([name, types[t][1], x, z]);
    for (const [m, h] of [[a, 0], [b, 1]]) {
      put(m, N + t, [x, .05, z], [.8 * h, .05 * h, .66 * h], null, C.folder);
      put(m, N + 6 + t, [x - .45, .07, z - .7], [.3 * h, .07 * h, .1 * h], null, C.folder);
    }
  });
  deck.forEach(([t, q], i) => {
    const tint = hex(types[t][2]).map((v, d) => mix(v, C.paper[d], q % 3 ? .82 : .12)), R = 2.9 * Math.sqrt(rnd()), f = rnd() * 6.283;
    put(a, i, [R * Math.cos(f) * 1.1, .06 + (1 - R / 3.2) * rnd() * .9, R * Math.sin(f) * .8], [.3, .013, .39], [toss[i] * .22, rnd() * 6.283, (rnd() - .5) * .4], tint);
    put(b, i, [trays[t][2] + (rnd() - .5) * .05, .125 + q * .031, trays[t][3] + (rnd() - .5) * .05], [.3, .013, .39], [0, Math.PI / 2 + (rnd() - .5) * .14, 0], tint);
  });
  scenes.push({a, b, when: order, width: .5}); }
// 4. One model, three apps
{ const a = blank(), b = blank(), s = .235, step = .485; let i = 0;
  for (const x of [0, -3.1, 3.1]) for (let q = 0; q < 64; q++, i++) {
    const u = q % 4 - 1.5, v = Math.floor(q / 4) % 4 - 1.5, l = Math.floor(q / 16), c = C.dev.map(t => t * (.9 + ((u + v + l) % 2 ? .1 : 0)));
    put(a, i, [x + u * step, s + l * step, v * step], [s, s, s], null, c);
    put(b, i, [u * step, s + l * step, v * step], [s, s, s], null, c); if (x) gone(b, i);
  }
  const m = 2 * step, wire = C.dev.map(v => v * .75);
  for (const k of [0, 1]) { const x = k ? 3.1 : -3.1; frame(a, k * 12, [x, m, 0], [m, m, m], wire, 0); frame(b, k * 12, [x, m, 0], [m, m, m], wire); }
  for (let e = N; e < ALL; e++) gone(a, e);
  scenes.push({a, b, when: order, width: .55}); }
// 5. The press
{ const a = blank(), b = blank(), s = .235, step = .48, tint = [C.apps, C.data, C.media, C.docs, C.dev, C.down, C.apps, C.data];
  for (let i = 0; i < 200; i++) {
    const u = i % 5 - 2, v = Math.floor(i / 5) % 5 - 2, l = Math.floor(i / 25), y = .14 + s + l * step;
    put(a, i, [u * step, y, v * step], [s, s, s], null, tint[l]); put(b, i, [u * step, .14 + (y - .14) * .5, v * step], [s, s * .5, s], null, tint[l]);
  }
  for (const [m, k] of [[a, 1], [b, .5]]) { put(m, N, [0, .07, 0], [1.6, .07, 1.6], null, C.steel); put(m, N + 1, [0, .22 + 8 * step * k, 0], [1.6, .08, 1.6], null, C.steel); put(m, N + 2, [0, .3 + 8 * step * k + 2, 0], [.16, 2, .16], null, C.steel); }
  scenes.push({a, b, width: 1}); }
// 6. Off limits
const vault = [['Photos', C.media], ['Mail', C.apps], ['Messages', C.down], ['Passwords', C.docs]];
{ const a = blank(), s = .24, step = .5;
  for (let i = 0; i < 108; i++) { const g = Math.floor(i / 27), q = i % 27; put(a, i, [(g - 1.5) * 1.78 + (q % 3 - 1) * step, s + Math.floor(q / 9) * step, (Math.floor(q / 3) % 3 - 1) * step], [s, s, s], null, vault[g][1]); }
  frame(a, 0, [0, 1.02, 0], [3.72, 1.02, 1.02], hex(0x2a2f38), .02);
  for (let i = 108; i < N; i++) { const f = rnd() * 6.283, r = 1 + rnd() * .75, h = .07 + rnd() * .13; put(a, i, [Math.cos(f) * 4.6 * r, h, Math.sin(f) * 2.5 * r], [h, h, h], [0, rnd() * 3, 0], C.steel); }
  const b = copy(a), when = new Float32Array(ALL).fill(9);
  for (let i = 108; i < N; i++) { when[i] = (a[i * F] + 8.2) / 16.4; b[i * F] += 3.5; b[i * F + 7] += 4; gone(b, i, .8); }
  scenes.push({a, b, when, width: .3}); }
// 7. Room
{ const a = blank(), keep = ids.filter(i => order[i] < .5); pack(a, keep, [-W / 2, .02, -D / 2, W / 2, H * .4, D / 2]); relief(a);
  ids.forEach(i => { if (order[i] >= .5) gone(a, i); }); frame(a, 0, [0, H / 2, 0], [W / 2 + .04, H / 2 + .02, D / 2 + .04], hex(0x98a0ad), .014);
  scenes.push({a}); }
// Where the blocks come from when the page opens
const start = copy(scenes[0].a);
for (let i = 0; i < N; i++) { const o = i * F; start[o] = start[o] * 1.5 + toss[i] * 3; start[o + 1] = start[o + 1] * 1.2 + 5 + order[i] * 5; start[o + 2] += toss[(i * 7) % N] * 3; start[o + 6] = toss[i] * 2; start[o + 7] = toss[(i * 3) % N] * 3; }

// Camera: turn, tilt, distance, target height, shift right, shift up; then the ground colour
const night = hex(0x111214), day = hex(0xf2f4f6);
const views = [[-.5, .22, 13.6, 1.95, .53, -.02, night], [.35, .82, 22, .2, -.44, 0, night], [-.24, .3, 18, 1.15, .37, -.04, night], [.3, .74, 14.6, .1, -.42, 0, night],
  [-.3, .26, 17.5, 1, 0, -.16, night], [.6, .24, 15.6, 2, .4, 0, night], [-.2, .34, 19.5, .8, 0, -.3, day], [-.5, .22, 19.5, 1.95, 0, -.36, day]];
const tall = [[.02, 1.9, .36], [0, 1.72, .36], [0, 1.75, .34], [0, 1.78, .36], [0, 2.0, .3], [0, 1.6, .34], [0, 2.1, .3], [0, 1.85, -.42]]; // phones: shift right, distance, shift up

// ---------- Drawing
const program = (v, f) => {
  const p = gl.createProgram();
  for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
    const o = gl.createShader(t); gl.shaderSource(o, '#version 300 es\nprecision highp float;precision highp sampler2DShadow;\n' + s); gl.compileShader(o);
    if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o));
    gl.attachShader(p, o);
  }
  ['corner', 'normal', 'place', 'half_', 'turn', 'color'].forEach((n, i) => gl.bindAttribLocation(p, i, n));
  gl.linkProgram(p); return new Proxy({p}, {get: (o, k) => k in o ? o[k] : o[k] = gl.getUniformLocation(p, k)});
};
const shape = `in vec3 corner,normal,place,half_,turn,color;uniform mat4 view,sun;
mat3 rot(vec3 r){vec3 c=cos(r),s=sin(r);return mat3(c.y,0,-s.y,0,1,0,s.y,0,c.y)*mat3(1,0,0,0,c.x,s.x,0,-s.x,c.x)*mat3(c.z,s.z,0,-s.z,c.z,0,0,0,1);}
vec3 world(out vec3 n){mat3 m=rot(turn);float r=min(.045,min(half_.x,min(half_.y,half_.z))*.6);n=m*normal;return m*(corner*(half_-r)+normal*r)+place;}`;
const shade = `uniform sampler2DShadow map;
float lit(vec4 s,float bias){vec3 q=s.xyz/s.w*.5+.5;if(any(greaterThan(abs(q-.5),vec3(.5))))return 1.;float a=fract(sin(dot(gl_FragCoord.xy,vec2(12.9,78.2)))*43758.5)*6.28,o=0.;
for(int i=0;i<12;i++){float r=sqrt((float(i)+.5)/12.)*.0042,f=a+float(i)*2.4;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias));}return o/12.;}`;
const solid = program(shape + `out vec3 n,w,c;out vec4 s;void main(){w=world(n);c=color;s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + `in vec3 n,w,c;in vec4 s;uniform vec3 eye,light,ground;out vec4 o;void main(){vec3 N=normalize(n),V=normalize(eye-w),L=light,H=normalize(L+V);
float d=max(dot(N,L),0.),k=lit(s,.0016)*smoothstep(0.,.12,d);vec3 a=pow(c,vec3(2.2)),sky=mix(vec3(.3,.31,.36),vec3(.74,.78,.86),N.y*.5+.5);
sky*=mix(.55,1.,smoothstep(-.1,1.1,w.y+N.y*.6));float f=pow(1.-max(dot(N,V),0.),4.);
vec3 x=a*(sky*.62+vec3(1.28,1.2,1.08)*d*k)+vec3(.32)*pow(max(dot(N,H),0.),46.)*k+(.05+.1*ground)*f*sky;
o=vec4(pow(x/(1.+x*.18),vec3(1./2.2)),1);}`);
const depth = program(shape + `void main(){vec3 n;gl_Position=sun*vec4(world(n),1);}`, `void main(){}`);
const floor_ = program(`in vec3 corner;uniform mat4 view,sun;out vec4 s;out vec3 w;void main(){w=vec3(corner.x*30.,0,corner.y*30.);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + `in vec4 s;in vec3 w;uniform vec3 ground;out vec4 o;void main(){float d=length(w.xz),k=1.-lit(s,.006);k*=1.-smoothstep(5.5,8.5,d);vec3 g=ground+.045*(1.-smoothstep(0.,7.5,d))*step(ground.r,.5);o=vec4(mix(g,g*mix(.28,.74,step(.5,ground.r)),k*.85),1.-smoothstep(9.,14.,d));}`);

const verts = [], index = [], S = 2, side = 2 * S + 2;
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
const now = new Float32Array(ALL * F), vao = gl.createVertexArray(), inst = gl.createBuffer();
gl.bindVertexArray(vao);
gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
for (const i of [0, 1]) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 24, i * 12); }
gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(index), gl.STATIC_DRAW);
gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferData(gl.ARRAY_BUFFER, now.byteLength, gl.DYNAMIC_DRAW);
for (let i = 0; i < 4; i++) { gl.enableVertexAttribArray(2 + i); gl.vertexAttribPointer(2 + i, 3, gl.FLOAT, false, F * 4, i * 12); gl.vertexAttribDivisor(2 + i, 1); }
const quad = gl.createVertexArray(); gl.bindVertexArray(quad);
gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0]), gl.STATIC_DRAW);
gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
const M = 2048, tex = gl.createTexture(), fbo = gl.createFramebuffer();
gl.bindTexture(gl.TEXTURE_2D, tex); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, M, M);
for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, tex, 0);
gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[r + 4] * b[c * 4 + 1] + a[r + 8] * b[c * 4 + 2] + a[r + 12] * b[c * 4 + 3]; return o; };
const norm = v => { const l = Math.hypot(...v); return v.map(x => x / l); }, cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const look = (e, t) => { const z = norm(e.map((v, i) => v - t[i])), x = norm(cross([0, 1, 0], z)), y = cross(z, x); return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1]; };
const light = norm([-.5, .98, .62]), sun = mul([1 / 9.5, 0, 0, 0, 0, 1 / 9.5, 0, 0, 0, 0, -2 / 40, 0, 0, 0, -1, 1], look(light.map(v => v * 20), [0, 0, 0]));

// ---------- Labels that stay on their things
const tags = [], holder = $('#tags');
const tag = (scene, at, name, note, show = () => 1, raise = 0) => { const el = holder.appendChild(document.createElement('div')); el.append(name); if (note) { const i = document.createElement('i'); i.textContent = note; el.append(i); } tags.push({scene, at, el, show, raise}); };
sectors.forEach(([n, gb, f]) => tag(1, [4.75 * Math.cos(f), .1, 4.75 * Math.sin(f)], n, gb + ' GB'));
[['Safe to remove', -2.75], ['Check first', 0], ['Not touched', 2.75]].forEach(([n, x]) => tag(2, [x, 0, 1.75], n));
trays.forEach(([n, c, x, z]) => tag(3, [x, .05, z + 1.0], n, String(c), k => clamp(k * 3 - 2)));
[['Ollama', -3.1], ['LM Studio', 0], ['Hugging Face', 3.1]].forEach(([n, x]) => tag(4, [x, 2.55, 0], n));
vault.forEach(([n], g) => tag(6, [(g - 1.5) * 1.78, 2.55, 0], n, '', () => 1, g % 2));

// ---------- Following the page
const parts = [...document.querySelectorAll('[data-scene]')].map(el => ({el, i: +el.dataset.scene})), k = new Float32Array(8), aim = new Float32Array(8);
let stops = [], u = 0, U = 0, born = performance.now(), wide = true, mouse = [0, 0], at = [0, 0], last = 0, size = [0, 0], shown = true;
k[2] = aim[2] = .4;
function measure() {
  stops = []; for (const p of parts) { const r = p.el.getBoundingClientRect(); p.top = r.top + scrollY; p.h = r.height; stops.push([p.top + p.h * (p.i ? .26 : 0), p.i], [p.top + p.h * .74, p.i]); }
  const w = canvas.clientWidth, h = canvas.clientHeight, q = Math.min(devicePixelRatio, w < 800 ? 2 : 1.75); wide = w / h > 1.05;
  if (size[0] !== w || size[1] !== h) { size = [w, h]; canvas.width = w * q; canvas.height = h * q; }
}
function follow() {
  const c = scrollY + innerHeight / 2;
  U = stops[0][1]; if (c > stops.at(-1)[0]) U = stops.at(-1)[1]; for (let i = 0; i < stops.length - 1; i++) { const [y, a] = stops[i], [z, b] = stops[i + 1]; if (c >= y) U = mix(a, b, clamp((c - y) / (z - y))); }
  const through = i => { const p = parts[i]; return (c - p.top) / p.h; };
  aim[4] = ease(clamp((through(4) - .38) / .24)); aim[5] = ease(clamp((through(5) - .36) / .26)); aim[6] = clamp((through(6) - .36) / .3);
  const d = through(3); if (d > .52 && !sort.touched) set(true); if (d < .2 && !sort.touched) set(false);
  shown = parts.some(p => scrollY + innerHeight > p.top && scrollY < p.top + p.h);
}
const sort = $('#sort'), amount = $('#amount'), back = $('#back'), what = $('#what');
const set = on => { aim[3] = on ? 1 : 0; sort.textContent = on ? 'Undo' : 'Sort 120 Files'; };
sort.onclick = () => { sort.touched = true; set(!aim[3]); };
const slide = () => { const v = +amount.value; back.textContent = v; aim[2] = v / 31; amount.style.setProperty('--at', v / 31 * 100 + '%');
  what.textContent = v === 0 ? 'Nothing yet' : ['Caches', 'extra copies', 'old build files', 'old tool versions'].slice(0, v <= 21 ? 1 : v <= 23 ? 2 : v <= 29 ? 3 : 4).join(', '); };
amount.oninput = slide; slide(); set(false);
addEventListener('scroll', follow, {passive: true}); addEventListener('resize', () => { measure(); follow(); });
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') mouse = [e.clientX / innerWidth - .5, e.clientY / innerHeight - .5]; }, {passive: true});
new ResizeObserver(() => { measure(); follow(); }).observe(document.body);

function spot(s, i, part, o, out) { // where block i is inside one scene
  const {a, b, when, width} = scenes[s]; let t = 0;
  if (b) t = ease(clamp(when ? (part * (1 + width) - (when === order ? order[i] : when[i])) / width : part));
  for (let d = 0; d < F; d++) out[d] = t ? mix(a[o + d], b[o + d], t) : a[o + d];
  if (t > 0 && t < 1 && s === 3) out[1] += Math.sin(t * Math.PI) * (.9 + order[i]);
}
const P = new Float32Array(F), Q = new Float32Array(F);
function draw(time) {
  requestAnimationFrame(draw);
  const dt = Math.min(.05, (time - last) / 1000); last = time;
  if (!shown && Math.abs(u - U) < .001) return;
  const quick = calm.matches ? 1 : 1 - Math.exp(-dt * 7);
  u += ((calm.matches ? Math.round(U) : U) - u) * quick; if (Math.abs(U - u) < .0004 && !calm.matches) u = U;
  for (let i = 0; i < 8; i++) k[i] += (aim[i] - k[i]) * (calm.matches ? 1 : 1 - Math.exp(-dt * (i === 3 ? 2.6 : 8)));
  for (const d of [0, 1]) at[d] += (mouse[d] - at[d]) * quick * .5;
  const from = Math.min(6, Math.floor(u)), f = u - from, open = calm.matches ? 1 : clamp((time - born) / 2300);
  for (let i = 0; i < ALL; i++) {
    const o = i * F, t = f <= 0 ? 0 : f >= 1 ? 1 : ease(clamp((f * 1.6 - order[i] * .6)));
    if (t < 1) spot(from, i, k[from], o, P); if (t > 0) spot(from + 1, i, k[from + 1], o, Q);
    for (let d = 0; d < F; d++) now[o + d] = t === 0 ? P[d] : t === 1 ? Q[d] : mix(P[d], Q[d], t);
    if (t > 0 && t < 1) { const h = Math.sin(t * Math.PI); now[o + 1] += h * (.5 + order[i] * 1.3); now[o + 6] += h * toss[i] * .8; now[o + 8] += h * toss[ALL - 1 - i] * .6; }
    if (open < 1 && from === 0) { const e = 1 - (1 - clamp(open * 1.7 - order[i] * .7)) ** 4; for (let d = 0; d < 9; d++) now[o + d] = mix(start[o + d], now[o + d], e); }
  }
  const A = views[from], B = views[Math.min(7, from + 1)], g = ease(clamp(f)), v = A.map((x, i) => i < 6 ? mix(x, B[i], g) : 0), sway = calm.matches ? 0 : Math.sin(time / 6000) * .09;
  let [yaw, tilt, far, high, right, up] = v; const ground = night.map((x, i) => mix(A[6][i], B[6][i], ease(clamp(f * 2.6 - .8))));
  if (!wide) { const p = tall[from], q = tall[Math.min(7, from + 1)]; right = mix(p[0], q[0], g); far *= mix(p[1], q[1], g) * clamp(.62 / (size[0] / size[1]), .75, 1.25); up = mix(p[2], q[2], g); }
  else far *= clamp(1.6 / (size[0] / size[1]), 1, 1.35);
  yaw += sway + at[0] * .22; tilt += at[1] * .08;
  const eye = [Math.sin(yaw) * Math.cos(tilt) * far, high + Math.sin(tilt) * far, Math.cos(yaw) * Math.cos(tilt) * far], z = 1 / Math.tan(.26), view = mul([z * size[1] / size[0], 0, 0, 0, 0, z, 0, 0, -right, -up, -1.02, -1, 0, 0, -2.02, 0], look(eye, [0, high, 0]));
  if (wide && !calm.matches && open === 1 && Math.abs(u % 7) < .02) { // blocks under the pointer lean out
    const L = look(eye, [0, high, 0]), dx = (at[0] * 2 - right) * size[0] / size[1] / z, dy = (-at[1] * 2 - up) / z;
    const ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), far_ = (D / 2 + .2 - eye[2]) / ray[2], px = eye[0] + ray[0] * far_, py = eye[1] + ray[1] * far_;
    for (let i = 0; i < N; i++) { const o = i * F, near = Math.hypot(now[o] - px, now[o + 1] - py); if (near < 1.3 && now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += (1 - near / 1.3) ** 2 * .75; }
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferSubData(gl.ARRAY_BUFFER, 0, now); gl.bindVertexArray(vao);
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.viewport(0, 0, M, M); gl.clear(gl.DEPTH_BUFFER_BIT); gl.useProgram(depth.p); gl.uniformMatrix4fv(depth.sun, false, sun);
  gl.drawElementsInstanced(gl.TRIANGLES, index.length, gl.UNSIGNED_SHORT, 0, ALL);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, canvas.width, canvas.height); gl.clearColor(...ground, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.useProgram(solid.p); gl.uniformMatrix4fv(solid.view, false, view); gl.uniformMatrix4fv(solid.sun, false, sun); gl.uniform3fv(solid.eye, eye); gl.uniform3fv(solid.light, light); gl.uniform3fv(solid.ground, ground);
  gl.drawElementsInstanced(gl.TRIANGLES, index.length, gl.UNSIGNED_SHORT, 0, ALL);
  gl.useProgram(floor_.p); gl.uniformMatrix4fv(floor_.view, false, view); gl.uniformMatrix4fv(floor_.sun, false, sun); gl.uniform3fv(floor_.ground, ground);
  gl.enable(gl.BLEND); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.CULL_FACE); gl.disable(gl.BLEND);
  for (const t of tags) {
    const near = clamp(1 - Math.abs(u - t.scene) * 5) * t.show(k[t.scene]); t.el.style.opacity = near; if (!near) continue;
    const [x, y, q] = [t.at[0], t.at[1] + (wide ? 0 : t.raise * 1.1), t.at[2]], half = t.el.offsetWidth / 2 + 6, w = view[3] * x + view[7] * y + view[11] * q + view[15];
    t.el.style.transform = `translate(${clamp(((view[0] * x + view[4] * y + view[8] * q + view[12]) / w * .5 + .5) * size[0], half, size[0] - half)}px,${(.5 - (view[1] * x + view[5] * y + view[9] * q + view[13]) / w * .5) * size[1]}px) translate(-50%,-50%)`;
  }
  const m = k[4]; $('#model').textContent = mix(14.1, 4.7, m).toFixed(1);
}
measure(); follow(); u = U; if (u > .2) born = -1e9;
requestAnimationFrame(draw);
}
}
