/* chat.js - the main chat page (index.html).

The page has two screens, and chat.js switches between them:
  - list screen: your chats, all other users (tap one to start a private chat) and the "New group" form
  - chat screen: the messages of ONE conversation
Messages travel through a "transport" (WebSocketTransport or HttpTransport). Both have the same
methods, so this file doesn't care which one is running. */

const session = requireLogin();     /* stores this session's info (token, username and user id) */
const $ = (id) => document.getElementById(id);      // shortcut: $("me") means document.getElementById("me")

const listView = $("list-view");     /*  stores elements from index.html in variables */
const chatView = $("chat-view");
const messagesEl = $("messages");
const inputEl = $("input");

let conversations = [];     // your chats from the server: [{conversation_id, type, name, member_ids}]
let users = [];     // all other registered users: [{user_id, username}]
let current = null;     // the conversation open on screen right now (null while the list screen is showing)
let shown = new Set();     // message_ids already drawn in the open conversation, so none is drawn twice
const unread = {};     // conversation_id -> number of unread messages (the badge in the list)
const rows = {};     // client_message_id -> the bubble on screen (to mark it "sent")

$("me").textContent = session.username;       /* shows the current user's name on the page */

/* ---------- drawing ---------- */

/** Draw one message bubble. textContent (never innerHTML) keeps special characters safe. */
function addMessage({ text, sender, mine, pending }) {
  const row = document.createElement("div");    // dynamically create div element
  row.className = "msg " + (mine ? "mine" : "theirs") + (pending ? " pending" : "");     
  // set the class of the div to "msg mine" or "msg theirs" and add "pending" if the message is not yet confirmed by the server

  if (!mine && sender) {      // if the message is from another user, show their name
    const who = document.createElement("div");
    who.className = "who";
    who.textContent = sender;
    row.appendChild(who);
  }

  const body = document.createElement("div");       // creates another div and places the message text inside it
  body.textContent = text;
  row.appendChild(body);

  messagesEl.appendChild(row);
  messagesEl.scrollTop = messagesEl.scrollHeight;       // automatically scrolls the chat container to the bottom so the newest message is visible
  return row;
}

/* Draws a message that came from the server, unless it was already drawn. */
function showServerMessage(m) {
  if (shown.has(m.message_id)) return;      // already on screen: ignore (prevents duplicates)
  shown.add(m.message_id);
  addMessage({ text: m.content, sender: m.sender_name, mine: m.sender_id === session.user_id });     // mine = we sent it
}

/* Builds one tappable row for the lists: a name, an optional badge, and what happens on tap. */
function makeRow(label, badge, onClick) {
  const li = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "row";
  const name = document.createElement("span");
  name.textContent = label;
  btn.appendChild(name);
  if (badge) {      // the badge is the unread count
    const b = document.createElement("span");
    b.className = "badge";
    b.textContent = badge;
    btn.appendChild(b);
  }
  btn.addEventListener("click", onClick);
  li.appendChild(btn);
  return li;
}

/* Redraws the "Chats" list from the conversations array. */
function renderChats() {
  const ul = $("chats");
  ul.textContent = "";      // empty the list, then rebuild it
  if (conversations.length === 0) {
    const li = document.createElement("li");
    li.className = "note";
    li.textContent = "No chats yet. Pick someone below.";
    ul.appendChild(li);
  }
  conversations.forEach((c) => {
    const label = c.type === "group" ? c.name + " (group)" : c.name;
    ul.appendChild(makeRow(label, unread[c.conversation_id] || "", () => openConversation(c)));
  });
}

/* Redraws the "People" list from the users array. */
function renderPeople() {
  const ul = $("people");
  ul.textContent = "";
  if (users.length === 0) {
    const li = document.createElement("li");
    li.className = "note";
    li.textContent = "No other users yet.";
    ul.appendChild(li);
  }
  users.forEach((u) => ul.appendChild(makeRow(u.username, "", () => startPrivate(u))));
}

/* ---------- loading data from the server ---------- */

async function loadLists() {
  try {
    const [c, u] = await Promise.all([api("/conversations"), api("/users")]);     // ask for both lists at the same time
    conversations = c;
    users = u;
    $("list-note").textContent = "";
    renderChats();
    renderPeople();
    fillMemberChoices($("group-members"), users);     // the group form needs the user list too
  } catch (e) {
    $("list-note").textContent = errorText(e);
  }
}

/* Tapping a person: ask the server for the private chat with them (it creates it if it doesn't exist), then open it. */
async function startPrivate(user) {
  try {
    const conv = await api("/conversations", { body: { type: "private", with_user_id: user.user_id } });
    if (!conversations.some((c) => c.conversation_id === conv.conversation_id)) conversations.push(conv);
    openConversation(conv);
  } catch (e) {
    $("list-note").textContent = errorText(e);
  }
}

/* ---------- switching screens ---------- */

function showList() {
  current = null;     // no conversation is open any more
  chatView.hidden = true;
  listView.hidden = false;
  loadLists();      // refresh so new chats and people show up
}

