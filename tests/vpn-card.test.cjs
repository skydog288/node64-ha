/* Native Node regression test for the dashboard's stale/error state machine. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
let Card;
global.HTMLElement = class {
  attachShadow() { this.shadowRoot = { innerHTML: '', querySelectorAll: () => [], querySelector: () => null }; }
};
global.customElements = { get: () => undefined, define: (_, ctor) => { Card = ctor; } };
global.window = { matchMedia: () => ({ matches: false }) };
vm.runInThisContext(fs.readFileSync(path.join(__dirname, '../custom_components/node64/frontend/node64-vpn-card.js'), 'utf8'));
const c = new Card();
c.setConfig({});
const fixture = (freshness, updated, rx) => ({
  supported: true, freshness, updated, age_seconds: 0, max_age_seconds: 150,
  servers: [{ uid: 's', name: 'Server', running: true, enabled: true, connected: 1, entities: {},
    devices: [{ uid: 'd', name: 'Device', access: 'home', connected: true, rx_bytes: rx, tx_bytes: rx, entities: {} }] }],
  clients: [], home_nets: [], node: {}, uplink: null,
});
let response = fixture('fresh', 100, 100);
c._hass = { language: 'en', states: {}, callWS: async () => {
  if (response instanceof Error) throw response;
  return response;
}};
(async () => {
  await c._fetch();
  assert.equal(c._stale(), false);
  response = fixture('fresh', 110, 200);
  await c._fetch();
  assert.equal(c._rates['dev:d'].rx, 10);
  response = fixture('stale', 110, 200);
  await c._fetch();
  assert.equal(c._stale(), true);
  assert.deepEqual(c._rates, {});
  assert.equal(c._prev, null);
  assert.match(c.shadowRoot.innerHTML, /Stale data – last known state/);
  response = fixture('fresh', 120, 400);
  await c._fetch();
  assert.equal(c._stale(), false);
  assert.deepEqual(c._rates, {});
  response = new Error('offline');
  await c._fetch();
  assert.equal(c._stale(), true);
  response = Object.assign(new Error('denied'), { code: 'unauthorized' });
  await c._fetch();
  assert.equal(c._topo, null);
  assert.match(c.shadowRoot.innerHTML, /restricted to administrators/);
})().catch(err => { console.error(err); process.exitCode = 1; });
