/* ═══════════════════════════════════════════════════════
   KITCHEN HYGIENE AI — dashboard.js
   Socket.IO · Chart.js · 4-camera controls · Sound · CSV
═══════════════════════════════════════════════════════ */
"use strict";

// ─── State ──────────────────────────────────────────────
let socket;
let soundEnabled  = true;
let audioCtx      = null;
let alertCount    = 0;
let logEntries    = [];
let slotActive    = [false, false, false, false];
let slotPaused    = [false, false, false, false];
let violCounts    = {};

// ─── Charts ─────────────────────────────────────────────
let compChart     = null;
let violTypeChart = null;
let perCamChart   = null;

const CHART_DEF = {
  responsive:          true,
  maintainAspectRatio: false,
  animation:           { duration: 180 },
  plugins:             { legend: { display: false } },
};

// ─── Init ────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initCharts();
  initSocket();
  startClock();
  initDropZones();
  updateConf(50);
});

// ─── Live Clock ──────────────────────────────────────────
function startClock() {
  const el = document.getElementById('live-clock');
  setInterval(() => {
    if (el) el.textContent = new Date().toTimeString().slice(0, 8);
  }, 1000);
}

// ─── Socket.IO ───────────────────────────────────────────
function initSocket() {
  socket = io({ transports: ['websocket', 'polling'] });

  socket.on('connect',    () => setConn(true));
  socket.on('disconnect', () => setConn(false));

  socket.on('connected', (data) => {
    console.log('[Socket] Connected. PPE loaded:', data.ppe_loaded);
  });

  socket.on('stats', (data) => {
    updateStatCards(data);
    updateCharts(data);
    updateSlotBadges(data.per_slot);
  });

  socket.on('alert', (alert) => {
    addAlert(alert);
    addLogRow(alert);
    if (soundEnabled) playBeep(alert.severity === 'high' ? 880 : 660);
    showToast(alert);
  });

  socket.on('slot_started', (data) => {
    slotActive[data.slot_id] = true;
    setSlotStatus(data.slot_id, 'live');
    hideSlotOverlay(data.slot_id);
    document.getElementById(`cam-cell-${data.slot_id}`)?.classList.add('active');
    showInfoToast(`CAM ${data.slot_id + 1} started`);
  });

  socket.on('slot_stopped', (data) => {
    slotActive[data.slot_id] = false;
    slotPaused[data.slot_id] = false;
    setSlotStatus(data.slot_id, 'idle');
    showSlotOverlay(data.slot_id);
    document.getElementById(`cam-cell-${data.slot_id}`)?.classList.remove('active', 'violating');
    const vb = document.getElementById(`cam-viol-${data.slot_id}`);
    if (vb) { vb.textContent = 'No violations'; vb.classList.remove('has-viol'); }
  });

  socket.on('slot_error', (data) => {
    showErrorToast(data.message);
    setSlotStatus(data.slot_id, 'idle');
  });

  socket.on('pause_state', (data) => {
    slotPaused[data.slot_id] = data.paused;
    setSlotStatus(data.slot_id, data.paused ? 'paused' : 'live');
    const btn = document.getElementById(`cam-pause-${data.slot_id}`);
    if (btn) btn.style.borderColor = data.paused ? 'var(--orange)' : '';
  });

  socket.on('dashboard_reset', () => {
    logEntries = [];
    alertCount = 0;
    violCounts = {};
    clearAlertsUI();
    clearLogUI();
    resetCharts();
    resetStatCards();
    showInfoToast('Dashboard reset');
  });

  socket.on('log_cleared', () => {
    logEntries = [];
    clearLogUI();
  });
}

// ─── Connection ──────────────────────────────────────────
function setConn(ok) {
  const dot  = document.querySelector('.conn-dot');
  const text = document.getElementById('conn-text');
  if (dot)  dot.className  = 'conn-dot ' + (ok ? 'on' : 'err');
  if (text) text.textContent = ok ? 'CONNECTED' : 'OFFLINE';
}

// ─── Slot Controls ───────────────────────────────────────
function startWebcamSlot(slotId) {
  if (socket) socket.emit('start_webcam', { slot_id: slotId });
}

function stopSlot(slotId) {
  if (socket) socket.emit('stop_slot', { slot_id: slotId });
}

function togglePauseSlot(slotId) {
  if (socket) socket.emit('toggle_pause', { slot_id: slotId });
}

