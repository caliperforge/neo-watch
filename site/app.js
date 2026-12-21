import { bars, stacked } from './sky-ui/charts.js';

const MPC = 'https://cgi.minorplanetcenter.net/cgi-bin/showobsorbs.cgi?Obj={}&obs=y';
const $ = (id) => document.getElementById(id);
const metres = (h) => Math.round((1329e3 / Math.sqrt(0.14)) * 10 ** (-h / 5));

const response = await fetch('data/views.json');
if (!response.ok) throw new Error(`views.json answered ${response.status}`);
const { generated_at, polled_at, tonight, days, outcomes } = await response.json();

$('waiting').textContent = tonight.length;
$('unseen').textContent = tonight.filter((r) => r.not_seen_days > 1).length;
$('lost').textContent = outcomes.all_time.lost;
$('last-poll').textContent = polled_at ? `${polled_at.slice(0, 16).replace('T', ' ')} UTC` : '—';

const HOUR = 36e5;
const DAY = 24 * HOUR;
const LAT = 14.63;
const LON = -90.51;
const W = 720;
const H = 360;
const SIZES = [[10, 'a bus'], [30, 'a house'], [100, 'a jumbo jet'], [300, 'a football pitch'], [Infinity, 'a stadium']];
const NS = 'http://www.w3.org/2000/svg';
const sin = (a) => Math.sin((a * Math.PI) / 180);
const cos = (a) => Math.cos((a * Math.PI) / 180);
const asin = (x) => (Math.asin(x) * 180) / Math.PI;
const atan2 = (y, x) => (Math.atan2(y, x) * 180) / Math.PI;
const signed = (v, digits = 0) => `${v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}`;

const altitude = (ra, dec, t) => {
  const lst = 280.46061837 + 360.98564736629 * (t / 864e5 - 10957.5) + LON;
  return asin(sin(LAT) * sin(dec) + cos(LAT) * cos(dec) * cos(lst - ra));
};
const galactic = (ra, dec) => asin(sin(dec) * sin(27.12825) + cos(dec) * cos(27.12825) * cos(ra - 192.85948));
const hammer = (ra, dec) => {
  const half = -(((ra + 180) % 360) - 180) / 2;
  const k = Math.sqrt(1 + cos(dec) * cos(half));
  return [W / 2 + ((W / 2) * cos(dec) * sin(half)) / k, H / 2 - ((H / 2) * sin(dec)) / k];
};
const svgEl = (name, attrs) => {
  const el = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
};

const night = Math.ceil((Date.parse(generated_at) - 11 * HOUR) / DAY) * DAY;
const sky = $('sky');
const svg = sky.querySelector('svg');
const ctx = sky.querySelector('canvas').getContext('2d');
const image = ctx.createImageData(W, H);
const cells = [];
for (let py = 0; py < H; py++) {
  for (let px = 0; px < W; px++) {
    const x = ((px + 0.5 - W / 2) * 2 * Math.SQRT2) / (W / 2);
    const y = ((H / 2 - py - 0.5) * Math.SQRT2) / (H / 2);
    if (x * x / 8 + y * y / 2 > 1) continue;
    const z = Math.sqrt(1 - x * x / 16 - y * y / 4);
    const ra = -2 * atan2(z * x, 2 * (2 * z * z - 1));
    const dec = asin(z * y);
    cells.push({ i: 4 * (py * W + px), ra, dec, band: Math.exp(-((galactic(ra, dec) / 12) ** 2)) });
  }
}

