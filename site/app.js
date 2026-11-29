import { bars, stacked } from './sky-ui/charts.js';

const MPC = 'https://cgi.minorplanetcenter.net/cgi-bin/showobsorbs.cgi?Obj={}&obs=y';
const $ = (id) => document.getElementById(id);
const metres = (h) => Math.round((1329e3 / Math.sqrt(0.14)) * 10 ** (-h / 5));

const response = await fetch('../data/views.json');
if (!response.ok) throw new Error(`views.json answered ${response.status}`);
const { polled_at, tonight, days, outcomes } = await response.json();

$('waiting').textContent = tonight.length;
$('unseen').textContent = tonight.filter((r) => r.not_seen_days > 1).length;
$('lost').textContent = outcomes.all_time.lost;
$('last-poll').textContent = polled_at ? `${polled_at.slice(0, 16).replace('T', ' ')} UTC` : '—';

const tbody = $('tonight').tBodies[0];
for (const r of tonight) {
  const row = tbody.insertRow();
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
  { label: 'Unresolved', value: all.unresolved },
], { title: 'Outcomes since 6 Nov' });
