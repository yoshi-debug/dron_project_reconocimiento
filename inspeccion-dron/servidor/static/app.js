const $ = s => document.querySelector(s);
// La autenticación del navegador va en una cookie HttpOnly (el JavaScript no puede leerla):
// no hay tokens en la URL, en el almacenamiento del navegador ni en este código.
const hdr = () => ({});
const q = () => '';
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const nf = new Intl.NumberFormat('es-PE', { maximumFractionDigits: 1 });
const RIESGO = { bajo: 'Bajo', medio: 'Medio', alto: 'Alto' };

// ------------------------------------------------------------- pestañas
function mostrar(v) {
  $('#vista-panel').hidden = v !== 'panel'; $('#vista-envio').hidden = v !== 'envio';
  $('#tab-panel').setAttribute('aria-selected', v === 'panel'); $('#tab-envio').setAttribute('aria-selected', v === 'envio');
  try { localStorage.setItem('vista', v); } catch (e) {}
  if (v === 'envio') cargar();
}
$('#tab-panel').onclick = () => mostrar('panel');
$('#tab-envio').onclick = () => mostrar('envio');

// ------------------------------------------------------------- formato
function tiempo(s) {
  if (s == null) return '—';
  s = Math.round(s); const m = Math.floor(s / 60), r = s % 60;
  return m ? `${m} min ${String(r).padStart(2, '0')} s` : `${r} s`;
}
function distancia(m) {
  if (m == null) return '—';
  return m >= 1000 ? `${nf.format(m / 1000)} km` : `${nf.format(m)} m`;
}

// ------------------------------------------------------------- panel
let grupoActual = null, refresco = null;

async function cargarGrupos() {
  try {
    const r = await fetch('/api/dashboard', { headers: hdr() });
    if (!r.ok) throw new Error(r.status);
    const gs = await r.json();
    const sel = $('#recorrido');
    if (!gs.length) { sel.innerHTML = ''; $('#panel').innerHTML = '<div class="card vacio">Aún no hay vuelos procesados. Envía uno en la pestaña «Enviar vuelo» o sincroniza la estación de tierra.</div>'; return; }
    let guardado = null; try { guardado = localStorage.getItem('grupo'); } catch (e) {}
    const elegido = grupoActual || (gs.some(g => g.grupo === guardado) ? guardado : gs[0].grupo);
    sel.innerHTML = gs.map(g => `<option value="${esc(g.grupo)}" ${g.grupo === elegido ? 'selected' : ''}>${esc(g.nombre)} · ${g.vuelos} vuelo${g.vuelos > 1 ? 's' : ''}</option>`).join('');
    cargarPanel(elegido);
  } catch (e) { $('#panel').innerHTML = `<div class="card vacio">No se pudo cargar el panel (${esc(e.message)}). ¿Se cerró la sesión? Recarga la página.</div>`; }
}
$('#recorrido').onchange = e => cargarPanel(e.target.value);

async function cargarPanel(grupo) {
  grupoActual = grupo; try { localStorage.setItem('grupo', grupo); } catch (e) {}
  const r = await fetch('/api/dashboard/' + encodeURIComponent(grupo), { headers: hdr() });
  if (!r.ok) { $('#panel').innerHTML = `<div class="card vacio">Error ${r.status}</div>`; return; }
  const d = await r.json();
  $('#meta').textContent = `Tipo de ruta: ${d.tipo_ruta.replace('_', ' ')} · actualizado ${new Date().toLocaleTimeString('es-PE')}`;
  $('#panel').innerHTML = render(d);
  clearTimeout(refresco); refresco = setTimeout(cargarGrupos, 30000);
}

