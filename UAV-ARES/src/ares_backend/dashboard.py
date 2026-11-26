"""A small self-contained status page served at ``/``.

It needs no internet and no build step, so it also works inside the VM. It is a
fallback and a debugging aid: the team's real dashboard talks to the same API
(``/api/...`` and ``/ws``).
"""

DASHBOARD_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ARES monitor</title>
<style>
:root{color-scheme:light dark;--bg:#0f1720;--fg:#e6edf3;--mut:#8b98a5;--card:#18232f;--line:#2a3948;--ok:#2ea043;--warn:#d29922;--crit:#f85149;--info:#58a6ff}
@media (prefers-color-scheme:light){:root{--bg:#f6f8fa;--fg:#1f2328;--mut:#59636e;--card:#fff;--line:#d1d9e0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,sans-serif}
header{display:flex;gap:12px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:16px;margin:0}.pill{padding:2px 10px;border-radius:99px;border:1px solid var(--line);font-size:12px}
.ok{color:var(--ok)}.warn{color:var(--warn)}.crit{color:var(--crit)}.mut{color:var(--mut)}
main{display:grid;grid-template-columns:minmax(300px,1fr) minmax(300px,1fr);gap:12px;padding:12px 16px}
@media (max-width:900px){main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.card h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut);margin:0 0 8px}
.kv{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.kv div span{display:block;font-size:11px;color:var(--mut)}
.kv div b{font-size:17px;font-variant-numeric:tabular-nums}
svg{width:100%;height:320px;background:var(--bg);border-radius:6px}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:5px 6px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;color:var(--mut);text-transform:uppercase}tr.active td:first-child{border-left:3px solid var(--crit)}
.full{grid-column:1/-1}.sev-CRITICAL{color:var(--crit);font-weight:600}.sev-WARNING{color:var(--warn);font-weight:600}.sev-INFO{color:var(--info)}
</style></head><body>
<header><h1>ARES monitor</h1><span id="conn" class="pill">connecting&hellip;</span>
<span id="age" class="pill mut">no telemetry yet</span><span id="alertpill" class="pill">0 active alerts</span>
<span class="mut" id="src"></span></header>
<main>
<section class="card"><h2>Aircraft</h2><div class="kv" id="kv"></div></section>
<section class="card"><h2>Position and mission</h2><svg id="map" viewBox="0 0 600 320" preserveAspectRatio="xMidYMid meet"></svg></section>
<section class="card full"><h2>Alerts</h2>
<table><thead><tr><th>Severity</th><th>Rule</th><th>State</th><th>Flight time</th><th>What happened</th><th>Affected waypoint</th><th>Mission impact</th></tr></thead>
<tbody id="alerts"><tr><td colspan="7" class="mut">No alerts.</td></tr></tbody></table></section>
<section class="card full"><h2>Pipeline</h2><pre id="status" class="mut" style="margin:0;white-space:pre-wrap"></pre></section>
</main>
<script>
const S={tel:null,age:null,alerts:[],mission:[],track:[],status:null,t0:performance.now()};
const $=id=>document.getElementById(id);
const f=(v,d=1)=>v==null?'--':Number(v).toFixed(d);
function render(){
 const t=S.tel||{};const kv=[['Mode',t.flight_mode||'--'],['Armed',t.armed==null?'--':(t.armed?'yes':'no')],['Vehicle',t.vehicle_type||'--'],
 ['Ground speed',f(t.groundspeed_fused)+' m/s'],['Airspeed',f(t.airspeed)+' m/s'],['Altitude',f(t.alt_relative)+' m'],
 ['GPS fix',t.gps_fix_type==null?'--':t.gps_fix_type+' ('+(t.satellites_visible??'--')+' sats)'],['Cross-track',f(t.cross_track_m)+' m'],['Course',t.course_status||'--']];
 $('kv').innerHTML=kv.map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('');
 const age=S.age==null?null:S.age+(performance.now()-S.t0)/1000;
 const ap=$('age');ap.textContent=age==null?'no telemetry yet':'telemetry '+age.toFixed(1)+' s old';ap.className='pill '+(age==null?'mut':age>3?'crit':'ok');
 const act=S.alerts.filter(a=>a.active).length;const pill=$('alertpill');pill.textContent=act+' active alert'+(act==1?'':'s');pill.className='pill '+(act?'crit':'ok');
 $('alerts').innerHTML=S.alerts.length?S.alerts.map(a=>{const w=a.affected_waypoint;const tc=a.telemetry_context||{};
  return `<tr class="${a.active?'active':''}"><td class="sev-${a.severity}">${a.severity||''}</td><td>${a.rule_id||''}<div class="mut">${a.source||''}</div></td>
  <td>${a.state||''}</td><td>${f(a.last_flight_time_s)} s</td><td>${esc(a.description||'')}</td>
  <td>${w?esc(w.name)+' ('+f(w.distance_m,0)+' m)':'<span class="mut">'+esc(a.affected_waypoint_reason||'--')+'</span>'}</td><td>${esc(a.impact||'')}</td></tr>`}).join('')
  :'<tr><td colspan="7" class="mut">No alerts.</td></tr>';
 drawMap();
 $('status').textContent=S.status?JSON.stringify({running:S.status.running,records:S.status.records_total,feed:S.status.feed_file,detector:S.status.detector,mission_impact:S.status.mission_impact,last_error:S.status.last_error},null,1):'';
 $('src').textContent=S.status&&S.status.feed_file?S.status.feed_file.split('/').pop():'';
}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function drawMap(){
 const pts=[...S.track];S.mission.forEach(w=>pts.push([w.lat,w.lon]));if(!pts.length){$('map').innerHTML='';return}
 let la=pts.map(p=>p[0]),lo=pts.map(p=>p[1]);const minLa=Math.min(...la),maxLa=Math.max(...la),minLo=Math.min(...lo),maxLo=Math.max(...lo);
 const k=Math.cos((minLa+maxLa)/2*Math.PI/180),W=600,H=320,pad=24;
 const dx=Math.max((maxLo-minLo)*k,1e-6),dy=Math.max(maxLa-minLa,1e-6),sc=Math.min((W-2*pad)/dx,(H-2*pad)/dy);
 const X=lon=>pad+((lon-minLo)*k)*sc+((W-2*pad)-dx*sc)/2,Y=lat=>H-pad-((lat-minLa))*sc-((H-2*pad)-dy*sc)/2;
 let s='';if(S.mission.length>1)s+=`<polyline fill="none" stroke="#58a6ff" stroke-width="1.5" stroke-dasharray="5 4" points="${S.mission.map(w=>X(w.lon)+','+Y(w.lat)).join(' ')}"/>`;
 S.mission.forEach(w=>s+=`<circle cx="${X(w.lon)}" cy="${Y(w.lat)}" r="4" fill="#58a6ff"/><text x="${X(w.lon)+6}" y="${Y(w.lat)-6}" font-size="11" fill="#8b98a5">${esc(w.name)}</text>`);
 if(S.track.length>1)s+=`<polyline fill="none" stroke="#2ea043" stroke-width="2" points="${S.track.map(p=>X(p[1])+','+Y(p[0])).join(' ')}"/>`;
 S.alerts.filter(a=>a.active&&a.telemetry_context&&a.telemetry_context.lat!=null).forEach(a=>{const c=a.telemetry_context;s+=`<circle cx="${X(c.lon)}" cy="${Y(c.lat)}" r="9" fill="none" stroke="#f85149" stroke-width="2"/>`});
 const last=S.track[S.track.length-1];if(last)s+=`<circle cx="${X(last[1])}" cy="${Y(last[0])}" r="5" fill="#f0883e"/>`;
 $('map').innerHTML=s;
}
function applyTel(m){S.tel=m.data;S.age=m.age_s;S.t0=performance.now();if(m.data&&m.data.lat!=null&&!(m.data.lat==0&&m.data.lon==0)){S.track.push([m.data.lat,m.data.lon]);if(S.track.length>2000)S.track.shift()}}
function upsert(ep){if(!ep)return;const i=S.alerts.findIndex(a=>a.alert_id===ep.alert_id);if(i>=0)S.alerts[i]=ep;else S.alerts.unshift(ep)}
function snapshot(m){S.tel=m.telemetry.data;S.age=m.telemetry.age_s;S.t0=performance.now();S.alerts=m.alerts.alerts;S.mission=m.mission.waypoints;S.track=m.track;S.status=m.status}
let ws,poll;
function connect(){
 const url=(location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws';ws=new WebSocket(url);
 ws.onopen=()=>{$('conn').textContent='live';$('conn').className='pill ok';if(poll){clearInterval(poll);poll=null}};
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.type==='snapshot')snapshot(m);else if(m.type==='telemetry')applyTel(m);else if(m.type==='alert')upsert(m.episode);else if(m.type==='status')S.status=m.status;render()};
 ws.onclose=()=>{$('conn').textContent='connection lost - retrying';$('conn').className='pill crit';if(!poll)poll=setInterval(fallback,1500);setTimeout(connect,2000)};
}
async function fallback(){try{const [t,a,s]=await Promise.all([fetch('/api/telemetry/latest'),fetch('/api/alerts'),fetch('/api/status')]);
 applyTel(await t.json());S.alerts=(await a.json()).alerts;S.status=await s.json();render()}catch(e){}}
setInterval(render,500);connect();render();
</script></body></html>
"""
