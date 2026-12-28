// A feather that falls like one: it swoops from side to side, hangs for a moment at the end of each swing,
// bends in the air, rolls a little, and settles. Drawn in thin slices along its spine, so it can bend.
const Feather = (canvas, img, dpr = 1) => {
  const LEAN = 53.5 * Math.PI / 180, W = img.naturalWidth, H = img.naturalHeight, ctx = canvas.getContext('2d');
  const w = Math.ceil(W * Math.cos(LEAN) + H * Math.sin(LEAN)), h = Math.ceil(W * Math.sin(LEAN) + H * Math.cos(LEAN)), flat = document.createElement('canvas');
  flat.width = w; flat.height = h; { const c = flat.getContext('2d'); c.translate(w / 2, h / 2); c.rotate(LEAN); c.drawImage(img, -W / 2, -H / 2); }
  const N = 72, a = new Float64Array(N + 1), px = new Float64Array(N + 1), py = new Float64Array(N + 1);
  // x, y: its middle. size: how tall it stands in the icon. turn, bend, flick, roll, twist: radians, all 0 at rest
  const draw = ({x, y, size, turn = 0, bend = 0, flick = 0, roll = 0, twist = 0, alpha = 1}) => {
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height); if (alpha <= 0) return;
    const k = size / H * dpr, step = w * k / N, rot = turn - LEAN; ctx.globalAlpha = alpha; ctx.imageSmoothingQuality = 'high';
    for (let i = 0; i <= N; i++) { const s = i / N; a[i] = -bend * (2 * s - 1) - flick * s * s * s; if (i) { px[i] = px[i - 1] + Math.cos(a[i - 1]) * step; py[i] = py[i - 1] + Math.sin(a[i - 1]) * step; } }
    const mx = px[N / 2], my = py[N / 2], c = Math.cos(rot), n = Math.sin(rot), sw = w / N;
    for (let i = 0; i < N; i++) {
      const s = i / N, flatness = Math.max(.24, Math.abs(Math.cos(roll + twist * (s - .4)))), lap = Math.min(w - i * sw - sw, h * .3 * Math.abs(a[i + 1] - a[i]) + 1.5 / k), X = px[i] - mx, Y = py[i] - my, q = rot + a[i];
      ctx.setTransform(Math.cos(q) * k, Math.sin(q) * k, -Math.sin(q) * k * flatness, Math.cos(q) * k * flatness, x * dpr + X * c - Y * n, y * dpr + X * n + Y * c);
      ctx.drawImage(flat, i * sw, 0, sw + Math.max(0, lap), h, 0, -h / 2, sw + Math.max(0, lap), h);
    }
    // the side turned away from the light is darker
    const shade = s => `rgb(4 30 24/${Math.min(.42, Math.abs(Math.sin(roll + twist * (s - .4))) * .4)})`;
    ctx.setTransform(1, 0, 0, 1, x * dpr, y * dpr); ctx.rotate(rot); const g = ctx.createLinearGradient(-w * k / 2, 0, w * k / 2, 0); for (const s of [0, .25, .5, .75, 1]) g.addColorStop(s, shade(s));
    ctx.globalCompositeOperation = 'source-atop'; ctx.globalAlpha = 1; ctx.fillStyle = g; ctx.fillRect(-w * k, -w * k, 2 * w * k, 2 * w * k); ctx.globalCompositeOperation = 'source-over';
  };
  return {draw};
};
// Where it is t seconds into a fall that takes `time`: distances are in heights of the feather. It ends at 0, 0, at rest.
Feather.fall = (t, time, {drop = 2.5, sway = .95, swings = 2.1, start = .15} = {}) => {
  const u = Math.min(1, Math.max(0, t / time)), r = 1 - u, soft = x => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); };
  const air = soft(r / .3), wide = (.45 + .55 * r) * soft(r / .34), q = 2 * Math.PI * (start + swings * u), p = q + .22 * Math.sin(2 * q);   // lingers at the ends, hurries through the middle
  const swing = Math.sin(p), speed = Math.cos(p), late = Math.sin(p - .5);      // its body follows a little behind
  const after = Math.max(0, t - time), rock = after > 0 ? Math.exp(-after * 3.6) * Math.sin(after * 8) : 0;
  return {x: sway * wide * swing, y: -drop * r ** 1.12 - .34 * wide * swing * swing,               // each swing is a scoop: down through the middle, up at the ends
    turn: .62 * air - .60 * wide * late + rock * .05, bend: air * (.26 + .26 * speed * speed) + rock * .06, flick: air * (.34 * Math.sin(p - 1.1) + .05 * Math.sin(t * 15)) + rock * .10,
    roll: air * (.66 * speed), twist: air * .7 * Math.sin(p + .8), near: r};
};

// The icon: it drifts down onto its tile the first time you see it, then the canvas goes and the plain image stays.
if (!matchMedia('(prefers-reduced-motion:reduce)').matches) for (const icon of document.querySelectorAll('.icon')) {
  const img = icon.querySelector('.feather'); img.style.visibility = 'hidden';
  new IntersectionObserver((seen, io) => {
    if (!seen.some(e => e.isIntersecting)) return; io.disconnect();
    img.decode().catch(() => {}).then(() => {
      const c = document.createElement('canvas'), dpr = Math.min(3, devicePixelRatio || 1), T = 3.4, size = icon.offsetHeight * .66; let t = -.9, last = 0;   // once the page has risen into place
      c.className = 'air'; c.width = 300 * dpr; c.height = 330 * dpr; icon.append(c); const f = Feather(c, img, dpr);
      const step = now => {
        t += last ? Math.min(.05, (now - last) / 1000) : 0; last = now;
        if (t > T + 1.6) { img.style.visibility = ''; c.remove(); return; }
        const o = Feather.fall(Math.max(0, t), T, {drop: 2.9, swings: 1.85});
        f.draw({...o, x: 150 + o.x * size * 1.15, y: 260 + o.y * size, size: size * (1 + .45 * o.near), alpha: Math.min(1, Math.max(0, t * 2.5))}); requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }, {threshold: .6}).observe(icon);
}
