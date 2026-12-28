// Epura's page. The window near the top is a small working copy of the app: every screen shares one made-up disk.
// Everything is plain HTML that fades or slides, and nothing runs while the page is still.
{
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)], html = (el, s) => { el.innerHTML = s; return el; };
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches, clamp = (x, a, b) => Math.min(b, Math.max(a, x)), sum = a => a.reduce((x, y) => x + y, 0);
const icon = (n, c = '') => `<svg class="${c}" aria-hidden="true"><use href="#${n}"/></svg>`, box = `<i class="box">${icon('tick')}</i>`;
const gb = v => v < .0005 ? '0 GB' : v < .9995 ? Math.round(v * 1000) + ' MB' : (v >= 20 ? Math.round(v) : +v.toFixed(1)) + ' GB';
const count = (el, a, b, ms) => { if (calm || a === b) return el.textContent = b; const t0 = performance.now(), f = t => { const p = clamp((t - t0) / ms, 0, 1); el.textContent = Math.round(a + (b - a) * (1 - (1 - p) ** 3)); if (p < 1) requestAnimationFrame(f); }; requestAnimationFrame(f); };

// A file as you'd see it on a desktop: a page, a photo, a video or an installer
const paper = (k, i) => `<i class="file k${k} v${(i * 5 + (i >> 3)) % 4}" data-k="${k}">${k === 2 ? '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 4.5v11l9-5.5z" fill="#fff"/></svg>' : k === 3 ? '<svg viewBox="0 0 40 40" aria-hidden="true"><path d="M20 9v14M13.5 17l6.5 6.5 6.5-6.5M10 30h20" fill="none" stroke="#3a7bf6" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/></svg>' : ''}</i>`;
// ---------- The disk
const ALL = 494, disk = [
  ['App Data', 118, '#00a888', [['AI models', 45, [['Hugging Face', 16], ['LM Studio', 15.5], ['Ollama', 13.3]]], ['Caches', 27, [['Browser', 9], ['Music', 7], ['pip', 4]]], ['Application Support', 26, [['Editors', 12], ['Chat', 7]]], ['Containers', 11, [['Docker', 8]]]]],
  ['Developer', 104, '#e76624', [['Xcode', 41, [['Simulators', 16], ['DerivedData', 15], ['Device support', 6]]], ['Projects', 28, [['recipes', 9], ['photo-sorter', 7], ['weather-app', 5]]], ['Homebrew', 16, [['Cellar', 10]]], ['Toolchains', 11, [['Swift', 5], ['Rust', 4]]]]],
  ['Documents', 74, '#d28e05', [['Work', 33, [['Video edits', 17], ['Reports', 8]]], ['Archive', 23, [['2024', 12], ['2023', 7]]], ['Notes', 9, []]]],
  ['Media', 66, '#e24d8b', [['Photos Library', 47, [['Originals', 38]]], ['Music', 12, [['Albums', 9]]]]],
  ['Applications', 55, '#338ced', [['Games', 15, [['Levels', 9]]], ['Xcode', 14, []], ['Video editor', 9, []], ['Photo Studio', 6, []]]],
  ['Downloads', 30, '#0aac23', [['Videos', 11, []], ['Installers', 8, []], ['Archives', 5, []]]], ['macOS', 28, '#7c7c82', []]];
// What each screen has freed so far, and where on the disk that was
const freed = {clean: 0, models: 0, press: 0, projects: 0, venvs: 0, tools: 0, apps: 0, downloads: 0};
const from = {clean: [['App Data', 'Caches', .5], ['Developer', 'Xcode', .35], ['Developer', 'Projects', .15]], models: [['App Data', 'AI models', 1]], press: [['Applications', 0, 1]], projects: [['Developer', 'Projects', 1]], venvs: [['Developer', 'Projects', 1]], tools: [['Developer', 'Xcode', 1]], apps: [['Applications', 0, 1]], downloads: [['Downloads', 0, 1]]};
const room = () => ALL - sum(disk.map(d => d[1])) + sum(Object.values(freed));
const tree = () => { const less = (kind, name) => sum(Object.keys(from).flatMap(k => from[k].filter(f => f[0] === kind && f[1] === name).map(f => freed[k] * f[2])));
  return {name: 'Macintosh HD', size: ALL - room(), kids: disk.map(([name, size, color, kids]) => { const all = less(name, 0), part = (size - all) / size; let gone = all;
    const kids_ = kids.map(([n, s, more]) => { const cut = less(name, n), left = Math.max(s * .04, s * part - cut); gone += cut; return {name: n, size: left, color, kids: more.map(([m, z]) => ({name: m, size: z * left / s, color, kids: []}))}; });
    return {name, size: size - gone, color, kids: kids_}; })}; };

