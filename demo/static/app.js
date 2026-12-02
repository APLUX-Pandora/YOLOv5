'use strict';
const $ = id => document.getElementById(id);
const colors = ['#2ecc71', '#3498db', '#e74c3c', '#f1c40f', '#9b59b6', '#1abc9c'];
let info = null, items = [], running = false, current = null;   // item: {name, url, sample?, file?}

function setStatus(text, error = false) { $('status').textContent = text; $('status').classList.toggle('error', error); }
function refresh() {
  $('detect').disabled = running || !info || items.length !== 1;
  $('clear').disabled = running || items.length === 0;
  $('model').disabled = $('precision').disabled = running || !current;
  $('input-placeholder').hidden = items.length > 0;
  $('input-title').textContent = items.length ? items[0].name : 'Choose an image';
  $('inputs').className = 'thumbs';
  $('inputs').replaceChildren(...items.map(item => { const img = new Image(); img.src = item.url; img.alt = item.name; return img; }));
  for (const chip of document.querySelectorAll('.sample')) chip.classList.toggle('selected', items.some(i => i.sample === chip.dataset.name));
}
function add(item) {
  items = [item];
  clearResults(); refresh();
}
function clearResults() {
  $('results').replaceChildren(); $('result-placeholder').hidden = false; $('summary').textContent = 'Ready when you are';
  for (const id of ['m-objects', 'm-time']) $(id).textContent = '—';
}
function render(item, result) {
  const figure = document.createElement('figure');
  const canvas = document.createElement('canvas');
  const image = new Image();
  image.onload = () => {
    const scale = Math.min(1, 1280 / Math.max(result.width, result.height));
    canvas.width = Math.round(result.width * scale); canvas.height = Math.round(result.height * scale);
    const g = canvas.getContext('2d');
    g.drawImage(image, 0, 0, canvas.width, canvas.height);
    g.lineWidth = Math.max(2, canvas.width / 400); g.font = `${Math.max(12, canvas.width / 70)}px Inter, sans-serif`;
    for (const o of result.objects) {
      const [x1, y1, x2, y2] = o.box.map(v => v * scale), c = colors[o.class_id % colors.length];
      g.strokeStyle = c; g.strokeRect(x1, y1, x2 - x1, y2 - y1);
      const text = `${o.label} ${o.score.toFixed(2)}`, w = g.measureText(text).width + 8, h = parseInt(g.font) + 6;
      g.fillStyle = c; g.fillRect(x1, Math.max(0, y1 - h), w, h);
      g.fillStyle = '#fff'; g.fillText(text, x1 + 4, Math.max(h - 4, y1 - 4));
    }
  };
  image.src = item.url;
  const caption = document.createElement('figcaption');
  const counts = {};
  for (const o of result.objects) counts[o.label] = (counts[o.label] || 0) + 1;
  caption.textContent = `${item.name} · ${result.objects.length} objects` +
    (result.objects.length ? ` · ${Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([k, v]) => `${v} ${k}`).join(', ')}` : '');
  figure.append(canvas, caption);
  return figure;
}
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
function label(name) { return name.replace(/^yolov5/, 'YOLOv5'); }
function showLoading(title, note) { $('loading-title').textContent = title; $('loading-note').textContent = note; $('loading').hidden = false; }
function options(select, values, selected, text = v => v) {
  select.replaceChildren(...values.map(v => new Option(text(v), v, v === selected, v === selected)));
}
function showModel(model) {
  current = model;
  const entry = info.models.find(m => m.name === model.name);
  options($('model'), info.models.map(m => m.name), model.name, label);
  options($('precision'), entry ? entry.precisions : [model.precision], model.precision);
  $('legend').textContent = `${label(model.name)} · ${model.precision} · ${model.input_size.join('×')} · ${model.classes} classes`;
  $('persons-only').disabled = !model.person;
  if (!model.person) $('persons-only').checked = false;
}
async function switchModel(name, precision) {
  running = true; refresh(); document.body.classList.add('busy');
  const what = `${label(name)} · ${precision}`;
  showLoading(`Initializing ${what}`, 'Loading the model onto the NPU…'); setStatus(`Loading ${what}…`);
  clearResults();
  try {
    // Loading takes a fraction of a second; the overlay stays long enough to be read.
    const [response] = await Promise.all([fetch('/api/model', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, precision})}), pause(600)]);
    const data = await response.json();
    if (data.current) showModel(data.current); else showModel(current);
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    setStatus(`${what} is ready (loaded in ${Math.round(data.elapsed_ms)} ms).`);
  } catch (error) { showModel(current); setStatus(error.message, true); }
  finally { running = false; $('loading').hidden = true; document.body.classList.remove('busy'); refresh(); }
}
async function detect() {
  running = true; refresh(); $('progress').hidden = false; document.body.classList.add('busy');
  setStatus('Detecting…');
  const form = new FormData();
  form.append('score_threshold', $('score').value);
  form.append('persons_only', $('persons-only').checked ? 'true' : 'false');
  for (const item of items) item.sample ? form.append('sample', item.sample) : form.append('image', item.file);
  try {
    const response = await fetch('/api/detect', {method: 'POST', body: form});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    $('results').className = 'results';
    $('results').replaceChildren(...data.results.map((r, i) => render(items[i], r)));
    $('result-placeholder').hidden = true;
    const objects = data.results.reduce((n, r) => n + r.objects.length, 0);
    $('m-objects').textContent = objects;
    $('m-time').textContent = `${data.npu_ms.toFixed(1)} ms`;
    $('summary').textContent = `${objects} objects · Inference ${data.npu_ms.toFixed(1)} ms · End-to-end ${data.elapsed_ms.toFixed(1)} ms`;
    showModel(data.current);   // another page may have switched the model
    setStatus('Done.');
  } catch (error) { setStatus(error.message, true); }
  finally { running = false; $('progress').hidden = true; document.body.classList.remove('busy'); refresh(); }
}
async function init() {
  $('single-tab').setAttribute('aria-current', 'page');
  $('score').oninput = () => { $('score-value').textContent = Number($('score').value).toFixed(2); };
  $('upload').onchange = () => { for (const file of $('upload').files) add({name: file.name, url: URL.createObjectURL(file), file}); $('upload').value = ''; };
  $('clear').onclick = () => { items = []; clearResults(); refresh(); };
  $('detect').onclick = detect;
  $('model').onchange = () => {
    const entry = info.models.find(m => m.name === $('model').value);
    switchModel(entry.name, entry.precisions.includes(current.precision) ? current.precision : entry.default);
  };
  $('precision').onchange = () => switchModel(current.name, $('precision').value);
  try {
    const response = await fetch('/api/info');
    info = await response.json();
    $('samples').replaceChildren(...info.samples.map(name => {
      const chip = document.createElement('button'); chip.className = 'sample'; chip.dataset.name = name; chip.title = name;
      const img = new Image(); img.src = `/samples/${encodeURIComponent(name)}`; img.alt = name; chip.append(img);
      chip.onclick = () => { if (!running) add({name, url: img.src, sample: name}); };
      return chip;
    }));
    showModel(info.current); $('loading').hidden = true;
    $('indicator').classList.add('ready'); $('connection').textContent = 'Ready';
    setStatus('Pick a sample or upload a photo, then click Detect.');
  } catch { $('loading').hidden = true; $('connection').textContent = 'Offline'; setStatus('Cannot reach the detector.', true); }
  refresh();
}
init();
