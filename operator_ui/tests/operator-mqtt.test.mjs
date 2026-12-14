import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
const callbacks = new Map();
let timer = 0;
let client;
let published;
const context = vm.createContext({
  URL, Date, Number, Object, Array, String, Uint8Array, crypto,
  setTimeout: (fn) => { callbacks.set(++timer,fn); return timer; },
  clearTimeout: (id) => callbacks.delete(id),
  mqtt: { connect: (url, config) => {
    assert.match(url,/^wss:/);
    assert.equal(config.protocolVersion,4);
    client = new EventEmitter();
    client.connected = true;
    client.end = () => {};
    client.subscribe = (topics, callback) => callback(null,[{qos:1},{qos:0}]);
    client.publish = (topic,payload,options,callback) => {
      published = JSON.parse(payload);
      assert.equal(topic,'mct431/operator/commands');
      assert.equal(options.qos,1);
      assert.equal(options.retain,false);
      callback(null);
    };
    return client;
  } }
});
vm.runInContext(await readFile(new URL('../assets/operator-mqtt.js', import.meta.url), 'utf8'), context);
let view;
const mqtt = context.OperatorMqtt.create((state) => { view = state; });
assert.throws(() => mqtt.connect('ws://localhost:9002','user','password'));
mqtt.connect('wss://localhost:9002/mqtt','user','password');
client.emit('connect');
const emit = (topic,payload,retain=false) => client.emit('message',topic,Buffer.from(JSON.stringify({ schema_version:1, ...payload })),{ retain });
const status = { session_id:'fixture', timestamp:new Date().toISOString(), state:'IDLE', operating_mode:'PRODUCTION' };
emit('mct431/gateway/status',status,true);
assert.equal(view.fresh,false);
emit('mct431/gateway/status',status);
assert.equal(view.fresh,true);
assert.equal(mqtt.send('START_BATCH',{ target_parts:10 }),true);
assert.equal(view.command.stage,'SUBMITTED');
assert.equal(view.command.brokerAcknowledged,true);
const emitEvent = (stage, extra) => emit('mct431/operator/events',{request_id:published.request_id,cmd_id:7,event:stage,...extra});
emitEvent('COMPLETED',{request_id:'another-request'});
assert.equal(view.command.stage,'SUBMITTED');
emitEvent('DELIVERY_ACK');
emitEvent('ACCEPTED');
emitEvent('DELIVERY_ACK');
emitEvent('COMPLETED',{result:'BATCH_STARTED'});
assert.deepEqual(Array.from(view.command.stages),['DELIVERED','ACCEPTED','COMPLETED']);
assert.equal(mqtt.send('PAUSE_BATCH',{ batch_id:1 }),true);
emitEvent('REJECTED',{error_code:'INVALID_STATE'});
assert.equal(view.command.result,'INVALID_STATE');
mqtt.send('STOP_BATCH',{batch_id:1});
const requestId=published.request_id;
client.emit('close');
assert.equal(view.connection,'OFFLINE');
assert.equal(view.fresh,false);
assert.equal(view.command.uncertain,true);
mqtt.connect('wss://localhost:9002/mqtt','user','password');
client.emit('connect');
emit('mct431/gateway/status',status);
assert.equal(mqtt.retry(),true);
assert.equal(published.request_id,requestId);
console.log('MQTT tests passed: WSS, freshness, QoS 1, correlation, rejection, disconnect and stable retry ID.');
