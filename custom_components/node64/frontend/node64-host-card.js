/* Node64 Host-Karte – custom:node64-host-card
 * Ein Gerät auf einen Blick: Zustand als farbiger Rand, Name, Typ und IP, Balken für CPU, RAM und Disk
 * und ein Verlauf (Sparkline) über die letzten Stunden. Alle Entitäten sind frei wählbar (visueller Editor),
 * sie müssen nicht von Node64 stammen. Wird von der Node64-Integration ausgeliefert und angemeldet;
 * der Verlauf kommt aus dem Recorder von Home Assistant, die Karte lädt nichts aus dem Internet. */
(() => {
const TAG = 'node64-host-card';
const TXT = {
  de: { name: 'Name', subtitle: 'Typ / Untertitel (z. B. Proxmox VE)', icon: 'Symbol', state_entity: 'Zustand (färbt den Rand links)',
        ip_entity: 'IP-Adresse aus Entität', ip: 'IP-Adresse von Hand (wenn keine Entität)', cpu_entity: 'CPU', ram_entity: 'RAM',
        disk_entity: 'Disk', graph_entity: 'Verlauf (Standard: CPU)', hours: 'Verlauf: Stunden', warn: 'Balken orange ab (%)',
        crit: 'Balken rot ab (%)', hrs: 'Std.', max: 'max.', none: 'keine Daten', choose: 'Bitte Entitäten wählen' },
  en: { name: 'Name', subtitle: 'Type / subtitle (e.g. Proxmox VE)', icon: 'Icon', state_entity: 'State (colours the left edge)',
        ip_entity: 'IP address from entity', ip: 'IP address (manual, if no entity)', cpu_entity: 'CPU', ram_entity: 'RAM',
        disk_entity: 'Disk', graph_entity: 'History (default: CPU)', hours: 'History: hours', warn: 'Bar orange from (%)',
        crit: 'Bar red from (%)', hrs: 'h', max: 'max.', none: 'no data', choose: 'Please pick entities' },
};
const BAD = new Set(['crit', 'critical', 'error', 'problem', 'off', 'offline', 'down', 'stopped', 'failed', 'not_home', 'disconnected']);
const WARN = new Set(['warn', 'warning', 'degraded', 'pending', 'unknown']);
const GOOD_COL = '#4cd07d', WARN_COL = '#F2A33A', BAD_COL = '#ef5d5d', IDLE_COL = '#6b7686';
const HISTORY_EVERY = 5 * 60 * 1000; // Verlauf alle 5 Minuten neu laden

const lang = hass => (((hass && (hass.locale && hass.locale.language || hass.language)) || 'en').startsWith('de') ? 'de' : 'en');
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = st => { if (!st) return null; const v = parseFloat(st.state); return Number.isFinite(v) ? v : null; };
const bad = st => !st || st.state === 'unavailable';

/** Farbe des Rands aus dem Zustand: ok/on/running grün, warn orange, crit/off rot; Problem-Sensoren umgekehrt. */
function stateColor(st) {
  if (bad(st)) return IDLE_COL;
  const s = String(st.state).toLowerCase();
  if (st.attributes && st.attributes.device_class === 'problem') return s === 'on' ? BAD_COL : s === 'off' ? GOOD_COL : IDLE_COL;
  if (BAD.has(s)) return BAD_COL;
  if (WARN.has(s)) return WARN_COL;
  return GOOD_COL;
}

/** Prozentwert für den Balken: Einheit %, sonst Anteil an attributes.max (falls vorhanden). */
function percent(st) {
  const v = num(st);
  if (v == null) return null;
  const unit = st.attributes && st.attributes.unit_of_measurement;
  if (unit === '%') return Math.max(0, Math.min(100, v));
  const max = st.attributes && parseFloat(st.attributes.max);
  return Number.isFinite(max) && max > 0 ? Math.max(0, Math.min(100, (v / max) * 100)) : null;
}

function valueText(st) {
  const v = num(st);
  if (v == null) return '–';
  const unit = st.attributes && st.attributes.unit_of_measurement;
  const r = Math.abs(v) >= 10 || Number.isInteger(v) ? Math.round(v) : Math.round(v * 10) / 10;
  return unit ? `${r} ${unit}` : String(r);
}

class Node64HostCard extends HTMLElement {
  static getConfigForm() {
    const ent = { entity: {} };
    return {
      schema: [
        { name: 'name', selector: { text: {} } },
        { name: 'subtitle', selector: { text: {} } },
        { name: 'state_entity', selector: ent },
        { type: 'grid', name: '', schema: [
          { name: 'ip_entity', selector: ent },
          { name: 'ip', selector: { text: {} } },
        ] },
        { name: 'cpu_entity', selector: { entity: { domain: 'sensor' } } },
        { name: 'ram_entity', selector: { entity: { domain: 'sensor' } } },
        { name: 'disk_entity', selector: { entity: { domain: 'sensor' } } },
        { type: 'grid', name: '', schema: [
          { name: 'graph_entity', selector: { entity: { domain: 'sensor' } } },
          { name: 'hours', selector: { number: { min: 1, max: 168, mode: 'box' } } },
        ] },
        { type: 'grid', name: '', schema: [
          { name: 'warn', selector: { number: { min: 1, max: 100, mode: 'box' } } },
          { name: 'crit', selector: { number: { min: 1, max: 100, mode: 'box' } } },
        ] },
        { name: 'icon', selector: { icon: {} } },
      ],
      computeLabel: (s, hass) => (TXT[lang(hass)][s.name] || s.name),
    };
  }

  /** Vorschlag im Karten-Dialog: der erste Monitor64-Host mit CPU-Sensor. */
  static getStubConfig(hass) {
    const ids = Object.keys((hass && hass.states) || {});
    const zustand = ids.find(e => e.startsWith('sensor.') && e.endsWith('_zustand') && ids.includes(e.replace(/_zustand$/, '_cpu')));
    if (!zustand) return { name: 'Server' };
    const base = zustand.replace(/_zustand$/, '');
    const pick = s => (ids.includes(base + s) ? base + s : undefined);
    const name = ((hass.states[zustand].attributes.friendly_name || '').replace(/ Zustand$/, '').replace(/^Monitor64 /, '')) || 'Server';
    return Object.fromEntries(Object.entries({
      name, state_entity: zustand, cpu_entity: pick('_cpu'), ram_entity: pick('_ram'), disk_entity: pick('_disk'),
    }).filter(([, v]) => v !== undefined));
  }

  setConfig(config) {
    if (!config || typeof config !== 'object') throw new Error('Invalid configuration');
    this._config = { hours: 24, warn: 70, crit: 90, ...config };
    this._histKey = null;
    if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
    this._sig = null;
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
    this._loadHistory();
  }

  getCardSize() { return 4; }
  getGridOptions() { return { columns: 6, min_columns: 4, rows: 4, min_rows: 3 }; }

  connectedCallback() { if (this._hass) this._loadHistory(true); }
  disconnectedCallback() { this._histAt = 0; }

  _graphEntity() { const c = this._config; return c.graph_entity || c.cpu_entity; }

  async _loadHistory(force = false) {
    const ent = this._graphEntity();
    if (!this._hass || !ent || !this.isConnected) return;
    const key = `${ent}|${this._config.hours}`;
    const now = Date.now();
    if (!force && key === this._histKey && now - (this._histAt || 0) < HISTORY_EVERY) return;
    this._histKey = key;
    this._histAt = now;
    try {
      const res = await this._hass.callWS({
        type: 'history/history_during_period',
        start_time: new Date(now - this._config.hours * 3600 * 1000).toISOString(),
        entity_ids: [ent],
        minimal_response: true,
        no_attributes: true,
        significant_changes_only: false,
      });
      const rows = (res && res[ent]) || [];
      this._hist = rows.map(r => [((r.lu || r.lc || 0) * 1000), parseFloat(r.s)]).filter(p => Number.isFinite(p[1]));
    } catch (e) {
      this._hist = [];
    }
    this._sig = null;
    this._render();
  }

  _more(entity) {
    if (!entity) return;
    this.dispatchEvent(new CustomEvent('hass-more-info', { bubbles: true, composed: true, detail: { entityId: entity } }));
  }

  _spark(points, w, h) {
    if (!points || points.length < 2) return '';
    const t0 = points[0][0], t1 = points[points.length - 1][0] || t0 + 1;
    const vs = points.map(p => p[1]);
    const lo = Math.min(...vs), hi = Math.max(...vs);
    const span = hi - lo || 1;
    const xy = points.map(([t, v]) => [((t - t0) / ((t1 - t0) || 1)) * w, h - 3 - ((v - lo) / span) * (h - 8)]);
    const line = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');
    return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7aa7ec" stop-opacity=".35"/><stop offset="1" stop-color="#7aa7ec" stop-opacity="0"/></linearGradient></defs>
      <path d="${line}L${w},${h}L0,${h}Z" fill="url(#g)"/><path d="${line}" fill="none" stroke="#7aa7ec" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
  }

  _render() {
    if (!this._config || !this._hass || !this.shadowRoot) return;
    const c = this._config, hs = this._hass.states, t = TXT[lang(this._hass)];
    const st = e => (e ? hs[e] : undefined);
    const bars = [['CPU', c.cpu_entity], ['RAM', c.ram_entity], ['Disk', c.disk_entity]].filter(([, e]) => e);
    const ipSt = st(c.ip_entity);
    const ip = ipSt && !bad(ipSt) && ipSt.state !== 'unknown' ? ipSt.state : (c.ip || '');
    const sig = JSON.stringify([c, [c.state_entity, c.ip_entity, ...bars.map(b => b[1])].map(e => { const s = st(e); return s && s.state; }), (this._hist || []).length, this._histAt]);
    if (sig === this._sig) return; // nichts geändert: nicht neu zeichnen
    this._sig = sig;

    const edge = c.state_entity ? stateColor(st(c.state_entity)) : IDLE_COL;
    const name = c.name || (st(c.state_entity) && st(c.state_entity).attributes.friendly_name) || 'Host';
    const sub = [c.subtitle, ip].filter(Boolean).map(esc).join(' · ');
    const rows = bars.map(([label, e]) => {
      const s = st(e), p = percent(s);
      const col = p == null ? IDLE_COL : p >= c.crit ? BAD_COL : p >= c.warn ? WARN_COL : GOOD_COL;
      return `<div class="row" data-e="${esc(e)}"><span class="l">${label}</span><span class="track"><i style="width:${p == null ? 0 : p}%;background:${col}"></i></span><span class="v">${esc(valueText(s))}</span></div>`;
    }).join('');
    const ge = this._graphEntity();
    const pts = this._hist || [];
    const gs = st(ge);
    const unit = (gs && gs.attributes.unit_of_measurement) || '';
    const mx = pts.length ? Math.max(...pts.map(p => p[1])) : null;
    const gLabel = ge === c.cpu_entity ? 'CPU' : ge === c.ram_entity ? 'RAM' : ge === c.disk_entity ? 'Disk' : ((gs && gs.attributes.friendly_name) || '');
    const graph = ge ? `<div class="graph" data-e="${esc(ge)}">${this._spark(pts, 300, 46) || `<div class="empty">${t.none}</div>`}</div>
      <div class="foot"><span>${esc(gLabel)} · ${c.hours} ${t.hrs}</span><span>${mx == null ? '' : `${t.max} ${Math.round(mx * 10) / 10}${unit ? ' ' + esc(unit) : ''}`}</span></div>` : '';
    const empty = !bars.length && !c.state_entity ? `<div class="empty">${t.choose}</div>` : '';

    this.shadowRoot.innerHTML = `<style>
      :host{display:block}
      ha-card{display:block;position:relative;overflow:hidden;background:var(--ha-card-background,var(--card-background-color,#1c1f26));padding:14px 16px 12px 20px;height:100%;box-sizing:border-box;border-radius:var(--ha-card-border-radius,14px)}
      .edge{position:absolute;left:0;top:0;bottom:0;width:5px;background:${edge}}
      .hd{display:flex;align-items:center;gap:10px;cursor:pointer}
      .hd ha-icon{--mdc-icon-size:22px;color:var(--secondary-text-color)}
      .n{font-size:18px;font-weight:800;color:var(--primary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .sub{margin:2px 0 10px 32px;font-size:13px;color:var(--secondary-text-color)}
      .row{display:grid;grid-template-columns:52px 1fr auto;align-items:center;gap:12px;margin:7px 0;cursor:pointer}
      .l{font-size:14px;color:var(--primary-text-color)}
      .track{height:7px;border-radius:4px;background:rgba(127,127,127,.18);overflow:hidden}
      .track i{display:block;height:100%;border-radius:4px;transition:width .4s}
      .v{font-size:14px;font-weight:800;color:var(--primary-text-color);min-width:44px;text-align:right}
      .graph{height:46px;margin-top:10px;cursor:pointer}
      .graph svg{width:100%;height:100%;display:block}
      .foot{display:flex;justify-content:space-between;margin-top:6px;font-size:12px;color:var(--secondary-text-color)}
      .empty{font-size:12px;color:var(--secondary-text-color);padding:8px 0}
      @media (prefers-reduced-motion:reduce){.track i{transition:none}}
    </style>
    <ha-card>
      <div class="edge"></div>
      <div class="hd" data-e="${esc(c.state_entity || '')}"><ha-icon icon="${esc(c.icon || 'mdi:server')}"></ha-icon><span class="n">${esc(name)}</span></div>
      <div class="sub">${sub}</div>
      ${rows}${graph}${empty}
    </ha-card>`;
    this.shadowRoot.querySelectorAll('[data-e]').forEach(el => el.addEventListener('click', () => this._more(el.dataset.e)));
  }
}

if (!customElements.get(TAG)) customElements.define(TAG, Node64HostCard);
window.customCards = window.customCards || [];
if (!window.customCards.find(c => c.type === TAG)) window.customCards.push({ type: TAG, name: 'Node64 Host', description: 'Ein Gerät auf einen Blick: Zustand, IP, CPU/RAM/Disk und Verlauf – Entitäten frei wählbar', preview: true, documentationURL: 'https://github.com/skydog288/node64-ha#host-karte' });
})();
