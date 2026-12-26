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
const N = 360, X = 12, ALL = N + X, F = 13; // blocks, extra parts, floats for each: place, half size, turn, colour, metal
const blocks = [];
kinds.forEach(([, gb], k) => { const n = Math.round(N * gb / 390); for (let i = 0; i < n; i++) blocks.push({k, w: .22 + rnd() ** 5 * 9}); });
while (blocks.length < N) blocks.push({k: 0, w: 1});
blocks.length = N;
const order = Float32Array.from({length: ALL}, rnd), toss = Float32Array.from({length: ALL}, () => rnd() * 2 - 1);

// ---------- Layouts: where every block is in each part of the story
const blank = () => { const a = new Float32Array(ALL * F); for (let i = 0; i < ALL; i++) { a[i * F] = toss[i] * 3; a[i * F + 1] = .2; a[i * F + 2] = (order[i] - .5) * 4; a.set(C.wire, i * F + 9); a[i * F + 12] = 1; } return a; };
const put = (a, i, p, h, r, c) => { a.set(p, i * F); a.set(h, i * F + 3); a.set(r || [0, 0, 0], i * F + 6); if (c) a.set(c, i * F + 9); };
const shadeOf = (c, i) => c.map(v => v * (.9 + order[i] * .16)); // no two pieces of metal come out quite alike
const paper = (a, i) => { a[i * F + 12] = 0; };
const copy = a => new Float32Array(a);
const gone = (a, i, y = 0) => { a[i * F + 1] += y; a[i * F + 3] = a[i * F + 4] = a[i * F + 5] = 0; };
const W = 6.2, H = 4, D = 1.7;

function pack(a, ids, box) { // one box cut in two again and again until each block has its own
  if (ids.length === 1) {
    const b = blocks[ids[0]], g = .014;
    return put(a, ids[0], [0, 1, 2].map(d => (box[d] + box[d + 3]) / 2), [0, 1, 2].map(d => (box[d + 3] - box[d]) / 2 - g), null, shadeOf(kinds[b.k][2], ids[0]));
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
      put(a, i, [x + u * step, s + l * step, v * step], [s, s, s], [0, 0, 0], shadeOf(c, i));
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
    paper(a, i); paper(b, i); put(a, i, [R * Math.cos(f) * 1.1, .06 + (1 - R / 3.2) * rnd() * .9, R * Math.sin(f) * .8], [.3, .009, .39], [toss[i] * .22, rnd() * 6.283, (rnd() - .5) * .4], tint);
    put(b, i, [trays[t][2] + (rnd() - .5) * .05, .125 + q * .031, trays[t][3] + (rnd() - .5) * .05], [.3, .009, .39], [0, Math.PI / 2 + (rnd() - .5) * .14, 0], tint);
  });
  scenes.push({a, b, when: order, width: .5}); }
// 4. One model, three apps
{ const a = blank(), b = blank(), s = .235, step = .485; let i = 0;
  for (const x of [0, -3.1, 3.1]) for (let q = 0; q < 64; q++, i++) {
    const u = q % 4 - 1.5, v = Math.floor(q / 4) % 4 - 1.5, l = Math.floor(q / 16), c = shadeOf(C.dev, q);
    put(a, i, [x + u * step, s + l * step, v * step], [s, s, s], null, c);
    put(b, i, [u * step, s + l * step, v * step], [s, s, s], null, c); if (x) gone(b, i);
  }
  for (let e = N; e < ALL; e++) gone(a, e);
  scenes.push({a, b, when: order, width: .55}); }
