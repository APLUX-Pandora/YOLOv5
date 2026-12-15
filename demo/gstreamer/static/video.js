'use strict';
const $ = id => document.getElementById(id);
const MAX = 16, HISTORY = 60;
let info = null, slots = [], running = false, stats = null, last = null, timer = null, still = [];
let history = {cpu: [], mem: []};
let startedAt = 0, hideTimer = null, updatingInterval = false;
// slot: {type: '' | 'sample' | 'upload' | 'url', value, label, busy, model: 'name|precision', or '' for no detection}

function setStatus(text, error = false) { $('status').textContent = text; $('status').classList.toggle('error', error); }
function filled() { return slots.filter(s => s.type && s.value && !s.busy); }
const gb = bytes => (bytes / 1024 ** 3).toFixed(1);

function rtspUrl(mount) { return `rtsp://${location.hostname}:${info?.rtsp_port || 8554}/${mount}`; }

// ---- models ---
const modelKey = (name, precision) => `${name}|${precision}`;
function splitKey(key) { const i = key.lastIndexOf('|'); return {model: key.slice(0, Math.max(i, 0)), precision: key.slice(i + 1)}; }
const modelText = (name, precision) => `${name.replace(/^yolov5/, 'YOLOv5')} · ${precision}`;
function modelOptions() {
  return [...(info?.models || []).flatMap(m => m.precisions.map(p => [modelKey(m.name, p), modelText(m.name, p)])), ['', 'No detection']];
}
function fillOptions(select, options, value) {
  select.replaceChildren(...options.map(([v, text]) => new Option(text, v)));
  select.value = value;
}
const defaultModel = () => info?.default ? modelKey(info.default.model, info.default.precision) : '';
const emptySlot = () => ({type: '', value: '', label: '', model: defaultModel()});

function showAllModels() {
  const used = slots.filter(s => s.type), keys = new Set((used.length ? used : slots).map(s => s.model));
  const mixed = keys.size > 1;
  fillOptions($('all-models'), mixed ? [['mixed', 'Mixed'], ...modelOptions()] : modelOptions(), mixed ? 'mixed' : [...keys][0] ?? '');
  $('all-models').disabled = running || !info?.available;
}

function showLoading(inputs) {
  const names = [...new Set(inputs.filter(i => i.model).map(i => modelText(i.model, i.precision)))];
  $('loading-title').textContent = names.length > 1 ? `Initializing ${names.length} models` : names.length ? 'Initializing the model' : 'Starting the streams';
  $('loading-note').textContent = names.length > 4 ? `${names.slice(0, 4).join(', ')} and ${names.length - 4} more…` : names.length ? `${names.join(', ')}…` : 'No model is selected.';
  clearTimeout(hideTimer); startedAt = performance.now(); $('loading').hidden = false;
}
function hideLoading() {      // shown for at least 600 ms, so that it does not flash
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => { $('loading').hidden = true; }, Math.max(0, 600 - (performance.now() - startedAt)));
}

// ---- inputs -------------------------------------------------------------------------------------
function renderSlots() {
  const options = [['', 'Empty'], ...(info?.samples || []).map(n => [`sample:${n}`, n]), ['upload', 'Upload a video…'], ['url', 'Stream address…']];
  $('slots').replaceChildren(...slots.map((slot, i) => {
    const card = document.createElement('div');
    card.className = 'slot' + (slot.type ? ' used' : '');
    const head = document.createElement('div'); head.className = 'slot-head';
    const num = document.createElement('span'); num.textContent = i + 1;
    const select = document.createElement('select'); select.disabled = running || slot.busy;
    select.setAttribute('aria-label', `Input ${i + 1}`);
    for (const [value, text] of options) { const o = document.createElement('option'); o.value = value; o.textContent = text; select.append(o); }
    select.value = slot.type === 'sample' ? `sample:${slot.value}` : slot.type;
    select.onchange = () => choose(i, select.value);
    head.append(num, select);
    card.append(head);
    if (slot.type) {
      const model = document.createElement('select'); model.className = 'slot-model'; model.disabled = running || slot.busy;
      model.setAttribute('aria-label', `Model of input ${i + 1}`);
      fillOptions(model, modelOptions(), slot.model);
      model.classList.toggle('none', slot.model === '');
      model.onchange = () => { slot.model = model.value; model.classList.toggle('none', slot.model === ''); showAllModels(); };
      card.append(model);
    }
    if (slot.type === 'url') {
      const input = document.createElement('input'); input.type = 'text'; input.placeholder = 'rtsp://… or rtmp://host/app/stream';
      input.value = slot.value || ''; input.disabled = running; input.spellcheck = false;
      input.oninput = () => { slot.value = input.value.trim(); refresh(); };
      card.append(input);
    } else if (slot.type === 'upload') {
      const note = document.createElement('span'); note.className = 'slot-note'; note.textContent = slot.label || '';
      card.append(note);
    }
    return card;
  }));
  refresh();
}