function setSlotStatus(slotId, state) {
  const el = document.getElementById(`cam-status-${slotId}`);
  if (!el) return;
  el.className   = 'cam-status ' + state;
  el.textContent = state.toUpperCase();
}

function hideSlotOverlay(slotId) {
  const ov = document.getElementById(`cam-overlay-${slotId}`);
  if (ov) ov.classList.add('hidden');
}

function showSlotOverlay(slotId) {
  const ov = document.getElementById(`cam-overlay-${slotId}`);
  if (ov) ov.classList.remove('hidden');
}

function setConf(val) {
  const pct  = ((val - 30) / 50) * 100;
  const sl   = document.getElementById('conf-slider');
  if (sl) sl.style.setProperty('--pct', pct + '%');
  const disp = document.getElementById('conf-val');
  if (disp) disp.textContent = (val / 100).toFixed(2);
  if (socket) socket.emit('set_confidence', { value: val / 100 });
}
// Alias for inline oninput
function updateConf(val) { setConf(val); }

function resetDashboard() {
  if (socket) socket.emit('reset_dashboard');
}

// ─── Stat Cards ──────────────────────────────────────────
let _prev = {};
function updateStatCards(data) {
  animNum('stat-workers',    _prev.workers,    data.workers);
  animNum('stat-violations', _prev.violations, data.violations);
  const c = document.getElementById('stat-compliance');
  if (c) {
    c.textContent = data.compliance + '%';
    c.style.color = data.compliance >= 90 ? 'var(--green)' : data.compliance >= 70 ? 'var(--orange)' : 'var(--red)';
  }
  const r = document.getElementById('stat-risk');
  if (r) r.textContent = data.risk;
  const rf = document.getElementById('risk-fill');
  if (rf) rf.style.width = Math.min(data.risk, 100) + '%';
  const vc = document.getElementById('stat-card-viol');
  if (vc) vc.style.borderColor = data.violations > 0 ? 'rgba(255,68,68,.4)' : '';
  _prev = { ...data };
}

function animNum(id, from, to) {
  const el = document.getElementById(id);
  if (!el) return;
  if (from === to) { el.textContent = to; return; }
  const steps = 8, diff = (to - (from || 0)) / steps;
  let cur = from || 0, step = 0;
  const t = setInterval(() => {
    step++; cur += diff; el.textContent = Math.round(cur);
    if (step >= steps) { el.textContent = to; clearInterval(t); }
  }, 18);
}

function resetStatCards() {
  ['stat-workers','stat-violations'].forEach(id => { const e = document.getElementById(id); if (e) e.textContent='0'; });
  const c = document.getElementById('stat-compliance'); if (c) { c.textContent='100%'; c.style.color='var(--green)'; }
  const r = document.getElementById('stat-risk'); if (r) r.textContent='0';
  const rf = document.getElementById('risk-fill'); if (rf) rf.style.width='0%';
}

// ─── Per-slot violation bars ─────────────────────────────
function updateSlotBadges(perSlot) {
  if (!Array.isArray(perSlot)) return;
  perSlot.forEach(s => {
    const fpsEl = document.getElementById(`cam-fps-${s.slot_id}`);
    if (fpsEl) fpsEl.textContent = s.active ? s.fps + ' FPS' : '—';

    if (!s.active) return;

    const vb = document.getElementById(`cam-viol-${s.slot_id}`);
    const cell = document.getElementById(`cam-cell-${s.slot_id}`);
    const viols = s.stats?.active_vtypes || [];

    if (vb) {
      if (viols.length) {
        vb.textContent = '⚠ ' + viols.join(' · ');
        vb.classList.add('has-viol');
        cell?.classList.add('violating');
      } else {
        vb.textContent = '✓ All PPE compliant';
        vb.classList.remove('has-viol');
        cell?.classList.remove('violating');
      }
    }
  });
}

