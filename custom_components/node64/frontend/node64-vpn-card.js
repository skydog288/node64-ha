/* Node64 VPN-Karte – custom:node64-vpn-card
 * Zeigt die VPN64-Verbindungen einer Node wie in ihrer Oberfläche: links die VPN-Geräte, in der Mitte die
 * VPN-Server dieser Node, rechts, was erreichbar ist (Heimnetz, Internet, Site-to-Site-Verbindungen).
 * Der Datenverkehr fließt als Punkte über die Linien: je mehr Daten, desto mehr und schnellere Punkte.
 * Daten kommen über den WebSocket-Befehl node64/vpn aus der Integration; die Karte lädt nichts aus dem Internet. */
(() => {
const TAG = 'node64-vpn-card';
const TXT = {
  de: {
    title: 'Verbindungen', devices: 'Geräte', reach: 'Erreichbar', node: 'Diese Node64', connected: 'verbunden',
    ready: 'bereit', off: 'getrennt', blocked: 'gesperrt', expired: 'abgelaufen', stopped: 'gestoppt', disabled: 'aus',
    nconnected: n => `${n} verbunden`, home: 'Heimnetz', homeSub: 'wird von verbundenen Geräten erreicht',
    homeNone: 'kein verbundenes Gerät hat Zugriff', inet: 'Internet', inetSub: 'über den Anschluss zu Hause',
    inetFor: n => (n === 1 ? 'für 1 Gerät freigegeben' : `für ${n} Geräte freigegeben`), inetNone: 'für kein Gerät freigegeben',
    site: 'Standort', cloud: 'CloudRouter64', cloudSub: 'Cloud-Verbindung', last: 'zuletzt', toDev: 'zum Gerät',
    fromDev: 'vom Gerät', hint: 'Ein Klick auf eine Karte öffnet die Einzelheiten. Punkte auf den Linien zeigen den Datenverkehr.',
    empty: 'Auf der Node ist noch kein VPN-Server eingerichtet. Anlegen in Node64 unter VPN64.',
    unsupported: 'VPN64 ist ausgeschaltet, nicht verfügbar oder nicht in OpenAPI dokumentiert.',
    stale: 'Veraltete Daten – letzter bekannter Stand, keine Live-Verbindung.', unavailable: 'Aktuell keine verlässlichen VPN-Daten.',
    updated: 'Letzter erfolgreicher VPN-Abruf', denied: 'VPN-Karte ist auf Administratoren beschränkt.',
    error: 'Die Node64-Integration antwortet nicht. Ist sie geladen?', multi: 'Mehrere Nodes: bitte im Editor eine Node wählen.',
    f_title: 'Überschrift', f_entry: 'Node (nur bei mehreren Nodes)', f_animate: 'Datenverkehr als fließende Punkte',
    f_internet: 'Internet immer zeigen',
  },
  en: {
    title: 'Connections', devices: 'Devices', reach: 'Reachable', node: 'This Node64', connected: 'connected',
    ready: 'ready', off: 'disconnected', blocked: 'blocked', expired: 'expired', stopped: 'stopped', disabled: 'off',
    nconnected: n => `${n} connected`, home: 'Home network', homeSub: 'reached by connected devices',
    homeNone: 'no connected device has access', inet: 'Internet', inetSub: 'through the connection at home',
    inetFor: n => (n === 1 ? 'allowed for 1 device' : `allowed for ${n} devices`), inetNone: 'allowed for no device',
    site: 'Site', cloud: 'CloudRouter64', cloudSub: 'Cloud connection', last: 'last', toDev: 'to device',
    fromDev: 'from device', hint: 'Click a card for details. Dots on the lines show the traffic.',
    empty: 'No VPN server is set up on the node yet. Create one in Node64 under VPN64.',
    unsupported: 'VPN64 is disabled, unavailable or not documented in OpenAPI.',
    stale: 'Stale data – last known state, not a live connection.', unavailable: 'No reliable VPN data currently available.',
    updated: 'Last successful VPN poll', denied: 'VPN card is restricted to administrators.',
    error: 'The Node64 integration does not answer. Is it loaded?', multi: 'Several nodes: please pick one in the editor.',
    f_title: 'Title', f_entry: 'Node (only with several nodes)', f_animate: 'Traffic as flowing dots',
    f_internet: 'Always show internet',
  },
};
// Was ein Gerät mit diesem Zugriff erreicht (Feld access der Node)
const REACH = { home: ['home'], sites: ['home', 'sites'], all: ['home', 'sites', 'inet'], vpn_inet: ['inet'], inet: ['inet'], vpn: [] };
const GREEN = '#4cd07d', READY = '#2f8a57', GREY = '#6b7686', ORANGE = '#F2A33A', BLUE = '#7aa7ec', RED = '#ef5d5d';
const POLL = 30 * 1000;
const UNIT = { B: 1, kB: 1e3, KB: 1e3, MB: 1e6, GB: 1e9, TB: 1e12, KiB: 1024, MiB: 1048576, GiB: 1073741824, TiB: 1099511627776 };

const lang = hass => (((hass && (hass.locale && hass.locale.language || hass.language)) || 'en').startsWith('de') ? 'de' : 'en');
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const reduced = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function fmt(n, loc, digits = 1) {
  return new Intl.NumberFormat(loc, { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n);
}
function bytes(v, loc) {
  if (v == null) return '–';
  const u = [['TB', 1e12], ['GB', 1e9], ['MB', 1e6], ['kB', 1e3]].find(([, f]) => v >= f);
  return u ? `${fmt(v / u[1], loc)} ${u[0]}` : `${Math.round(v)} B`;
}
function bits(bps, loc) {
  const b = bps * 8;
  if (!(b > 0)) return '';
  const u = [['Gbit/s', 1e9], ['Mbit/s', 1e6], ['kbit/s', 1e3]].find(([, f]) => b >= f);
  return u ? `${fmt(b / u[1], loc, b / u[1] >= 10 ? 0 : 1)} ${u[0]}` : `${Math.round(b)} bit/s`;
}
function ago(iso, loc) {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return '';
  const s = (t - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(loc, { numeric: 'auto' });
  for (const [u, f] of [['day', 86400], ['hour', 3600], ['minute', 60]]) if (Math.abs(s) >= f) return rtf.format(Math.round(s / f), u);
  return rtf.format(Math.round(s), 'second');
}

/** Punkte je Richtung: Anzahl und Dauer eines Durchlaufs aus der Datenrate (Bytes/s), logarithmisch. */
function flow(bps) {
  if (!(bps > 1)) return null;
  const l = Math.log10(bps); // 2 = 100 B/s, 6 = 1 MB/s
  return { n: Math.max(1, Math.min(7, Math.round(l - 1))), dur: Math.max(0.9, Math.min(7, 8.2 - l * 1.05)), r: Math.max(2, Math.min(3.6, 1.4 + l * 0.32)) };
}

class Node64VpnCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        { name: 'title', selector: { text: {} } },
        { name: 'config_entry_id', selector: { config_entry: { integration: 'node64' } } },
        { type: 'grid', name: '', schema: [
          { name: 'animate', selector: { boolean: {} } },
          { name: 'show_internet', selector: { boolean: {} } },
        ] },
      ],
      computeLabel: (s, hass) => (TXT[lang(hass)][`f_${s.name === 'config_entry_id' ? 'entry' : s.name}`] || s.name),
    };
  }

  static getStubConfig() { return {}; }

  setConfig(config) {
    if (!config || typeof config !== 'object') throw new Error('Invalid configuration');
    this._config = { animate: true, show_internet: true, ...config };
    if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
    this._sig = null;
    this._generation = (this._generation || 0) + 1;
    this._busy = false;
    this._err = null;
    this._receivedAt = null;
    this._topo = undefined;
    this._rates = {};
    this._prev = null;
    if (this._hass) this._fetch();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { this._fetch(); return; }
    // Hat sich eine der Entitäten geändert (neuer Abruf der Integration), Aufbau neu holen
    const sig = this._watch().map(e => { const s = hass.states[e]; return s ? s.last_updated : ''; }).join('|');
    if (this._watchSig != null && sig !== this._watchSig) this._fetchSoon();
    this._watchSig = sig;
  }

  getCardSize() { return 6; }
  getGridOptions() { return { columns: 'full', min_columns: 6, rows: 'auto' }; }

  connectedCallback() {
    this._timer = setInterval(() => { this._render(); this._fetch(); }, POLL);
    if (this._hass && this._topo !== undefined) this._fetch();
    this._rmq = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._soon);
    if (this._ro) { this._ro.disconnect(); this._ro = null; }
  }

  _watch() {
    const t = this._topo;
    if (!t || !t.servers) return [];
    const out = [];
    for (const s of t.servers) {
      if (s.entities.running) out.push(s.entities.running);
      for (const d of s.devices) ['connected', 'rx', 'switch', 'access'].forEach(k => d.entities[k] && out.push(d.entities[k]));
    }
    for (const c of t.clients) ['connected', 'rx', 'switch'].forEach(k => c.entities[k] && out.push(c.entities[k]));
    return out;
  }

  _fetchSoon() {
    clearTimeout(this._soon);
    this._soon = setTimeout(() => this._fetch(), 800);
  }

  _stale() {
    const topo = this._topo;
    if (!topo || !topo.supported) return false;
    return !!this._err || topo.freshness === 'stale' || topo.freshness === 'unavailable'
      || (Number.isFinite(topo.age_seconds) && this._receivedAt != null
        && topo.age_seconds + (performance.now() - this._receivedAt) / 1000 > topo.max_age_seconds);
  }

  async _fetch() {
    if (!this._config || !this._hass || this._busy) return;
    this._busy = true;
    const generation = this._generation;
    const msg = { type: 'node64/vpn' };
    if (this._config.config_entry_id) msg.config_entry_id = this._config.config_entry_id;
    try {
      const topo = await this._hass.callWS(msg);
      if (generation !== this._generation) return;
      const first = !this._topo;
      const wasStale = this._stale();
      this._topo = topo;
      this._receivedAt = performance.now();
      this._err = null;
      if (this._stale() || !topo.supported) { this._rates = {}; this._prev = null; }
      else {
        if (wasStale) { this._rates = {}; this._prev = null; }
        this._rate(topo);
        if (first) this._initialRates();
      }
    } catch (e) {
      if (generation !== this._generation) return;
      this._err = e && e.code === 'unauthorized' ? 'denied' : /multiple/.test(String((e && e.message) || '')) ? 'multi' : 'error';
      this._rates = {}; this._prev = null;
      if (this._topo === undefined || this._err === 'denied') this._topo = null;
    } finally {
      if (generation === this._generation) this._busy = false;
    }
    this._render();
  }

  /** Datenrate aus zwei Abrufen der Integration (Bytes und Zeitpunkt des Abrufs). */
  _rate(topo) {
    const now = {};
    const add = (key, x) => { now[key] = { rx: x.rx_bytes, tx: x.tx_bytes }; };
    (topo.servers || []).forEach(s => s.devices.forEach(d => add(`dev:${d.uid}`, d)));
    (topo.clients || []).forEach(c => add(`cli:${c.uid}`, c));
    const prev = this._prev;
    if (prev && topo.updated && prev.updated && topo.updated > prev.updated) {
      this._rates = {};
      const dt = topo.updated - prev.updated;
      for (const [k, v] of Object.entries(now)) {
        const p = prev.bytes[k];
        if (!p) continue;
        const r = {};
        for (const dir of ['rx', 'tx']) {
          const d = v[dir] != null && p[dir] != null ? v[dir] - p[dir] : null;
          r[dir] = d != null && d >= 0 ? d / dt : 0; // kleiner als vorher: Server neu gestartet
        }
        this._rates[k] = r;
      }
    }
    if (!prev || topo.updated !== prev.updated) this._prev = { updated: topo.updated, bytes: now };
  }

  /** Beim ersten Laden: Rate aus dem Verlauf der Sensoren Empfangen/Gesendet (letzte 20 Minuten). */
  async _initialRates() {
    const t = this._topo;
    if (!t || !t.servers || this._stale()) return;
    const generation = this._generation;
    const items = [];
    t.servers.forEach(s => s.devices.forEach(d => d.connected && items.push([`dev:${d.uid}`, d.entities])));
    t.clients.forEach(c => c.connected && items.push([`cli:${c.uid}`, c.entities]));
    const ids = items.flatMap(([, e]) => [e.rx, e.tx]).filter(Boolean);
    if (!ids.length) return;
    let res;
    try {
      res = await this._hass.callWS({
        type: 'history/history_during_period', start_time: new Date(Date.now() - 20 * 60 * 1000).toISOString(),
        entity_ids: ids, minimal_response: true, no_attributes: true, significant_changes_only: false,
      });
    } catch (e) { return; }
    if (generation !== this._generation || this._topo !== t || this._stale()) return;
    const rateOf = ent => {
      const st = this._hass.states[ent];
      const mult = UNIT[st && st.attributes.unit_of_measurement] || 1;
      const pts = ((res && res[ent]) || []).map(r => [(r.lu || r.lc || 0), parseFloat(r.s)]).filter(p => Number.isFinite(p[1]));
      if (pts.length < 2) return 0;
      const [t1, v1] = pts[pts.length - 2], [t2, v2] = pts[pts.length - 1];
      return t2 > t1 && v2 >= v1 && Date.now() / 1000 - t2 <= (t.max_age_seconds || 150) ? ((v2 - v1) * mult) / (t2 - t1) : 0;
    };
    let any = false;
    for (const [k, e] of items) {
      if (this._rates[k]) continue;
      this._rates[k] = { rx: e.rx ? rateOf(e.rx) : 0, tx: e.tx ? rateOf(e.tx) : 0 };
      any = true;
    }
    if (any) { this._sig = null; this._render(); }
  }

  _more(entity) {
    if (!entity) return;
    this.dispatchEvent(new CustomEvent('hass-more-info', { bubbles: true, composed: true, detail: { entityId: entity } }));
  }

  /** Zustand eines VPN-Geräts: [Farbe, Text, leuchtet]. */
  _devState(d, t, loc) {
    if (d.expired) return [GREY, t.expired, false];
    if (d.enabled === false) return [GREY, t.blocked, false];
    if (d.connected) return [GREEN, t.connected, true];
    const last = d.last_handshake ? ` · ${t.last} ${ago(d.last_handshake, loc)}` : '';
    return [READY, `${t.ready}${last}`, false];
  }

  _render() {
    if (!this._config || !this._hass || !this.shadowRoot) return;
    const t = TXT[lang(this._hass)], loc = (this._hass.locale && this._hass.locale.language) || this._hass.language || 'de';
    const topo = this._topo, c = this._config;
    const stale = this._stale();
    if (stale) { this._rates = {}; this._prev = null; }
    const sig = JSON.stringify([c, topo, this._rates, this._err, stale, reduced()]);
    if (sig === this._sig) return;
    this._sig = sig;

    const head = `<div class="hd"><span class="ttl"><ha-icon icon="mdi:sitemap-outline"></ha-icon>${esc(c.title || t.title)}</span>
      <span class="legend">${stale ? t.stale : `<i style="background:${GREEN}"></i>${t.connected}<i style="background:${READY}"></i>${t.ready}<i style="background:${GREY}"></i>${t.off}`}</span></div>`;
    let body;
    if (topo === undefined) body = `<div class="msg">…</div>`;
    else if (!topo) body = `<div class="msg">${this._err === 'denied' ? t.denied : this._err === 'multi' ? t.multi : t.error}</div>`;
    else if (!topo.supported) body = `<div class="msg">${topo.freshness === 'unavailable' || this._err ? t.unavailable : t.unsupported}</div>`;
    else if (!topo.servers.length && !topo.clients.length) body = `<div class="msg">${t.empty}</div>`;
    else body = this._map(topo, t, loc);

    const stamp = topo && Number.isFinite(topo.updated) ? new Date(topo.updated * 1000).toLocaleString(loc) : "";
    const warning = stale ? `<div class="warning" role="status"><ha-icon icon="mdi:alert-outline"></ha-icon> ${t.stale}${stamp ? ` · ${t.updated}: ${esc(stamp)}` : ""}</div>` : "";
    const anim = !stale && c.animate !== false && !reduced();
    this.shadowRoot.innerHTML = `<style>
      :host{display:block}
      ha-card{display:block;overflow:hidden;container:n64vpn/inline-size;background:var(--ha-card-background,var(--card-background-color,#1c1f26));border-radius:var(--ha-card-border-radius,14px)}
      .hd{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 18px;border-bottom:1px solid var(--divider-color,rgba(127,127,127,.2));flex-wrap:wrap}
      .ttl{display:flex;align-items:center;gap:8px;font-size:16px;font-weight:700;color:var(--primary-text-color)}
      .ttl ha-icon{--mdc-icon-size:18px;color:${ORANGE}}
      .legend{display:flex;align-items:center;gap:6px;font-size:13px;font-weight:600;color:var(--secondary-text-color)}
      .legend i{width:9px;height:9px;border-radius:50%;display:inline-block;margin-left:8px}
      .map{position:relative;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,1fr);column-gap:clamp(36px,6vw,84px);padding:18px 18px 20px;
        background-image:radial-gradient(rgba(127,127,127,.11) 1px,transparent 1px);background-size:18px 18px}
      svg.links{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
      .col{position:relative;display:flex;flex-direction:column;gap:12px;z-index:1;min-width:0}
      .mid{justify-content:center}
      .colh{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--secondary-text-color);margin-bottom:2px}
      .colh ha-icon{--mdc-icon-size:15px}
      .grp{font-size:12px;color:var(--secondary-text-color);margin:4px 0 -4px}
      .box{position:relative;border:1px solid var(--divider-color,rgba(127,127,127,.28));border-radius:10px;padding:11px 13px;
        background:var(--ha-card-background,var(--card-background-color,#1c1f26));cursor:pointer;transition:border-color .2s}
      .box:hover{border-color:rgba(127,127,127,.55)}
      .box:focus-visible{outline:2px solid ${ORANGE};outline-offset:2px}
      .box.static{cursor:default}
      .box.dim{opacity:.62}
      .top{display:flex;align-items:center;gap:8px}
      .top ha-icon{--mdc-icon-size:17px;color:var(--secondary-text-color)}
      .nm{flex:1;font-size:15px;font-weight:700;color:var(--primary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .dot{width:10px;height:10px;border-radius:50%;flex:none}
      .dot.on{box-shadow:0 0 0 0 rgba(76,208,125,.55);animation:pulse 2.4s ease-out infinite}
      .ip{font-family:var(--code-font-family,ui-monospace,Menlo,Consolas,monospace);font-size:12.5px;color:var(--secondary-text-color);margin-top:5px}
      .net{display:flex;align-items:center;gap:5px;font-family:var(--code-font-family,ui-monospace,Menlo,Consolas,monospace);font-size:12.5px;color:var(--primary-text-color);margin-top:3px}
      .net ha-icon{--mdc-icon-size:14px;color:${ORANGE}}
      .ft{display:flex;align-items:flex-end;justify-content:space-between;gap:10px;margin-top:6px;font-size:13px;color:var(--secondary-text-color)}
      .tr{font-family:var(--code-font-family,ui-monospace,Menlo,Consolas,monospace);font-size:12px;text-align:right;white-space:nowrap}
      .tr .rate{display:block;color:var(--primary-text-color);font-size:11.5px;margin-top:1px}
      .tr .d{color:${GREEN}} .tr .u{color:${BLUE}}
      .frame{display:flex;flex-direction:column;gap:12px;border:1px dashed rgba(242,163,58,.38);border-radius:14px;padding:10px 12px 12px;background:rgba(242,163,58,.035)}
      .chip{display:flex;align-items:center;gap:7px;font-size:13px;color:var(--secondary-text-color);margin:0 0 0 2px}
      .chip b{display:inline-flex;align-items:center;justify-content:center;background:${ORANGE};color:#1b1b1b;font-weight:800;font-size:11px;border-radius:4px;padding:1px 3px;line-height:1.15}
      .chip .ip{margin:0}
      .srv{border-color:${ORANGE};box-shadow:0 0 0 1px rgba(242,163,58,.15),0 0 26px -6px rgba(242,163,58,.45)}
      .srv.down{border-color:var(--divider-color,rgba(127,127,127,.28));box-shadow:none}
      .sub{font-size:13px;color:var(--secondary-text-color);margin-top:4px;line-height:1.35}
      .rc{margin-top:14px}
      .warning{padding:12px 18px;color:var(--warning-color,#cb8500);font-weight:600;border-bottom:1px solid var(--divider-color)}
      .stale-map{filter:grayscale(1);opacity:.72}
      .stale-map .dot.on{animation:none;box-shadow:none}
      .msg{padding:22px 18px;font-size:14px;color:var(--secondary-text-color)}
      .foot{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:10px 18px 12px;border-top:1px solid var(--divider-color,rgba(127,127,127,.2));font-size:12.5px;color:var(--secondary-text-color)}
      .foot .k{display:flex;gap:12px}
      .foot .k span{display:flex;align-items:center;gap:5px}
      .foot .k i{width:8px;height:8px;border-radius:50%;display:inline-block}
      .flow{filter:drop-shadow(0 0 3px currentColor)}
      @keyframes pulse{0%{box-shadow:0 0 0 0 rgba(76,208,125,.5)}70%{box-shadow:0 0 0 7px rgba(76,208,125,0)}100%{box-shadow:0 0 0 0 rgba(76,208,125,0)}}
      @container n64vpn (max-width:760px){.map{grid-template-columns:minmax(0,1fr);row-gap:44px}}
      @media (prefers-reduced-motion:reduce){.dot.on{animation:none}}
    </style>
    <ha-card>${head}${warning}<div class="${stale ? 'stale-map' : ''}">${body}</div>${topo && topo.supported && !stale ? `<div class="foot"><span>${t.hint}</span>${anim ? `<span class="k"><span><i style="background:${GREEN}"></i>${t.toDev}</span><span><i style="background:${BLUE}"></i>${t.fromDev}</span></span>` : ''}</div>` : ''}</ha-card>`;

    this.shadowRoot.querySelectorAll('[data-e]').forEach(el => {
      const open = () => this._more(el.dataset.e);
      el.addEventListener('click', open);
      el.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
    });
    const map = this.shadowRoot.querySelector('.map');
    if (this._ro) this._ro.disconnect();
    if (map) {
      this._ro = new ResizeObserver(() => this._drawLinks());
      this._ro.observe(map);
      requestAnimationFrame(() => this._drawLinks());
    }
  }

  _box(id, entity, cls, inner) {
    const e = entity ? ` data-e="${esc(entity)}" tabindex="0" role="button"` : '';
    return `<div class="box ${cls}${entity ? '' : ' static'}" data-id="${esc(id)}"${e}>${inner}</div>`;
  }

  _traffic(down, up, rate, loc) {
    const r = rate && (rate.tx > 1 || rate.rx > 1)
      ? `<span class="rate"><span class="d">↓</span> ${bits(rate.tx, loc) || '0'} <span class="u">↑</span> ${bits(rate.rx, loc) || '0'}</span>` : '';
    return `<span class="tr"><span class="d">↓</span> ${bytes(down, loc)} <span class="u">↑</span> ${bytes(up, loc)}${r}</span>`;
  }

  _map(topo, t, loc) {
    this._links = [];
    const multi = topo.servers.length > 1;
    const reachBy = { home: [], sites: [], inet: [] }; // verbundene Geräte je Ziel
    const allowed = { inet: 0 };
    let left = `<div class="colh"><ha-icon icon="mdi:cellphone"></ha-icon>${t.devices}</div>`;
    let mid = `<div class="chip"><b>64</b>${t.node}${topo.node.host ? ` · <span class="ip">${esc(topo.node.host)}</span>` : ''}</div>`;

    for (const s of topo.servers) {
      if (multi && s.devices.length) left += `<div class="grp">${esc(s.name)}</div>`;
      for (const d of s.devices) {
        const [col, txt, lit] = this._devState(d, t, loc);
        const rate = this._rates[`dev:${d.uid}`];
        const reach = REACH[d.access] || [];
        if ((d.enabled !== false) && !d.expired && reach.includes('inet')) allowed.inet += 1;
        if (lit) reach.forEach(k => reachBy[k] && reachBy[k].push(rate));
        const nets = (d.networks || []).map(n => `<div class="net"><ha-icon icon="mdi:lan"></ha-icon>${esc(n)}</div>`).join('');
        left += this._box(`dev-${d.uid}`, d.entities.connected, lit ? '' : 'dim', `
          <div class="top"><ha-icon icon="mdi:cellphone"></ha-icon><span class="nm">${esc(d.name)}</span><span class="dot${lit ? ' on' : ''}" style="background:${col}"></span></div>
          ${d.address4 ? `<div class="ip">${esc(d.address4)}</div>` : ''}${nets}
          <div class="ft"><span>${esc(txt)}</span>${this._traffic(d.tx_bytes, d.rx_bytes, lit ? rate : null, loc)}</div>`);
        this._links.push({ a: `dev-${d.uid}`, b: `srv-${s.uid}`, lit, color: lit ? GREEN : GREY, ready: !lit && d.enabled !== false && !d.expired,
          toA: lit && rate ? rate.tx : 0, toB: lit && rate ? rate.rx : 0 });
      }
      const sum = k => s.devices.reduce((a, d) => a + (d[k] || 0), 0);
      const on = s.running && s.enabled !== false;
      const sub = [s.net4, s.port ? `UDP ${s.port}` : ''].filter(Boolean).map(esc).join(' · ');
      const stateTxt = on ? t.nconnected(s.connected || 0) : (s.enabled === false ? t.disabled : t.stopped);
      mid += this._box(`srv-${s.uid}`, s.entities.running, `srv${on ? '' : ' down'}`, `
        <div class="top"><ha-icon icon="mdi:server-network"></ha-icon><span class="nm">${esc(s.name)}</span><span class="dot${on ? ' on' : ''}" style="background:${on ? GREEN : GREY}"></span></div>
        <div class="ip">${sub}</div>
        <div class="ft"><span>${esc(stateTxt)}</span>${this._traffic(sum('rx_bytes'), sum('tx_bytes'), null, loc)}</div>`);
    }

    // rechts: Heimnetz, Internet, Site-to-Site, CloudRouter64
    const sumRate = list => list.reduce((a, r) => ({ rx: a.rx + ((r && r.rx) || 0), tx: a.tx + ((r && r.tx) || 0) }), { rx: 0, tx: 0 });
    let right = `<div class="colh"><ha-icon icon="mdi:sign-direction"></ha-icon>${t.reach}</div>`;
    const homeLit = reachBy.home.length > 0;
    right += this._box('tgt-home', null, homeLit ? '' : 'dim', `
      <div class="top"><ha-icon icon="mdi:home-outline"></ha-icon><span class="nm">${t.home}</span><span class="dot${homeLit ? ' on' : ''}" style="background:${homeLit ? GREEN : GREY}"></span></div>
      ${topo.home_nets.map(n => `<div class="ip">${esc(n)}</div>`).join('')}
      <div class="sub">${homeLit ? t.homeSub : t.homeNone}</div>`);
    const hr = sumRate(reachBy.home);
    topo.servers.forEach(s => this._links.push({ a: `srv-${s.uid}`, b: 'tgt-home', lit: homeLit && s.running, color: homeLit && s.running ? GREEN : GREY, toB: hr.rx, toA: hr.tx, share: 1 }));

    if (this._config.show_internet !== false || allowed.inet > 0) {
      const inLit = reachBy.inet.length > 0;
      right += this._box('tgt-inet', null, inLit ? '' : 'dim', `
        <div class="top"><ha-icon icon="mdi:web"></ha-icon><span class="nm">${t.inet}</span><span class="dot${inLit ? ' on' : ''}" style="background:${inLit ? GREEN : GREY}"></span></div>
        <div class="sub">${t.inetSub}<br>${allowed.inet ? t.inetFor(allowed.inet) : t.inetNone}</div>`);
      const ir = sumRate(reachBy.inet);
      if (allowed.inet) topo.servers.forEach(s => this._links.push({ a: `srv-${s.uid}`, b: 'tgt-inet', lit: inLit && s.running, color: inLit && s.running ? GREEN : GREY, toB: ir.rx, toA: ir.tx }));
    }

    for (const cl of topo.clients) {
      const lit = cl.connected && cl.enabled !== false;
      const col = lit ? GREEN : cl.enabled === false ? GREY : READY;
      const rate = this._rates[`cli:${cl.uid}`];
      const nets = cl.networks.map(n => `<div class="net"><ha-icon icon="mdi:lan"></ha-icon>${esc(n.network)}</div>`).join('');
      right += this._box(`cli-${cl.uid}`, cl.entities.connected, `rc${lit ? '' : ' dim'}`, `
        <div class="top"><ha-icon icon="mdi:office-building-outline"></ha-icon><span class="nm">${esc(cl.name)}</span><span class="dot${lit ? ' on' : ''}" style="background:${col}"></span></div>
        ${nets}<div class="ft"><span>${t.site} · ${lit ? t.connected : cl.enabled === false ? t.disabled : t.ready}</span>${this._traffic(cl.rx_bytes, cl.tx_bytes, null, loc)}</div>`);
      this._links.push({ a: 'node', b: `cli-${cl.uid}`, lit, color: lit ? GREEN : GREY, toB: lit && rate ? rate.tx : 0, toA: lit && rate ? rate.rx : 0 });
    }
    if (topo.uplink) {
      const lit = topo.uplink.connected;
      right += this._box('tgt-up', topo.uplink.entity, lit ? '' : 'dim', `
        <div class="top"><ha-icon icon="mdi:cloud-outline"></ha-icon><span class="nm">${t.cloud}</span><span class="dot${lit ? ' on' : ''}" style="background:${lit ? GREEN : READY}"></span></div>
        <div class="sub">${t.cloudSub} · ${lit ? t.connected : t.ready}</div>`);
      this._links.push({ a: 'node', b: 'tgt-up', lit, color: lit ? GREEN : GREY });
    }
    return `<div class="map"><svg class="links" aria-hidden="true"></svg>
      <div class="col left">${left}</div><div class="col mid"><div class="frame" data-id="node">${mid}</div></div><div class="col right">${right}</div></div>`;
  }

  /** Linien zwischen den Karten zeichnen (nach dem Layout, bei jeder Größenänderung neu). */
  _drawLinks() {
    const root = this.shadowRoot, map = root && root.querySelector('.map'), svg = map && map.querySelector('svg.links');
    if (!svg || !this._links) return;
    const base = map.getBoundingClientRect();
    const rect = id => { const el = map.querySelector(`[data-id="${CSS.escape(id)}"]`); return el ? el.getBoundingClientRect() : null; };
    const stale = this._stale();
    const anim = !stale && this._config.animate !== false && !reduced();
    let paths = '', dots = '', flows = '';
    this._links.forEach((l, i) => {
      const A = rect(l.a), B = rect(l.b);
      if (!A || !B) return;
      let d, mx, my;
      if (B.left >= A.right - 1) { // nebeneinander: von rechts nach links
        const x1 = A.right - base.left, y1 = A.top + A.height / 2 - base.top, x2 = B.left - base.left, y2 = B.top + B.height / 2 - base.top;
        const k = (x2 - x1) * 0.55;
        d = `M${x1},${y1} C${x1 + k},${y1} ${x2 - k},${y2} ${x2},${y2}`;
        mx = (x1 + x2) / 2; my = (y1 + y2) / 2;
      } else { // untereinander (schmale Ansicht): Schiene am linken (Geräte) bzw. rechten Rand (Ziele)
        const leftRail = l.a.startsWith('dev-');
        const ax = (leftRail ? A.left : A.right) - base.left, bx = (leftRail ? B.left : B.right) - base.left;
        const y1 = A.top + A.height / 2 - base.top, y2 = B.top + B.height / 2 - base.top;
        const rx = leftRail ? Math.min(ax, bx) - 11 : Math.max(ax, bx) + 11;
        const r = Math.min(10, Math.abs(y2 - y1) / 2);
        const s1 = Math.sign(y2 - y1) || 1;
        d = `M${ax},${y1} L${rx + (leftRail ? r : -r)},${y1} Q${rx},${y1} ${rx},${y1 + s1 * r} L${rx},${y2 - s1 * r} Q${rx},${y2} ${rx + (leftRail ? r : -r)},${y2} L${bx},${y2}`;
        mx = rx; my = (y1 + y2) / 2;
      }
      const col = stale ? GREY : l.lit ? GREEN : l.ready ? READY : GREY;
      paths += `<path id="p${i}" d="${d}" fill="none" stroke="${col}" stroke-width="${l.lit ? 1.8 : 1.3}" stroke-opacity="${l.lit ? 0.9 : 0.55}"${l.lit ? '' : ' stroke-dasharray="4 5"'} stroke-linecap="round"/>`;
      if (l.lit && !stale) paths += `<path d="${d}" fill="none" stroke="${GREEN}" stroke-width="6" stroke-opacity=".08" stroke-linecap="round"/>`;
      dots += `<circle cx="${mx}" cy="${my}" r="6.5" fill="var(--ha-card-background,var(--card-background-color,#1c1f26))" stroke="${col}" stroke-opacity=".5"/><circle cx="${mx}" cy="${my}" r="3.6" fill="${col}"/>`;
      if (!anim || !l.lit) return;
      // Punkte: grün in Richtung Gerät (a), blau Richtung Server/Ziel (b)
      for (const [bps, color, rev] of [[l.toA, GREEN, true], [l.toB, BLUE, false]]) {
        const f = flow(bps);
        if (!f) continue;
        for (let j = 0; j < f.n; j++) {
          const begin = -((f.dur / f.n) * j).toFixed(2);
          flows += `<circle class="flow" r="${f.r}" fill="${color}" color="${color}" opacity="0">
            <animateMotion dur="${f.dur.toFixed(2)}s" repeatCount="indefinite" begin="${begin}s" calcMode="linear"${rev ? ' keyPoints="1;0" keyTimes="0;1"' : ''}><mpath href="#p${i}"/></animateMotion>
            <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.12;.85;1" dur="${f.dur.toFixed(2)}s" begin="${begin}s" repeatCount="indefinite"/></circle>`;
        }
      }
    });
    svg.innerHTML = `${paths}${flows}${dots}`;
  }
}

if (!customElements.get(TAG)) customElements.define(TAG, Node64VpnCard);
window.customCards = window.customCards || [];
if (!window.customCards.find(c => c.type === TAG)) window.customCards.push({ type: TAG, name: 'Node64 VPN', description: 'VPN64-Verbindungen als Schaubild: Geräte, Server und erreichbare Netze, Datenverkehr fließt über die Linien', preview: true, documentationURL: 'https://github.com/skydog288/node64-ha#vpn-karte' });
})();
