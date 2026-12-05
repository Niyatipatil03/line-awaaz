'use strict';
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};

let ws = null;
let micCtx = null, playCtx = null, micStream = null, captureNode = null;
let noiseSource = null, noiseGain = null, noiseMonitor = null;
let running = false;
let nextPlayTime = 0;
let playing = [];
let lastVoiceAt = 0, waitingForReply = false;
const latencies = [];
let userBubble = null, agentBubble = null;
const seenSources = new Set();

// ---------- UI helpers ----------
function setStatus(text, lamp) {
  $('status').textContent = text;
  $('lamp').className = 'lamp' + (lamp ? ' ' + lamp : '');
}

function addBubble(kind, who, text) {
  $('transcript-empty')?.remove();
  const bubble = el('div', 'bubble ' + kind);
  if (who) bubble.appendChild(el('span', 'who', who));
  const body = el('span', 'body', text || '');
  bubble.appendChild(body);
  const box = $('transcript');
  box.appendChild(bubble);
  box.scrollTop = box.scrollHeight;
  return body;
}

function appendTo(body, text) {
  body.textContent += text;
  const box = $('transcript');
  box.scrollTop = box.scrollHeight;
}

function addSource(id) {
  if (!id || seenSources.has(id)) return;
  seenSources.add(id);
  $('sources').appendChild(el('span', 'chip', 'Source: ' + id));
}

const TOOL_TITLES = {
  get_work_instruction: 'Looked up work instruction',
  search_knowledge: 'Searched plant documents',
  get_production_summary: 'Read production summary',
  get_open_items: 'Read open items',
  log_deviation: 'Deviation',
  create_recheck_task: 'Recheck task',
  flag_quality_hold: 'Quality hold',
  create_countermeasure_task: 'Countermeasure task',
  undo_last_action: 'Undo last record',
};

function describeTool(name, args, result) {
  const a = args || {}, r = result || {};
  const where = a.line ? 'Line ' + a.line + (a.station ? ', Station ' + a.station : '') : '';
  const id = r.deviation_id || r.recheck_task_id || r.hold_id || r.countermeasure_id || r.record || '';
  let detail = where;
  if (name === 'get_work_instruction' && r.title) detail = where + ' · ' + r.title;
  if (name === 'search_knowledge') detail = '"' + (a.query || '') + '"';
  if (name === 'get_production_summary') detail = (r.day || a.day || 'yesterday') + (a.line ? ', Line ' + a.line : ', all lines');
  if (name === 'log_deviation') detail = where + ' · ' + (a.task || '');
  if (name === 'create_recheck_task') detail = where + ' · last ' + (r.vehicles || a.vehicles || '?') + ' vehicles';
  if (name === 'flag_quality_hold') detail = where + ' · ' + (a.reason || 'repeat task miss');
  if (name === 'create_countermeasure_task') detail = where + ' · ' + (a.action || '') + ' · owner ' + (a.owner || '?') + ' · due ' + (a.due_date || '?');
  if (r.status === 'needs_confirmation' && r.read_back) detail = r.read_back;
  if (r.status === 'error' || r.status === 'not_found') detail = r.message || detail;
  if (r.hold_recommended) detail += ' · hold threshold reached (' + r.misses_today_at_station + ' misses today)';
  let badge = ['look', 'Looked up'];
  if (r.status === 'saved') badge = ['saved', 'Saved ' + id];
  else if (r.status === 'undone') badge = ['saved', 'Cancelled ' + id];
  else if (r.status === 'needs_confirmation') badge = ['wait', 'Read back, waiting for yes'];
  else if (r.status === 'error' || r.status === 'not_found' || r.status === 'nothing_to_undo') badge = ['err', 'Not done'];
  return { title: TOOL_TITLES[name] || name, detail, badge };
}

