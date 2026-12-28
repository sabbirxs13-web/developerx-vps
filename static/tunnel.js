/* DeveloperX Tunnel Manager — Cloudflare/localtunnel/serveo/localhost.run/bore/ngrok
   Low RAM: poll shudhu window khola thakle, log cap backend-e. */
(function () {
'use strict';
if (window.parent !== window) return; // iframe view-te na, shudhu main desktop-e
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let pollT = null, state = {providers: [], tunnels: [], panel_port: null};

const css = document.createElement('style');
css.textContent = `
#dxTunnelWin{position:fixed;inset:0;z-index:9990;display:none;align-items:center;justify-content:center;background:rgba(5,8,18,.45);backdrop-filter:blur(6px)}
#dxTunnelWin.open{display:flex}
.dx-tun-card{width:min(680px,94vw);max-height:90vh;overflow:auto;background:linear-gradient(160deg,rgba(30,34,48,.90),rgba(17,20,32,.92));backdrop-filter:blur(20px) saturate(1.25);border:1px solid rgba(255,255,255,.15);border-radius:18px;box-shadow:0 30px 80px rgba(0,0,0,.6);color:#e5e7eb;font-family:system-ui,-apple-system,sans-serif}
.dx-tun-head{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid rgba(255,255,255,.08);position:sticky;top:0;background:inherit;border-radius:18px 18px 0 0}
.dx-tun-head h2{font-size:16px;margin:0;flex:1}
.dx-tun-body{padding:16px 18px}
.dx-tun-urlbar{position:sticky;top:57px;z-index:3;display:flex;gap:8px;align-items:center;padding:10px 18px;background:rgba(15,20,32,.96);border-bottom:1px solid rgba(255,255,255,.1)}
.dx-tun-urlbar .dot{width:9px;height:9px;border-radius:50%;background:#64748b;flex:none}
.dx-tun-urlbar.live .dot{background:#34d399}
.dx-tun-urlbar input{flex:1;min-width:0;background:#0c0e16;border:1px solid #262b3a;color:#e5e7eb;border-radius:8px;padding:8px 10px;font-size:13px}
.dx-tun-urlbar button{border:none;border-radius:8px;padding:8px 13px;font-weight:700;cursor:pointer;background:#0284c7;color:#fff}
.dx-tun-urlbar button:disabled{opacity:.4;cursor:not-allowed}
.dx-tun-warn{background:rgba(245,158,11,.12);border:1px solid rgba(245,158,11,.4);color:#fcd34d;border-radius:12px;padding:10px 12px;font-size:12.5px;line-height:1.55;margin-bottom:14px}
.dx-tun-row{display:flex;gap:10px;flex-wrap:wrap;align-items:end;margin-bottom:14px}
.dx-tun-row label{font-size:11px;color:#9ca3af;display:block;margin-bottom:5px;text-transform:uppercase;letter-spacing:.06em}
.dx-tun-row select{min-width:min(230px,72vw);flex:1 1 220px}.dx-tun-row input,.dx-tun-row select{background:#0c0e16;border:1px solid #262b3a;color:#e5e7eb;border-radius:10px;padding:10px 12px;font-size:14px;outline:none;color-scheme:dark}
.dx-tun-row input:focus,.dx-tun-row select:focus{border-color:#38bdf8}
.dx-tun-btn{border:none;border-radius:10px;padding:10px 18px;font-weight:700;cursor:pointer;font-size:13.5px}
.dx-tun-start{background:linear-gradient(135deg,#0ea5e9,#6366f1);color:#fff}
.dx-tun-stop{background:rgba(239,68,68,.16);color:#fca5a5;border:1px solid rgba(239,68,68,.45)}
.dx-tun-btn:disabled{opacity:.45;cursor:not-allowed}
.dx-tun-prov{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:9px;margin-bottom:14px}
.dx-tun-p{border:1px solid rgba(255,255,255,.1);border-radius:12px;padding:10px 12px;cursor:pointer;background:rgba(255,255,255,.03)}
.dx-tun-p.sel{border-color:#38bdf8;background:rgba(56,189,248,.1)}
.dx-tun-p b{font-size:13px;display:block;margin-bottom:4px}
.dx-tun-p small{color:#9ca3af;font-size:11px;line-height:1.5;display:block}
.dx-tun-badge{font-size:10px;padding:2px 7px;border-radius:99px;background:rgba(16,185,129,.18);color:#6ee7b7}
.dx-tun-badge.no{background:rgba(239,68,68,.16);color:#fca5a5}
.dx-tun-badge.tok{background:rgba(245,158,11,.18);color:#fcd34d}
.dx-tun-url{display:flex;gap:8px;align-items:center;background:rgba(16,185,129,.1);border:1px solid rgba(16,185,129,.4);border-radius:12px;padding:11px 13px;margin-bottom:12px;flex-wrap:wrap}
.dx-tun-url a{color:#6ee7b7;font-weight:700;word-break:break-all;flex:1;min-width:200px}
.dx-tun-log{background:#07090f;border:1px solid rgba(255,255,255,.08);border-radius:12px;padding:11px 13px;font-family:ui-monospace,monospace;font-size:11.5px;line-height:1.65;color:#a5b4fc;max-height:190px;overflow:auto;white-space:pre-wrap;word-break:break-all}
.dx-tun-x{background:rgba(255,255,255,.08);border:none;color:#e5e7eb;width:30px;height:30px;border-radius:50%;cursor:pointer;font-size:14px}
`;
document.head.appendChild(css);

const win = document.createElement('div');
win.id = 'dxTunnelWin';
win.innerHTML = `<div class="dx-tun-card" role="dialog" aria-label="Tunnel Manager">
  <div class="dx-tun-head"><span style="font-size:20px">🌐</span><h2>Tunnel Manager</h2>
  <span id="dxTunStatus" style="font-size:12px;color:#9ca3af"></span>
  <button class="dx-tun-x" id="dxTunClose" title="Close" aria-label="Close Tunnel Manager">✕</button></div>
  <div class="dx-tun-urlbar" id="dxTunUrlBar"><span class="dot"></span><input id="dxTunUrlInput" readonly value="Tunnel off — Run dile public URL ekhane asbe" aria-label="Tunnel public URL"><button id="dxTunBarCopy" disabled>Copy</button><button id="dxTunBarOpen" disabled>Open</button></div>
  <div class="dx-tun-body">
    <div class="dx-tun-warn">⚠️ <b>Public URL mane link jana jekeu dhukte parbe.</b> Website-er port (3000/8000) expose koro. Panel-er nijer port expose korle login page-o public hobe — tokhon alada confirm chaibe. Tunnel default <b>off</b>, Stop dile URL sathe sathe more jabe.</div>
    <div class="dx-tun-prov" id="dxTunProv"></div>
    <div class="dx-tun-row">
      <div style="flex:1;min-width:240px"><label>Local URL (jekono)</label>
        <input id="dxTunLocalUrl" type="text" value="http://localhost:3000" placeholder="http://localhost:3000/path ba 127.0.0.1:8000" style="width:100%;box-sizing:border-box" autocomplete="off" spellcheck="false">
        <div id="dxTunParse" style="font-size:11.5px;color:#93c5fd;margin-top:6px"></div>
        <div style="margin-top:7px;display:flex;gap:6px;flex-wrap:wrap">
          ${[3000,8000,5000,5173].map(n=>`<button type="button" class="dx-tun-chip" data-port="${n}" style="background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.14);color:#cbd5e1;border-radius:99px;padding:4px 11px;cursor:pointer;font-size:11.5px">localhost:${n}</button>`).join('')}
        </div></div>
      <div><label>Tunnel select</label><select id="dxTunSel"></select></div>
      <button class="dx-tun-btn dx-tun-start" id="dxTunStart">▶ Run Tunnel</button>
      <button class="dx-tun-btn dx-tun-stop" id="dxTunStop" disabled>■ Stop</button>
    </div>
    <div id="dxTunUrl"></div>
    <label style="font-size:11px;color:#9ca3af;text-transform:uppercase;letter-spacing:.06em">Logs</label>
    <div class="dx-tun-log" id="dxTunLog">Tunnel off ache. Local URL likhe tunnel select kore Run dao.</div>
  </div></div>`;
document.body.appendChild(win);

const $ = id => document.getElementById(id);
function toast(msg, ok) {
  if (window.Toast) Toast.fire({icon: ok === false ? 'error' : 'success', title: msg});
}
function parseLocalUrl(raw) {
  let v = String(raw || '').trim();
  if (!v) return {error: 'Local URL dao, jemon http://localhost:3000'};
  if (!v.includes('://')) v = 'http://' + v;
  let u; try { u = new URL(v); } catch (e) { return {error: 'URL thik na — jemon http://localhost:3000/path'}; }
  if (!['http:', 'https:'].includes(u.protocol)) return {error: 'Shudhu http/https local URL'};
  const host = u.hostname.toLowerCase();
  const priv = host === 'localhost' || host === '127.0.0.1' || host === '::1' || host.endsWith('.local') ||
    /^10\./.test(host) || /^192\.168\./.test(host) || /^172\.(1[6-9]|2\d|3[01])\./.test(host);
  if (!priv) return {error: 'Shudhu local/private URL (localhost, 127.0.0.1, 192.168.x.x) — public site na'};
  const port = u.port ? parseInt(u.port, 10) : (u.protocol === 'https:' ? 443 : 80);
  const path = (u.pathname || '/') + u.search;
  return {scheme: u.protocol.slice(0, -1), host, port, path,
          target: u.protocol + '//' + host + ':' + port + path};
}
function showParse() {
  const r = parseLocalUrl($('dxTunLocalUrl').value), el = $('dxTunParse');
  el.textContent = r.error ? '⚠️ ' + r.error
    : 'Forward hobe → ' + r.target + '  (host ' + r.host + ' · port ' + r.port + ' · path ' + r.path + ')';
  el.style.color = r.error ? '#fca5a5' : '#93c5fd';
  return r;
}
function current() {
  const p = $('dxTunSel').value, r = parseLocalUrl($('dxTunLocalUrl').value);
  return state.tunnels.find(t => t.provider === p && !r.error && t.port === r.port && t.host === r.host) ||
         state.tunnels.find(t => t.status === 'running' || t.status === 'starting');
}
function visibleProviders() {
  // Clean list: localtunnel hidden; ngrok shudhu token set thakle.
  return state.providers.filter(p => p.id !== 'localtunnel' && (p.id !== 'ngrok' || p.token_set));
}
function render() {
  const prov = $('dxTunProv'), sel = $('dxTunSel'), keep = sel.value;
  const providers = visibleProviders();
  const available = providers.filter(p => p.installed && (p.id !== 'ngrok' || p.token_set));
  const selected = available.some(p => p.id === keep) ? keep : (available[0] ? available[0].id : '');
  prov.innerHTML = (providers.length ? (available.length ? '' : '<div class="dx-tun-p" aria-disabled="true"><b>No tunnel providers available</b><small>Ei server-e usable tunnel provider nai.</small></div>') + providers.map(p => {
    const ok = p.installed && (p.id !== 'ngrok' || p.token_set);
    return `<div class="dx-tun-p ${p.id === selected ? 'sel' : ''}" data-p="${p.id}" ${ok ? '' : 'aria-disabled="true" style="opacity:.55;cursor:not-allowed"'}>
      <b>${esc(p.name)}${p.token ? ' <span class="dx-tun-badge tok">token set</span>' : ''}${p.installed ? '' : ' <span class="dx-tun-badge no">unavailable</span>'}</b>
      <small>${esc(p.note)}</small></div>`;}).join('')
    : '<div class="dx-tun-p" aria-disabled="true"><b>No tunnel providers available</b><small>Ei server-e kono tunnel binary/provider paoa jayni.</small></div>');
  sel.innerHTML = available.length ? available.map(p =>
    `<option value="${p.id}">${esc(p.name)}${p.token ? ' (token)' : ''}</option>`).join('')
    : '<option value="">No providers available</option>';
  sel.value = selected; sel.disabled = !available.length;
  prov.querySelectorAll('.dx-tun-p[data-p]').forEach(el => el.onclick = () => {
    if (!available.some(p => p.id === el.dataset.p)) return;
    sel.value = el.dataset.p; render(); });
  const t = current();
  const running = t && (t.status === 'running' || t.status === 'starting');
  $('dxTunStart').disabled = !!running || !available.length;
  $('dxTunStop').disabled = !running;
  $('dxTunStatus').textContent = running ? (t.url ? '● Live' : '● Start hocche…') : (available.length ? '○ Off' : '○ No providers');
  $('dxTunStatus').style.color = running ? '#6ee7b7' : '#9ca3af';
  const fwd = t && (t.forwarded_url || t.url);
  const bar = $('dxTunUrlBar'), barIn = $('dxTunUrlInput');
  if (bar && barIn) {
    const live = !!(t && t.url);
    bar.classList.toggle('live', live);
    barIn.value = live ? fwd : (running ? 'Tunnel start hocche… public URL asche' : 'Tunnel off — Run dile public URL ekhane asbe');
    $('dxTunBarCopy').disabled = !live;
    $('dxTunBarOpen').disabled = !live;
    $('dxTunBarCopy').onclick = async () => { try { await navigator.clipboard.writeText(fwd); toast('Tunnel URL copy hoyeche'); } catch(e){ prompt('Copy koro:', fwd); } };
    $('dxTunBarOpen').onclick = () => window.open(fwd.startsWith('http') ? fwd : 'http://' + fwd, '_blank', 'noopener');
  }
  $('dxTunUrl').innerHTML = t && t.url ? `<div class="dx-tun-url">
      <div style="flex:1;min-width:220px"><a href="${esc(fwd.startsWith('http') ? fwd : 'http://' + fwd)}" target="_blank" rel="noopener">${esc(fwd)}</a>
      <div style="font-size:11.5px;color:#a7f3d0;margin-top:4px">↪ forward hocche: ${esc(t.target || '')} · ${esc(t.path_note || '')}</div></div>
      <button class="dx-tun-btn dx-tun-start" id="dxTunCopy">Copy</button>
      <a class="dx-tun-btn dx-tun-start" style="text-decoration:none" href="${esc(fwd.startsWith('http') ? fwd : 'http://' + fwd)}" target="_blank" rel="noopener">Open</a></div>`
    : (t && t.target ? `<div style="font-size:12px;color:#93c5fd;margin-bottom:10px">↪ ${esc(t.provider)} → ${esc(t.target)} start hocche…</div>` : '');
  const cp = $('dxTunCopy');
  if (cp) cp.onclick = async () => {
    try { await navigator.clipboard.writeText(fwd); toast('Tunnel URL copy hoyeche'); }
    catch (e) { prompt('Copy koro:', fwd); }
  };
  if (t && t.logs && t.logs.length) {
    const log = $('dxTunLog');
    log.textContent = t.logs.join('\n');
    log.scrollTop = log.scrollHeight;
  }
}
async function refresh() {
  try {
    const r = await fetch('/api/tunnels');
    const d = await r.json();
    if (d.status === 'success') { state = d; render(); }
  } catch (e) {}
}
async function start(confirmPanel) {
  const provider = $('dxTunSel').value, parsed = showParse();
  if (!provider) { toast('No tunnel providers available', false); return; }
  if (parsed.error) { toast(parsed.error, false); return; }
  $('dxTunStart').disabled = true;
  $('dxTunLog').textContent = 'Tunnel start hocche… URL ashte 5–15 second lagte pare.';
  try {
    const r = await fetch('/api/tunnels/start', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({provider, local_url: parsed.target, confirm_panel: !!confirmPanel})});
    const d = await r.json();
    if (d.need_confirm) {
      if (confirm(d.msg)) return start(true);
      $('dxTunStart').disabled = false; return;
    }
    if (d.status !== 'success') { toast(d.msg || 'Tunnel start hoyni', false); $('dxTunLog').textContent = d.msg || ''; }
    else if (d.tunnel && d.tunnel.url) toast('Tunnel live: ' + d.tunnel.url);
    else if (d.tunnel && d.tunnel.status === 'exited') toast('Tunnel beriye geche — log dekho', false);
  } catch (e) { toast('Network error', false); }
  await refresh();
}
async function stop() {
  const t = current(); if (!t) return;
  try {
    await fetch('/api/tunnels/stop', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({provider: t.provider, port: t.port, local_url: t.target})});
    toast('Tunnel bondho — public URL ar kaj korbe na');
  } catch (e) {}
  await refresh();
}
let returnFocus = null;
function open() {
  if (!win.classList.contains('open')) returnFocus = document.activeElement;
  win.classList.add('open');
  setTimeout(() => { const c = $('dxTunClose'); if (c) c.focus({preventScroll: true}); }, 30);
  refresh();
  clearInterval(pollT);
  pollT = setInterval(() => { if (!document.hidden && win.classList.contains('open')) refresh(); }, 2500);
}
function close() {
  win.classList.remove('open'); clearInterval(pollT);
  /* Round17: focus exact opener-e (dock Tunnel tile), body-te na */
  let t = returnFocus;
  if (!t || t === document.body || !document.contains(t))
    t = document.querySelector('#macDockPinned button[data-app="tunnel"]');
  returnFocus = null;
  if (t) { try { t.focus({preventScroll: true}); } catch (e) {} }
}
win.addEventListener('keydown', e => {
  if (e.key === 'Escape') { e.preventDefault(); close(); return; }
  if (e.key !== 'Tab') return;
  const f = [...win.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),a[href]')]
    .filter(el => el.offsetParent !== null);
  if (!f.length) return;
  const i = f.indexOf(document.activeElement);
  e.preventDefault();
  f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
});
$('dxTunClose').onclick = close;
win.addEventListener('click', e => { if (e.target === win) close(); });
$('dxTunStart').onclick = () => start(false);
$('dxTunStop').onclick = stop;
$('dxTunSel').onchange = render;
$('dxTunLocalUrl').oninput = () => { showParse(); };
document.querySelectorAll('.dx-tun-chip').forEach(c => c.onclick = () => {
  $('dxTunLocalUrl').value = 'http://localhost:' + c.dataset.port; showParse(); render(); });
showParse();
window.dxTunnelOpen = open;
window.dxTunnel = open;
window.dxTunnelToggle = async function(){
  open();
  await refresh();
  const t = current();
  if (t && (t.status === 'running' || t.status === 'starting')) await stop();
  else await start(false);
};

/* Desktop icon + Dock button (macOS shell thakle dock-e, na hole desktop-e) */
function addLaunchers() {
  const desk = document.querySelector('.pc-icons, #pcIcons, .desktop-icons');
  if (desk && !desk.querySelector('[data-app="tunnel"]')) {
    const ic = document.createElement('div');
    ic.className = 'pc-icon'; ic.dataset.app = 'tunnel'; ic.title = 'Double-click to open';
    ic.innerHTML = '<div class="pc-ico bg-gradient-to-br from-[#f97316] to-[#db2777]"><i class="fas fa-globe"></i></div><span>Tunnel</span>';
    ic.ondblclick = open; ic.onclick = e => { if (e.detail === 0) open(); };
    desk.appendChild(ic);
  }
}
addLaunchers();
new MutationObserver(() => addLaunchers()).observe(document.body, {childList: true, subtree: false});
setTimeout(addLaunchers, 800);
})();
