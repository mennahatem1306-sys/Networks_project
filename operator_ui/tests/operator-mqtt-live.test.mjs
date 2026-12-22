import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';

test('MQTT status expiry, reconnect isolation and retained-session rules (no publishes)', async () => {
  let now = Date.now(), timer = 0, view;
  const timers = new Map(), clients = [];
  class ClockDate extends Date { static now() { return now; } }
  const context = vm.createContext({ URL, Date: ClockDate, Number, Object, Array, String,
    setTimeout(fn, delay) { timers.set(++timer, { fn, delay }); return timer; },
    clearTimeout(id) { timers.delete(id); },
    mqtt: { connect() {
      const client = new EventEmitter();
      client.end = () => {}; client.connected = true;
      client.subscribe = (_, callback) => callback(null, [{ qos: 1 }, { qos: 0 }]);
      client.publish = () => assert.fail('This status-only fixture must not publish commands');
      clients.push(client); return client;
    } }
  });
  vm.runInContext(await readFile(new URL('../assets/operator-mqtt.js', import.meta.url), 'utf8'), context);
  const operator = context.OperatorMqtt.create(state => { view = state; });
  const status = (client, fields = {}, retained = false) => client.emit('message',
    'mct431/gateway/status', Buffer.from(JSON.stringify({ schema_version: 1,
      session_id: 'first', state: 'IDLE', operating_mode: 'PRODUCTION',
      timestamp: new Date(now).toISOString(), ...fields })), { retain: retained });
  operator.connect('wss://fixture.invalid/mqtt', 'fixture', 'fixture');
  clients[0].emit('connect');
  status(clients[0], {}, true); assert.equal(view.fresh, false);
  status(clients[0]); assert.equal(view.fresh, true);
  now += 16000;
  for (const { fn } of [...timers.values()]) fn();
  assert.equal(view.fresh, false);
  status(clients[0], { timestamp: new Date(now - 16000).toISOString() });
  assert.equal(view.fresh, false);
  status(clients[0], { timestamp: new Date(now + 3000).toISOString() });
  assert.equal(view.fresh, false);
  status(clients[0]); assert.equal(view.fresh, true);
  clients[0].emit('close'); assert.equal(view.fresh, false);
  operator.connect('wss://fixture.invalid/mqtt', 'fixture', 'fixture');
  clients[1].emit('connect');
  status(clients[0]); assert.equal(view.fresh, false);
  status(clients[1], { session_id: 'second' }, true); assert.equal(view.fresh, false);
  status(clients[1], { session_id: 'second', state: 'RUNNING' });
  assert.equal(view.fresh, true); assert.equal(view.snapshot.state, 'RUNNING');
  status(clients[1], { session_id: 'second', state: 'FAULT', timestamp: new Date(now - 1000).toISOString() });
  assert.equal(view.snapshot.state, 'RUNNING');
  operator.disconnect(); assert.equal(view.fresh, false);
});
