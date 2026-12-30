/* Node64 WARgames – custom:node64-wargames: Honeypot-Angriffe der Node als Weltkarte.
 * Wird von der Node64-Integration ausgeliefert und angemeldet; Daten über den WebSocket-Befehl node64/honeypot.
 * style: crt (80er-Terminal, Standard) | butsmart (ruhiges Dunkelblau-Design)
 * Schrift VT323 (SIL OFL 1.1) und Weltkarte world-atlas (ISC) liegen bei – keine Abrufe aus dem Internet. */
(() => {
const BASE = new URL('.', import.meta.url).href;
const WG_C = 'US:39.8,-98.6|CA:56.1,-106.3|MX:23.6,-102.5|BR:-14.2,-51.9|AR:-38.4,-63.6|CL:-35.7,-71.5|CO:4.6,-74.1|PE:-9.2,-75|VE:6.4,-66.6|EC:-1.8,-78.2|BO:-16.3,-63.6|UY:-32.5,-55.8|PY:-23.4,-58.4|CU:21.5,-77.8|DO:18.7,-70.2|PA:8.5,-80.8|CR:9.7,-83.8|GT:15.8,-90.2|HN:15.2,-86.2|PR:18.2,-66.6|GB:54,-2|IE:53.4,-8.2|FR:46.2,2.2|DE:51.2,10.4|NL:52.1,5.3|BE:50.5,4.5|LU:49.8,6.1|CH:46.8,8.2|AT:47.5,14.6|IT:41.9,12.6|ES:40.5,-3.7|PT:39.4,-8.2|DK:56.3,9.5|NO:60.5,8.5|SE:60.1,18.6|FI:61.9,25.7|IS:64.9,-19|PL:51.9,19.1|CZ:49.8,15.5|SK:48.7,19.7|HU:47.2,19.5|RO:45.9,24.97|BG:42.7,25.5|GR:39.1,21.8|RS:44,21|HR:45.1,15.2|SI:46.2,14.99|BA:43.9,17.7|AL:41.2,20.2|MK:41.6,21.7|MD:47.4,28.4|UA:48.4,31.2|BY:53.7,27.95|LT:55.2,23.9|LV:56.9,24.6|EE:58.6,25|RU:61.5,105.3|TR:38.96,35.2|CY:35.1,33.4|IL:31,34.9|PS:31.9,35.2|LB:33.9,35.9|JO:30.6,36.2|SY:34.8,39|IQ:33.2,43.7|IR:32.4,53.7|SA:23.9,45.1|AE:23.4,53.8|QA:25.4,51.2|KW:29.3,47.5|BH:26,50.6|OM:21.5,55.9|YE:15.6,48.5|EG:26.8,30.8|LY:26.3,17.2|TN:33.9,9.5|DZ:28,1.7|MA:31.8,-7.1|NG:9.1,8.7|GH:7.9,-1|CI:7.5,-5.5|SN:14.5,-14.5|KE:-0.02,37.9|ET:9.1,40.5|TZ:-6.4,34.9|UG:1.4,32.3|ZA:-30.6,22.9|ZW:-19,29.2|AO:-11.2,17.9|CM:7.4,12.4|CD:-4,21.8|MZ:-18.7,35.5|MG:-18.8,46.9|SD:12.9,30.2|KZ:48,66.9|UZ:41.4,64.6|TM:38.97,59.6|KG:41.2,74.8|TJ:38.9,71.3|AZ:40.1,47.6|GE:42.3,43.4|AM:40.1,45|AF:33.9,67.7|PK:30.4,69.3|IN:20.6,78.96|BD:23.7,90.4|LK:7.9,80.8|NP:28.4,84.1|CN:35.9,104.2|HK:22.3,114.2|TW:23.7,121|MO:22.2,113.5|MN:46.9,103.8|JP:36.2,138.3|KR:35.9,127.8|KP:40.3,127.5|VN:14.1,108.3|TH:15.9,100.99|MY:4.2,101.98|SG:1.35,103.8|ID:-0.8,113.9|PH:12.9,121.8|KH:12.6,104.99|LA:19.9,102.5|MM:21.9,95.96|AU:-25.3,133.8|NZ:-40.9,174.9';
const CENT = {}; WG_C.split('|').forEach(p => { const [k, v] = p.split(':'); const [a, b] = v.split(',').map(Number); CENT[k] = [a, b]; });
const COL = { scan: '#39ff6a', research: '#ffd23f', exploit: '#ff3b3b', bad: '#ff7a3b', known: '#5f7f68' };
const MONO = "'JetBrains Mono','Cascadia Code',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace";
const SANS = "Inter,'Segoe UI',system-ui,-apple-system,Roboto,sans-serif";
const BOOT_TEXT = 'LOGON: JOSHUA\n\nGREETINGS PROFESSOR FALKEN.\n\nSHALL WE PLAY A GAME?\n\n> GLOBAL THERMONUCLEAR WAR\n\nVERBINDE MIT NODE64 ...';
const THEMES = {
  crt: { fx: true, col: COL, lvl: { 1: COL.exploit, 2: COL.exploit, 3: COL.bad, 4: COL.research, 5: COL.scan }, lvlLabel: 'DEFCON', grid: 'rgba(57,255,106,0.07)', land: 'rgba(57,255,106,0.5)', landShadow: 'rgba(57,255,106,0.6)', landBlur: 3, fg: '#39ff6a', hq: '#39ff6a', f: s => s + 'px VT323, monospace' },
  butsmart: { fx: false, col: { scan: '#8FB8E8', research: '#ffc58a', exploit: '#ff7a6b', bad: '#F28C28', known: '#5b7091' }, lvl: { 1: '#ff7a6b', 2: '#ff7a6b', 3: '#F28C28', 4: '#8FB8E8', 5: '#5fd49a' }, lvlLabel: 'LAGE', grid: 'rgba(143,184,232,0.06)', land: '#2d4a72', landShadow: 'rgba(0,0,0,0)', landBlur: 0, fg: '#9fb0c8', hq: '#F28C28', f: (s, b) => b ? `900 ${Math.round(s * 0.75)}px ${SANS}` : `600 ${Math.round(s * 0.72)}px ${MONO}` }
};
const BS_CSS = `
      .crt{background:radial-gradient(ellipse 60% 45% at 0 0,rgba(31,58,95,.85),rgba(31,58,95,0) 70%),radial-gradient(ellipse 45% 35% at 100% 100%,rgba(242,140,40,.14),rgba(242,140,40,0) 70%),linear-gradient(rgba(143,184,232,.045) 1px,transparent 1px) 0 0/60px 60px,linear-gradient(90deg,rgba(143,184,232,.045) 1px,transparent 1px) 0 0/60px 60px,#0b1422;border-color:rgba(143,184,232,.18);color:#e8eef7;font-family:${SANS};font-size:14px;text-shadow:none;box-shadow:0 8px 24px rgba(0,0,0,.35)}
      .crt:after,.crt:before{display:none}
      .crt.alarm{border-color:#ff7a6b;animation:none;box-shadow:0 0 0 1px rgba(255,122,107,.35),0 0 32px rgba(255,122,107,.25)}
      .crt.night{filter:brightness(.7)}
      .boot,.det{background:#0f1b2d}
      .boot pre{font-family:${MONO};font-size:18px;color:#8FB8E8}
      .top,.tl,.side,.log,.foot,.crt.wide .side{border-color:#223a5c}
      .top{padding:12px 20px}
      .ttl{font-size:15px;font-weight:900;letter-spacing:1.5px;color:#F28C28;text-transform:uppercase}
      .clk{font-family:${MONO};font-size:13px;color:#9fb0c8;letter-spacing:0;opacity:1}
      .snd,.zm button{background:#12223a;border:1px solid #223a5c;border-radius:10px;color:#e8eef7;font:600 13px/1 ${SANS};letter-spacing:1px;padding:0 12px;min-height:32px}
      .snd:hover,.zm button:hover{border-color:#8FB8E8}
      .snd:focus-visible,.zm button:focus-visible{outline:2px solid #8FB8E8;outline-offset:2px}
      .zm{top:10px;left:10px;gap:6px}
      .zm .zl{background:rgba(7,13,23,.8);border-radius:6px;font-family:${MONO};font-size:12px;color:#9fb0c8;padding:2px 8px}
      .map{background:#070d17}
      .dc{gap:6px}
      .dc em{font-size:12px;font-weight:800;letter-spacing:1.5px;color:#9fb0c8}
      .dc span{border-width:1.5px;border-radius:8px;padding:0;min-width:28px;height:28px;display:inline-flex;align-items:center;justify-content:center;font:800 13px/1 ${MONO};opacity:.35}
      .dc span.on{opacity:1}
      .dc b{font-weight:800}
      .dc span.on b{color:#1a0f02}
      .dc.blink span.on{animation:none}
      .stat,.log{padding:14px 20px}
      .h{font-size:13px;font-weight:900;letter-spacing:1.5px;color:#F28C28;opacity:1;text-transform:uppercase;margin-bottom:8px}
      .ln,.k{font-family:${MONO};font-size:13px;line-height:1.6}
      .k{color:#9fb0c8}
      .ln.click:hover{background:rgba(143,184,232,.08)}
      .ln.new{animation:none}
      .tl{padding:12px 20px 24px}
      .tb i{border-radius:3px 3px 0 0;box-shadow:none}
      .tb span{font-family:${MONO};font-size:11px;color:#9fb0c8;opacity:1}
      .bar{margin-bottom:4px}
      .bar .bb{border:0;border-radius:4px;background:#12223a}
      .bar .bb i{border-radius:4px;box-shadow:none!important}
      .bar .bl,.bar .bn{font-family:${MONO};font-size:13px}
      .x{font-family:${MONO};color:#8FB8E8}
      .foot{padding:10px 20px 12px}
      .lg{font-size:13px;color:#9fb0c8;opacity:1}
      .msg{font-family:${MONO};font-size:13px;color:#9fb0c8;margin-top:6px}
      .cur{color:#8FB8E8}
      @media (prefers-reduced-motion:reduce){.cur{animation:none}}`;
const SEV = { scan: 1, research: 1, bad: 2, exploit: 3 };
const kindKey = k => !k ? 'scan' : k.includes('exploit') ? 'exploit' : k.includes('research') ? 'research' : k.includes('bad') ? 'bad' : 'scan';
const kindLbl = { scan: 'SCAN', research: 'RESEARCH', exploit: 'EXPLOIT', bad: 'BAD-UA' };
const KNOWN_UA = /censys|shodan|zgrab|masscan|expanse|internet-measurement|paloalto|onyphe|leakix|netcraft|bitsight|criminalip|binaryedge|stretchoid|recyber|modat|internetcensus|cortex/i;
const KNOWN_NET = ['162.142.125.', '167.94.138.', '167.94.145.', '167.94.146.', '199.45.154.', '199.45.155.', '206.168.34.', '206.168.35.', '66.240.192.', '66.240.205.', '66.240.219.', '66.240.236.', '71.6.135.', '71.6.146.', '71.6.158.', '71.6.165.', '71.6.167.', '71.6.199.', '198.20.69.', '198.20.70.', '198.20.87.', '198.20.99.', '205.210.31.', '147.185.132.', '35.203.210.', '35.203.211.'];
const isKnown = e => kindKey(e.kind) === 'research' || KNOWN_UA.test(e.user_agent || '') || KNOWN_NET.some(p => (e.src || '').startsWith(p));
const LAT_MAX = 80, LAT_MIN = -58, TAU = 6.2832;
const hash = s => { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; };
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const tStr = d => new Date(d).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} } };

