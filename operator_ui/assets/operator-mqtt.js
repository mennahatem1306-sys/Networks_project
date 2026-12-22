(() => {
  "use strict";

  const topics = {
    commands: "mct431/operator/commands",
    events: "mct431/operator/events",
    status: "mct431/gateway/status",
  };
  const eventStages = {
    DELIVERY_ACK: "DELIVERED", DELIVERED: "DELIVERED", ACCEPTED: "ACCEPTED",
    IN_PROGRESS: "IN_PROGRESS", COMPLETED: "COMPLETED", REJECTED: "REJECTED", FAILED: "FAILED",
  };
  const ranks = { SUBMITTED: 0, DELIVERED: 1, ACCEPTED: 2, IN_PROGRESS: 3, COMPLETED: 4, REJECTED: 4, FAILED: 4 };
  const statusLifetime = 15000;

  function create(notify) {
    let client;
    let connection = "OFFLINE";
    let snapshot;
    let session;
    let lastTimestamp = 0;
    let expiry;
    let command;
    let commandTimeout;
    let principal;

    const fresh = () => connection === "CONNECTED" && snapshot !== undefined && Date.now() - snapshot.timestamp < statusLifetime;
    const pending = () => Boolean(command && ranks[command.stage] < ranks.COMPLETED);
    const update = () => notify({ connection, fresh: fresh(), snapshot, command });

    function offline(reason) {
      connection = reason;
      clearTimeout(expiry);
      if (pending()) command.uncertain = true;
      update();
    }

    function disconnect() {
      const previous = client;
      client = undefined;
      if (previous) previous.end(true);
      offline("OFFLINE");
    }

    function receiveStatus(message, retained) {
      const timestamp = Date.parse(message.timestamp);
      const age = Date.now() - timestamp;
      const id = message.session_id;
      if (!Number.isFinite(timestamp) || age < -2000 || age >= statusLifetime ||
          !["string", "number"].includes(typeof id) || !String(id).trim() ||
          !["IDLE", "RUNNING", "PAUSED", "FAULT"].includes(message.state) ||
          !["PRODUCTION", "BENCHMARKING"].includes(message.operating_mode)) return;
      // A retained snapshot cannot establish a new session. Wait for a live update.
      if (retained && id !== session || timestamp < lastTimestamp) return;
      session = id;
      lastTimestamp = timestamp;
      snapshot = { timestamp, state: message.state, mode: message.operating_mode };
      clearTimeout(expiry);
      expiry = setTimeout(update, statusLifetime - age + 1);
      update();
    }

    function receiveEvent(message, retained) {
      if (retained || !pending() || message.request_id !== command.requestId ||
          !Number.isSafeInteger(message.cmd_id) || message.cmd_id < 1 ||
          (command.cmdId !== undefined && message.cmd_id !== command.cmdId)) return;
      const kind = message.event ?? message.msg_type;
      if (!Object.hasOwn(eventStages, kind)) return;
      const stage = eventStages[kind];
      if (ranks[stage] < ranks[command.stage] || command.stages.includes(stage)) return;
      command.cmdId = message.cmd_id;
      command.stage = stage;
      command.stages.push(stage);
      command.uncertain = false;
      command.result = message.error_code ?? message.result ?? "";
      command.reason = message.reason ?? "";
      if (!pending()) clearTimeout(commandTimeout);
      update();
    }

    function connect(endpoint, username, password) {
      const url = new URL(endpoint);
      if (url.protocol !== "wss:" || url.username || url.password || url.hash) throw new Error("Enter a WSS URL without credentials or a fragment.");
      if (!globalThis.mqtt?.connect) throw new Error("The MQTT client could not load. Open the dashboard through the Gateway.");
      if (!username || !password) throw new Error("Enter your operator credentials.");
      const identity = JSON.stringify([url.href, username]);
      if (pending() && identity !== principal) throw new Error("Reconnect with the original operator account to resolve its pending request.");
      principal = identity;
      disconnect();
      snapshot = undefined;
      session = undefined;
      lastTimestamp = 0;
      connection = "CONNECTING";
      update();
      const current = globalThis.mqtt.connect(url.href, { username, password, protocolVersion: 4,
        clean: true, reconnectPeriod: 0, connectTimeout: 8000, queueQoSZero: false });
      client = current;
      current.on("connect", () => {
        current.subscribe({ [topics.events]: { qos: 1 }, [topics.status]: { qos: 0 } }, (error, granted) => {
          if (client !== current) return;
          if (error || granted?.length !== 2 || granted.some(({ qos }) => qos >= 128)) {
            disconnect();
            offline("SUBSCRIPTION REJECTED");
            return;
          }
          connection = "CONNECTED";
          update();
        });
      });
      current.on("message", (topic, payload, packet) => {
        if (client !== current || payload.length > 32768) return;
        let message;
        try { message = JSON.parse(payload.toString()); } catch { return; }
        if (!message || message.schema_version !== 1) return;
        if (topic === topics.status) receiveStatus(message, packet?.retain);
        if (topic === topics.events) receiveEvent(message, packet?.retain);
      });
      current.on("close", () => { if (client === current) offline("OFFLINE"); });
      current.on("error", () => {
        if (client !== current) return;
        disconnect();
        offline("CONNECTION REJECTED OR UNREACHABLE");
      });
    }

    function send(type, fields, retry = false) {
      if (!fresh() || !client?.connected || (pending() && (!retry || !command.uncertain))) return false;
      if (!retry) {
        const requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
        command = { requestId, stage: "SUBMITTED", stages: [], brokerAcknowledged: false,
          payload: JSON.stringify({ schema_version: 1, msg_type: type, request_id: requestId, ...fields }) };
      }
      const submitted = command;
      submitted.uncertain = false;
      submitted.brokerAcknowledged = false;
      clearTimeout(commandTimeout);
      commandTimeout = setTimeout(() => { if (command === submitted && pending()) { submitted.uncertain = true; update(); } }, 20000);
      update();
      client.publish(topics.commands, submitted.payload, { qos: 1, retain: false }, (error) => {
        if (command !== submitted) return;
        if (error && pending()) submitted.uncertain = true;
        if (!error) submitted.brokerAcknowledged = true;
        update();
      });
      return true;
    }

    return { connect, disconnect, fresh, pending, send, retry: () => send(undefined, undefined, true) };
  }

  globalThis.OperatorMqtt = { create };
})();
