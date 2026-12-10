/**
 * dashboard.js - live server statistics (dashboard.html).
 *
 * Reads the server's metrics once per second and updates the numbers on the
 * page without reloading it.
 */

// Student 4 will provide /api/metrics later; change this one line then.
const METRICS_URL = "/metrics";
const REFRESH_MS = 1000;
const MAX_POINTS = 60;

// [field name in the server's JSON, label shown on screen]
const FIELDS = [
  ["active_connections", "Active connections"],
  ["messages_total", "Messages total"],
  ["messages_per_second", "Messages per second"],
  ["avg_processing_ms", "Avg processing time (ms)"],
  ["duplicates_blocked", "Duplicates blocked"],
  ["errors_total", "Errors"],
  ["connections_total", "Connections since start"],
  ["uptime_seconds", "Uptime (seconds)"],
];

const statusEl = document.getElementById("status");
const lineEl = document.getElementById("line");
const history = []; // recent messages_per_second readings, for the chart
const valueEls = {}; // field name -> the element showing its value

// Build one tile per metric (once).
const tilesEl = document.getElementById("tiles");
FIELDS.forEach(([key, label]) => {
  const tile = document.createElement("div");
  tile.className = "tile";
  const l = document.createElement("div");
  l.className = "label";
  l.textContent = label;
  const v = document.createElement("div");
  v.className = "value";
  v.textContent = "-";
  tile.appendChild(l);
  tile.appendChild(v);
  tilesEl.appendChild(tile);
  valueEls[key] = v;
});

function drawChart() {
  const max = Math.max(1, ...history);
  const step = 300 / (MAX_POINTS - 1);
  lineEl.setAttribute(
    "points",
    history.map((v, i) => `${(i * step).toFixed(1)},${(76 - (v / max) * 72).toFixed(1)}`).join(" ")
  );
}

async function refresh() {
  try {
    const res = await fetch(METRICS_URL, { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();

    FIELDS.forEach(([key]) => {
      if (key in data) valueEls[key].textContent = data[key];
    });
    history.push(Number(data.messages_per_second) || 0);
    if (history.length > MAX_POINTS) history.shift();
    drawChart();

    statusEl.className = "status connected";
    statusEl.textContent = "live";
  } catch (e) {
    statusEl.className = "status disconnected";
    statusEl.textContent = "server unreachable";
  }
}

refresh();
setInterval(refresh, REFRESH_MS);