// ---------- Disk map: point at a slice to read it, click to go inside, click the middle to come back
const maps = [], shades = [1, .8, .64, .52, .43, .36];
const map = (wheel, list, trail) => {
  let path = [];
  const here = () => { let n = tree(); for (const p of path) n = n.kids.find(k => k.name === p) || n; return n; };
  const say = (a, b) => { const [x, y] = $$('text', wheel); x.textContent = a; y.textContent = b; };
  const go = p => { path = p; draw(true); };
  const draw = fresh => {
    const top = here(), whole = path.length ? top.size : ALL, out = [], put = (r, f) => `${(160 + r * Math.sin(f)).toFixed(2)} ${(160 - r * Math.cos(f)).toFixed(2)}`;
    const arc = (r0, r1, a, b, fill, o, n, size, to) => { b = Math.min(b, a + 6.2831); if (b - a < .008) return; const big = b - a > Math.PI ? 1 : 0; out.push(`<path d="M${put(r1, a)}A${r1} ${r1} 0 ${big} 1 ${put(r1, b)}L${put(r0, b)}A${r0} ${r0} 0 ${big} 0 ${put(r0, a)}Z" fill="${fill}" fill-opacity="${o}" data-n="${n}" data-g="${gb(size)}"${to ? ` data-to="${to}"` : ''}/>`); };
    const turn = Math.PI * 2 / whole; let f = 0;
    top.kids.forEach((k, i) => { const tone = path.length ? shades[i] || .3 : 1, w = k.size * turn, to = k.kids.length ? k.name : ''; arc(58, 98, f, f + w, k.color, tone, k.name, k.size, to); let q = f;
      for (const m of k.kids) { const e = q + m.size * turn; arc(98, 130, q, e, k.color, tone * .7, m.name, m.size, to); let z = q; for (const o of m.kids) { const x = z + o.size * turn; arc(130, 156, z, x, k.color, tone * .43, o.name, o.size, to); z = x; } q = e; } f += w; });
    if (f < Math.PI * 2 - .01) arc(58, 98, f, Math.PI * 2, '#fff', .09, path.length ? 'Everything else' : 'Free', path.length ? whole - sum(top.kids.map(k => k.size)) : room());
    html(wheel, `<svg viewBox="0 0 320 320" class="${fresh ? 'fresh' : ''}" role="img" aria-label="Map of ${top.name}">${out.join('')}<circle cx="160" cy="160" r="56" fill="transparent"${path.length ? ' data-up="1"' : ''}/><text x="160" y="161"></text><text x="160" y="177"></text></svg>`); say(gb(top.size), path.length ? 'Back' : 'in use');
    const most = Math.max(...top.kids.map(k => k.size));
    if (list) html(list, top.kids.map((k, i) => `<li><button type="button" data-to="${k.kids.length ? k.name : ''}"${k.kids.length ? '' : ' disabled'} style="--c:${k.color};--o:${path.length ? shades[i] || .3 : 1};--w:${k.size / most}"><span>${k.name}</span><b>${gb(k.size)}</b></button></li>`).join(''));
    if (trail) html(trail, ['Macintosh HD', ...path].map((n, i) => `<button type="button" data-i="${i}">${n}</button>`).join('')); };
  wheel.onpointerover = e => { const p = e.target.closest('path'); if (p) say(p.dataset.g, p.dataset.n); }; wheel.onpointerleave = () => say(gb(here().size), path.length ? 'Back' : 'in use');
  wheel.onclick = e => { if (e.target.dataset.up) go(path.slice(0, -1)); else if (e.target.dataset.to && path.length < 1) go([...path, e.target.dataset.to]); };
  if (list) list.onclick = e => { const b = e.target.closest('button'); if (b?.dataset.to && path.length < 1) go([b.dataset.to]); }; if (trail) trail.onclick = e => { const i = e.target.dataset.i; if (i !== undefined) go(path.slice(0, +i)); };
  maps.push(draw); };

// ---------- Screens
const app = (n, a, b, d) => `<svg class="ai" viewBox="0 0 48 48" aria-hidden="true"><defs><linearGradient id="${n}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect x="3" y="3" width="42" height="42" rx="10.5" fill="url(#${n})"/><g fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">${d}</g></svg>`;
const apps = [
  ['Photo Studio', 'Last used yesterday', app('ga', '#ffb45e', '#f0632f', '<circle cx="24" cy="24" r="9"/><circle cx="24" cy="24" r="2.5" fill="#fff" stroke="none"/>'), 3.1, 1.9, 1.4], ['Star Racer', 'Last used 8 months ago', app('gb', '#8a7bff', '#4a35d6', '<path d="M17 20v8M13 24h8"/><circle cx="32" cy="21" r="1.5" fill="#fff"/><circle cx="35" cy="27" r="1.5" fill="#fff"/>'), 4.6, .3, .2], ['Sketchpad', 'Last used 5 months ago', app('gc', '#6fe0b8', '#12967a', '<path d="M14 32c3-9 6-14 9-14s0 9 3 9 4-6 8-9"/>'), .9, .8, .4],
  ['Podcasts Pro', 'Last used a year ago', app('gd', '#f58ac0', '#c93480', '<path d="M15 21v6M21 16v16M27 19v10M33 22v4"/>'), .2, .6, .1], ['Old Video Tool', 'Removed, but its files stayed', app('ge', '#9aa0ac', '#5b606b', '<path d="M19 16l12 8-12 8z" fill="#fff"/>'), 0, 1.1, .7], ['Quick Notes', 'Last used today', app('gf', '#ffd968', '#e2a01c', '<path d="M15 18h18M15 24h18M15 30h11"/>'), .1, .3, .1]];
const things = {
  'Safe to remove': [['Caches', 'Apps make these again', [['Xcode DerivedData', 'Xcode builds it again', 8.4], ['Homebrew downloads', 'Homebrew downloads them again', 3.1], ['npm cache', 'npm re-downloads on next install', 2.3], ['Music app cache', 'The app makes it again', 1.9], ['pip download cache', 'Python re-downloads on next install', 1.6], ['Browser cache', 'The browser makes it again', 1.2], ['Cargo registry cache', 'Cargo re-downloads on next build', .98], ['Playwright browsers', 'Playwright downloads them again', .87], ['Go build cache', 'Go rebuilds it', .64]]],
    ['Duplicate files', 'One copy always stays', [['Holiday video.mov', '2 copies in Downloads', 1.3], ['Slides final.key', '3 copies in Documents', .6], ['Backup.zip', '2 copies in Downloads', .3]]], ['Project build files', 'Your next build makes them', [['weather-map', 'node_modules, untouched for 9 months', 2.8], ['course-notes', '.next, untouched for 6 months', 2.1], ['game-jam', 'target, untouched for a year', 1.3]]], ['Old tool versions', 'You can reinstall them', [['Python 3.9', 'You use 3.13', .6], ['Node 18', 'You use 24', .5], ['Rust 1.78', 'You use the newest', .3]]]],
  'Check first': [['App data', 'May hold things you made', [['Chat attachments', 'Files other people sent you', 3.4], ['Editor workspaces', 'Unsaved work may be here', 1.8]]], ['Left by removed apps', 'May hold saves or settings', [['Old Video Tool', 'Removed a year ago', 2.2], ['Star Racer beta', 'Removed 7 months ago', 1.5]]]]};