function choose(i, value) {
  const slot = slots[i];
  if (value === 'upload') {
    const picker = document.createElement('input'); picker.type = 'file'; picker.accept = 'video/mp4,.mp4';
    picker.onchange = () => { if (picker.files[0]) upload(i, picker.files[0]); else renderSlots(); };
    picker.click();
    Object.assign(slot, {type: 'upload', value: '', label: 'Choose a file…'});
  } else if (value === 'url') Object.assign(slot, {type: 'url', value: '', label: ''});
  else if (value.startsWith('sample:')) Object.assign(slot, {type: 'sample', value: value.slice(7), label: ''});
  else Object.assign(slot, {type: '', value: '', label: ''});
  renderSlots();
}

async function upload(i, file) {
  const slot = slots[i];
  Object.assign(slot, {type: 'upload', value: '', label: `Uploading ${file.name}…`, busy: true}); renderSlots();
  const form = new FormData(); form.append('video', file);
  try {
    const response = await fetch('/api/video/upload', {method: 'POST', body: form});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Upload failed (${response.status})`);
    Object.assign(slot, {value: data.id, label: `${data.name} · ${data.width}×${data.height} · ${data.seconds} s`, busy: false});
    setStatus(`Uploaded ${data.name}.`);
  } catch (error) {
    Object.assign(slot, {type: '', value: '', label: '', busy: false}); setStatus(error.message, true);
  }
  renderSlots();
}

function refresh() {
  const n = filled().length;
  $('start').disabled = running || !info?.available || n === 0;
  $('start').hidden = running; $('stop').hidden = !running;
  $('fill').disabled = $('clear').disabled = running;
  showAllModels();
  $('persons-only').disabled = $('score').disabled = running;
  $('interval').disabled = !info?.available;
  $('inputs-count').textContent = `${n} of ${MAX} inputs`;
  if (!running) $('inputs-title').textContent = n ? `${n} stream${n > 1 ? 's' : ''}` : 'Up to 16 streams';
}

function fillSamples() {
  const names = info?.samples || [];
  if (!names.length) return;
  slots = Array.from({length: MAX}, (_, i) => ({type: 'sample', value: names[i % names.length], label: '', model: slots[i]?.model ?? defaultModel()}));
  renderSlots();
}

// ---- session ------------------------------------------------------------------------------------
async function start() {
  const inputs = filled().map(s => ({type: s.type, value: s.value, ...splitKey(s.model)}));
  setStatus(`Starting ${inputs.length} stream${inputs.length > 1 ? 's' : ''}…`); $('start').disabled = true;
  showLoading(inputs);
  try {
    const response = await fetch('/api/video/start', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({inputs, persons_only: $('persons-only').checked, score_threshold: Number($('score').value), interval: Number($('interval').value)})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Start failed (${response.status})`);
    begin();
  } catch (error) { hideLoading(); setStatus(error.message, true); refresh(); }
}

function begin() {
  running = true; last = null; still = []; history = {cpu: [], mem: []};
  $('url-overview').textContent = rtspUrl('overview'); $('url-zoom').textContent = rtspUrl('zoom');
  $('grid-placeholder').hidden = true;
  renderSlots(); poll();
}

async function stop() {
  $('stop').disabled = true;
  try { await fetch('/api/video/stop', {method: 'POST'}); } catch { /* reported on the next start */ }
  $('stop').disabled = false; ended('Stopped.');
}

function ended(message, error = false) {
  running = false; clearTimeout(timer); hideLoading();
  $('grid').replaceChildren(); $('grid-placeholder').hidden = false;
  for (const id of ['url-overview', 'url-zoom']) $(id).textContent = '—';
  for (const id of ['s-overview', 's-zoom']) $(id).textContent = 'Start a session to open the stream.';
  for (const id of ['m-streams', 'm-decoded', 'm-analyses', 'm-inferences', 'm-objects']) $(id).textContent = '—';
  $('clients').textContent = ''; $('video-summary').textContent = '—';
  renderSlots(); setStatus(message, error);
}

async function select(i) {
  const response = await fetch('/api/video/select', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({index: i})});
  const data = await response.json();
  setStatus(response.ok ? `Zoom shows stream ${i + 1}.` : data.error, !response.ok);
}

function formatInterval(v) { return Number(v) === 0 ? '0 (every frame)' : `${Number(v)} (every ${Number(v) + 1} frames)`; }