function collectSources(result) {
  const r = result || {};
  addSource(r.source_doc);
  (r.results || []).forEach((hit) => addSource(hit.doc_id));
  (r.lines || []).forEach((line) => (line.findings || []).forEach((f) => addSource(f.past_countermeasure_doc)));
}

function addTimeline(name, args, result, ts, atTop = true) {
  $('timeline-empty')?.remove();
  const d = describeTool(name, args, result);
  const item = el('li');
  item.appendChild(el('span', 'title', d.title));
  item.appendChild(el('span', 'badge ' + d.badge[0], d.badge[1]));
  item.appendChild(el('span', 'detail', d.detail));
  item.appendChild(el('span', 'when', ts || new Date().toLocaleTimeString()));
  const list = $('timeline-list');
  if (atTop) list.prepend(item); else list.appendChild(item);
  collectSources(result);
}

function fillTable(id, headers, rows) {
  const table = $(id);
  table.replaceChildren();
  const head = el('tr');
  headers.forEach((h) => head.appendChild(el('th', null, h)));
  table.appendChild(head);
  if (!rows.length) {
    const tr = el('tr');
    const td = el('td', 'none', 'None yet');
    td.colSpan = headers.length;
    tr.appendChild(td);
    table.appendChild(tr);
    return;
  }
  rows.forEach((cells) => {
    const tr = el('tr');
    cells.forEach((c) => tr.appendChild(el('td', null, c === null || c === undefined ? '' : String(c))));
    table.appendChild(tr);
  });
}

async function refreshState(loadLog = false) {
  let data;
  try {
    data = await (await fetch('/api/state')).json();
  } catch (err) {
    return;
  }
  $('yday').textContent = '(' + data.yesterday + ')';
  const cards = $('line-cards');
  cards.replaceChildren();
  (data.summary.lines || []).forEach((line) => {
    const card = el('div', 'line-card');
    card.appendChild(el('h4', null, 'Line ' + line.line));
    const nums = el('div', 'nums');
    [[line.total_defects, 'defects found'], [line.total_task_misses, 'task misses logged']].forEach(([n, lab]) => {
      const box = el('div');
      box.appendChild(el('b', null, n));
      box.appendChild(el('span', null, lab));
      nums.appendChild(box);
    });
    card.appendChild(nums);
    (line.findings || []).forEach((f) => {
      const linked = f.linked_task_misses > 0;
      let text = f.qty + ' × ' + f.defect + ' (' + f.found_at + '). ';
      text += linked
        ? 'Linked: Station ' + f.station + ' logged ' + f.linked_task_misses + ' misses of "' + f.linked_task + '".'
        : 'No task miss logged at Station ' + f.station + '.';
      if (f.past_countermeasure_doc) text += ' Past fix: ' + f.past_countermeasure_doc + '.';
      card.appendChild(el('div', 'finding' + (linked ? '' : ' nolink'), text));
    });
    cards.appendChild(card);
  });
  const loc = (r) => 'L' + r.line + (r.station ? ' S' + r.station : '');
  fillTable('t-deviations', ['ID', 'Day', 'Where', 'Task', 'Shift'],
    data.deviations.map((r) => [r.code, r.day, loc(r), r.task, r.shift]));
  fillTable('t-recheck', ['ID', 'Where', 'Vehicles', 'Status'],
    data.recheck_tasks.map((r) => [r.code, loc(r), r.vehicles, r.status]));
  fillTable('t-holds', ['ID', 'Where', 'Reason', 'Status'],
    data.holds.map((r) => [r.code, loc(r), r.reason, r.status]));
  fillTable('t-cm', ['ID', 'Where', 'Action', 'Owner', 'Due'],
    data.countermeasures.map((r) => [r.code, loc(r), r.action, r.owner, r.due_date]));
  if (loadLog) {
    $('timeline-list').replaceChildren();
    data.action_log.forEach((e) => addTimeline(e.tool, e.args, e.result, (e.ts || '').slice(11), false));
  }
}

