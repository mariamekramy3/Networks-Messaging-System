/**
 * http.js - HTTP long-polling transport (the second protocol).
 *
 * Same methods and callbacks as WebSocketTransport (websocket.js), so chat.js
 * can use either one. Load websocket.js BEFORE this file (it provides makeId).
 *
 * Endpoints (docs/protocol_specification.md, section 9). Both send the header
 * "Authorization: Bearer <token>":
 *   POST /api/messages                 body = SEND_MESSAGE fields; reply = the ACK
 *   GET  /api/sync?last_message_id=N   server holds the request open until
 *                                      something newer than N exists, then answers
 *
 * ASSUMPTIONS to confirm with Student 4: the sync reply is {"messages":[...]}
 * or a plain list of NEW_MESSAGE objects, and the POST reply contains message_id.
 *
 * How it differs from WebSocket: the phone asks "anything new?" over and over
 * (each question waits up to ~25 s on the server) instead of keeping one
 * connection open. Sending is a separate request.
 */

const POLL_TIMEOUT_MS = 30000; // give up on one poll after 30 s and ask again
const MIN_POLL_GAP_MS = 1000;  // if the server answers instantly with nothing, wait a bit
const HTTP_MAX_BACKOFF_MS = 10000;

function sleepMs(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

class HttpTransport {
  constructor({ token, onMessage, onAck, onStatus, onError }) {
    this.token = token;
    this.onMessage = onMessage || (() => {});
    this.onAck = onAck || (() => {});
    this.onStatus = onStatus || (() => {});
    this.onError = onError || (() => {});

    this.stopped = true;
    this.controller = null;
    this.backoff = 1000;
    this.flushing = false;
    this.status = "";

    this.seen = new Set();
    // Same storage keys as WebSocketTransport, so switching protocol keeps your state.
    this.lastId = this._load("last_id", 0);
    this.outbox = this._load("outbox", []);
  }

  // ---------- public API (same as WebSocketTransport) ----------

  start() {
    if (!this.stopped) return;
    this.stopped = false;
    this._setStatus("connecting");
    this._pollLoop();
    this._flush();
  }

  stop() {
    this.stopped = true;
    if (this.controller) this.controller.abort();
  }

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

  getPending() {
    return this.outbox.slice();
  }

  // ---------- receiving: the long-poll loop ----------

  async _pollLoop() {
    while (!this.stopped) {
      const started = Date.now();
      const controller = new AbortController();
      this.controller = controller;
      const timer = setTimeout(() => controller.abort(), POLL_TIMEOUT_MS);
      try {
        const res = await fetch(`/api/sync?last_message_id=${this.lastId}`, {
          headers: this._headers(false),
          signal: controller.signal,
          cache: "no-store",
        });
        if (res.status === 401) {
          this.onError({ code: "AUTH_FAILED", detail: "Please log in again" });
          this.stop();
          this._setStatus("disconnected");
          return;
        }
        if (!res.ok) throw new Error("HTTP " + res.status);

        const data = await res.json();
        const msgs = Array.isArray(data) ? data : data.messages || [];
        this._setStatus("connected");
        this.backoff = 1000;
        msgs.forEach((m) => this._deliver(m));
        this._flush(); // retry anything still unacknowledged

        if (msgs.length === 0 && Date.now() - started < MIN_POLL_GAP_MS) {
          await sleepMs(MIN_POLL_GAP_MS); // don't hammer a server that answers instantly
        }
      } catch (e) {
        if (this.stopped) return;
        if (e.name === "AbortError") continue; // poll timed out: just ask again
        this._setStatus("disconnected");
        await sleepMs(this.backoff);
        this.backoff = Math.min(this.backoff * 2, HTTP_MAX_BACKOFF_MS);
      } finally {
        clearTimeout(timer);
      }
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

  // ---------- sending: POST each unacknowledged message ----------

  async _flush() {
    if (this.flushing) return;
    this.flushing = true;
    try {
      for (const item of this.outbox.slice()) {
        if (this.stopped) break;
        const res = await fetch("/api/messages", {
          method: "POST",
          headers: this._headers(true),
          body: JSON.stringify(item),
        });
        if (res.status === 401) break; // not logged in: keep the message
        if (res.status >= 400 && res.status < 500) {
          // The server refused it for good, so retrying would never help.
          let err = {};
          try { err = await res.json(); } catch (e) {}
          this._removeFromOutbox(item.client_message_id);
          this.onError({ code: err.code || "HTTP_" + res.status, detail: err.detail || "Message rejected" });
          continue;
        }
        if (!res.ok) break; // server problem: keep it, retry later
        let ack = {};
        try { ack = await res.json(); } catch (e) {}
        this._removeFromOutbox(item.client_message_id);
        this.onAck({ ...ack, client_message_id: item.client_message_id });
      }
    } catch (e) {
      /* network is down: messages stay in the outbox and are retried after the next successful poll */
    } finally {
      this.flushing = false;
    }
  }

  _removeFromOutbox(id) {
    this.outbox = this.outbox.filter((o) => o.client_message_id !== id);
    this._save("outbox", this.outbox);
  }

  // ---------- helpers ----------

  _headers(json) {
    const h = { Authorization: "Bearer " + this.token };
    if (json) h["Content-Type"] = "application/json";
    return h;
  }

  _setStatus(s) {
    if (s === this.status) return;
    this.status = s;
    this.onStatus(s);
  }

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