const meter = (a, b) => `<span class="meter mini"><i style="width:${b / a * 100}%"></i></span><span class="to">${gb(a)} to ${gb(b)}</span>`;
const squash = [['Apps', 7.2, 3.9], ['Rust toolchains', 3.4, 1.6], ['Homebrew packages', 2.9, 1.7], ['Command line tools', 1.8, .9], ['conda', 1.2, .9], ['uv’s Pythons', .9, .6], ['Editor extensions', .6, .4]];
const lists = { // screens that are a list with ticks and one button
  Compress: {key: 'press', title: '18 GB becomes 10 GB', note: 'Every file stays, and opens the same way.', verb: 'Compress', done: 'Compressed', bar: true, rows: squash.map(([a, b, c]) => ({name: a, size: b - c, extra: meter(b, c), minus: true, on: true}))},
  'Venvs & Packages': {key: 'venvs', title: 'Venvs and packages', note: 'From projects you’re done with.', verb: 'Move to Trash', done: 'In the Trash', back: true, rows: [['notes-cli', 'Python environment, untouched for a year', 2.4, 1], ['shop-admin', 'node_modules, untouched for 9 months', 1.8, 1], ['thesis', 'Python environment, untouched for 7 months', 1.6, 1], ['api-tests', 'node_modules, untouched for 4 months', .9, 1], ['blog', 'node_modules, changed last week', .5, 0]].map(([name, note, size, on]) => ({name, note, size, on: !!on}))},
  Projects: {key: 'projects', title: 'Projects', note: 'Only build files go. Your code stays where it is.', verb: 'Remove Build Files', done: 'Code only', back: true, rows: [['recipes', 'DerivedData, untouched for 5 months', 6.1, 1, 'All pushed'], ['photo-sorter', '.venv, untouched for a year', 3.4, 1, 'All pushed'], ['tiny-engine', 'target, untouched for 3 months', 2.2, 1, 'All pushed'], ['weather-app', 'node_modules, untouched for 7 months', 1.9, 1, 'All pushed'], ['epura-themes', 'build, changed today', .4, 0, '2 commits to push']].map(([name, note, size, on, git]) => ({name, note, size, on: !!on, extra: `<span class="to ${git[0] === 'A' ? '' : 'check'}">${git}</span>`}))},
  'Docker & Tools': {key: 'tools', title: 'Docker and tools', note: 'Old images, simulators and versions, one by one.', verb: 'Remove', done: 'Removed', rows: [['iOS 17 simulator', 'Not used for 6 months', 7.8, 1, 'Xcode'], ['Unused images', 'No container uses them', 5.1, 1, 'Docker'], ['Device support', 'Older iOS versions', 3.4, 1, 'Xcode'], ['Build cache', 'Docker makes it again', 1.9, 0, 'Docker'], ['conda packages', 'Downloaded archives', .7, 0, 'conda']].map(([name, note, size, on, tool]) => ({name, note, size, on: !!on, extra: `<span class="to">${tool}</span>`}))},
};
const rowOf = (r, i) => `<li data-i="${i}" role="checkbox" tabindex="0">${box}${r.icon || icon('folder', 'f')}<span>${r.name}${r.note ? `<em>${r.note}</em>` : ''}</span>${r.extra || ''}<b>${r.minus ? '−' : ''}${gb(r.size)}</b></li>`, float = '<div class="float"><span></span><button class="key" type="button"></button></div>';
const folders = [['PDFs', 'PDF files', 21], ['Images', 'JPG and PNG', 14], ['Documents', 'Word and text', 6], ['Archives', 'ZIP and RAR', 4], ['Code', 'Scripts', 3], ['Audio', 'MP3 and WAV', 2], ['Installers', 'DMG and PKG', 2], ['Spreadsheets', 'Excel and CSV', 2], ['Videos', 'MP4 and MOV', 1]];
const screens = {
  Overview: `<div class="title"><h4><span data-free></span> GB free</h4><p>Macintosh HD, ${ALL} GB</p></div><div class="disk" id="disk">${disk.map(([, g, c]) => `<i style="--g:${g};--c:${c}"></i>`).join('')}<i class="none"></i></div><ul class="legend">${disk.map(([n, , c]) => `<li style="--c:${c}">${n} <span data-kind="${n}"></span></li>`).join('')}</ul>
    <div class="two"><div class="card"><h5>Make Room</h5><ul class="ways-in">${[['Clean up', 'Caches, build files and extra copies', 'Clean Up', 'safe'], ['Compress apps and tools', 'Same files, less space', 'Compress', 'safe'], ['Clear used downloads', 'Extra copies and old installers', 'Downloads', 'safe'], ['AI models', 'One is stored three times', 'AI Models', 'check'], ['Venvs and packages', 'From projects you’re done with', 'Venvs & Packages', 'check'], ['Sort Downloads into folders', 'With a way back for every file', 'Downloads:sort', '']].map(([a, b, c, d]) => `<li><button type="button" data-go="${c}"><span>${a}<em>${b}</em></span><b class="${d}" data-way="${c}"></b>${icon('next')}</button></li>`).join('')}</ul></div>
    <div class="pile"><div class="card"><h5>Free Space</h5><svg class="graph" viewBox="0 0 300 150" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#3a7bf6" stop-opacity=".38"/><stop offset="1" stop-color="#3a7bf6" stop-opacity="0"/></linearGradient></defs><path class="area" d="M0 28C30 32 52 44 84 52S130 74 150 82L158 44C190 52 214 74 244 98S286 126 300 130V150H0Z"/><path d="M0 28C30 32 52 44 84 52S130 74 150 82L158 44C190 52 214 74 244 98S286 126 300 130"/></svg></div><div class="card"><h5>Changed Lately</h5><ul class="rows plain">${[['AI models', '+13 GB'], ['DerivedData', '+6.2 GB'], ['Downloads', '+1.9 GB']].map(([a, b]) => `<li><span>${a}</span><b class="rose">${b}</b></li>`).join('')}</ul></div></div></div>`,
  'Disk Map': `<div class="atlas"><div class="wheel"></div><ul class="parts"></ul></div><div class="trail"></div>`,
  'Clean Up': `<label class="make"><span>Make room for</span><input type="range" min="0" max="31" value="21" id="make"><b></b></label><div class="split"><div class="groups"></div><div><h5></h5><ul class="rows ticks"></ul></div></div>${float}`,
  Downloads: `<div class="modes" role="group"><button type="button" aria-pressed="true">${icon('folder')}<span>Sort Into Folders<em>55 files to sort</em></span></button><button type="button" aria-pressed="false">${icon('bin')}<span>Clear Out<em>Move files to the Trash</em></span></button></div>
    <div class="mode" id="tidy"><div class="card tidy"><div class="pileup" aria-hidden="true">${[0, 1, 2, 3, 1].map((k, i) => paper(k, i)).join('')}${icon('done')}</div><div class="title"><h4>55 files to sort</h4><p>Into 9 folders in Downloads. Nothing is deleted.</p></div><button class="key" type="button">Sort 55 Files</button><label><span>Keep it sorted for me<em>New downloads go to their folder by themselves</em></span><input type="checkbox" role="switch"></label></div><h5>Where things go</h5><ul class="folders">${folders.map(([a, b, c], i) => `<li class="card" style="--i:${i}"><span class="fold" aria-hidden="true"><i class="under"></i>${paper([0, 1, 0, 3, 0, 2, 3, 0, 2][i], i)}${paper([0, 1, 0, 3, 0, 2, 3, 0, 2][i], i + 1)}<i class="over"></i></span><span>${a}<em>${b}</em></span><b>+${c}</b></li>`).join('')}</ul></div><div class="mode" id="clear" hidden><ul class="rows card ticks"></ul>${float}</div>`,
  Apps: `<div class="shelf"><ul class="rows installed"></ul><aside></aside></div>`,
  'AI Models': `<div class="title withkey"><div><h4 id="mt"></h4><p id="ms"></p></div><button class="key" type="button" id="share"></button></div><div class="shops">${[['Ollama', 13.3, [['nomic-embed', .3]]], ['LM Studio', 15.5, [['qwen3-4b', 2.5]]], ['Hugging Face', 16.1, [['whisper-large', 3.1]]]].map(([a, , more], i) => `<div class="card"><h5>${a}<b data-shop="${i}"></b></h5><div class="chips"><p class="same">mistral-small-24b<em>${i ? '' : 'The copy that stays'}</em><b>13 GB</b></p>${more.map(([m, g]) => `<p>${m}<em>Only here</em><b>${gb(g)}</b></p>`).join('')}</div></div>`).join('')}</div>`,
  History: `<div class="title"><h4 id="saved"></h4><p>saved since 1 December</p></div><div class="weeks"></div><ul class="rows card log"></ul>`,
};
for (const n in lists) { const l = lists[n]; screens[n] = `<div class="title"><h4>${l.title}</h4><p>${l.note}</p></div>${l.bar ? '<div class="meter"><i style="width:55.5%"></i></div>' : ''}<ul class="rows card ticks"></ul>${float}`; }