async function openConversation(conv) {
  current = conv;
  unread[conv.conversation_id] = 0;     // opening a chat clears its unread badge
  shown = new Set();      // start with a clean "already drawn" list for this conversation
  messagesEl.textContent = "";      // clear the old bubbles
  $("chat-title").textContent = conv.type === "group" ? conv.name + " (group)" : conv.name;
  listView.hidden = true;
  chatView.hidden = false;

  try {
    const history = await api("/history/" + conv.conversation_id);      // every earlier message of this chat, oldest first
    if (current !== conv) return;     // the user already went back while we were loading: stop
    history.forEach(showServerMessage);
  } catch (e) {
    addMessage({ text: "Could not load history: " + errorText(e), sender: "server", mine: false });
  }
  // Messages typed earlier that never got confirmed (e.g. page reloaded while offline) are still in the outbox;
  // show the ones for this chat as pending. They are resent automatically once connected.
  transport.getPending()
    .filter((p) => p.conversation_id === conv.conversation_id)
    .forEach((p) => {
      rows[p.client_message_id] = addMessage({ text: p.content, mine: true, pending: true });
    });
}

/* ---------- which protocol to use: "ws" (WebSocket) or "http" (long polling) ---------- */

function getProtocol() {
  try { return localStorage.getItem("protocol") === "http" ? "http" : "ws"; } catch (e) { return "ws"; }      // the choice is remembered in the browser; default is WebSocket
}
function setProtocol(p) {
  try { localStorage.setItem("protocol", p); } catch (e) {}
}

const protocol = getProtocol();
$("protocol").value = protocol;     // make the dropdown show the saved choice
$("protocol").addEventListener("change", () => {      // when the user picks the other protocol
  setProtocol($("protocol").value);
  location.reload();      // simplest way to start cleanly on the other protocol
});

const STATUS_TEXT = {       // JavaScript object that maps connection states to the text displayed to the user
  connecting: "connecting",
  connected: "connected",
  disconnected: "offline, retrying",
};

const Transport = protocol === "http" ? HttpTransport : WebSocketTransport;     // pick the class; both work the same way from here on

const transport = new Transport({
  token: session.token,
  onMessage: (m) => {      // function runs when a message from SOMEONE ELSE arrives; m is the message object
    if (current && m.conversation_id === current.conversation_id) {     // it belongs to the chat that is open: draw it
      showServerMessage(m);
      return;
    }
    unread[m.conversation_id] = (unread[m.conversation_id] || 0) + 1;     // otherwise count it as unread
    if (conversations.some((c) => c.conversation_id === m.conversation_id)) renderChats();     // a chat we know: update its badge
    else loadLists();     // a chat we haven't seen yet (someone started a chat with us or added us to a group): reload the lists
  },

  onAck: (ack) => {     // handles the acknowledgment from the server that a message sent by the client has been received and processed
    shown.add(ack.message_id);      // remember its id so loading the history never draws our own message a second time
    const row = rows[ack.client_message_id];        // finds the html bubble with the same client_message_id as the ack received from the server
    if (row) row.classList.remove("pending");       // If the bubble exists, removes its pending CSS class.
  },

  onStatus: (s) => {       // runs whenever the connection status changes
    document.querySelectorAll(".status-live").forEach((el) => {     // update the status label on BOTH screens
      el.className = "status status-live " + s;
      el.textContent = STATUS_TEXT[s];
    });
  },

  onError: (err) => {       // If the transport reports an error, this displays it in the chat window as a message from the server
    if (err.code === "AUTH_FAILED") { logout(); return; }     // our token is no longer valid: back to the login page
    addMessage({ text: err.code + ": " + err.detail, sender: "server", mine: false });
  },
});

/* ---------- buttons ---------- */

$("logout").addEventListener("click", () => {     /* when the logout button is clicked */
  transport.stop();     /* stops the connection to the server */
  logout();     /* calls the logout function from auth.js to clear the session and redirect to login.html */
});

$("back").addEventListener("click", showList);      // "Back" in a chat returns to the list screen

// Sending.
$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = inputEl.value;
  if (!current || !text.trim()) return; // no chat open, or an empty message: ignore (the rest is sent exactly as typed)

  const id = transport.send(current.conversation_id, text);
  // The server does not echo our own message back, so we draw it ourselves.
  rows[id] = addMessage({ text, mine: true, pending: true });

  inputEl.value = "";
  inputEl.focus();
});

// Creating a group.
$("create-group").addEventListener("click", async () => {
  const errorEl = $("group-error");
  errorEl.textContent = "";
  const name = $("group-name").value.trim();
  const ids = selectedMemberIds($("group-members"));      // ids of the ticked users (from groups.js)
  if (!name) { errorEl.textContent = "Enter a group name"; return; }
  if (ids.length === 0) { errorEl.textContent = "Pick at least one member"; return; }
  try {
    const conv = await createGroup(name, ids);      // ask the server to create it (groups.js)
    conversations.push(conv);
    $("group-name").value = "";
    clearMemberChoices($("group-members"));
    $("new-group").open = false;      // close the form
    openConversation(conv);     // jump straight into the new group
  } catch (e) {
    errorEl.textContent = errorText(e);
  }
});

transport.start();      // connect to the server
loadLists();      // fetch the chats and people lists