// ---------- audio out ----------
function playPcm(arrayBuffer) {
  if (!playCtx) return;
  const pcm = new Int16Array(arrayBuffer);
  if (!pcm.length) return;
  const buffer = playCtx.createBuffer(1, pcm.length, 24000);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768;
  const source = playCtx.createBufferSource();
  source.buffer = buffer;
  source.connect(playCtx.destination);
  const now = playCtx.currentTime;
  nextPlayTime = Math.max(nextPlayTime, now + 0.03);
  source.start(nextPlayTime);
  nextPlayTime += buffer.duration;
  playing.push(source);
  source.onended = () => { playing = playing.filter((s) => s !== source); };
}

function stopPlayback() {
  playing.forEach((s) => { try { s.stop(); } catch (e) { /* already stopped */ } });
  playing = [];
  nextPlayTime = 0;
}

const agentSpeaking = () => playCtx && nextPlayTime > playCtx.currentTime + 0.05;

function noteFirstAudio() {
  if (!waitingForReply || !lastVoiceAt) return;
  waitingForReply = false;
  const ms = Math.round(performance.now() - lastVoiceAt);
  if (ms < 0 || ms > 20000) return;
  latencies.push(ms);
  $('latency').textContent = ms;
  $('latency-avg').textContent = Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length);
}

// ---------- demo noise ----------
function makeNoise() {
  const seconds = 4, rate = micCtx.sampleRate;
  const buffer = micCtx.createBuffer(1, seconds * rate, rate);
  const data = buffer.getChannelData(0);
  let last = 0;
  for (let i = 0; i < data.length; i++) {
    const white = Math.random() * 2 - 1;
    last = (last + 0.02 * white) / 1.02;          // brown noise: machinery rumble
    const hum = Math.sin((2 * Math.PI * 100 * i) / rate) * 0.04;
    const clank = (i % rate) < 400 ? (Math.random() * 2 - 1) * 0.25 : 0; // once a second
    data[i] = last * 3.2 + hum + clank;
  }
  noiseSource = micCtx.createBufferSource();
  noiseSource.buffer = buffer;
  noiseSource.loop = true;
  noiseGain = micCtx.createGain();
  noiseGain.gain.value = $('noise').checked ? 0.35 : 0;
  noiseMonitor = micCtx.createGain();           // quiet copy on the speakers for the video
  noiseMonitor.gain.value = 0.25;
  noiseSource.connect(noiseGain);
  noiseGain.connect(captureNode, 0, 1);
  noiseGain.connect(noiseMonitor).connect(micCtx.destination);
  noiseSource.start();
}

// ---------- session ----------
function onServerMessage(event) {
  if (event.data instanceof ArrayBuffer) {
    noteFirstAudio();
    playPcm(event.data);
    $('lamp').className = 'lamp talk';
    return;
  }
  const msg = JSON.parse(event.data);
  if (msg.type === 'ready') {
    setStatus('Listening', 'on');
    $('model').textContent = msg.model;
  } else if (msg.type === 'input_transcript') {
    if (!userBubble) { userBubble = addBubble('user', 'You'); agentBubble = null; }
    appendTo(userBubble, msg.text);
  } else if (msg.type === 'output_transcript') {
    if (!agentBubble) { agentBubble = addBubble('agent', 'Line Awaaz'); userBubble = null; }
    appendTo(agentBubble, msg.text);
  } else if (msg.type === 'interrupted') {
    stopPlayback();
    if (agentBubble) agentBubble.parentElement.classList.add('cut');
    agentBubble = null;
  } else if (msg.type === 'turn_complete') {
    agentBubble = null;
    userBubble = null;
    if (running) $('lamp').className = 'lamp on';
  } else if (msg.type === 'tool') {
    addTimeline(msg.name, msg.args, msg.result);
    refreshState();
  } else if (msg.type === 'notice') {
    addBubble('note', null, msg.text);
  } else if (msg.type === 'error') {
    addBubble('error', null, msg.text);
    setStatus('Error', 'err');
  }
}