let ecliptic = '';
let lastX;
for (let lambda = 0; lambda <= 360; lambda += 2) {
  const [x, y] = hammer(atan2(sin(lambda) * cos(23.4393), cos(lambda)), asin(sin(23.4393) * sin(lambda)));
  ecliptic += `${lastX === undefined || Math.abs(x - lastX) > W / 2 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
  lastX = x;
}
svg.append(svgEl('path', { class: 'ecliptic', d: ecliptic }));

const card = $('card');
const hour = $('hour');
const at = () => night + hour.valueAsNumber * HOUR;
const dots = new Map();
let pinned = null;
let shown = null;

const line = (text) => Object.assign(document.createElement('p'), { textContent: text });
const show = (r) => {
  shown = r;
  card.hidden = !r;
  if (!r) return;
  const alt = altitude(r.ra, r.dec, at());
  const m = metres(r.h);
  const minutes = Math.round(r.ra * 4);
  const score = line(`Score ${r.score} `);
  score.append(Object.assign(document.createElement('meter'), { min: 0, max: 100, value: r.score }));
  card.replaceChildren(
    line(r.id),
    line(`${alt < 0 ? 'Below horizon' : 'Up'} · ${signed(Math.round(alt))}°`),
    line(`${m} m · about ${SIZES.find(([max]) => m <= max)[1]}`),
    line(`V ${r.mag}`),
    score,
    line(`${r.n_obs} obs over ${r.arc_days} d`),
    line(`Last seen ${r.not_seen_days} d ago`),
    line(`${Math.floor(minutes / 60) % 24}h ${String(minutes % 60).padStart(2, '0')}m · ${signed(r.dec, 1)}°`),
  );
  if (pinned === r.id) {
    const link = document.createElement('a');
    link.href = MPC.replace('{}', encodeURIComponent(r.id));
    link.textContent = 'MPC';
    card.append(link);
  }
  const box = sky.getBoundingClientRect();
  const dot = dots.get(r.id).getBoundingClientRect();
  card.style.left = `${Math.max(0, Math.min(dot.right - box.left, box.width - card.offsetWidth))}px`;
  card.style.top = `${dot.bottom - box.top}px`;
};
const pin = (r) => {
  pinned = pinned === r.id ? null : r.id;
  show(r);
};

for (const r of tonight) {
  const [x, y] = hammer(r.ra, r.dec);
  const size = Math.max(3, 3 + Math.log2(metres(r.h) / 5));
  const glow = Math.min(1, Math.max(0.15, (23 - r.mag) / 5));
  const dot = svgEl('g', { class: 'dot', 'data-id': r.id, tabindex: 0, 'aria-label': r.id, transform: `translate(${x.toFixed(1)},${y.toFixed(1)})` });
  dot.append(svgEl('circle', { class: 'glow', r: 3 * size, opacity: 0.4 * glow }), svgEl('circle', { class: 'core', r: size, opacity: 0.5 + glow / 2 }));
  if (r.not_seen_days > 1) dot.append(svgEl('circle', { class: 'ring', r: size + 2 }));
  for (const type of ['mouseenter', 'focus']) dot.addEventListener(type, () => pinned || show(r));
  for (const type of ['mouseleave', 'blur']) dot.addEventListener(type, () => pinned || show(null));
  dot.addEventListener('click', () => pin(r));
  dot.addEventListener('keydown', (e) => e.key === 'Enter' && pin(r));
  svg.append(dot);
  dots.set(r.id, dot);
}

const redraw = () => {
  const t = at();
  $('hour-label').textContent = `${String((18 + hour.valueAsNumber) % 24).padStart(2, '0')}:00 GT`;
  for (const c of cells) {
    const f = altitude(c.ra, c.dec, t) < 0 ? 0.35 : 1;
    image.data.set([(14 + 60 * c.band) * f, (22 + 64 * c.band) * f, (44 + 80 * c.band) * f, 255], c.i);
  }
  ctx.putImageData(image, 0, 0);
  for (const r of tonight) dots.get(r.id).classList.toggle('below', altitude(r.ra, r.dec, t) < 0);
  if (shown) show(shown);
};
hour.addEventListener('input', redraw);
redraw();

const tbody = $('tonight').tBodies[0];
for (const r of tonight) {
  const row = tbody.insertRow();
  row.dataset.id = r.id;
  row.addEventListener('mouseenter', () => dots.get(row.dataset.id).classList.add('hl'));
  row.addEventListener('mouseleave', () => dots.get(row.dataset.id).classList.remove('hl'));
  const link = document.createElement('a');
  link.href = MPC.replace('{}', encodeURIComponent(r.id));
  link.textContent = r.id;
  row.insertCell().append(link);
  for (const cell of [r.score, `${metres(r.h)} m`, r.mag, r.n_obs, `${r.arc_days} d`, `${r.not_seen_days} d`]) {
    row.insertCell().textContent = cell;
  }
}

stacked($('per-day'), days.map((d) => ({ label: d.day, values: { appeared: d.appeared, vanished: d.vanished } })), { title: 'Per day' });

const all = outcomes.all_time;
bars($('outcomes'), [
  { label: 'Confirmed NEO', value: all.confirmed_neo },
  { label: 'Not NEO', value: all.not_neo },
  { label: 'Lost', value: all.lost },
  { label: 'Retracted', value: all.retracted },
  { label: 'Not a minor planet', value: all.not_minor_planet },
  { label: 'Artificial', value: all.artificial },
  { label: 'Unresolved', value: all.unresolved },
], { title: 'Outcomes since 6 Nov' });