// ─── Charts ──────────────────────────────────────────────
function initCharts() {
  Chart.defaults.color       = '#6e7681';
  Chart.defaults.borderColor = 'rgba(255,255,255,0.05)';

  // Compliance Trend — line
  const cCtx = document.getElementById('chart-compliance');
  if (cCtx) {
    compChart = new Chart(cCtx, {
      type: 'line',
      data: {
        labels:   Array(60).fill(''),
        datasets: [{
          data:            Array(60).fill(100),
          borderColor:     '#00ff88',
          backgroundColor: 'rgba(0,255,136,0.07)',
          borderWidth:     2,
          pointRadius:     0,
          fill:            true,
          tension:         0.4,
        }],
      },
      options: {
        ...CHART_DEF,
        scales: {
          x: { display: false },
          y: { min: 0, max: 100, ticks: { stepSize: 25, font: { size: 10 } }, grid: { color: 'rgba(255,255,255,0.04)' } },
        },
      },
    });
  }

  // Violations by Type — doughnut
  const vCtx = document.getElementById('chart-viol-type');
  if (vCtx) {
    violTypeChart = new Chart(vCtx, {
      type: 'doughnut',
      data: {
        labels: ['No mask', 'No gloves', 'No hairnet', 'No apron', 'Mobile'],
        datasets: [{
          data:            [1, 0, 0, 0, 0],
          backgroundColor: ['#ff4444','#ff8c00','#ffaa00','#ffd700','#00a5ff'],
          borderColor:     ['rgba(255,68,68,.4)','rgba(255,140,0,.4)','rgba(255,170,0,.4)','rgba(255,215,0,.4)','rgba(0,165,255,.4)'],
          borderWidth: 1, hoverOffset: 4,
        }],
      },
      options: {
        ...CHART_DEF,
        cutout: '62%',
        plugins: {
          legend: {
            display: true, position: 'right',
            labels: { boxWidth: 9, padding: 7, font: { size: 10 }, color: '#6e7681' },
          },
        },
      },
    });
  }

  // Per-camera violations — bar
  const pCtx = document.getElementById('chart-per-cam');
  if (pCtx) {
    perCamChart = new Chart(pCtx, {
      type: 'bar',
      data: {
        labels:   ['CAM 1', 'CAM 2', 'CAM 3', 'CAM 4'],
        datasets: [{
          data:            [0, 0, 0, 0],
          backgroundColor: ['rgba(255,68,68,.55)','rgba(255,68,68,.55)','rgba(255,68,68,.55)','rgba(255,68,68,.55)'],
          borderColor:     ['rgba(255,68,68,.8)','rgba(255,68,68,.8)','rgba(255,68,68,.8)','rgba(255,68,68,.8)'],
          borderWidth: 1, borderRadius: 3,
        }],
      },
      options: {
        ...CHART_DEF,
        scales: {
          x: { ticks: { font: { size: 10 } }, grid: { display: false } },
          y: { min: 0, ticks: { stepSize: 1, font: { size: 10 } }, grid: { color: 'rgba(255,255,255,0.04)' } },
        },
      },
    });
  }
}

function updateCharts(data) {
  // Compliance trend
  if (compChart) {
    const d = compChart.data.datasets[0].data;
    d.push(data.compliance);
    if (d.length > 60) d.shift();
    const cur = data.compliance;
    compChart.data.datasets[0].borderColor = cur < 70 ? '#ff4444' : cur < 90 ? '#ffaa00' : '#00ff88';
    compChart.update('none');
  }

  // Violations by type doughnut
  if (violTypeChart && data.viol_counts) {
    const vc = data.viol_counts;
    violTypeChart.data.datasets[0].data = [
      vc['No mask'] || 0,
      vc['No gloves'] || 0,
      vc['No hairnet'] || 0,
      vc['No apron'] || 0,
      vc['Mobile phone in kitchen'] || 0,
    ];
    violTypeChart.update('none');
  }

  // Per-camera bar
  if (perCamChart && data.per_slot) {
    perCamChart.data.datasets[0].data = data.per_slot.map(s => s.stats?.violations || 0);
    perCamChart.update('none');
  }
}

function resetCharts() {
  if (compChart)     { compChart.data.datasets[0].data = Array(60).fill(100); compChart.update('none'); }
  if (violTypeChart) { violTypeChart.data.datasets[0].data = [1,0,0,0,0]; violTypeChart.update('none'); }
  if (perCamChart)   { perCamChart.data.datasets[0].data = [0,0,0,0]; perCamChart.update('none'); }
}

// ─── Alerts Panel ────────────────────────────────────────
function addAlert(alert) {
  alertCount++;
  const badge = document.getElementById('alert-badge');
  if (badge) badge.textContent = alertCount;

  const body = document.getElementById('alerts-body');
  if (!body) return;
  const empty = body.querySelector('.alerts-empty');
  if (empty) empty.remove();

  const cls  = alert.type?.includes('Mobile') ? 'phone' : (alert.severity === 'high' ? 'high' : 'medium');
  const row  = document.createElement('div');
  row.className = `alert-row ${cls}`;
  row.innerHTML = `
    <div class="alert-dot"></div>
    <div class="alert-info">
      <div class="alert-msg">${esc(alert.message)}</div>
      <div class="alert-meta">${esc(alert.time)} &mdash; ${esc(alert.cam)} &mdash; conf ${alert.confidence}</div>
    </div>`;
  body.insertBefore(row, body.firstChild);
  while (body.children.length > 50) body.removeChild(body.lastChild);
}