async function start() {
  if (running) return;
  running = true;
  $('mic').setAttribute('aria-pressed', 'true');
  $('mic-label').textContent = 'Stop';
  setStatus('Connecting', '');
  try {
    playCtx = new AudioContext({ sampleRate: 24000 });
    micCtx = new AudioContext({ sampleRate: 16000 });
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    await micCtx.audioWorklet.addModule('/static/worklet.js');
    captureNode = new AudioWorkletNode(micCtx, 'pcm-capture', { numberOfInputs: 2, numberOfOutputs: 1 });
    micCtx.createMediaStreamSource(micStream).connect(captureNode, 0, 0);
    const silent = micCtx.createGain();
    silent.gain.value = 0;
    captureNode.connect(silent).connect(micCtx.destination);
    makeNoise();

    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(scheme + '://' + location.host + '/ws');
    ws.binaryType = 'arraybuffer';
    ws.onmessage = onServerMessage;
    ws.onclose = () => { if (running) stop('Disconnected'); };
    ws.onerror = () => setStatus('Connection error', 'err');

    captureNode.port.onmessage = (e) => {
      const { pcm, rms } = e.data;
      $('level-bar').style.width = Math.min(100, Math.round(rms * 600)) + '%';
      if (rms > 0.02 && !agentSpeaking()) {
        lastVoiceAt = performance.now();
        waitingForReply = true;
      }
      if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm);
    };
  } catch (err) {
    addBubble('error', null, 'Could not start: ' + err.message);
    stop('Not connected');
  }
}

function stop(statusText) {
  running = false;
  $('mic').setAttribute('aria-pressed', 'false');
  $('mic-label').textContent = 'Start';
  $('level-bar').style.width = '0';
  stopPlayback();
  try { if (ws) { ws.onclose = null; ws.close(); } } catch (e) { /* ignore */ }
  ws = null;
  if (micStream) micStream.getTracks().forEach((t) => t.stop());
  micStream = null;
  [micCtx, playCtx].forEach((ctx) => { try { if (ctx) ctx.close(); } catch (e) { /* ignore */ } });
  micCtx = playCtx = captureNode = noiseSource = noiseGain = null;
  userBubble = agentBubble = null;
  setStatus(typeof statusText === 'string' ? statusText : 'Not connected', '');
}

// ---------- wiring ----------
$('mic').addEventListener('click', () => (running ? stop() : start()));
$('noise').addEventListener('change', (e) => { if (noiseGain) noiseGain.gain.value = e.target.checked ? 0.35 : 0; });
$('text-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = $('text-input').value.trim();
  if (!text) return;
  if (!running) await start();
  const send = () => {
    ws.send(JSON.stringify({ type: 'text', text }));
    addBubble('user', 'You (typed)', text);
    userBubble = null;
    lastVoiceAt = performance.now();
    waitingForReply = true;
  };
  if (ws && ws.readyState === WebSocket.OPEN) send();
  else if (ws) ws.addEventListener('open', send, { once: true });
  $('text-input').value = '';
});
document.querySelectorAll('.tab').forEach((tab) => tab.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach((t) => {
    t.classList.toggle('active', t === tab);
    t.setAttribute('aria-selected', t === tab ? 'true' : 'false');
  });
  document.querySelectorAll('.panel').forEach((p) => p.classList.toggle('active', p.id === tab.dataset.tab));
}));
$('reset').addEventListener('click', async () => {
  await fetch('/api/reset', { method: 'POST' });
  seenSources.clear();
  $('sources').replaceChildren();
  refreshState(true);
});

fetch('/api/health').then((r) => r.json()).then((h) => {
  $('model').textContent = h.model;
  if (h.problem) addBubble('error', null, h.problem);
});
refreshState(true);