class Node64Wargames extends HTMLElement {
  static getStubConfig() { return {}; }

  setConfig(c) {
    this.cfg = Object.assign({ limit: 400, refresh: 60, height: 560, title: 'NODE64 · GLOBAL THREAT MONITOR', home_label: 'HQ', loop: 75, night_start: 22, night_end: 6, night: true, boot: true, boot_text: null, wide_from: 1100, start_view: null, max_zoom: 10, style: 'crt', strip_domain: null, config_entry_id: null }, c || {});
    this.T = THEMES[this.cfg.style] || THEMES.crt;
    if (!this.T.fx && !(c && 'boot' in c)) this.cfg.boot = false;
  }
  getCardSize() { return 10; }
  getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  set hass(h) { this._hass = h; if (!this._built) this._build(); if (!this._timer) this._start(); }

  _target(e) {
    let s = e.sni || e.host || '';
    const d = this.cfg.strip_domain;
    if (d && s.toLowerCase().endsWith(String(d).toLowerCase())) s = s.slice(0, s.length - String(d).length);
    return s;
  }

  _build() {
    this._built = true;
    if (this.T.fx && !document.getElementById('node64-vt323')) {
      const st = document.createElement('style'); st.id = 'node64-vt323';
      st.textContent = `@font-face{font-family:'VT323';font-style:normal;font-weight:400;font-display:swap;src:url('${BASE}vt323.woff2') format('woff2')}`;
      document.head.appendChild(st);
    }
    const r = this.attachShadow({ mode: 'open' });
    const COL = this.T.col; const dc = [5, 4, 3, 2, 1].map(l => `<span data-l="${l}"><b>${l}</b></span>`).join('');
    r.innerHTML = `<style>
      :host{display:block}
      .crt{position:relative;background:#010402;border:1px solid #1d5a2c;border-radius:14px;overflow:hidden;color:#39ff6a;font-family:'VT323','Share Tech Mono','Lucida Console','Courier New',monospace;font-size:17px;text-shadow:0 0 4px rgba(57,255,106,.75);box-shadow:0 0 30px rgba(57,255,106,.12) inset,0 6px 24px rgba(0,0,0,.5);transition:filter 2s,border-color .5s}
      .crt:after{content:'';position:absolute;inset:0;pointer-events:none;background:repeating-linear-gradient(to bottom,rgba(0,0,0,0) 0,rgba(0,0,0,0) 2px,rgba(0,0,0,.28) 3px);mix-blend-mode:multiply;animation:fl 6s infinite;z-index:4}
      .crt:before{content:'';position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse at center,rgba(57,255,106,.06) 0,rgba(0,0,0,.55) 100%);z-index:4}
      .crt.alarm{border-color:#ff3b3b;animation:al 1.6s infinite}
      @keyframes al{0%,100%{box-shadow:0 0 30px rgba(255,59,59,.15) inset,0 0 10px rgba(255,59,59,.2)}50%{box-shadow:0 0 60px rgba(255,59,59,.35) inset,0 0 28px rgba(255,59,59,.5)}}
      .crt.night{filter:brightness(.55) saturate(.8)}
      @keyframes fl{0%,100%{opacity:.9}50%{opacity:1}97%{opacity:.75}}
      .boot{position:absolute;inset:0;z-index:6;background:#010402;display:flex;align-items:center;justify-content:center;cursor:pointer;transition:opacity .6s}
      .boot pre{font:inherit;font-size:24px;line-height:1.35;margin:0;min-width:60%;white-space:pre-wrap}
      .boot.hide{opacity:0}
      .top{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 16px;border-bottom:1px solid #1d5a2c;letter-spacing:2px;flex-wrap:wrap}
      .ttl{font-size:21px}
      .clk{opacity:.85}
      .rt{display:flex;align-items:center;gap:12px}
      .snd{background:none;border:1px solid #1d5a2c;color:inherit;font:inherit;letter-spacing:2px;padding:1px 8px;cursor:pointer;text-shadow:inherit}
      .dc{display:flex;align-items:center;gap:4px}
      .dc em{font-style:normal;margin-right:6px;letter-spacing:3px}
      .dc span{border:2px solid currentColor;padding:0 9px;opacity:.28;transition:all .4s}
      .dc span.on{opacity:1;background:currentColor;box-shadow:0 0 14px currentColor}
      .dc span.on b{color:#010402;text-shadow:none}
      .dc b{font-weight:400}
      .dc.blink span.on{animation:bl .8s steps(1) infinite}
      .body{display:grid;grid-template-columns:minmax(0,1fr)}
      .crt.wide .body{grid-template-columns:minmax(0,1fr) 380px}
      .map{position:relative;width:100%}
      .map.shake{animation:sh .4s}
      @keyframes sh{0%,100%{transform:none}20%{transform:translate(-5px,2px)}40%{transform:translate(4px,-3px)}60%{transform:translate(-3px,-1px)}80%{transform:translate(2px,2px)}}
      canvas{display:block;width:100%;cursor:grab;touch-action:none}
      canvas.drag{cursor:grabbing}
      .zm{position:absolute;top:8px;left:8px;display:flex;gap:4px;align-items:center;z-index:2;flex-wrap:wrap}
      .zm button{background:rgba(1,4,2,.8);border:1px solid #1d5a2c;color:inherit;font:inherit;font-size:16px;padding:0 9px;min-width:30px;cursor:pointer;text-shadow:inherit;letter-spacing:1px}
      .zm button:hover{border-color:#39ff6a}
      .zm .zl{background:rgba(1,4,2,.8);padding:0 6px;opacity:.85}
      .tl{padding:8px 16px 22px;border-top:1px solid #1d5a2c}
      .bars{display:flex;gap:3px;height:52px;align-items:flex-end}
      .tb{flex:1;height:100%;display:flex;flex-direction:column;justify-content:flex-end;position:relative}
      .tb i{display:block;width:100%;opacity:.85;box-shadow:0 0 6px rgba(57,255,106,.4)}
      .tb span{position:absolute;bottom:-18px;left:0;font-size:13px;opacity:.6}
      .side{position:relative;display:flex;flex-direction:column;border-top:1px solid #1d5a2c;min-width:0}
      .crt.wide .side{border-top:0;border-left:1px solid #1d5a2c}
      .stat,.log{padding:10px 16px}
      .log{border-top:1px solid #1d5a2c;flex:1;min-height:150px;overflow:hidden}
      .det{position:absolute;inset:0;background:#010402;z-index:3;overflow:auto;padding:10px 16px}
      .det[hidden]{display:none}
      .det .ln{white-space:normal;word-break:break-all}
      .x{float:right;background:none;border:0;color:inherit;font:inherit;cursor:pointer;text-shadow:inherit}
      .h{opacity:.7;letter-spacing:3px;margin-bottom:6px}
      .ln{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.3}
      .ln.click{cursor:pointer}.ln.click:hover{background:rgba(57,255,106,.08)}
      .ln.new{animation:ty .9s steps(40,end)}
      @keyframes ty{from{max-width:0}to{max-width:100%}}
      .k{display:inline-block;min-width:92px}
      .bar{display:flex;gap:8px;align-items:center;line-height:1.3}
      .bar .bl{min-width:74px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      .bar .bb{flex:1;height:8px;border:1px solid rgba(57,255,106,.25)}
      .bar .bb i{display:block;height:100%}
      .bar .bn{min-width:30px;text-align:right}
      .cur{animation:bl 1s steps(1) infinite}@keyframes bl{50%{opacity:0}}
      .foot{padding:6px 16px 10px;border-top:1px solid #1d5a2c;opacity:.9}
      .lg{display:flex;gap:14px;flex-wrap:wrap;font-size:15px;opacity:.85}
      .lg i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:middle}${this.T.fx ? '' : BS_CSS}
    </style>
    <div class="crt">
      <div class="boot"><pre></pre></div>
      <div class="top"><span class="ttl">${esc(this.cfg.title)}</span><span class="clk"></span><div class="rt"><button class="snd">♪ AUS</button><div class="dc"><em>${this.T.lvlLabel}</em>${dc}</div></div></div>
      <div class="body">
        <div class="main"><div class="map"><canvas></canvas><div class="zm"><button data-z="in">+</button><button data-z="out">−</button><button data-p="welt">WELT</button><button data-p="europa">EUROPA</button><button data-p="hq">HQ</button><span class="zl">1,0×</span></div></div><div class="tl"><div class="h tlh">// LETZTE 24 H</div><div class="bars"></div></div></div>
        <div class="side"><div class="stat"><div class="h">// LAGE</div><div class="sv">–</div></div><div class="log"><div class="h">// EREIGNISPROTOKOLL · KLICK = DETAILS</div><div class="lines">VERBINDE MIT NODE64 ...</div></div><div class="det" hidden></div></div>
      </div>
      <div class="foot"><div class="lg"><span><i style="background:${COL.scan}"></i>SCAN</span><span><i style="background:${COL.research}"></i>RESEARCH</span><span><i style="background:${COL.bad}"></i>BÖSER USER-AGENT</span><span><i style="background:${COL.exploit}"></i>EXPLOIT</span><span><i style="background:${COL.known}"></i>BEKANNTER SCANNER</span></div>
      <div class="msg">&gt; HONEYPOT AKTIV. ALLE ZIELE WERDEN VERFOLGT<span class="cur">_</span></div></div>
    </div>`;
    this.$ = s => r.querySelector(s);
    this.$$ = s => [...r.querySelectorAll(s)];
    this.cv = this.$('canvas'); this.ctx = this.cv.getContext('2d');
    this.ev = []; this.att = []; this.cty = []; this.seen = new Set(); this.missiles = []; this.flash = [];
    this._initView();
    this._ro = new ResizeObserver(() => this._layout()); this._ro.observe(this.$('.crt')); this._ro.observe(this.$('.map'));
    this._vis = true; this._io = new IntersectionObserver(es => { this._vis = es[es.length - 1].isIntersecting; if (this._vis && this._timer && !this._raf) this._raf = requestAnimationFrame(t => this._draw(t)); }); this._io.observe(this);
    this.$('.lines').addEventListener('click', ev => { const l = ev.target.closest('[data-src]'); if (l) this._detail(l.dataset.src); });
    this.$('.det').addEventListener('click', ev => { if (ev.target.closest('.x')) this.$('.det').hidden = true; });
    this.sound = store.get('node64_wg_sound') === '1';
    this._sndLabel();
    this.$('.snd').addEventListener('click', () => { this.sound = !this.sound; store.set('node64_wg_sound', this.sound ? '1' : '0'); this._audio(); this._sndLabel(); if (this.sound) this._beep(3, true); });
    this.$('.crt').addEventListener('pointerdown', () => { if (this.sound) this._audio(); }, { once: true });
    this._setDef(5);
    this._boot();
    this._loadLand();
  }