function render(d) {
  const k = d.kpis, dc = d.decision;
  const icono = { recomendable: '✓', precaucion: '!', no_recomendable: '✕' }[dc.veredicto];
  const viables = k.tramos_por_riesgo.bajo;
  const tiles = [
    ['Tiempo de vuelo', tiempo(k.tiempo_vuelo_s), `${k.vuelos} vuelo(s) · ${tiempo(k.tiempo_analizado_s)} con video`],
    ['Distancia (GPS)', distancia(k.distancia_m), `GPS en ${nf.format(k.pct_gps)} % de los fotogramas`],
    ['Tramos viables', `${viables} de ${k.tramos}`, `${nf.format(k.pct_viable)} % del tiempo analizado · ${distancia(k.distancia_por_riesgo.bajo)}`],
    ['Precipicios', k.tramos_con_precipicio, k.frames_precipicio ? `${k.frames_precipicio} fotogramas confirmados` : 'ninguno confirmado'],
    ['Personas', `máx. ${k.personas_max}`, `aglomeración en ${k.frames_aglomeracion} fotogramas`],
    ['Obstáculos', k.obstaculos, `${k.frames_terreno_peligroso} fotogramas de terreno peligroso`],
    ['Vehículos', k.frames_vehiculos, 'fotogramas con vehículos'],
    ['Batería usada', k.bateria_consumida_pct != null ? `${nf.format(k.bateria_consumida_pct)} %` : '—',
      k.altitud_max_m != null ? `altitud máx. ${nf.format(k.altitud_max_m)} m` : ''],
    ['Incidencias', k.incidencias, 'paradas, errores de aterrizaje…'],
  ];
  return `
  <div class="card veredicto ${dc.veredicto}">
    <div class="icono" aria-hidden="true">${icono}</div>
    <div>
      <small>Veredicto para ruta ${esc(d.tipo_ruta.replace('_', ' '))}</small>
      <h2>${esc(dc.texto)}</h2>
      <ul>${dc.motivos.map(m => `<li>${esc(m)}</li>`).join('')}</ul>
      <div class="avisos">${dc.avisos.map(esc).join('<br>')}</div>
    </div>
  </div>
  <div class="kpis">${tiles.map(([et, v, det]) => `<div class="kpi"><div class="et">${et}</div><div class="v">${esc(v)}</div><div class="d">${esc(det)}</div></div>`).join('')}</div>
  <div class="grid2">
    <div class="card"><h2>Ruta por nivel de riesgo</h2>${mapa(d)}${leyenda()}</div>
    <div class="card"><h2>Tramos viables</h2>${franjas(d)}
      <h2 style="margin-top:18px">Terreno observado</h2>${terreno(d.terreno)}</div>
  </div>
  <div class="card"><h2>Detalle por tramo</h2><div class="tabla">${tabla(d.tramos)}</div></div>
  <div class="card"><h2>Hallazgos críticos</h2>${galeria(d.criticos)}</div>`;
}

function leyenda() {
  return `<div class="leyenda">${['bajo', 'medio', 'alto'].map(r => `<span><i style="background:var(--${r})"></i>${RIESGO[r]}${r === 'bajo' ? ' (viable)' : ''}</span>`).join('')}<span><i style="background:var(--alto);border-radius:50%"></i>Hallazgo crítico</span></div>`;
}