// 5. The press
{ const a = blank(), b = blank(), s = .235, step = .48, tint = [C.apps, C.data, C.media, C.docs, C.dev, C.down, C.apps, C.data];
  for (let i = 0; i < 200; i++) {
    const u = i % 5 - 2, v = Math.floor(i / 5) % 5 - 2, l = Math.floor(i / 25), y = .14 + s + l * step;
    put(a, i, [u * step, y, v * step], [s, s, s], null, shadeOf(tint[l], i)); put(b, i, [u * step, .14 + (y - .14) * .5, v * step], [s, s * .5, s], null, shadeOf(tint[l], i));
  }
  for (const [m, k] of [[a, 1], [b, .5]]) { put(m, N, [0, .07, 0], [1.6, .07, 1.6], null, C.steel); put(m, N + 1, [0, .22 + 8 * step * k, 0], [1.6, .08, 1.6], null, C.steel); put(m, N + 2, [0, .3 + 8 * step * k + 2, 0], [.16, 2, .16], null, C.steel); }
  scenes.push({a, b, width: 1}); }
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
// Where the blocks come from when the page opens
const start = copy(scenes[0].a);
for (let i = 0; i < N; i++) { const o = i * F; start[o] = start[o] * 1.5 + toss[i] * 3; start[o + 1] = start[o + 1] * 1.2 + 5 + order[i] * 5; start[o + 2] += toss[(i * 7) % N] * 3; start[o + 6] = toss[i] * 2; start[o + 7] = toss[(i * 3) % N] * 3; }

// Camera: turn, tilt, distance, target height, shift right, shift up; then the ground colour
const night = hex(0x111215), day = hex(0xeceef1);
const views = [[-.5, .22, 13.6, 1.95, .53, -.02, night], [.35, .82, 22, .2, -.44, 0, night], [-.24, .3, 18, 1.15, .37, -.04, night], [.3, .74, 14.6, .1, -.42, 0, night],
  [-.3, .26, 17.5, 1, 0, -.16, night], [.6, .24, 15.6, 2, .4, 0, night], [-.2, .34, 19.5, .8, 0, -.3, day], [-.5, .22, 19.5, 1.95, 0, -.36, day]];
const tall = [[.02, 1.9, .36], [0, 1.72, .36], [0, 1.75, .34], [0, 1.78, .36], [0, 2.0, .3], [0, 1.6, .34], [0, 2.1, .3], [0, 1.85, -.42]]; // phones: shift right, distance, shift up