// ---------- The window
const groups = [['', ['Overview', 'Disk Map']], ['Make Room', ['Clean Up', 'Downloads', 'Apps', 'Compress']], ['Developer', ['AI Models', 'Venvs & Packages', 'Projects', 'Docker & Tools']], ['', ['History']]], names = groups.flatMap(g => g[1]);
html($('#tabs'), groups.map(([t, l], g) => (t ? `<h6>${t}</h6>` : g ? '<h6 aria-hidden="true"></h6>' : '') + l.map(n => { const i = names.indexOf(n); return `<button type="button" role="tab" id="t${i}" aria-controls="p${i}">${icon('s' + i, 'si')}<span>${n}</span><b></b></button>`; }).join('')).join(''));
html($('#panes'), names.map((n, i) => `<div class="pane" role="tabpanel" id="p${i}" aria-labelledby="t${i}">${screens[n]}</div>`).join(''));
const tabs = $$('#tabs button'), panes = $$('.pane'), pane = n => panes[names.indexOf(n)]; let open_ = 0, touring = !calm, near = false;
const turn = i => { open_ = i; tabs.forEach((t, q) => { t.setAttribute('aria-selected', q === i); t.tabIndex = q === i ? 0 : -1; }); panes.forEach((p, q) => p.classList.toggle('on', q === i)); const t = tabs[i], r = $('#tabs'); if (r.scrollWidth > r.clientWidth + 2) r.scrollTo({left: t.offsetLeft - r.clientWidth / 2 + t.offsetWidth / 2, behavior: calm ? 'auto' : 'smooth'}); };
tabs.forEach((t, i) => { t.onclick = () => turn(i); t.onkeydown = e => { const d = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[e.key]; if (d) { e.preventDefault(); turn((i + d + tabs.length) % tabs.length); tabs[open_].focus(); } }; });
turn(0); for (const e of ['pointerdown', 'keydown']) $('#window').addEventListener(e, () => touring = false);
{ const tour = ['Overview', 'Disk Map', 'Clean Up', 'Downloads', 'Apps', 'AI Models'].map(n => names.indexOf(n)); let i = 0; setInterval(() => { if (touring && near && !document.hidden) turn(tour[i = (i + 1) % tour.length]); }, 4800); }
new IntersectionObserver(l => near = l[0].isIntersecting, {threshold: .3}).observe($('#window'));