function clearAlertsUI() {
  alertCount = 0;
  const badge = document.getElementById('alert-badge');
  if (badge) badge.textContent = '0';
  const body = document.getElementById('alerts-body');
  if (body) body.innerHTML = '<div class="alerts-empty">No alerts — all cameras monitoring</div>';
}

// ─── Detection Log ───────────────────────────────────────
const MAX_LOG = 200;

function addLogRow(entry) {
  logEntries.unshift(entry);
  if (logEntries.length > MAX_LOG) logEntries.pop();

  const tbody = document.getElementById('log-tbody');
  if (!tbody) return;
  const empty = tbody.querySelector('.log-empty');
  if (empty) tbody.innerHTML = '';

  const isPhone = (entry.type || '').includes('Mobile');
  const isHigh  = entry.severity === 'high';
  const rowCls  = isPhone ? 'row-phone' : isHigh ? 'row-high' : 'row-medium';
  const sevCls  = isPhone ? 'sev-phone' : isHigh ? 'sev-high' : 'sev-medium';
  const sevTxt  = isPhone ? 'PHONE' : isHigh ? 'HIGH' : 'MEDIUM';

  const tr = document.createElement('tr');
  tr.className = rowCls;
  tr.innerHTML = `
    <td>${esc(entry.time)}</td>
    <td>${esc(entry.cam)}</td>
    <td style="color:${isPhone?'#00a5ff':isHigh?'var(--red)':'var(--orange)'};font-weight:600">${esc(entry.type)}</td>
    <td>${entry.confidence}</td>
    <td><span class="sev-badge ${sevCls}">${sevTxt}</span></td>`;
  tbody.insertBefore(tr, tbody.firstChild);
  while (tbody.rows.length > MAX_LOG) tbody.deleteRow(tbody.rows.length - 1);

  const cnt = document.getElementById('log-count');
  if (cnt) cnt.textContent = logEntries.length + ' entries';
}

function clearLogUI() {
  const tbody = document.getElementById('log-tbody');
  if (tbody) tbody.innerHTML = '<tr><td colspan="5" class="log-empty">No violations logged yet</td></tr>';
  logEntries = [];
  const cnt = document.getElementById('log-count');
  if (cnt) cnt.textContent = '0 entries';
}

function clearLog() {
  if (socket) socket.emit('clear_log');
  clearLogUI();
}

// ─── File Upload ─────────────────────────────────────────
function uploadToSlot(slotId, event) {
  const file = event.target.files[0];
  if (!file) return;
  const ext = file.name.split('.').pop().toLowerCase();
  if (!['mp4','avi','mov','mkv'].includes(ext)) {
    showErrorToast('Unsupported type. Use MP4, AVI, MOV, MKV.'); return;
  }

  const prog = document.getElementById(`cam-prog-${slotId}`);
  const fill = document.getElementById(`cam-prog-fill-${slotId}`);
  if (prog) prog.style.display = 'block';

  // Set overlay to uploading state
  const ov = document.getElementById(`cam-overlay-${slotId}`);
  if (ov) {
    ov.classList.remove('hidden');
    ov.innerHTML = `<div class="cam-overlay-content"><div class="cam-no-signal" style="font-size:1.2rem;animation:blink 1s infinite">Uploading…</div><div class="cam-no-signal-sub">${esc(file.name)}</div></div>`;
  }

  const fd = new FormData();
  fd.append('video', file);
  fd.append('slot_id', slotId);

  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/upload');
  xhr.upload.addEventListener('progress', e => {
    if (e.lengthComputable && fill) fill.style.width = Math.round(e.loaded/e.total*100) + '%';
  });
  xhr.addEventListener('load', () => {
    if (prog) prog.style.display = 'none';
    try {
      const r = JSON.parse(xhr.responseText);
      if (r.success) showInfoToast(`CAM ${slotId+1}: video loaded, starting…`);
      else { showErrorToast(r.error || 'Upload failed'); showSlotOverlay(slotId); }
    } catch { showErrorToast('Upload error'); showSlotOverlay(slotId); }
  });
  xhr.addEventListener('error', () => {
    if (prog) prog.style.display = 'none';
    showErrorToast('Network error during upload');
    showSlotOverlay(slotId);
  });
  xhr.send(fd);
}