// ---------- Drawing
const program = (v, f) => {
  const p = gl.createProgram();
  for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
    const o = gl.createShader(t); gl.shaderSource(o, '#version 300 es\nprecision highp float;precision highp int;precision highp sampler2D;precision highp sampler2DShadow;\n' + s); gl.compileShader(o);
    if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o));
    gl.attachShader(p, o);
  }
  ['corner', 'normal', 'place', 'half_', 'turn', 'color', 'metal'].forEach((n, i) => gl.bindAttribLocation(p, i, n));
  gl.linkProgram(p); return new Proxy({p}, {get: (o, k) => k in o ? o[k] : o[k] = gl.getUniformLocation(p, k)});
};
const shape = `in vec3 corner,normal,place,half_,turn,color;in float metal;uniform mat4 view,sun;
mat3 rot(vec3 r){vec3 c=cos(r),s=sin(r);return mat3(c.y,0,-s.y,0,1,0,s.y,0,c.y)*mat3(1,0,0,0,c.x,s.x,0,-s.x,c.x)*mat3(c.z,s.z,0,-s.z,c.z,0,0,0,1);}
vec3 world(out vec3 n){mat3 m=rot(turn);float r=min(.03,min(half_.x,min(half_.y,half_.z))*.5);n=m*normalize(normal+corner*.12*step(.03,min(half_.x,min(half_.y,half_.z))));return m*(corner*(half_-r)+normal*r)+place;}`;
const noise = `uniform float tick;float hash(vec2 p){p=fract((p+tick*vec2(5.588,3.117))*vec2(.1031,.1030));p+=dot(p,p.yx+33.33);return fract((p.x+p.y)*p.x*43.758);}`; // changes every frame, so the eye averages it away
const shade = noise + `uniform sampler2DShadow map;
float lit(vec4 s,float bias){vec3 q=s.xyz/s.w*.5+.5;if(any(greaterThan(abs(q-.5),vec3(.5))))return 1.;float a=hash(gl_FragCoord.xy)*6.283,o=0.;
for(int i=0;i<20;i++){float r=sqrt((float(i)+.5)/20.)*.0062,f=a+float(i)*2.4;o+=texture(map,vec3(q.xy+r*vec2(cos(f),sin(f)),q.z-bias));}return o/20.;}`;
// The room the blocks stand in: a dark or white studio with three soft lights. Metal is only as good as what it reflects.
const studio = `uniform float day;
float lamp(vec3 r,vec3 d,vec3 u,vec2 s,float a){float z=dot(r,d);if(z<=0.)return 0.;vec3 v=cross(d,u);vec2 q=abs(vec2(dot(r,v),dot(r,cross(v,d))))/z;q=1.-smoothstep(s-a,s+a,q);return q.x*q.y*smoothstep(0.,.25,z);}
vec3 env(vec3 r,float rough){float a=.06+rough*.95,g=1./(1.+rough*1.1);
vec3 c=mix(mix(vec3(.018,.02,.024),vec3(.13,.145,.175),smoothstep(-.35-rough*.4,.95,r.y)),mix(vec3(.30,.31,.33),vec3(.70,.72,.75),smoothstep(-.7,.7,r.y)),day);
c+=vec3(1.,.955,.89)*(4.4-day*2.)*g*lamp(r,normalize(vec3(-.62,.7,.42)),vec3(0,1,0),vec2(.62,.34),a);
c+=vec3(.80,.89,1.)*(2.9-day*1.4)*g*lamp(r,normalize(vec3(.93,.28,.25)),vec3(0,1,0),vec2(.13,1.05),a*.7);
c+=vec3(1.,.97,.93)*(2.5-day*1.5)*g*lamp(r,normalize(vec3(.62,.06,.8)),vec3(0,1,0),vec2(.2,.3),a*1.1);
c+=vec3(.86,.92,1.)*(1.5-day*.8)*g*lamp(r,normalize(vec3(-.35,.42,.85)),vec3(0,1,0),vec2(.7,.07),a*.8);return c;}
vec3 film(vec3 x){x*=.92;return pow(clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.),vec3(1./2.2));}`;
const solid = program(shape + `out vec3 n,w,c,l;out float m;out vec4 s,e;uniform vec3 fwd;uniform vec3 eye;void main(){w=world(n);c=color;m=metal;l=corner*half_;s=sun*vec4(w,1);gl_Position=view*vec4(w,1);e=gl_Position;}`,
  shade + studio + `in vec3 n,w,c,l;in float m;in vec4 s,e;uniform vec3 eye,light,ground;uniform mat3 cam;uniform vec4 lens;uniform float mirror;uniform sampler2D near;out vec4 o;
vec3 back(vec2 ndc){float d=textureLod(near,ndc*.5+.5,0.).r*2.-1.,z=-2.02/(1.02-d);return vec3((ndc.x-lens.z)*-z/lens.x,(ndc.y-lens.w)*-z/lens.y,z);}
float open_(vec3 N,vec3 P){float a=hash(gl_FragCoord.yx+3.)*6.283,k=0.;vec2 c=e.xy/e.w,r=.62*lens.xy/-P.z;
for(int i=0;i<16;i++){float q=(float(i)+.6)/16.,f=a+float(i)*2.4;vec3 v=back(c+r*q*vec2(cos(f),sin(f)))-P;float d=dot(v,v);k+=max(0.,dot(v,N)-.012)/(d+.012)*smoothstep(.7,.1,d);}return clamp(1.-k*.125,0.,1.);}
void main(){if(mirror>.5&&w.y<.0)discard;vec3 N=normalize(n),V=normalize(eye-w),H=normalize(light+V);float nv=max(dot(N,V),.001),nl=dot(N,light),k=lit(s,.0014)*smoothstep(0.,.1,nl);nl=max(nl,0.);
vec3 a=pow(c,vec3(2.2+day*.5));float ao=mirror>.5?.8:open_(cam*N,vec3(cam*(w-eye)));ao*=mix(.6,1.,smoothstep(-.02,.5,w.y+max(N.y,0.)*.3));
float rough=mix(.86,.27,m);vec3 F0=mix(vec3(.035),pow(a,vec3(.86))*1.05+.02,m),F=F0+(max(vec3(1.-rough),F0)-F0)*pow(1.-nv,5.);
vec3 hemi=mix(mix(vec3(.10,.105,.12),vec3(.40,.43,.50),N.y*.5+.5),mix(vec3(.40),vec3(.74,.76,.80),N.y*.5+.5),day);
float r2=rough*rough;r2*=r2;float d=max(dot(N,H),0.);d=d*d*(r2-1.)+1.;float G=r2/(3.1416*d*d)/(4.*max(.1,pow(max(dot(light,H),0.),2.))*(rough+.5));
vec3 key=vec3(3.1,2.95,2.7)*mix(1.,.62,day)*k*nl;
vec3 x=a*mix(1.,mix(.3,.42,day),m)*(hemi*ao+key*.5)+env(reflect(-V,N),rough)*F*mix(ao,1.,.12)*mix(.65,1.,.35+.65*k)*mix(.5,1.,m)+F*min(G,6.)*key*.5;
x=film(x)+(hash(gl_FragCoord.xy)-.5)/220.;if(mirror>.5)x=mix(x,ground,smoothstep(.0,2.6,w.y));o=vec4(x,1);}`);
const depth = program(shape + `void main(){vec3 n;gl_Position=sun*vec4(world(n),1);}`, `void main(){}`);
const plate = `in vec3 corner;`;
const backdrop = program(plate + `out vec2 p;void main(){p=corner.xy;gl_Position=vec4(corner.xy,1,1);}`,
  noise + `in vec2 p;uniform vec3 ground;uniform float day;uniform vec2 at;out vec4 o;void main(){float d=length((p-at)*vec2(.8,1.));vec3 g=ground*mix(mix(1.75,.62,smoothstep(0.,1.5,d)),mix(1.035,.965,smoothstep(.1,1.6,d)),day);o=vec4(g+(hash(gl_FragCoord.xy)-.5)/200.,1);}`);