function mapa(d) {
  const pts = d.ruta;
  if (pts.length < 2) return '<div class="vacio">Sin posiciones GPS para dibujar la ruta.</div>';
  const lat0 = pts.reduce((a, p) => a + p.lat, 0) / pts.length, kx = Math.cos(lat0 * Math.PI / 180) * 111320, ky = 110540;
  const xy = p => [(p.lon - pts[0].lon) * kx, -(p.lat - pts[0].lat) * ky];
  const P = pts.map(xy), xs = P.map(p => p[0]), ys = P.map(p => p[1]);
  let [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const span = Math.max(x1 - x0, y1 - y0, 10);                 // mínimo 10 m para no exagerar el ruido GPS
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, W = 640, H = 420, pad = 30;
  const s = Math.min((W - 2 * pad) / span, (H - 2 * pad) / span);
  const T = ([x, y]) => [W / 2 + (x - cx) * s, H / 2 + (y - cy) * s];
  let lineas = '', run = [], ant = null;
  const cerrar = () => { if (run.length > 1) lineas += `<polyline points="${run.map(p => p.join(',')).join(' ')}" fill="none" stroke="var(--${ant.riesgo})" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><title>Vuelo ${ant.vuelo} · tramo ${ant.tramo} · riesgo ${ant.riesgo}</title></polyline>`; };
  pts.forEach((p, i) => {
    const t = T(P[i]);
    if (ant && (p.riesgo !== ant.riesgo || p.vuelo !== ant.vuelo)) { if (p.vuelo === ant.vuelo) run.push(t); cerrar(); run = p.vuelo === ant.vuelo ? [run[run.length - 1]] : []; }
    run.push(t); ant = p;
  });
  cerrar();
  const crit = d.criticos.filter(c => c.lat != null).map(c => {
    const [x, y] = T(xy(c));
    return `<circle cx="${x}" cy="${y}" r="6.5" fill="var(--alto)" stroke="var(--card)" stroke-width="2"><title>${esc(c.tipo)} · vuelo ${esc(c.vuelo)} · tramo ${c.tramo}${c.t_vuelo_s != null ? ' · t=' + c.t_vuelo_s + ' s' : ''}</title></circle>`;
  }).join('');
  const [ix, iy] = T(P[0]), [fx, fy] = T(P[P.length - 1]);
  const barra = [5, 10, 20, 50, 100, 200, 500, 1000].find(m => m * s >= 60) || 1000;
  return `<svg class="mapa" viewBox="0 0 ${W} ${H}" role="img" aria-label="Mapa de la ruta coloreado por nivel de riesgo">
    ${lineas}${crit}
    <circle cx="${ix}" cy="${iy}" r="5" fill="var(--card)" stroke="var(--tx)" stroke-width="2"/><text x="${ix + 8}" y="${iy - 8}">Inicio</text>
    <rect x="${fx - 5}" y="${fy - 5}" width="10" height="10" fill="var(--tx)"/><text x="${fx + 8}" y="${fy - 8}">Fin</text>
    <line x1="${W - pad - barra * s}" y1="${H - 14}" x2="${W - pad}" y2="${H - 14}" stroke="var(--tx2)" stroke-width="2"/>
    <text x="${W - pad}" y="${H - 20}" text-anchor="end">${barra} m</text>
    <text x="${pad}" y="${H - 10}">N ↑</text>
  </svg>`;
}

function franjas(d) {
  const porVuelo = {};
  d.tramos.forEach(t => (porVuelo[t.n_vuelo] ??= []).push(t));
  return Object.entries(porVuelo).map(([n, ts]) => {
    const tot = ts.reduce((a, t) => a + (t.duracion_s || 0), 0) || 1;
    return `<div class="fr-et">Vuelo ${n} · ${esc(ts[0].vuelo)}</div><div class="franja">${ts.map(t =>
      `<div class="${t.riesgo}" style="flex:${(t.duracion_s || 0) / tot};background:var(--${t.riesgo})" title="Tramo ${t.tramo}: riesgo ${t.riesgo}, ${tiempo(t.duracion_s)}, ${distancia(t.distancia_m)}">T${t.tramo}</div>`).join('')}</div>`;
  }).join('') + leyenda().replace('<span><i style="background:var(--alto);border-radius:50%"></i>Hallazgo crítico</span>', '');
}

function terreno(t) {
  const tot = Object.values(t).reduce((a, b) => a + b, 0) || 1;
  const max = Math.max(...Object.values(t), 1);
  return Object.entries(t).slice(0, 8).map(([c, n]) => `<div class="barra"><span>${esc(c.replace(/_/g, ' '))}</span>
    <div><div class="b" style="width:${100 * n / max}%" title="${n} fotogramas"></div></div><span class="n">${Math.round(100 * n / tot)} %</span></div>`).join('');
}

function tabla(ts) {
  return `<table><thead><tr><th>Vuelo</th><th>Tramo</th><th>Riesgo</th><th>Duración</th><th>Distancia</th>
    <th>Personas máx.</th><th>Aglomeración</th><th>Vehículos</th><th>Obstáculos</th><th>Precipicio</th><th>Terreno</th><th></th></tr></thead><tbody>${
    ts.map(t => `<tr><td>${t.n_vuelo}</td><td>${t.tramo}</td><td><span class="badge ${t.riesgo}">${RIESGO[t.riesgo]}</span></td>
      <td class="num">${tiempo(t.duracion_s)}</td><td class="num">${distancia(t.distancia_m)}</td><td class="num">${t.personas_max}</td>
      <td class="num">${t.aglomeracion}</td><td class="num">${t.vehiculos}</td><td class="num">${t.obstaculos}</td>
      <td class="num">${t.precipicios ? '⚠ ' + t.precipicios : '—'}</td><td>${esc(t.terreno.replace(/_/g, ' '))}</td>
      <td><a href="${t.informe}${q()}">informe</a></td></tr>`).join('')}</tbody></table>`;
}

function galeria(cs) {
  if (!cs.length) return '<div class="vacio">Sin hallazgos críticos.</div>';
  return `<div class="galeria">${cs.map(c => `<figure><a href="${c.imagen}${q()}" target="_blank"><img loading="lazy" src="${c.imagen}${q()}" alt="${esc(c.tipo)}"></a>
    <figcaption><span class="badge ${c.riesgo}">${esc(c.tipo)}</span><br><small>Vuelo ${esc(c.vuelo)} · tramo ${c.tramo}${c.t_vuelo_s != null ? ' · t=' + c.t_vuelo_s + ' s' : ''}${c.lat != null ? '<br>' + c.lat.toFixed(6) + ', ' + c.lon.toFixed(6) : ''}</small></figcaption></figure>`).join('')}</div>`;
}

// ------------------------------------------------------------- envío (sin cambios)
$('#f').addEventListener('submit', ev => {
  ev.preventDefault();
  const fd = new FormData(ev.target);
  for (const k of ['video_start_epoch_ms', 'nombre']) if (!fd.get(k)) fd.delete(k);
  const xhr = new XMLHttpRequest();
  const bar = $('#subida');
  xhr.open('POST', '/api/vuelos');
  Object.entries(hdr()).forEach(([k, v]) => xhr.setRequestHeader(k, v));
  xhr.upload.onprogress = e => { if (e.lengthComputable) bar.value = e.loaded / e.total; };
  xhr.onload = () => {
    $('#btn').disabled = false; bar.hidden = true;
    let r = {}; try { r = JSON.parse(xhr.responseText); } catch (e) {}
    $('#msg').innerHTML = xhr.status === 202
      ? `<span class="listo">Recibido: ${esc(r.id)}. Procesando…</span>`
      : `<span class="error">Error ${xhr.status}: ${esc(r.detail || xhr.responseText)}</span>`;
    cargar();
  };
  xhr.onerror = () => { $('#btn').disabled = false; $('#msg').innerHTML = '<span class="error">Error de red</span>'; };
  $('#btn').disabled = true; bar.hidden = false; bar.value = 0; $('#msg').textContent = 'Subiendo…';
  xhr.send(fd);
});

const ETQ = { en_cola:'En cola', procesando_video:'Analizando video', generando_informe:'Redactando informe',
              listo:'Listo', error:'Error' };
async function cargar() {
  try {
    const r = await fetch('/api/vuelos', { headers: hdr() });
    if (!r.ok) { $('#lista').innerHTML = `<small class="error">No autorizado o error (${r.status})</small>`; return; }
    const vs = await r.json();
    $('#lista').innerHTML = vs.length ? vs.map(v => {
      const cls = v.estado === 'listo' ? 'listo' : v.estado === 'error' ? 'error' : 'pend';
      const link = v.estado === 'listo' ? `<a href="/vuelos/${v.id}${q()}">ver informe</a>` : '';
      const barra = cls === 'pend' ? `<progress max="1" value="${v.progreso || 0}"></progress>` : '';
      return `<div class="vuelo"><div class="top"><span>${esc(v.nombre || v.id)} · <small>${esc(v.tipo_ruta)}</small></span>
        <span class="est ${cls}">${ETQ[v.estado] || esc(v.estado)}</span></div>
        <small>${esc(v.mensaje)}</small> ${link}${barra}</div>`;
    }).join('') : '<small>Aún no hay vuelos.</small>';
    if (vs.some(v => !['listo', 'error'].includes(v.estado))) setTimeout(cargar, 3000);
  } catch (e) { $('#lista').innerHTML = '<small class="error">Sin conexión con el servidor</small>'; }
}
$('#recargar').onclick = e => { e.preventDefault(); cargar(); };

// ------------------------------------------------------------- sesión
function pedirLogin() {
  $('#vista-login').hidden = false; $('#vista-panel').hidden = true; $('#vista-envio').hidden = true;
  document.querySelector('nav').hidden = true;
  $('#clave').focus();
}
$('#login').addEventListener('submit', async ev => {
  ev.preventDefault();
  const r = await fetch('/api/sesion', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                         body: JSON.stringify({ token: $('#clave').value }) });
  if (r.ok) { location.reload(); return; }
  $('#login-msg').textContent = r.status === 429 ? 'Demasiados intentos. Espera unos minutos.' : 'Token incorrecto.';
  $('#clave').value = '';
});
$('#salir').onclick = async () => { await fetch('/api/sesion', { method: 'DELETE' }); location.reload(); };

(async () => {
  const s = await (await fetch('/api/sesion')).json();
  if (!s.autenticado) { pedirLogin(); return; }
  $('#salir').hidden = s.local;
  let vista = 'panel'; try { vista = localStorage.getItem('vista') || 'panel'; } catch (e) {}
  mostrar(vista);
  cargarGrupos();
})();