  connectedCallback() { if (this._built && !this._timer) this._start(); }
  disconnectedCallback() { clearInterval(this._timer); this._timer = null; cancelAnimationFrame(this._raf); this._raf = null; clearInterval(this._clk); clearInterval(this._bt); }

  _start() {
    if (!this._hass) return;
    this._fetch();
    this._timer = setInterval(() => { if (this._vis !== false) this._fetch(); }, Math.max(20, this.cfg.refresh) * 1000);
    const tick = () => {
      const c = this.$('.clk'); if (c) c.textContent = new Date().toLocaleString('de-DE', { hour: '2-digit', minute: '2-digit', second: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' }).toUpperCase();
      const h = new Date().getHours(), ns = this.cfg.night_start, ne = this.cfg.night_end;
      this._night = this.cfg.night !== false && (ns > ne ? (h >= ns || h < ne) : (h >= ns && h < ne));
      const crt = this.$('.crt'); if (crt) crt.classList.toggle('night', !!this._night);
    };
    tick(); this._clk = setInterval(tick, 1000);
    if (!this._raf) this._raf = requestAnimationFrame(t => this._draw(t));
  }

  _boot() {
    const b = this.$('.boot'); let skip = this.cfg.boot === false;
    try { if (sessionStorage.getItem('node64_wg_boot')) skip = true; sessionStorage.setItem('node64_wg_boot', '1'); } catch (e) {}
    if (skip) { b.remove(); return; }
    const txt = String(this.cfg.boot_text || BOOT_TEXT);
    const pre = b.querySelector('pre'); let i = 0, done = false;
    const end = () => { if (done) return; done = true; clearInterval(this._bt); b.classList.add('hide'); setTimeout(() => b.remove(), 700); };
    this._bt = setInterval(() => { i++; pre.textContent = txt.slice(0, i) + '_'; if (i >= txt.length) { clearInterval(this._bt); setTimeout(end, 900); } }, 30);
    b.addEventListener('click', end);
  }

  _sndLabel() { const b = this.$('.snd'); if (b) b.textContent = this.sound ? '♪ AN' : '♪ AUS'; }
  _audio() {
    try { if (!this.ac) this.ac = new (window.AudioContext || window.webkitAudioContext)(); if (this.ac.state === 'suspended') this.ac.resume(); } catch (e) { this.ac = null; }
  }
  _beep(lvl, test) {
    if (!this.sound || !this.ac || (this._night && !test)) return;
    const n = lvl <= 2 ? 3 : 1;
    for (let i = 0; i < n; i++) {
      const o = this.ac.createOscillator(), g = this.ac.createGain();
      o.type = 'square'; o.frequency.value = lvl <= 2 ? 880 : 660; g.gain.value = 0.04;
      o.connect(g); g.connect(this.ac.destination);
      const t0 = this.ac.currentTime + i * 0.25; o.start(t0); o.stop(t0 + 0.14);
    }
  }

  _ws(limit) {
    const msg = { type: 'node64/honeypot', limit };
    if (this.cfg.config_entry_id) msg.config_entry_id = this.cfg.config_entry_id;
    return this._hass.callWS(msg);
  }

  async _fetch() {
    try {
      let res;
      try { res = await this._ws(this.cfg.limit); } catch (e) {
        // ältere Nodes erlauben weniger Ereignisse je Abfrage
        if (this.cfg.limit > 150 && e && e.code !== 'not_found' && e.code !== 'node_not_found' && e.code !== 'unauthorized') res = await this._ws(150); else throw e;
      }
      let ev = res && res.events;
      if (!Array.isArray(ev)) throw new Error('keine Daten');
      this.st = res.status; this.err = null;
      const first = !this.ev.length;
      ev.sort((a, b) => new Date(a.time) - new Date(b.time));
      const bk = e => e.src + '|' + Math.floor(new Date(e.time) / 60000);
      const hp = new Set(ev.filter(e => e.source !== 'log').map(bk));
      ev = ev.filter(e => e.source !== 'log' || !hp.has(bk(e)));
      this.ev = ev;
      const fresh = [];
      ev.forEach(e => { const id = e.time + e.src + e.src_port + e.path + e.source; if (!this.seen.has(id)) { this.seen.add(id); if (!first) fresh.push(e); } });
      if (this.seen.size > 20000) this.seen = new Set(ev.map(e => e.time + e.src + e.src_port + e.path + e.source));
      this._agg(); this._plan();
      const bySrc = new Map();
      fresh.forEach(e => { const o = bySrc.get(e.src); if (!o || SEV[kindKey(e.kind)] > SEV[kindKey(o.kind)]) bySrc.set(e.src, e); });
      [...bySrc.values()].slice(-15).forEach((e, i) => this._launch(e, i * 350, true));
      this._panels(fresh.length);
    } catch (e) {
      const code = e && e.code;
      if (code === 'unauthorized') {
        this.ev = []; this.st = null; this.seen.clear(); this.missiles = [];
        this._agg(); this._plan(); this._panels(0);
        const detail = this.$('.det');
        if (detail) detail.hidden = true;
      }
      this.err = code === 'not_found' ? 'HONEYPOT-MODUL AUS ODER NODE ZU ALT' : code === 'node_not_found' ? 'NODE NICHT GEFUNDEN (config_entry_id?)' : String(e && e.message || e);
      const COL = this.T.col;
      this.$('.lines').innerHTML = `<div class="ln" style="color:${COL.exploit}">!! KEINE VERBINDUNG ZU NODE64: ${esc(this.err)}</div>`;
    }
  }

  _agg() {
    const now = Date.now(), m = new Map();
    this.ev.forEach(e => {
      if (now - new Date(e.time) > 86400000) return;
      let a = m.get(e.src);
      if (!a) { a = { src: e.src, country: (e.country || '??').toUpperCase(), n: 0, k: 'scan', known: false, geo: this._geo(e) }; m.set(e.src, a); }
      a.n++; const k = kindKey(e.kind); if (SEV[k] > SEV[a.k]) a.k = k; if (isKnown(e)) a.known = true;
    });
    this.att = [...m.values()];
    const cm = new Map();
    this.att.forEach(a => {
      const g = CENT[a.country]; if (!g) return;
      let o = cm.get(a.country); if (!o) { o = { k: a.country, g, a: 0, w: 'scan', known: true }; cm.set(a.country, o); }
      o.a++; if (!a.known) { o.known = false; if (SEV[a.k] > SEV[o.w]) o.w = a.k; }
    });
    this.cty = [...cm.values()];
  }

  _plan() {
    const b = new Map();
    this.ev.forEach(e => { const k = e.src + '|' + Math.floor(new Date(e.time) / 60000); const o = b.get(k); if (!o) b.set(k, { e, n: 1 }); else { o.n++; if (SEV[kindKey(e.kind)] > SEV[kindKey(o.e.kind)]) o.e = e; } });
    const list = [...b.values()].sort((a, c) => new Date(a.e.time) - new Date(c.e.time));
    if (!list.length) { this.replay = []; return; }
    const tmin = +new Date(list[0].e.time), tmax = +new Date(list[list.length - 1].e.time), span = Math.max(1, tmax - tmin), L = this.cfg.loop * 1000;
    this.replay = []; list.forEach(o => { const at = ((+new Date(o.e.time) - tmin) / span) * (L - 6000); const n = o.n > 20 ? 2 : 1; for (let i = 0; i < n; i++) this.replay.push({ e: o.e, at: at + i * 260 }); });
    this.replay.sort((a, c) => a.at - c.at);
    this.loopLen = L;
    if (this.loopStart == null) this.loopStart = performance.now();
    const el = performance.now() - this.loopStart; this.rIdx = this.replay.findIndex(r => r.at > el); if (this.rIdx < 0) this.rIdx = this.replay.length;
  }

  _geo(e) {
    const c = CENT[(e.country || '').toUpperCase()]; if (!c) return null;
    const h = hash(e.src || ''); return [c[0] + ((h & 255) / 255 - 0.5) * 3, c[1] + (((h >> 8) & 255) / 255 - 0.5) * 4];
  }
  _xy(lat, lon) { const bx = (lon + 180) / 360, by = (LAT_MAX - lat) / (LAT_MAX - LAT_MIN); return [(bx - this.vx) * this.W * this.vz + this.W / 2, (by - this.vy) * this.H * this.vz + this.H / 2]; }
  _home() { const c = this._hass && this._hass.config || {}; return [c.latitude || 51.2, c.longitude || 10.4]; }
  _ctrl(sx, sy, hx, hy) { const d = Math.hypot(hx - sx, hy - sy); return [(sx + hx) / 2, Math.min(sy, hy) - Math.min(this.H * 0.35, d * 0.35)]; }

  _launch(e, delay, live) {
    const g = this._geo(e); if (!g) return;
    this.missiles.push({ e, g, start: performance.now() + (delay || 0), dur: 2200 + Math.random() * 1200, k: kindKey(e.kind), known: isKnown(e), live });
    if (this.missiles.length > 80) this.missiles.splice(0, this.missiles.length - 80);
  }

  _initView() {
    this.vz = 1; this.vx = 0.5; this.vy = 0.5;
    let saved = null; try { saved = JSON.parse(store.get('node64_wg_view') || 'null'); } catch (e) {}
    if (this.cfg.start_view) this._preset(this.cfg.start_view, true);
    else if (saved && saved.z) { this.vz = saved.z; this.vx = saved.x; this.vy = saved.y; this._clampView(); }
    const cv = this.cv, pts = new Map(); let last = null;
    const rel = (x, y) => { const rc = cv.getBoundingClientRect(); return [x - rc.left, y - rc.top]; };
    cv.addEventListener('wheel', ev => { ev.preventDefault(); this._anim = null; this._zoomAt(Math.exp(-ev.deltaY * 0.0015), ...rel(ev.clientX, ev.clientY)); }, { passive: false });
    cv.addEventListener('dblclick', ev => this._zoomAt(2, ...rel(ev.clientX, ev.clientY), true));
    cv.addEventListener('pointerdown', ev => { try { cv.setPointerCapture(ev.pointerId); } catch (e) {} pts.set(ev.pointerId, [ev.clientX, ev.clientY]); this._drag = true; this._anim = null; cv.classList.add('drag'); last = null; });
    cv.addEventListener('pointermove', ev => {
      if (!pts.has(ev.pointerId)) return;
      const prev = pts.get(ev.pointerId); pts.set(ev.pointerId, [ev.clientX, ev.clientY]);
      if (pts.size === 1) { this.vx -= (ev.clientX - prev[0]) / (this.W * this.vz); this.vy -= (ev.clientY - prev[1]) / (this.H * this.vz); this._viewChanged(); }
      else if (pts.size === 2) { const [a, b] = [...pts.values()]; const d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (last) this._zoomAt(d / last, ...rel((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)); last = d; }
    });
    const up = ev => { pts.delete(ev.pointerId); last = null; if (!pts.size) { this._drag = false; cv.classList.remove('drag'); } };
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
    this.$('.zm').addEventListener('click', ev => { const b = ev.target.closest('button'); if (!b) return; if (b.dataset.z) this._zoomAt(b.dataset.z === 'in' ? 1.8 : 1 / 1.8, this.W / 2, this.H / 2, true); else if (b.dataset.p) this._preset(b.dataset.p); });
    this._zLabel();
  }
  _zoomAt(f, sx, sy, anim) {
    if (!this.W) return;
    const z = Math.min(this.cfg.max_zoom, Math.max(1, this.vz * f));
    const bx = (sx - this.W / 2) / (this.W * this.vz) + this.vx, by = (sy - this.H / 2) / (this.H * this.vz) + this.vy;
    const to = { z, x: bx - (sx - this.W / 2) / (this.W * z), y: by - (sy - this.H / 2) / (this.H * z) };
    if (anim) this._animTo(to); else { this.vz = to.z; this.vx = to.x; this.vy = to.y; this._viewChanged(); }
  }
  _preset(p, now) {
    const hq = this._home();
    const ll = p === 'europa' ? [50, 12, 3.4] : p === 'hq' ? [hq[0], hq[1], 7] : null;
    const to = ll ? { z: Math.min(this.cfg.max_zoom, ll[2]), x: (ll[1] + 180) / 360, y: (LAT_MAX - ll[0]) / (LAT_MAX - LAT_MIN) } : { z: 1, x: 0.5, y: 0.5 };
    if (now) { this.vz = to.z; this.vx = to.x; this.vy = to.y; this._clampView(); } else this._animTo(to);
  }
  _animTo(to) { this._anim = { from: { z: this.vz, x: this.vx, y: this.vy }, to, t0: performance.now() }; }
  _stepAnim(t) {
    const a = this._anim, q = Math.min(1, Math.max(0, (t - a.t0) / 700)), e = q < 0.5 ? 2 * q * q : 1 - Math.pow(-2 * q + 2, 2) / 2;
    this.vz = Math.exp(Math.log(a.from.z) + (Math.log(a.to.z) - Math.log(a.from.z)) * e);
    this.vx = a.from.x + (a.to.x - a.from.x) * e; this.vy = a.from.y + (a.to.y - a.from.y) * e;
    this._viewChanged(); if (q >= 1) this._anim = null;
  }
  _clampView() { const m = 0.5 / this.vz; this.vx = Math.min(1 - m, Math.max(m, this.vx)); this.vy = Math.min(1 - m, Math.max(m, this.vy)); }
  _viewChanged() {
    this._clampView(); this._bgDirty = performance.now(); this._zLabel();
    clearTimeout(this._vs); this._vs = setTimeout(() => store.set('node64_wg_view', JSON.stringify({ z: this.vz, x: this.vx, y: this.vy })), 500);
  }
  _zLabel() { const l = this.$('.zl'); if (l) l.textContent = this.vz.toFixed(1).replace('.', ',') + '×'; }

  _shake() { const m = this.$('.map'); if (!m) return; m.classList.remove('shake'); void m.offsetWidth; m.classList.add('shake'); }

  async _loadLand() {
    try { const r = await fetch(BASE + 'land-110m.json'); this.rings = this._decode(await r.json()); } catch (e) { this.rings = null; }
    this._resize();
  }

  _decode(t) {
    const [sx, sy] = t.transform.scale, [tx, ty] = t.transform.translate;
    const arcs = t.arcs.map(a => { let x = 0, y = 0; return a.map(p => { x += p[0]; y += p[1]; return [x * sx + tx, y * sy + ty]; }); });
    const ring = ids => { const out = []; ids.forEach(i => { const a = i < 0 ? arcs[~i].slice().reverse() : arcs[i]; a.forEach((p, j) => { if (j || !out.length) out.push(p); }); }); return out; };
    const rings = [];
    const geo = g => { if (g.type === 'Polygon') g.arcs.forEach(r => rings.push(ring(r))); else if (g.type === 'MultiPolygon') g.arcs.forEach(p => p.forEach(r => rings.push(ring(r)))); else if (g.type === 'GeometryCollection') g.geometries.forEach(geo); };
    Object.values(t.objects).forEach(geo);
    return rings;
  }

  _layout() {
    const crt = this.$('.crt'); if (!crt) return;
    const wide = crt.clientWidth >= this.cfg.wide_from;
    if (wide !== crt.classList.contains('wide')) crt.classList.toggle('wide', wide);
    this._resize();
  }

  _resize() {
    const box = this.$('.map'); if (!box) return;
    const w = box.clientWidth || 800; const h = Math.min(this.cfg.height, Math.round(w * 0.5));
    if (w === this.W && h === this.H && this._bgRings === !!this.rings) return;
    const dpr = window.devicePixelRatio || 1;
    this.W = w; this.H = h; this.cv.width = w * dpr; this.cv.height = h * dpr; this.cv.style.height = h + 'px';
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this._clampView(); this._renderBg();
  }

  _renderBg() {
    const w = this.W, h = this.H; if (!w) return;
    this._bgRings = !!this.rings;
    const dpr = window.devicePixelRatio || 1, gs = this.vz >= 4 ? 10 : 30;
    const bg = document.createElement('canvas'); bg.width = w * dpr; bg.height = h * dpr; const b = bg.getContext('2d'); b.setTransform(dpr, 0, 0, dpr, 0, 0);
    b.strokeStyle = this.T.grid; b.lineWidth = 1;
    for (let lon = -180; lon <= 180; lon += gs) { const [x] = this._xy(0, lon); b.beginPath(); b.moveTo(x, 0); b.lineTo(x, h); b.stroke(); }
    for (let lat = gs === 30 ? -30 : -50; lat <= 70; lat += gs) { const [, y] = this._xy(lat, 0); b.beginPath(); b.moveTo(0, y); b.lineTo(w, y); b.stroke(); }
    if (this.rings) {
      const m = document.createElement('canvas'); m.width = w; m.height = h; const mc = m.getContext('2d');
      mc.fillStyle = '#fff'; mc.beginPath();
      this.rings.forEach(r => { let px = null; r.forEach((p, i) => { const [x, y] = this._xy(p[1], p[0]); if (i === 0 || (px !== null && Math.abs(x - px) > w * this.vz / 2)) mc.moveTo(x, y); else mc.lineTo(x, y); px = x; }); mc.closePath(); });
      mc.fill('evenodd');
      const d = mc.getImageData(0, 0, w, h).data; const step = Math.max(4, Math.round(w / 190));
      b.fillStyle = this.T.land; b.shadowColor = this.T.landShadow; b.shadowBlur = this.T.landBlur;
      for (let y = step / 2; y < h; y += step) for (let x = step / 2; x < w; x += step) { if (d[(Math.floor(y) * w + Math.floor(x)) * 4] > 128) { b.beginPath(); b.arc(x, y, step * 0.22, 0, TAU); b.fill(); } }
    } else {
      b.fillStyle = this.T.fg; b.font = this.T.f(16); b.fillText('KARTENDATEN NICHT ERREICHBAR – NUR RASTER', 16, 24);
    }
    this.bg = bg; this.bgView = { z: this.vz, x: this.vx, y: this.vy };
  }

  _draw(t) {
    if (this._vis === false) { this._raf = null; return; }
    this._raf = requestAnimationFrame(tt => this._draw(tt));
    const night = !!this._night; const COL = this.T.col, fx = this.T.fx;
    if (t - (this._lt || 0) < (night ? 120 : 32)) return; this._lt = t;
    const c = this.ctx; if (!c || !this.W) return;
    const W = this.W, H = this.H;
    c.clearRect(0, 0, W, H);
    if (this._anim) this._stepAnim(t);
    if (this._bgDirty && !this._anim && !this._drag && t - this._bgDirty > 160) { this._bgDirty = 0; this._renderBg(); }
    if (this.bg) { const v = this.bgView, k = this.vz / v.z; c.drawImage(this.bg, W / 2 * (1 - k) + (v.x - this.vx) * W * this.vz, H / 2 * (1 - k) + (v.y - this.vy) * H * this.vz, W * k, H * k); }
    const [hl, hn] = this._home(); const [hx, hy] = this._xy(hl, hn);
    const sw = ((t / 4500) * TAU) % TAU;

    if (!night && fx) {
      c.strokeStyle = 'rgba(57,255,106,0.07)'; c.lineWidth = 1;
      for (let rr = 70; rr < W; rr += 110) { c.beginPath(); c.arc(hx, hy, rr, 0, TAU); c.stroke(); }
      if (c.createConicGradient) {
        const wedge = 0.6, f = wedge / TAU, g = c.createConicGradient(sw - wedge, hx, hy);
        g.addColorStop(0, 'rgba(57,255,106,0)'); g.addColorStop(f * 0.98, 'rgba(57,255,106,0.17)'); g.addColorStop(f, 'rgba(57,255,106,0)'); g.addColorStop(1, 'rgba(57,255,106,0)');
        c.fillStyle = g; c.fillRect(0, 0, W, H);
      }
      c.strokeStyle = 'rgba(57,255,106,0.5)'; c.beginPath(); c.moveTo(hx, hy); c.lineTo(hx + Math.cos(sw) * W * 1.5, hy + Math.sin(sw) * W * 1.5); c.stroke();
    }
    const glow = (x, y) => { if (night || !fx) return 0; const d = ((sw - Math.atan2(y - hy, x - hx)) % TAU + TAU) % TAU; return d < 0.7 ? 1 - d / 0.7 : 0; };

    if (!night && this.replay && this.replay.length) {
      const el = t - this.loopStart;
      if (el > this.loopLen) { this.loopStart = t; this.rIdx = 0; }
      while (this.rIdx < this.replay.length && this.replay[this.rIdx].at <= t - this.loopStart) { this._launch(this.replay[this.rIdx].e, 0, false); this.rIdx++; }
    }

    this.att.forEach(a => {
      if (!a.geo) return;
      const [sx, sy] = this._xy(a.geo[0], a.geo[1]); const [cx, cy] = this._ctrl(sx, sy, hx, hy);
      c.strokeStyle = a.known ? COL.known : COL[a.k]; c.globalAlpha = a.known ? 0.14 : 0.26; c.lineWidth = 0.8 + Math.log2(a.n + 1) * 0.55;
      c.beginPath(); c.moveTo(sx, sy); c.quadraticCurveTo(cx, cy, hx, hy); c.stroke();
    });
    c.globalAlpha = 1;
    const top = this.att.filter(a => a.geo && !a.known).sort((a, b) => b.n - a.n).slice(0, 6);
    c.font = this.T.f(14);
    top.forEach(a => { const [x, y] = this._xy(a.geo[0], a.geo[1]); c.fillStyle = COL[a.k]; c.globalAlpha = 0.8; c.fillText((this.vz >= 3 ? a.src + ' ' : '') + '×' + a.n, x + 4, y + 12); });
    c.globalAlpha = 1;

    this.cty.forEach(o => {
      const [x, y] = this._xy(o.g[0], o.g[1]); const gl = glow(x, y); const p = 0.5 + 0.5 * Math.sin(t / 400 + hash(o.k));
      const col = o.known ? COL.known : COL[o.w]; const rad = 2.5 + Math.log2(o.a + 1) * 2.4;
      c.strokeStyle = col; c.globalAlpha = Math.min(1, 0.25 + 0.4 * p + 0.5 * gl); c.lineWidth = 1 + gl * 1.5;
      c.beginPath(); c.arc(x, y, rad + 3 * p + gl * 5, 0, TAU); c.stroke();
      c.globalAlpha = 1; c.fillStyle = col; c.beginPath(); c.arc(x, y, 1.8 + gl * 1.8, 0, TAU); c.fill();
      c.font = this.T.f(15); c.globalAlpha = 0.7 + 0.3 * gl; c.fillText(o.k + ' ' + o.a, x + rad + 5, y - 3);
      c.globalAlpha = 1;
    });

    c.save(); c.globalCompositeOperation = 'lighter';
    this.missiles = this.missiles.filter(m => t - m.start < m.dur + 5000);
    this.missiles.forEach(m => {
      if (t < m.start) return;
      const [sx, sy] = this._xy(m.g[0], m.g[1]); const [cx, cy] = this._ctrl(sx, sy, hx, hy);
      const p = Math.min(1, (t - m.start) / m.dur);
      const fade = p < 1 ? 1 : Math.max(0, 1 - (t - m.start - m.dur) / 5000);
      const col = m.known ? COL.known : COL[m.k];
      const pt = u => [(1 - u) * (1 - u) * sx + 2 * (1 - u) * u * cx + u * u * hx, (1 - u) * (1 - u) * sy + 2 * (1 - u) * u * cy + u * u * hy];
      c.strokeStyle = col; c.globalAlpha = 0.2 * fade; c.lineWidth = 1; c.beginPath();
      for (let u = 0; u <= p; u += 0.02) { const [x, y] = pt(u); u === 0 ? c.moveTo(x, y) : c.lineTo(x, y); } c.stroke();
      if (p < 1) {
        c.globalAlpha = 1; c.lineWidth = m.live ? 2.5 : 2; c.shadowColor = col; c.shadowBlur = 5; c.beginPath();
        const a = Math.max(0, p - 0.18); for (let u = a; u <= p; u += 0.01) { const [x, y] = pt(u); u === a ? c.moveTo(x, y) : c.lineTo(x, y); } c.stroke();
        const [x, y] = pt(p); c.fillStyle = '#fff'; c.beginPath(); c.arc(x, y, m.live ? 3 : 2.3, 0, TAU); c.fill(); c.shadowBlur = 0;
      } else if (!m.hit) {
        m.hit = true; const big = m.live && m.k === 'exploit' && !m.known;
        this.flash.push({ t, col, big }); if (big && !night && fx) this._shake();
      }
    });
    c.restore(); c.globalAlpha = 1;

    this.flash = this.flash.filter(f => t - f.t < (f.big ? 1800 : 1200));
    this.flash.forEach(f => {
      const q = (t - f.t) / (f.big ? 1800 : 1200);
      if (f.big) { const g = c.createRadialGradient(hx, hy, 0, hx, hy, 30 + q * 60); g.addColorStop(0, `rgba(255,255,255,${0.5 * (1 - q)})`); g.addColorStop(1, 'rgba(255,59,59,0)'); c.fillStyle = g; c.beginPath(); c.arc(hx, hy, 30 + q * 60, 0, TAU); c.fill(); }
      c.strokeStyle = f.col; c.globalAlpha = 1 - q; c.lineWidth = f.big ? 3 : 2; c.beginPath(); c.arc(hx, hy, 4 + q * (f.big ? 80 : 26), 0, TAU); c.stroke();
    });
    c.globalAlpha = 1;
    const pulse = 0.5 + 0.5 * Math.sin(t / 250);
    c.strokeStyle = this.T.hq; c.lineWidth = 1.5; c.shadowColor = this.T.hq; c.shadowBlur = 4;
    c.beginPath(); c.arc(hx, hy, 6 + pulse * 3, 0, TAU); c.stroke();
    c.beginPath(); c.moveTo(hx - 16, hy); c.lineTo(hx - 8, hy); c.moveTo(hx + 8, hy); c.lineTo(hx + 16, hy); c.moveTo(hx, hy - 16); c.lineTo(hx, hy - 8); c.moveTo(hx, hy + 8); c.lineTo(hx, hy + 16); c.stroke();
    c.shadowBlur = 0; c.fillStyle = this.T.hq; c.font = this.T.f(16, true); c.fillText(this.cfg.home_label, hx + 18, hy + 16);
  }

  _setDef(lvl) {
    const cols = this.T.lvl;
    this.$$('.dc span').forEach(s => { const l = +s.dataset.l; s.style.color = cols[l]; s.classList.toggle('on', l === lvl); });
    this.$('.dc').classList.toggle('blink', lvl <= 2);
    this.$('.crt').classList.toggle('alarm', lvl <= 2);
    if (this.lvl != null && lvl < this.lvl && lvl <= 3) this._beep(lvl);
    this.lvl = lvl;
    this.$('.msg').innerHTML = lvl <= 2 ? '&gt; WARNUNG: MEHRERE ANGREIFER GLEICHZEITIG AKTIV<span class="cur">_</span>' : '&gt; HONEYPOT AKTIV. ALLE ZIELE WERDEN VERFOLGT<span class="cur">_</span>';
  }

  _bar(label, n, max, col) {
    return `<div class="bar"><span class="bl">${esc(label)}</span><span class="bb"><i style="width:${Math.max(4, Math.round(n / max * 100))}%;background:${col};box-shadow:0 0 6px ${col}"></i></span><span class="bn">${n}</span></div>`;
  }

  _panels(newCount) {
    const ev = this.ev, now = Date.now(), COL = this.T.col;
    const lines = ev.slice(-16).reverse().map((e, i) => {
      const k = kindKey(e.kind), kn = isKnown(e); const tgt = this._target(e);
      return `<div class="ln click${i < newCount ? ' new' : ''}" data-src="${esc(e.src)}" style="color:${kn ? COL.known : COL[k]}">${tStr(e.time)}&nbsp; ${esc((e.country || '??').padEnd(2))} &nbsp;${esc((e.src || '').padEnd(15))} &#8594; ${esc(tgt || e.service)} &nbsp;${esc((e.path || '').slice(0, 30))} &nbsp;[${kn ? 'SCANNER' : kindLbl[k]}]</div>`;
    }).join('');
    this.$('.lines').innerHTML = lines || 'KEINE EREIGNISSE.';

    const h1 = ev.filter(e => now - new Date(e.time) < 3600000);
    const h1r = h1.filter(e => !isKnown(e));
    const exSrc = new Set(h1r.filter(e => kindKey(e.kind) === 'exploit').map(e => e.src)).size;
    const allSrc = new Set(h1r.map(e => e.src)).size;
    const knSrc = new Set(h1.filter(isKnown).map(e => e.src)).size;
    this._setDef(exSrc >= 10 ? 1 : exSrc >= 5 ? 2 : exSrc >= 2 ? 3 : (exSrc >= 1 || allSrc >= 10) ? 4 : 5);

    const real = this.att.filter(a => !a.known);
    const byC = {}; real.forEach(a => { const o = byC[a.country] || (byC[a.country] = { n: 0, w: 'scan' }); o.n++; if (SEV[a.k] > SEV[o.w]) o.w = a.k; });
    const topC = Object.entries(byC).sort((a, b) => b[1].n - a[1].n).slice(0, 5); const maxC = topC.length ? topC[0][1].n : 1;
    const tg = {}; ev.forEach(e => { if (isKnown(e)) return; const s = (e.sni ? this._target({ sni: e.sni }) : '') || 'IP direkt'; const o = tg[s] || (tg[s] = { n: 0, w: 'scan' }); o.n++; const k = kindKey(e.kind); if (SEV[k] > SEV[o.w]) o.w = k; });
    const topT = Object.entries(tg).sort((a, b) => b[1].n - a[1].n).slice(0, 5); const maxT = topT.length ? topT[0][1].n : 1;
    const r = this.st && this.st.report || {};
    const exAll = ev.filter(e => kindKey(e.kind) === 'exploit').length;
    this.$('.sv').innerHTML =
      `<div class="ln"><span class="k">QUELLEN</span>${r.sources_today != null ? esc(r.sources_today) + ' HEUTE · ' + esc(r.sources_total) + ' GESAMT' : '–'}</div>` +
      `<div class="ln"><span class="k">ANGREIFER</span>${allSrc} LETZTE STD · ${knSrc} SCANNER</div>` +
      `<div class="ln" style="color:${exSrc ? COL.exploit : 'inherit'}"><span class="k">EXPLOITS</span>${exAll} · ${exSrc} ANGREIFER LETZTE STD</div>` +
      `<div class="ln"><span class="k">EREIGN.</span>${ev.length} · ${h1.length} LETZTE STD</div>` +
      `<div class="h" style="margin-top:8px">// HERKUNFT (ANGREIFER)</div>` + (topC.map(([k, o]) => this._bar(k, o.n, maxC, COL[o.w])).join('') || '<div class="ln">–</div>') +
      `<div class="h" style="margin-top:8px">// ZIELE (EREIGNISSE)</div>` + (topT.map(([k, o]) => this._bar(k.toUpperCase(), o.n, maxT, COL[o.w])).join('') || '<div class="ln">–</div>');
    this._timeline();
  }

  _timeline() {
    const COL = this.T.col; const now = Date.now(), H0 = Math.floor(now / 3600000);
    const b = Array.from({ length: 24 }, () => ({ n: 0, w: null }));
    this.ev.forEach(e => { const h = H0 - Math.floor(new Date(e.time) / 3600000); if (h < 0 || h > 23) return; const o = b[23 - h]; o.n++; if (!isKnown(e)) { const k = kindKey(e.kind); if (!o.w || SEV[k] > SEV[o.w]) o.w = k; } });
    const max = Math.max(1, ...b.map(o => o.n));
    this.$('.bars').innerHTML = b.map((o, i) => {
      const hr = new Date((H0 - 23 + i) * 3600000).getHours();
      return `<div class="tb" title="${String(hr).padStart(2, '0')}:00 · ${o.n} Ereignisse"><i style="height:${o.n ? Math.max(6, o.n / max * 100) : 0}%;background:${o.w ? COL[o.w] : COL.known}"></i><span>${i % 6 === 0 ? String(hr).padStart(2, '0') : ''}</span></div>`;
    }).join('');
    const old = this.ev.length ? new Date(this.ev[0].time) : null;
    this.$('.tlh').textContent = '// LETZTE 24 H' + (old && now - old < 86400000 ? ' · DATEN AB ' + old.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) + ' UHR' : '');
  }

  _detail(src) {
    const evs = this.ev.filter(e => e.src === src); if (!evs.length) return; const COL = this.T.col;
    const kn = evs.some(isKnown); const kinds = {}; evs.forEach(e => { const k = kindKey(e.kind); kinds[k] = (kinds[k] || 0) + 1; });
    const paths = [...new Set(evs.map(e => e.path).filter(Boolean))];
    const tg = [...new Set(evs.map(e => this._target(e)).filter(Boolean))];
    const ua = (evs.find(e => e.user_agent) || {}).user_agent || '–';
    const row = (k, v, col) => `<div class="ln"${col ? ` style="color:${col}"` : ''}><span class="k">${k}</span>${v}</div>`;
    const d = this.$('.det');
    d.innerHTML = `<div class="h">// ZIEL ${esc(src)}<button class="x">[ X ]</button></div>` +
      row('LAND', esc(evs[0].country || '??')) +
      row('ZEITRAUM', tStr(evs[0].time) + ' – ' + tStr(evs[evs.length - 1].time)) +
      row('EREIGN.', evs.length) +
      row('ARTEN', Object.entries(kinds).map(([k, n]) => kindLbl[k] + ' ' + n).join(' · ')) +
      row('ZIELE', esc(tg.join(', ') || '–')) +
      row('KENNUNG', kn ? 'BEKANNTER SCANNER' : 'UNBEKANNT', kn ? COL.known : COL.exploit) +
      row('AGENT', esc(ua)) +
      `<div class="h" style="margin-top:8px">// PFADE (${paths.length})</div>` +
      (paths.slice(0, 80).map(p => `<div class="ln">${esc(p)}</div>`).join('') || '<div class="ln">–</div>');
    d.hidden = false; d.scrollTop = 0;
  }
}
if (!customElements.get('node64-wargames')) customElements.define('node64-wargames', Node64Wargames);
window.customCards = window.customCards || [];
if (!window.customCards.find(c => c.type === 'node64-wargames')) window.customCards.push({ type: 'node64-wargames', name: 'Node64 WARgames', description: 'Honeypot-Angriffe der Node als Weltkarte (style: crt | butsmart)', preview: false, documentationURL: 'https://github.com/skydog288/node64-ha#wargames-karte' });
})();
