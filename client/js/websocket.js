/**
 * websocket.js - WebSocket transport for the chat client (Student 3).
 *
 * Talks to the server using docs/protocol_specification.md (v0.2).
 *
 * What this class does:
 *   1. Connects to /ws?token=... and sends SYNC right away to get missed messages.
 *   2. Keeps an "outbox" of messages that haven't been ACKed yet. The outbox is
 *      saved in localStorage, and everything in it is resent after every reconnect.
 *      The server ignores repeats because the client_message_id is the same.
 *   3. Ignores messages it has already shown (dedupe by message_id).
 *   4. Sends PING every 5 s. If nothing arrives for 10 s, it assumes the
 *      connection is dead (e.g. airplane mode) and reconnects.
 *   5. Reconnects automatically with backoff (1s, 2s, 4s ... max 10s), and also
 *      when the browser says it is back online or the tab becomes visible again.
 *
 * Usage:
 *   const t = new WebSocketTransport({
 *     token: "1",
 *     onMessage: (msg) => { ... },   // msg = NEW_MESSAGE object from someone else
 *     onAck:     (ack) => { ... },   // ack = {client_message_id, message_id, timestamp}
 *     onStatus:  (s)   => { ... },   // "connecting" | "connected" | "disconnected"
 *     onError:   (err) => { ... },   // err = {code, detail}
 *   });
 *   t.start();
 *   t.send(conversationId, "hello");  // returns the client_message_id
 */

const PING_EVERY_MS = 5000;     // Send a PING every 5 seconds
const DEAD_AFTER_MS = 10000;        // Assume connection is dead if nothing arrives for 10 seconds
const MAX_BACKOFF_MS = 10000;       // Maximum wait before attempting reconnection

/** UUID (Universal Unique Identifier) v4 that works on plain http:// pages (crypto.randomUUID does not). */
function makeId() {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => { 
// Every outgoing message gets its own ID. 
// This lets the client and server recognize the same message even if it is transmitted more than once.
    const r = (Math.random() * 16) | 0;    // integer from 0 to 15
    return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
  });
}

class WebSocketTransport {
  constructor({ token, onMessage, onAck, onStatus, onError }) {
    this.token = token;
    this.onMessage = onMessage || (() => {});       // If onMessage was provided, use it. Otherwise, use an empty function.
    this.onAck = onAck || (() => {});
    this.onStatus = onStatus || (() => {});
    this.onError = onError || (() => {});

    this.ws = null;
    this.stopped = false;
    this.backoff = 1000;
    this.reconnectTimer = null;
    this.pingTimer = null;
    this.lastHeard = 0;

    this.seen = new Set(); // message_ids already shown
    this.lastId = this._load("last_id", 0); // highest message_id from OTHERS
    this.outbox = this._load("outbox", []); // unacked outgoing messages
  }

  // ---------- public API ----------

  start() {
    this.stopped = false;
    window.addEventListener("online", this._wake);
    document.addEventListener("visibilitychange", this._wake);
    this._connect();
  }

  /** Fully shut down (used when switching protocol or logging out). */
  stop() {
    this.stopped = true;
    window.removeEventListener("online", this._wake);
    document.removeEventListener("visibilitychange", this._wake);
    this._teardown();
  }

  /** Queue a message and send it if connected. Returns its client_message_id. */
  send(conversationId, content) {
    const item = {
      client_message_id: makeId(),
      conversation_id: conversationId,
      content: content,
    };
    this.outbox.push(item);
    this._save("outbox", this.outbox);
    this._flush();
    return item.client_message_id;
  }

  /** Messages still waiting for an ACK (UI can show them as "pending"). */
  getPending() {
    return this.outbox.slice();
  }

  // ---------- connection handling ----------