// ---------- One disk, shared by every screen
const left = {'Clean Up': () => 30.8, Compress: () => 8 - freed.press, Downloads: () => 3.2 - freed.downloads, 'AI Models': () => 45 - freed.models, 'Venvs & Packages': () => 7.2 - freed.venvs, Projects: () => 14 - freed.projects, 'Docker & Tools': () => 18.9 - freed.tools}, log = [['Shared one AI model', 'Monday', 13], ['Moved 3 projects’ build files', '18 December', 9.4], ['Cleaned caches', '12 December', 21], ['Compressed apps and tools', '4 December', 6]].map(([title, when, size]) => ({title, when, size}));
let told = ALL - sum(disk.map(d => d[1]));
const refresh = () => {
  const r = room(), t = tree(); maps.forEach(m => m()); const bars = $('#disk').children; t.kids.forEach((k, i) => { bars[i].style.setProperty('--g', k.size); $(`[data-kind="${k.name}"]`).textContent = gb(k.size); }); bars[disk.length].style.setProperty('--g', r);
  names.forEach((n, i) => { const g = left[n]?.() || 0; tabs[i].lastChild.textContent = g > .01 && n !== 'Projects' ? gb(g) : ''; });
  for (const b of $$('[data-way]')) { const g = b.dataset.way === 'AI Models' ? 26 - freed.models : left[b.dataset.way]?.(); b.textContent = b.dataset.way === 'Downloads:sort' ? sorted ? 'Sorted' : '55 files' : g > .01 ? gb(g) : 'Done'; }
  for (const e of $$('[data-free]')) count(e, told, Math.round(r), 700); told = Math.round(r);
  const now_ = sum(log.filter(l => l.now).map(l => l.size)), weeks = [6, 21, 9.4, 13 + now_]; $('#saved').textContent = gb(sum(log.map(l => l.size)));
  html($('.weeks'), weeks.map((w, i) => `<i style="--h:${w / Math.max(...weeks)}"><b>${Math.round(w)}</b><span>${['1 Dec', '8 Dec', '15 Dec', 'This week'][i]}</span></i>`).join(''));
  html($('.log'), log.slice(0, 7).map((l, i) => `<li>${icon('done', 'f')}<span>${l.title}<em>${l.when}</em></span>${l.undo ? `<button type="button" class="soft" data-i="${i}">Put Back</button>` : ''}<b>${l.size ? gb(l.size) : ''}</b></li>`).join('')); };
$('.log').onclick = e => { const l = log[e.target.dataset.i]; if (l?.undo) l.undo(); };
const record = (title, size, undo) => { const l = {title, when: 'Just now', size, undo, now: true}; log.unshift(l); return l; }, forget = l => { const i = log.indexOf(l); if (i >= 0) log.splice(i, 1); };
const items = n => n + (n === 1 ? ' item' : ' items');
const press_ = (el, fn) => { el.addEventListener('click', e => { const li = e.target.closest('[data-i]'); if (li) fn(+li.dataset.i); }); el.addEventListener('keydown', e => { if (e.key === ' ' || e.key === 'Enter') { const li = e.target.closest('li[data-i]'); if (li) { e.preventDefault(); fn(+li.dataset.i); } } }); };

// A list with ticks and one button. What's done stays in the list, greyed, until you start over.
const tickList = (root, l) => {
  const ul = $('.ticks', root), [note, button] = $('.float', root).children, first = l.rows.map(r => r.on); let entry = null; html(ul, l.rows.map(rowOf).join(''));
  const show = () => { const on = l.rows.filter(r => r.on && !r.gone), v = sum(on.map(r => r.size)); [...ul.children].forEach((li, i) => { const r = l.rows[i]; li.classList.toggle('on', !!r.on && !r.gone); li.classList.toggle('gone', !!r.gone); li.setAttribute('aria-checked', !!r.on && !r.gone); li.lastChild.textContent = r.gone ? l.done : (r.minus ? '−' : '') + gb(r.size); });
    html(note, entry ? `<b>${gb(entry.size)}</b> ${l.key === 'press' ? 'saved' : 'freed'}` : on.length ? `${items(on.length)}, <b>${gb(v)}</b>` : 'Nothing ticked'); button.textContent = entry ? 'Start Over' : l.verb; button.disabled = !entry && !on.length; };
  const again = () => { l.rows.forEach((r, i) => { r.gone = false; r.on = first[i]; }); forget(entry); entry = null; freed[l.key] = 0; show(); refresh(); };
  press_(ul, i => { if (entry) return; l.rows[i].on = !l.rows[i].on; show(); });
  button.onclick = () => { if (entry) return again(); const on = l.rows.filter(r => r.on), v = sum(on.map(r => r.size)); on.forEach(r => r.gone = true); freed[l.key] = v; entry = record(l.said || {press: 'Compressed apps and tools', venvs: 'Moved packages to the Trash', projects: 'Removed build files', tools: 'Removed old tools', downloads: 'Cleared out Downloads'}[l.key], v, l.back ? again : null); show(); refresh(); };
  show(); };
for (const n in lists) tickList(pane(n), lists[n]);
tickList($('#clear'), {key: 'downloads', verb: 'Move to Trash', done: 'In the Trash', back: true, rows: [['Extra copies', 'The same file, downloaded again', 1.1, 1], ['Used installers', 'The apps are already installed', 1.6, 1], ['Not opened in 3 months', '14 files', .5, 1]].map(([name, note, size, on]) => ({name, note, size, on: !!on}))});