const floor_ = program(plate + `uniform mat4 view,sun;out vec4 s;out vec3 w;void main(){w=vec3(corner.x*30.,0,corner.y*30.);s=sun*vec4(w,1);gl_Position=view*vec4(w,1);}`,
  shade + `in vec4 s;in vec3 w;uniform vec3 ground,eye;uniform float day;out vec4 o;void main(){float d=length(w.xz),k=(1.-lit(s,.004))*(1.-smoothstep(6.,9.,d)),f=pow(1.-normalize(eye-w).y,3.);
vec3 g=ground*mix(1.5,1.02,day);float a=mix(.86,.8,day)-f*.22;a*=1.-smoothstep(5.,11.,d);float q=k*mix(.78,.3,day);o=vec4(g*(1.-q),max(a,q*(1.-smoothstep(6.,10.,d)))+hash(gl_FragCoord.xy)/255.);}`);
const glass = program(shape + `out vec3 n,w,l,h;void main(){w=world(n);l=corner*half_;h=half_;gl_Position=view*vec4(w,1);}`,
  noise + studio + `in vec3 n,w,l,h;uniform vec3 eye;uniform float show;out vec4 o;void main(){vec3 N=normalize(n),V=normalize(eye-w);if(!gl_FrontFacing)N=-N;float nv=max(dot(N,V),0.),f=.045+.955*pow(1.-nv,4.);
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
  for (let i = 0; i < 5; i++) { gl.enableVertexAttribArray(2 + i); gl.vertexAttribPointer(2 + i, i < 4 ? 3 : 1, gl.FLOAT, false, F * 4, i * 12); gl.vertexAttribDivisor(2 + i, 1); }
  return count => { gl.bindVertexArray(vao); if (count === 0) { gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); } else gl.drawElementsInstanced(gl.TRIANGLES, index.length, gl.UNSIGNED_SHORT, 0, count); };
};
const now = new Float32Array(ALL * F), all = bodies(now), pane = new Float32Array(2 * F), panes = bodies(pane);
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
gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE);

const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[r + 4] * b[c * 4 + 1] + a[r + 8] * b[c * 4 + 2] + a[r + 12] * b[c * 4 + 3]; return o; };
const norm = v => { const l = Math.hypot(...v); return v.map(x => x / l); }, cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const look = (e, t) => { const z = norm(e.map((v, i) => v - t[i])), x = norm(cross([0, 1, 0], z)), y = cross(z, x); return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1]; };
const light = norm([-.55, .98, .58]), sun = mul([1 / 9.5, 0, 0, 0, 0, 1 / 9.5, 0, 0, 0, 0, -2 / 40, 0, 0, 0, -1, 1], look(light.map(v => v * 20), [0, 0, 0]));

let tick = 0;
function paint(eye, L, lens, ground, day) {
  const P = [lens[0], 0, 0, 0, 0, lens[1], 0, 0, -lens[2], -lens[3], -1.02, -1, 0, 0, -2.02, 0], view = mul(P, L), under = mul(view, [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  const W = canvas.width, H = canvas.height, w = W >> 1, h = H >> 1; if (!front || front.w !== w || front.h !== h) { front?.drop(); front = room(w, h); }
  tick = (tick + 1) % 64; all(0); gl.useProgram(depth.p); gl.disable(gl.BLEND);
  gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, null); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, null);
  for (const [r, m] of [[shadow, sun], [front, view]]) { gl.bindFramebuffer(gl.FRAMEBUFFER, r.fbo); gl.viewport(0, 0, r.w, r.h); gl.clear(gl.DEPTH_BUFFER_BIT); gl.uniformMatrix4fv(depth.sun, false, m); all(ALL); }
  gl.bindTexture(gl.TEXTURE_2D, front.tex); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, shadow.tex);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); gl.clearColor(...ground, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const use = p => { gl.useProgram(p.p); gl.uniform1i(p.map, 0); gl.uniform1i(p.near, 1); gl.uniform1f(p.tick, calm.matches ? 0 : tick); gl.uniform1f(p.day, day); gl.uniform3fv(p.ground, ground); gl.uniform3fv(p.eye, eye); gl.uniform3fv(p.light, light); gl.uniformMatrix4fv(p.sun, false, sun); gl.uniformMatrix4fv(p.view, false, view); };
  use(backdrop); gl.uniform2f(backdrop.at, lens[2], lens[3] - .1); gl.depthMask(false); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.depthMask(true);
  use(solid); gl.uniformMatrix3fv(solid.cam, false, [L[0], L[1], L[2], L[4], L[5], L[6], L[8], L[9], L[10]]); gl.uniform4fv(solid.lens, lens); gl.uniform1f(solid.mirror, 0); all(ALL);
  gl.uniform1f(solid.mirror, 1); gl.uniformMatrix4fv(solid.view, false, under); gl.frontFace(gl.CW); all(ALL); gl.frontFace(gl.CCW);
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); use(floor_); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quad); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); gl.enable(gl.CULL_FACE);
  if (cases.length) { use(glass); gl.uniform1f(glass.show, cases[0].show); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); pane.fill(0); cases.forEach((c, i) => pane.set([...c.at, ...c.half, 0, 0, 0, 1, 1, 1, 1], i * F)); panes(0); for (const s of [gl.FRONT, gl.BACK]) { gl.cullFace(s); panes(cases.length); } gl.cullFace(gl.BACK); }
  gl.depthMask(true); return view;
}

// ---------- Labels that stay on their things
const tags = [], holder = $('#tags');
const tag = (scene, at, name, note, show = () => 1, raise = 0) => { const el = holder.appendChild(document.createElement('div')); el.append(name); if (note) { const i = document.createElement('i'); i.textContent = note; el.append(i); } tags.push({scene, at, el, show, raise}); };
sectors.forEach(([n, gb, f]) => tag(1, [4.75 * Math.cos(f), .1, 4.75 * Math.sin(f)], n, gb + ' GB'));
[['Safe to remove', -2.75], ['Check first', 0], ['Not touched', 2.75]].forEach(([n, x]) => tag(2, [x, 0, 1.75], n));
trays.forEach(([n, c, x, z]) => tag(3, [x, .05, z + 1.0], n, String(c), k => clamp(k * 3 - 2)));
[['Ollama', -3.1], ['LM Studio', 0], ['Hugging Face', 3.1]].forEach(([n, x]) => tag(4, [x, 2.55, 0], n));
vault.forEach(([n], g) => tag(6, [(g - 1.5) * 1.78, 2.55, 0], n, '', () => 1, g % 2));

// ---------- Following the page
const solids = [...document.querySelectorAll('.solid')], parts = [...document.querySelectorAll('[data-scene]')].map(el => ({el, i: +el.dataset.scene})), k = new Float32Array(8), aim = new Float32Array(8);
let edge = '', slow = 0, quality = 1, cases = [], stops = [], u = 0, U = 0, born = performance.now(), wide = true, mouse = [0, 0], at = [0, 0], last = 0, size = [0, 0], shown = true;
k[2] = aim[2] = .4;
function measure() {
  stops = []; for (const p of parts) { const r = p.el.getBoundingClientRect(); p.top = r.top + scrollY; p.h = r.height; stops.push([p.i === 7 ? p.top - innerHeight : p.top + p.h * (p.i ? .26 : 0), p.i], [p.top + p.h * (p.i === 6 ? 1.2 : .74), p.i]); }
  const w = canvas.clientWidth, h = canvas.clientHeight, q = Math.min(devicePixelRatio, 1.75); wide = w / h > 1.05;
  if (size[0] !== w || size[1] !== h) { size = [w, h]; canvas.width = w * q * quality; canvas.height = h * q * quality; }
}
function follow() {
  const c = scrollY + innerHeight / 2;
  U = stops[0][1]; if (c > stops.at(-1)[0]) U = stops.at(-1)[1]; for (let i = 0; i < stops.length - 1; i++) { const [y, a] = stops[i], [z, b] = stops[i + 1]; if (c >= y) U = mix(a, b, clamp((c - y) / (z - y))); }
  const through = i => { const p = parts[i]; return (c - p.top) / p.h; };
  aim[4] = ease(clamp((through(4) - .38) / .24)); aim[5] = ease(clamp((through(5) - .36) / .26)); aim[6] = clamp((through(6) - .36) / .3); aim[7] = clamp((through(7) - .3) / .42);
  const d = through(3); if (d > .52 && !sort.touched) set(true); if (d < .2 && !sort.touched) set(false);
  for (const {el, i} of parts) { const p = parts[i], t = (c - p.top) / p.h, last = i === 7, a = calm.matches ? 1 : (i ? last ? ease(clamp((k[7] - .5) / .3)) : ease(clamp((t - .1) / .13)) : 1) * (last ? 1 : ease(clamp(((i ? .92 : 1.02) - t) / .13))); p.text = p.text || el.querySelector('.say'); p.text.style.opacity = a; p.text.style.visibility = a < .01 ? 'hidden' : ''; p.text.style.transform = a === 1 ? '' : `translateY(${(t < .5 ? 1 : -1) * (1 - a) * 34}px)`; }
  const over = solids.some(e => { const b = e.getBoundingClientRect(); return b.top < 40 && b.bottom > 40; }); document.documentElement.classList.toggle('lit', over || u > 5.5);
  shown = parts.some(p => scrollY + innerHeight > p.top && scrollY < p.top + p.h);
}
const sort = $('#sort'), amount = $('#amount'), back = $('#back'), what = $('#what');
const set = on => { aim[3] = on ? 1 : 0; sort.textContent = on ? 'Undo' : 'Sort 120 Files'; };
sort.onclick = () => { sort.touched = true; set(!aim[3]); };
const slide = () => { const v = +amount.value; back.textContent = v; aim[2] = v / 31; amount.style.setProperty('--at', v / 31 * 100 + '%');
  what.textContent = v === 0 ? 'Nothing yet' : ['Caches', 'extra copies', 'old build files', 'old tool versions'].slice(0, v <= 21 ? 1 : v <= 23 ? 2 : v <= 29 ? 3 : 4).join(', '); };
amount.oninput = slide; slide(); set(false);
for (const li of document.querySelectorAll('.more li')) li.onpointermove = e => { const b = li.getBoundingClientRect(); li.style.setProperty('--x', e.clientX - b.left + 'px'); li.style.setProperty('--y', e.clientY - b.top + 'px'); };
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
  slow = mix(slow, dt, .04); if (slow > .026 && quality > .5 && time - born > 3500) { quality *= .8; slow = 0; size = [0, 0]; measure(); } // slower machines get fewer pixels, not fewer frames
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
  const six = parts[6].top + parts[6].h - scrollY, seven = parts[7].top - scrollY, tallness = innerHeight; if (six > 0 && six < tallness) up += (1 - six / tallness) * 2; else if (seven > 0 && seven < tallness) up -= seven / tallness * 2;
  const z = 1 / Math.tan(.26), lens = [z * size[1] / size[0], z, right, up], eye = [Math.sin(yaw) * Math.cos(tilt) * far, high + Math.sin(tilt) * far, Math.cos(yaw) * Math.cos(tilt) * far], L = look(eye, [0, high, 0]);
  if (wide && !calm.matches && open === 1 && u < .02) { // blocks under the pointer lean out
    const dx = (at[0] * 2 - right) / lens[0], dy = (-at[1] * 2 - up) / z, ray = [0, 1, 2].map(d => L[d * 4] * dx + L[d * 4 + 1] * dy - L[d * 4 + 2]), t = (D / 2 + .2 - eye[2]) / ray[2], px = eye[0] + ray[0] * t, py = eye[1] + ray[1] * t;
    for (let i = 0; i < N; i++) { const o = i * F, near = Math.hypot(now[o] - px, now[o + 1] - py); if (near < 1.3 && now[o + 2] + now[o + 5] > D / 2 - .05) now[o + 2] += (1 - near / 1.3) ** 2 * .75; }
  }
  const here = i => clamp(1 - Math.abs(u - i) * 3.2);
  cases = u < 5 ? [-3.1, 3.1].map(x => ({at: [x, 1, 0], half: [.99, 1, .99], show: here(4) * k[4]})) : u < 6.5 ? [{at: [0, 1.06, 0], half: [3.74, 1.06, 1.06], show: here(6)}] : [{at: [0, H / 2 + .03, 0], half: [W / 2 + .07, H / 2 + .03, D / 2 + .07], show: here(7)}];
  if (cases[0].show < .004) cases = [];
  const view = paint(eye, L, lens, ground, clamp((ground[0] - night[0]) / (day[0] - night[0])));
  for (const t of tags) {
    const near = clamp(1 - Math.abs(u - t.scene) * 5) * t.show(k[t.scene]); t.el.style.opacity = near; if (!near) continue;
    const [x, y, q] = [t.at[0], t.at[1] + (wide ? 0 : t.raise * 1.1), t.at[2]], half = t.el.offsetWidth / 2 + 6, w = view[3] * x + view[7] * y + view[11] * q + view[15];
    t.el.style.transform = `translate(${clamp(((view[0] * x + view[4] * y + view[8] * q + view[12]) / w * .5 + .5) * size[0], half, size[0] - half)}px,${(.5 - (view[1] * x + view[5] * y + view[9] * q + view[13]) / w * .5) * size[1]}px) translate(-50%,-50%)`;
  }
  follow(); const paper_ = `rgb(${ground.map(v => Math.round(v * 255))})`; if (paper_ !== edge) document.documentElement.style.backgroundColor = edge = paper_;
  const m = k[4]; $('#model').textContent = mix(14.1, 4.7, m).toFixed(1);
}
measure(); follow(); u = U; if (u > .2) born = -1e9;
requestAnimationFrame(draw);
}
const copy_ = document.querySelector('#copy'); copy_.onclick = async () => { await navigator.clipboard.writeText(document.querySelector('#line').textContent); copy_.textContent = 'Copied'; setTimeout(() => copy_.textContent = 'Copy', 1600); };
}