// ─── Drag-Drop zones ─────────────────────────────────────
function initDropZones() {
  for (let i = 0; i < 4; i++) {
    const wrap = document.getElementById(`cam-wrap-${i}`);
    if (!wrap) continue;
    wrap.addEventListener('dragover',  e => { e.preventDefault(); wrap.style.boxShadow = '0 0 0 2px var(--green) inset'; });
    wrap.addEventListener('dragleave', ()  => { wrap.style.boxShadow = ''; });
    wrap.addEventListener('drop',      e  => {
      e.preventDefault(); wrap.style.boxShadow = '';
      const f = e.dataTransfer.files[0];
      if (f) uploadToSlot(i, { target: { files: [f] } });
    });
  }
}

// ─── Screenshot ───────────────────────────────────────────
function screenshotSlot(slotId) {
  const img = document.getElementById(`cam-feed-${slotId}`);
  if (!img) return;
  const canvas = document.createElement('canvas');
  canvas.width  = img.naturalWidth  || img.width  || 640;
  canvas.height = img.naturalHeight || img.height || 480;
  try {
    canvas.getContext('2d').drawImage(img, 0, 0);
    const ts = new Date().toISOString().replace(/[:.]/g, '-');
    const a  = document.createElement('a');
    a.href     = canvas.toDataURL('image/png');
    a.download = `cam${slotId+1}_${ts}.png`;
    a.click();
  } catch { showErrorToast('Screenshot failed (cross-origin restriction)'); }
}

function takeScreenshot() { screenshotSlot(0); }

// ─── CSV Download ─────────────────────────────────────────
async function downloadCSV() {
  try {
    const resp = await fetch('/violations/export');
    if (!resp.ok) { showErrorToast('Export failed'); return; }
    const blob = await resp.blob();
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    a.href     = url;
    a.download = `violations_${new Date().toISOString().slice(0,19).replace(/T/g,'_').replace(/:/g,'-')}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    showInfoToast('CSV downloaded');
  } catch (e) { showErrorToast('CSV export failed: ' + e.message); }
}

// ─── Sound ────────────────────────────────────────────────
function toggleSound() {
  soundEnabled = !soundEnabled;
  const btn = document.getElementById('btn-sound');
  if (btn) {
    btn.textContent = soundEnabled ? '🔔' : '🔕';
    btn.style.borderColor = soundEnabled ? '' : 'rgba(255,68,68,.4)';
  }
  if (soundEnabled && !audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
}

function playBeep(freq = 880) {
  try {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === 'suspended') audioCtx.resume();
    const osc  = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.type = 'square'; osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.3, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.28);
    osc.start(audioCtx.currentTime); osc.stop(audioCtx.currentTime + 0.28);
  } catch (e) { console.warn('Audio error:', e); }
}

// ─── Toasts ──────────────────────────────────────────────
function showToast(alert) {
  const isPhone = alert.type?.includes('Mobile');
  const cls     = isPhone ? 'phone' : (alert.severity === 'high' ? '' : 'medium');
  _toast('⚠', alert.severity === 'high' ? (isPhone ? 'PHONE DETECTED' : 'PPE VIOLATION') : 'PPE WARNING',
    alert.message, alert.time, cls);
}
function showErrorToast(msg)   { _toast('✗', 'ERROR',   msg, _now(), ''); }
function showInfoToast(msg)    { _toast('ℹ', 'INFO',    msg, _now(), 'medium'); }

function _toast(icon, title, msg, time, cls) {
  const c = document.getElementById('toast-container');
  if (!c) return;
  const el = document.createElement('div');
  el.className = 'toast' + (cls ? ` ${cls}` : '');
  el.innerHTML = `<div class="toast-icon">${icon}</div><div><div class="toast-title">${esc(title)}</div><div class="toast-msg">${esc(msg)}</div><div class="toast-meta">${esc(time)}</div></div>`;
  c.appendChild(el);
  setTimeout(() => { el.style.animation = 'toastOut .3s ease forwards'; setTimeout(() => el.remove(), 310); }, 4000);
  while (c.children.length > 5) c.removeChild(c.firstChild);
}

// ─── Utils ────────────────────────────────────────────────
function esc(s) {
  if (s == null) return '';
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function _now() { return new Date().toTimeString().slice(0, 8); }