// Clean Up: the slider ticks the easiest things first, and every tick can be changed
{ const root = pane('Clean Up'), make = $('#make'), said = $('.make b', root), side = $('.groups', root), ul = $('.ticks', root), head = $('h5', root), [note, button] = $('.float', root).children;
  const all = Object.entries(things).flatMap(([kind, gs]) => gs.map(([name, hint, rows]) => ({kind, name, hint, rows: rows.map(([name, note, size]) => ({name, note, size, on: false}))}))), safe = all.filter(g => g.kind === 'Safe to remove').flatMap(g => g.rows); let at = 0, entry = null;
  html(side, all.map((g, i) => `${i === 0 || all[i - 1].kind !== g.kind ? `<h5 class="${i ? 'check' : 'safe'}">${g.kind}</h5>` : ''}<div data-g="${i}"><button type="button" class="tickall" aria-label="Tick ${g.name}">${box}</button><button type="button" class="pickg"><span>${g.name}<em>${g.hint}</em></span><b>${gb(sum(g.rows.map(r => r.size)))}</b></button></div>`).join('') + '<h5>Not touched</h5><div class="kept"><span>Left alone<em>In use, synced or protected</em></span><b>38 GB</b></div>');
  const fill = v => { let s = 0; for (const r of safe) { r.on = s < v - .3; s += r.size; } };
  const show = () => { said.textContent = make.value + ' GB'; make.style.setProperty('--v', make.value / 31); const g = all[at], on = all.flatMap(x => x.rows).filter(r => r.on && !r.gone); head.textContent = g.name;
    $$('[data-g]', side).forEach((d, i) => { const n = all[i].rows.filter(r => r.on && !r.gone).length; d.classList.toggle('now', i === at); d.classList.toggle('on', n === all[i].rows.length); d.classList.toggle('some', n > 0 && n < all[i].rows.length); });
    html(ul, g.rows.map(rowOf).join('')); [...ul.children].forEach((li, i) => { const r = g.rows[i]; li.classList.toggle('on', r.on && !r.gone); li.classList.toggle('gone', !!r.gone); li.setAttribute('aria-checked', r.on && !r.gone); if (r.gone) li.lastChild.textContent = 'Removed'; });
    html(note, entry ? `<b>${gb(entry.size)}</b> freed` : on.length ? `${items(on.length)}, <b>${gb(sum(on.map(r => r.size)))}</b>` : 'Nothing ticked'); button.textContent = entry ? 'Start Over' : 'Clean Up'; button.disabled = !entry && !on.length; make.disabled = !!entry; };
  make.oninput = () => { fill(+make.value); show(); }; press_(ul, i => { if (entry) return; const r = all[at].rows[i]; r.on = !r.on; show(); $(`[data-i="${i}"]`, ul)?.focus({preventScroll: true}); });
  side.onclick = e => { const d = e.target.closest('[data-g]'); if (!d) return; const g = all[+d.dataset.g]; at = +d.dataset.g; if (e.target.closest('.tickall') && !entry) { const on = !g.rows.every(r => r.on); g.rows.forEach(r => r.on = on); } show(); };
  button.onclick = () => { if (entry) { all.forEach(g => g.rows.forEach(r => { r.gone = r.on = false; })); forget(entry); entry = null; freed.clean = 0; fill(+make.value); } else { const on = all.flatMap(g => g.rows).filter(r => r.on), v = sum(on.map(r => r.size)); on.forEach(r => r.gone = true); freed.clean = v; entry = record('Cleaned up ' + items(on.length), v); } show(); refresh(); };
  left['Clean Up'] = () => sum(safe.filter(r => !r.gone).map(r => r.size)); fill(21); show(); }

// Downloads: sort them all, or clear some out
let sorted = false; { const root = pane('Downloads'), [a, b] = $$('.modes button', root), tidy = $('#tidy'), button = $('.key', tidy); let entry = null;
  const mode = n => { a.setAttribute('aria-pressed', !n); b.setAttribute('aria-pressed', !!n); tidy.hidden = !!n; $('#clear').hidden = !n; }; a.onclick = () => mode(0); b.onclick = () => mode(1); root.mode = mode;
  const set = on => { sorted = on; tidy.classList.toggle('done', on); $('h4', tidy).textContent = on ? '55 files sorted' : '55 files to sort'; $('.title p', tidy).textContent = on ? 'Every one can go back where it was.' : 'Into 9 folders in Downloads. Nothing is deleted.'; $('em', a).textContent = on ? 'All sorted' : '55 files to sort'; button.textContent = on ? 'Undo' : 'Sort 55 Files'; $$('.folders b', tidy).forEach((e, i) => e.textContent = on ? folders[i][2] : '+' + folders[i][2]); if (on) entry = record('Sorted 55 downloads', 0, () => set(false)); else if (entry) { forget(entry); entry = null; } refresh(); };
  button.onclick = () => set(!sorted); }

// Apps: what each one keeps, and a way to remove all of it
{ const root = pane('Apps'), ul = $('.installed', root), aside = $('aside', root), most = Math.max(...apps.map(a => a[3] + a[4] + a[5])), state = apps.map(a => ({on: [a[3] > 0, true, false], gone: null})); let at = 1;
  const parts = i => [['The app', 'In Applications', apps[i][3]], ['Caches', 'Made again when it needs them', apps[i][4]], ['Settings and saves', 'You can’t download these again', apps[i][5]]].map((p, q) => ({name: p[0], note: p[1], size: p[2], q})).filter(p => p.size > 0);
  const show = () => { html(ul, apps.map((a, i) => { const s = state[i], g = parts(i); return `<li data-i="${i}" tabindex="0" class="${i === at ? 'now' : ''} ${s.gone ? 'gone' : ''}">${a[2]}<span>${a[0]}<em class="${/months|year|Removed/.test(a[1]) ? 'check' : ''}">${s.gone ? 'In the Trash' : a[1]}</em></span><span class="mix">${g.map(p => `<i style="--g:${p.size / most};--c:${['#338ced', '#d28e05', '#00a888'][p.q]}"></i>`).join('')}</span><b>${gb(sum(g.map(p => p.size)))}</b></li>`; }).join(''));
    const a = apps[at], s = state[at], v = sum(parts(at).filter(p => s.on[p.q]).map(p => p.size)); html(aside, `${a[2]}<h5>${a[0]}</h5><p>${a[1]}</p><ul>${parts(at).map(p => `<li data-q="${p.q}" role="checkbox" tabindex="0" aria-checked="${s.on[p.q]}" class="${s.on[p.q] ? 'on' : ''}">${box}<span>${p.name}<em>${p.note}</em></span><b>${gb(p.size)}</b></li>`).join('')}</ul><button class="key" type="button"${v || s.gone ? '' : ' disabled'}>${s.gone ? 'Put Back' : (s.on[0] ? 'Remove ' : 'Clear ') + gb(v)}</button>`); aside.classList.toggle('gone', !!s.gone); };
  press_(ul, i => { at = i; show(); });
  const act = () => { const s = state[at], me = at; if (s.gone) { freed.apps -= s.gone.size; forget(s.gone); s.gone = null; } else { const v = sum(parts(at).filter(p => s.on[p.q]).map(p => p.size)); freed.apps += v; s.gone = record('Removed ' + apps[at][0], v, () => { freed.apps -= v; forget(s.gone); s.gone = null; show(); refresh(); }); } show(); refresh(); };
  const flip = e => { const li = e.target.closest('[data-q]'); if (li && !state[at].gone) { const q = +li.dataset.q; state[at].on[q] = !state[at].on[q]; show(); $(`[data-q="${q}"]`, aside)?.focus({preventScroll: true}); } };
  aside.onclick = e => e.target.closest('.key') ? act() : flip(e); aside.onkeydown = e => { if (e.target.dataset.q && (e.key === ' ' || e.key === 'Enter')) { e.preventDefault(); flip(e); } }; show(); }

