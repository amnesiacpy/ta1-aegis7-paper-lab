const money = v => Number.isFinite(Number(v)) ? Number(v).toLocaleString(undefined,{style:'currency',currency:'USD',maximumFractionDigits:2}) : '—';
const num = v => Number.isFinite(Number(v)) ? Number(v).toLocaleString(undefined,{maximumFractionDigits:8}) : '—';
async function get(path){const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw new Error(`${path}: HTTP ${r.status}`);return r.json()}
async function refresh(){
  try{
    const [mode,state,health,cvar,audit]=await Promise.all([get('/api/mode'),get('/api/state'),get('/health'),get('/api/cvar'),get('/api/audit/tail?n=20')]);
    document.querySelector('#mode').textContent=mode.mode;
    document.querySelector('#health').textContent=health.status==='ok'?'Feed active':health.status;
    document.querySelector('.dot').style.background=health.status==='ok'?'#6dd6c2':'#f2bd67';
    document.querySelector('#equity').textContent=money(state.equity);
    document.querySelector('#cash').textContent=money(state.cash);
    document.querySelector('#gross').textContent=(Number(state.gross_exposure_ratio||0)*100).toFixed(2)+'%';
    document.querySelector('#kill').textContent=state.kill_switch?'HALTED':'CLEAR';
    document.querySelector('#killReason').textContent=state.kill_reason||'No active halt reason';
    document.querySelector('#tickAge').textContent=health.last_tick_age_s==null?'Waiting for first tick':health.last_tick_age_s+' s';
    document.querySelector('#pollError').textContent=health.last_poll_error||'No current poll error';
    document.querySelector('#seq').textContent=state.seq;
    document.querySelector('#updated').textContent=health.last_tick_age_s==null?'Waiting for first tick':`Updated ${new Date().toLocaleTimeString()}`;
    const symbols=[...new Set([...Object.keys(state.last_price||{}),...Object.keys(state.positions||{})])];
    document.querySelector('#positions').innerHTML=symbols.length?symbols.map(s=>{const p=state.positions[s]||{};return `<tr><td>${s}</td><td>${money(state.last_price[s])}</td><td>${num(p.qty||0)}</td><td>${money(p.avg_price||0)}</td><td>${money(p.market_value||0)}</td><td>${money(p.unrealized||0)}</td></tr>`}).join(''):'<tr><td colspan="6">Waiting for public market data…</td></tr>';
    const risks=cvar.cvar_95_by_symbol_est||{};
    document.querySelector('#risk').innerHTML=Object.keys(risks).map(s=>`<p><strong>${s}</strong>: ${risks[s]==null?'Warming up':(Number(risks[s])*100).toFixed(3)+'%'}</p>`).join('')||'Waiting for observations.';
    document.querySelector('#audit').textContent=(audit.records||[]).map(x=>JSON.stringify(x)).join('\n')||'No audit events yet.';
  }catch(e){document.querySelector('#health').textContent='API unavailable';document.querySelector('#pollError').textContent=e.message}
}
refresh();setInterval(refresh,15000);