  _connect() {
    if (this.stopped || this.ws) return;
    this.onStatus("connecting");

    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/ws?token=${encodeURIComponent(this.token)}`;
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onopen = () => {
      if (this.ws !== ws) return;
      this.backoff = 1000;
      this.lastHeard = Date.now();
      this.onStatus("connected");
      this._sendRaw({ type: "SYNC", last_message_id: this.lastId });
      this._flush(); // resend anything still unacked
      this._startHeartbeat();
    };

    ws.onmessage = (event) => {
      if (this.ws !== ws) return;
      this.lastHeard = Date.now();
      let m;
      try {
        m = JSON.parse(event.data);
      } catch (e) {
        return;
      }
      this._handle(m);
    };

    ws.onclose = () => {
      if (this.ws !== ws) return; // an old socket we already replaced
      this._teardown();
      this._scheduleReconnect();
    };

    ws.onerror = () => {}; // onclose always follows
  }

  _handle(m) {
    switch (m.type) {
      case "NEW_MESSAGE":
        this._deliver(m);
        break;
      case "SYNC_RESULT":
        (m.messages || []).forEach((x) => this._deliver(x));
        break;
      case "ACK":
        // Message is safely stored on the server: remove it from the outbox.
        // NOTE: we do NOT move lastId here. The ACK is for our own message,
        // and moving lastId could make us skip older messages from others.
        this.outbox = this.outbox.filter(
          (o) => o.client_message_id !== m.client_message_id
        );
        this._save("outbox", this.outbox);
        this.onAck(m);
        break;
      case "ERROR":
        this.onError({ code: m.code, detail: m.detail });
        break;
      case "PONG":
        break; // lastHeard already updated
    }
  }

  _deliver(m) {
    if (this.seen.has(m.message_id)) return; // duplicate: ignore
    this.seen.add(m.message_id);
    if (m.message_id > this.lastId) {
      this.lastId = m.message_id;
      this._save("last_id", this.lastId);
    }
    this.onMessage(m);
  }

  _flush() {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    for (const item of this.outbox) {
      this._sendRaw({ type: "SEND_MESSAGE", ...item });
    }
  }

  _sendRaw(obj) {
    try {
      this.ws.send(JSON.stringify(obj));
    } catch (e) {
      /* socket is dying; heartbeat or onclose will handle it */
    }
  }

  // ---------- heartbeat and reconnect ----------

  _startHeartbeat() {
    clearInterval(this.pingTimer);
    this.pingTimer = setInterval(() => {
      if (Date.now() - this.lastHeard > DEAD_AFTER_MS) {
        // Silent for too long: treat as dead and start over.
        this._teardown();
        this._scheduleReconnect(0);
        return;
      }
      this._sendRaw({ type: "PING" });
    }, PING_EVERY_MS);
  }

  _teardown() {
    clearInterval(this.pingTimer);
    const ws = this.ws;
    this.ws = null; // handlers check this, so the old socket becomes harmless
    if (ws) {
      try {
        ws.close();
      } catch (e) {}
    }
    this.onStatus("disconnected");
  }

  _scheduleReconnect(delay) {
    if (this.stopped || this.reconnectTimer) return;
    const wait = delay === undefined ? this.backoff : delay;
    this.backoff = Math.min(this.backoff * 2, MAX_BACKOFF_MS);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this._connect();
    }, wait);
  }

  /** Browser came back online or tab became visible: reconnect now if needed. */
  _wake = () => {
    if (this.stopped || document.hidden) return;
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
      this._teardown();
      this._connect();
    }
  };

  // ---------- localStorage helpers (wrapped: storage can fail) ----------

  _key(name) {
    return `chat_${name}_${this.token}`;
  }
  _load(name, fallback) {
    try {
      const v = localStorage.getItem(this._key(name));
      return v === null ? fallback : JSON.parse(v);
    } catch (e) {
      return fallback;
    }
  }
  _save(name, value) {
    try {
      localStorage.setItem(this._key(name), JSON.stringify(value));
    } catch (e) {}
  }
}