// AI models: one file, three apps
{ const own = [.3, 2.5, 3.1]; let entry = null; const show = () => { const on = !!entry; $('#mt').textContent = on ? '19 GB of AI models' : '45 GB of AI models'; $('#ms').textContent = on ? 'All three apps use the same file now.' : 'One of them is stored three times.'; $('#share').textContent = on ? 'Start Over' : 'Share One Copy'; $$('[data-shop]').forEach((e, i) => e.textContent = gb(own[i] + (on && i ? 0 : 13))); $$('.same').forEach((e, i) => { if (!i) return; e.classList.toggle('shared', on); $('em', e).textContent = on ? 'Shared with Ollama' : 'An extra copy'; $('b', e).textContent = on ? '0 GB' : '13 GB'; }); };
  $('#share').onclick = () => { if (entry) { forget(entry); entry = null; freed.models = 0; } else { freed.models = 26; entry = record('Shared one AI model', 26); } show(); refresh(); }; show(); }
map($('.wheel', pane('Disk Map')), $('.parts', pane('Disk Map')), $('.trail', pane('Disk Map'))); map($('#wheel'), $('#parts'));
for (const b of $$('[data-go]')) b.onclick = () => { const [n, m] = b.dataset.go.split(':'); if (n === 'Downloads') pane(n).mode(m ? 0 : 1); turn(names.indexOf(n)); };
refresh();

// ---------- A target: the ruler is a real scroller, so it moves exactly as your Mac scrolls
const STEP = 26, MOST = 31, ruler = $('#ruler'), pot = [['Caches', 21], ['Duplicate files', 2.2], ['Old build files', 6.2], ['Old tool versions', 1.4]];
html($('#ruled'), Array.from({length: MOST + 1}, (_, i) => `<i class="${i % 5 ? '' : 'five'}">${i % 5 ? '' : i}</i>`).join(''));
html($('#fills'), pot.map(([a, c]) => `<li>${box}<span>${a}</span><b>${gb(c)}</b></li>`).join('')); const fills = [...$('#fills').children]; let shown = -1, held = false;
const read = () => { const v = clamp(Math.round(ruler.scrollLeft / STEP), 0, MOST); if (v === shown) return; shown = v; $('#amount').textContent = v; ruler.setAttribute('aria-valuenow', v); let s = 0; pot.forEach(([, c], i) => { const part = clamp((v - s) / c, 0, 1); s += c; fills[i].classList.toggle('on', part > .01); fills[i].style.setProperty('--f', part); }); };
ruler.addEventListener('scroll', read, {passive: true}); read();
const glide = (to, ms) => { ruler.style.scrollSnapType = 'none'; const a = ruler.scrollLeft, t0 = performance.now(), step = t => { if (held) return; const p = clamp((t - t0) / ms, 0, 1), e = p < .5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2; ruler.scrollLeft = a + (to * STEP - a) * e; if (p < 1) requestAnimationFrame(step); else ruler.style.scrollSnapType = ''; }; requestAnimationFrame(step); };
const hold = () => { held = true; ruler.style.scrollSnapType = ''; }; for (const e of ['wheel', 'touchstart', 'keydown']) ruler.addEventListener(e, hold, {passive: true});
ruler.addEventListener('keydown', e => { const d = {ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1}[e.key]; if (d) { e.preventDefault(); ruler.scrollLeft = (shown + d) * STEP; } });
{ let x = null, s = 0; ruler.addEventListener('pointerdown', e => { if (e.pointerType !== 'mouse') return; hold(); x = e.clientX; s = ruler.scrollLeft; ruler.style.scrollSnapType = 'none'; ruler.setPointerCapture(e.pointerId); }); ruler.addEventListener('pointermove', e => { if (x !== null) ruler.scrollLeft = s - e.clientX + x; });
  for (const n of ['pointerup', 'pointercancel']) ruler.addEventListener(n, () => { if (x === null) return; x = null; ruler.scrollTo({left: shown * STEP, behavior: 'smooth'}); setTimeout(() => ruler.style.scrollSnapType = '', 400); }); }