async function setIntervalValue(val) {
  if (!running) return;
  updatingInterval = true;
  try {
    const response = await fetch('/api/video/interval', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({interval: val})});
    const data = await response.json();
    setStatus(response.ok ? `Interval set to ${formatInterval(data.interval ?? val)}.` : (data.error || `Request failed (${response.status})`), !response.ok);
  } catch { setStatus('Cannot reach the Demo.', true); }
  finally { updatingInterval = false; }
}

// ---- display ------------------------------------------------------------------------------------
function drawGrid(rates, analyses) {
  const g = stats.grid, box = $('grid');
  if (box.childElementCount !== stats.streams.length) {
    box.style.gridTemplateColumns = `repeat(${g}, 1fr)`;
    box.replaceChildren(...stats.streams.map((s, i) => {
      const tile = document.createElement('button'); tile.className = 'stream-tile'; tile.title = `${i + 1}: ${s.name}`;
      tile.onclick = () => select(i);
      for (const cls of ['t-num', 't-name', 't-model', 't-stats']) { const span = document.createElement('span'); span.className = cls; tile.append(span); }
      return tile;
    }));
  }
  stats.streams.forEach((s, i) => {
    const tile = box.children[i];
    still[i] = rates && rates[i] === 0 ? (still[i] || 0) + 1 : 0;   // no new frames for 3 s: ended or lost
    tile.classList.toggle('selected', i === stats.zoom);
    tile.classList.toggle('ended', still[i] >= 3);
    tile.children[0].textContent = i + 1;
    tile.children[1].textContent = s.name.split('/').pop();
    const d = s.detector === null ? null : stats.detectors[s.detector];
    tile.children[2].textContent = d ? modelText(d.name, d.precision) : 'No detection';
    const analysed = d ? ` · int=${stats.interval ?? 0}` : '';
    tile.children[3].textContent = still[i] >= 3 ? 'no signal' : `${rates ? rates[i].toFixed(1) : '—'} fps${analysed}`;
  });
}

function chart(canvas, values, max, color) {
  const g = canvas.getContext('2d'), w = canvas.width, h = canvas.height;
  g.clearRect(0, 0, w, h);
  g.strokeStyle = '#ececf3'; g.lineWidth = 1;
  for (const f of [0.25, 0.5, 0.75]) { g.beginPath(); g.moveTo(0, h * f); g.lineTo(w, h * f); g.stroke(); }
  if (values.length < 2) return;
  const x = i => (w * (HISTORY - values.length + i)) / (HISTORY - 1), y = v => h - (h * Math.min(v, max)) / max;
  g.beginPath(); g.moveTo(x(0), h);
  values.forEach((v, i) => g.lineTo(x(i), y(v)));
  g.lineTo(x(values.length - 1), h); g.closePath(); g.fillStyle = color + '22'; g.fill();
  g.beginPath(); values.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v))));
  g.strokeStyle = color; g.lineWidth = 2; g.stroke();
}

function drawLoad() {
  const m = stats.memory;
  history.cpu.push(stats.cpu); history.mem.push(m.used / m.total * 100);
  for (const k of ['cpu', 'mem']) if (history[k].length > HISTORY) history[k].shift();
  $('cpu').textContent = `${stats.cpu}%`;
  $('mem').textContent = `${gb(m.used)} / ${gb(m.total)} GB`;
  $('mem-note').textContent = `Video worker process: ${gb(m.worker)} GB. Hardware video buffers count in the system total, not in the process.`;
  chart($('cpu-chart'), history.cpu, 100, '#5e50d8');
  chart($('mem-chart'), history.mem, 100, '#2e9e8f');
  $('cores').replaceChildren(...stats.cores.map((v, i) => {
    const core = document.createElement('div'); core.className = 'core'; core.title = `Core ${i}`;
    const bar = document.createElement('span'); bar.style.height = `${Math.max(2, v)}%`;
    const label = document.createElement('small'); label.textContent = `${v}%`;
    core.append(bar, label); return core;
  }));
}