// ---------- Files into folders: 24 loose files drop into four folders, and stay there, sticking out of the top
const desk = $('#desk'), sort = $('#sort'), part = $('.files'); let touched = false, inView = false;
html(desk, ['Documents', 'Pictures', 'Videos', 'Installers'].map((n, i) => `<i class="under" data-f="${i}"></i><i class="over" data-f="${i}"></i><span class="named" data-f="${i}">${n}<small>6 files</small></span>`).join('') + Array.from({length: 24}, (_, i) => paper((i * 7 + (i >> 2)) % 4, i)).join(''));
const files = $$('.file', desk).map((el, i) => ({el, kind: +el.dataset.k, i, at: ''})), folds = $$('[data-f]', desk); for (const k of [0, 1, 2, 3]) files.filter(f => f.kind === k).forEach((f, n) => f.n = n);
const lay = move => { const W = desk.clientWidth, H = desk.clientHeight, done = part.classList.contains('sorted'), s = clamp(W / 470, .7, 1.05), fw = Math.min(W * .37, (H / 2 - 74) / .76), fh = fw * .76, spot = k => [W * (k % 2 ? .755 : .245) - fw / 2, (k > 1 ? H / 2 : 0) + 30];
  for (const e of folds) { const [x, y] = spot(+e.dataset.f); e.style.cssText = `--w:${fw}px;--h:${fh}px;left:${x}px;top:${y}px;--d:${e.dataset.f * .06}s`; }
  for (const f of files) { const w = f.el.offsetWidth, h = f.el.offsetHeight, [x, y] = spot(f.kind), put = (cx, cy, r, z) => `translate(${(cx - w / 2).toFixed(1)}px,${(cy - h / 2).toFixed(1)}px) rotate(${r}deg) scale(${z.toFixed(3)})`, small = fw / 200, c = f.i % 6, l = Math.floor(f.i / 6);
    const show = f.n < 3, tx = x + fw * (show ? [.27, .73, .5][f.n] : .5), ty = y + (show ? [.23, .25, .16][f.n] * fh : fh * .55), tilt = show ? [-9, 8, -1][f.n] : 0;
    const to = done ? put(tx, ty, tilt, small) : put(W * .085 + c * W * .166 + Math.sin(f.i * 12.9) * W * .022, H * .13 + l * H * .245 + Math.cos(f.i * 7.3) * H * .026, (Math.sin(f.i * 5.1) * 10).toFixed(1), s);
    if (move && !calm) { const old = getComputedStyle(f.el).transform, over = put(tx, y - 6, tilt * .5, small * 1.08); f.go?.cancel();
      f.go = f.el.animate(done ? [{transform: old, zIndex: 5, easing: 'cubic-bezier(.45,0,.2,1)'}, {transform: over, zIndex: 5, offset: .66, easing: 'cubic-bezier(.5,0,.6,1)'}, {transform: over, zIndex: 2, offset: .661, easing: 'cubic-bezier(.3,0,.2,1.15)'}, {transform: to, zIndex: 2}] : [{transform: old, zIndex: 2, easing: 'cubic-bezier(.3,0,.5,1)'}, {transform: over, zIndex: 2, offset: .3}, {transform: over, zIndex: 5, offset: .301, easing: 'cubic-bezier(.3,0,.1,1)'}, {transform: to, zIndex: 5}], {duration: done ? 1050 : 950, delay: (done ? 180 + (5 - f.n) * 95 + f.kind * 45 : (f.n * 55 + f.kind * 25)), fill: 'backwards'}); }
    f.el.style.transform = to; f.el.style.zIndex = done ? 2 : 3; } };
const file = on => { part.classList.toggle('sorted', on); sort.setAttribute('aria-label', on ? 'Undo' : 'Sort 24 Files'); lay(true); }; lay(); sort.onclick = () => { touched = true; file(!part.classList.contains('sorted')); }; new ResizeObserver(() => lay()).observe(desk);

// ---------- Small drawings
html($('#bulk'), [['weather-app', 'node_modules', 1.9, '#0aac23'], ['photo-sorter', '.venv', 3.4, '#338ced'], ['tiny-engine', 'target', 2.2, '#e76624'], ['recipes', 'DerivedData', 6.1, '#8b6cf0']].map(([a, b, c, d], i) => `<li><div>${a}<b>${b}, ${gb(c)}</b></div><span class="track"><i class="was" style="--all:${c / 6.1 * 100}%;--c:${d}"></i><i class="junk" style="--all:${c / 6.1 * 100}%;--c:${d};--i:${i}"></i><i class="code" style="--code:${2 + i % 3}%"></i></span></li>`).join(''));
html($('#press'), squash.slice(0, 4).map(([a, b, c], i) => `<li><div>${a}<b>${gb(b)} to ${gb(c)}</b></div><span class="track"><i class="full" style="--all:${b / 7.2 * 100}%"></i><i class="now" style="--all:${b / 7.2 * 100}%;--to:${c / b};--i:${i}"></i></span></li>`).join(''));
html($('#left'), `<li class="whose">${apps[1][2]}<span>${apps[1][0]}<em>${apps[1][1]}</em></span></li>` + [['The app', '4.6 GB'], ['Caches', '300 MB'], ['Settings and saves', '200 MB']].map(([a, b], i) => `<li style="--i:${i}" class="on">${box}${a}<b>${b}</b></li>`).join(''));
html($('#switches'), [['Keep 20 GB free', 'Clears caches that rebuild themselves'], ['Sort new downloads', 'An hour after they arrive'], ['Empty its Trash items after 30 days', 'Only what Epura put there'], ['Tell me what deleted apps leave', 'With one click to clear it']].map(([a, b]) => `<li><label><span>${a}<em>${b}</em></span><input type="checkbox" role="switch"></label></li>`).join(''));
for (const li of $$('.locks li')) li.insertAdjacentHTML('afterbegin', icon('lock'));

// ---------- As you go down
document.documentElement.classList.add('live');
const rise = new IntersectionObserver(l => { for (const e of l) if (e.isIntersecting) { e.target.classList.add('in'); rise.unobserve(e.target); } }, {rootMargin: '0px 0px -10% 0px'});
for (const e of $$('.facts,.where>*,.close>h2,.cell,.install>h2,.ask>*,.end>:not(.band)')) rise.observe(e);
const once = (el, fn, at = .45) => new IntersectionObserver((l, o) => { if (l.some(e => e.isIntersecting)) { o.disconnect(); fn(); } }, {threshold: at}).observe(el);
once($('.dial'), () => { calm ? ruler.scrollLeft = 22 * STEP : setTimeout(() => glide(22, 2200), 500); }, .7);
new IntersectionObserver(l => inView = l[0].isIntersecting, {threshold: .7}).observe(desk);
once(desk, () => { setTimeout(() => { if (!touched) file(true); }, 1300); if (!calm) setInterval(() => { if (!touched && inView && !document.hidden) file(!part.classList.contains('sorted')); }, 6400); }, .7);
once($('.trio'), () => { $('.models').classList.add('on'); setTimeout(() => count($('#models'), 0, 26, 900), calm ? 0 : 1300); }, .8);
for (const p of $$('.squash,.old,.goner')) once(p, () => p.classList.add('on'), .6);
if (location.protocol === 'https:') $('#line').textContent = `curl -fsSL ${new URL('install.sh', location.href).href} | sh`;   // whatever address the site is at
const copy = $('#copy'); copy.onclick = async () => { await navigator.clipboard.writeText($('#line').textContent); copy.textContent = 'Copied'; setTimeout(() => copy.textContent = 'Copy', 1600); };
}