async function poll() {
  try {
    stats = await (await fetch('/api/video/stats')).json();
    if (stats.state === 'idle') { ended('The session ended.'); return; }
    if (stats.state === 'error') {
      await fetch('/api/video/stop', {method: 'POST'});
      ended(`The pipeline stopped: ${stats.error}`, true); return;
    }
    const now = performance.now();
    let rates = null, analyses = null;
    if (stats.state === 'playing' && !$('loading').hidden) hideLoading();
    if (!updatingInterval && typeof stats.interval === 'number') {
      const val = String(stats.interval);
      if ([...$('interval').options].some(o => o.value === val)) $('interval').value = val;
    }
    if (last && stats.state === 'playing') {
      const dt = (now - last.t) / 1000;
      rates = stats.streams.map((s, i) => (s.frames - last.frames[i]) / dt);
      analyses = stats.streams.map((s, i) => (s.analyses - last.analyses[i]) / dt);
      const decoded = rates.reduce((a, b) => a + b, 0), inferences = analyses.reduce((a, b) => a + b, 0);
      const detected = stats.streams.filter(s => s.detector !== null).length;
      const each = detected ? inferences / detected : 0;
      $('m-decoded').textContent = decoded.toFixed(0);
      $('m-analyses').textContent = detected ? each.toFixed(1) : '—';
      $('m-inferences').textContent = inferences.toFixed(0);
      $('video-summary').textContent = detected ? `${detected} stream${detected > 1 ? 's' : ''} analyzed about ${each.toFixed(1)} times per second each` : 'No stream is analyzed';
      for (const name of ['overview', 'zoom']) {
        const o = stats.outputs[name], p = last.outputs[name];
        const fps = (o.frames - p.frames) / dt, mbit = (o.bytes - p.bytes) * 8 / dt / 1e6;
        const what = name === 'overview' ? `${stats.overview_size[0]}×${stats.overview_size[1]}` : `stream ${stats.zoom + 1}`;
        $(`s-${name}`).textContent = `${what} · ${fps.toFixed(0)} fps · ${mbit.toFixed(1)} Mbit/s · ${o.clients} player${o.clients === 1 ? '' : 's'}`;
      }
    }
    last = {t: now, frames: stats.streams.map(s => s.frames), analyses: stats.streams.map(s => s.analyses), outputs: stats.outputs};
    const n = stats.streams.length, objects = stats.streams.reduce((a, s) => a + s.objects, 0);
    $('m-streams').textContent = n; $('m-objects').textContent = objects;
    $('inputs-title').textContent = `${n} stream${n > 1 ? 's' : ''} running`;
    $('grid-title').textContent = `${n} stream${n > 1 ? 's' : ''} · ${stats.grid}×${stats.grid} on Overview · click one for Zoom`;
    const z = stats.streams[stats.zoom];
    $('o-zoom').textContent = z ? `Stream ${stats.zoom + 1}: ${z.name.split('/').pop()}` : 'The stream chosen below';
    $('clients').textContent = `${stats.outputs.overview.clients + stats.outputs.zoom.clients} player(s) connected`;
    $('pipeline').textContent = stats.pipeline.replace(/ (?=(multifilesrc|rtspsrc|rtmp2src|input-selector|qtivcomposer|pandorayolov5preproc|pandorayolov5infer|pandorayolov5post|post\d+\.src_))/g, '\n');
    drawGrid(rates, analyses); drawLoad();
    if (stats.state === 'playing' && !$('status').textContent.startsWith('Zoom') && !$('status').textContent.startsWith('Interval') && !$('status').classList.contains('error')) setStatus('Running. Open the addresses above in VLC; click a stream to show it on Zoom.');
  } catch { setStatus('Cannot reach the Demo.', true); }
  if (running) timer = setTimeout(poll, 1000);
}

async function init() {
  $('score').oninput = () => { $('score-value').textContent = Number($('score').value).toFixed(2); };
  $('interval').onchange = () => setIntervalValue(Number($('interval').value));
  $('fill').onclick = fillSamples;
  $('clear').onclick = () => { slots = Array.from({length: MAX}, emptySlot); renderSlots(); };
  $('all-models').onchange = () => {
    if ($('all-models').value !== 'mixed') for (const s of slots) s.model = $('all-models').value;
    renderSlots();
  };
  $('start').onclick = start; $('stop').onclick = stop;
  for (const button of document.querySelectorAll('.copy')) {
    button.onclick = async () => {
      const target = $(button.dataset.target), text = target.textContent;
      if (!text.startsWith('rtsp://')) return;
      try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
      catch { const r = document.createRange(); r.selectNodeContents(target); getSelection().removeAllRanges(); getSelection().addRange(r); button.textContent = 'Selected'; }
      setTimeout(() => { button.textContent = 'Copy'; }, 1500);
    };
  }
  slots = Array.from({length: MAX}, emptySlot);
  try {
    info = await (await fetch('/api/video/info')).json();
    slots = Array.from({length: MAX}, emptySlot);      // with the default model, now known
    if (!info.available) {
      $('connection').textContent = 'Unavailable'; setStatus(info.reason, true);
    } else {
      $('indicator').classList.add('ready'); $('connection').textContent = 'Ready';
      if (info.samples.length) { fillSamples(); setStatus('16 sample streams are ready. Click Start, then open the RTSP addresses in VLC.'); }
      else setStatus('No sample videos found: see the Web Demo guide to download them, or upload videos below.');
    }
    if (info.running) begin();
  } catch { $('connection').textContent = 'Offline'; setStatus('Cannot reach the Demo.', true); }
  renderSlots();
}
init();
