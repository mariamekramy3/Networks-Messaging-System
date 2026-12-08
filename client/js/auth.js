/* auth.js - remembers who is logged in on THIS browser tab.

We use sessionStorage (not localStorage) so that two tabs on the same 
computer can be logged in as two different users, which is handy for testing.
 */

function getSession() {
  try {
    const s = sessionStorage.getItem("session");         /* sessionStorage a storage area provided by the browser that allows JavaScript to save information. */
    return s ? JSON.parse(s) : null;        /* data stored using browser storage is stored as a string. JSON.parse() converts a JSON string back into a JavaScript object. */
  } catch (e) {
    return null;        /* handles errors by treating the session as unavailable */
  }
}

function saveSession(token, username, userId) {     /* save the login information in the browser's sessionStorage, under a key called "session" */
  try {
    sessionStorage.setItem("session", JSON.stringify({         /* JSON.stringify() converts a JavaScript object into a JSON string. Opposite of JSON.parse(). */
        token: token,
        username: username,
        user_id: userId     // the server's id for this user; chat.js uses it to tell which messages are ours
    }));
  } catch (e) {}        /* catches errors and ignores them */
}

function logout() {
  try {
    sessionStorage.removeItem("session");
  } catch (e) {}
  location.href = "login.html";     /* redirects the browser to the login page upon ending session*/
}

/* Call at the top of a page that needs a logged-in user. */
function requireLogin() {
  const s = getSession();
  if (!s) location.href = "login.html";     /* if s doesn't exist, redirect to login page */
  return s;
}

/* Talks to the server's API. Examples: api("/users")  or  api("/login", { body: { username, password } }).
   It adds the login token to every request, sends the body as JSON and returns the server's reply as an object.
   If the server answers with an error, it throws an Error whose message is the server's "detail" text. */
async function api(path, options = {}) {      // async means this function can wait (await) for the server's answer
  const s = getSession();
  const hasBody = options.body !== undefined;     // true when we have data to send
  const headers = {};
  if (s) headers.Authorization = "Bearer " + s.token;     // proves to the server who we are
  if (hasBody) headers["Content-Type"] = "application/json";     // tells the server the body is JSON

  const res = await fetch("/api" + path, {     // fetch sends the request over the network and waits for the reply
    method: options.method || (hasBody ? "POST" : "GET"),     // POST when sending data, GET when only asking
    headers,
    body: hasBody ? JSON.stringify(options.body) : undefined,     // turn the object into JSON text
  });

  let data = null;
  try { data = await res.json(); } catch (e) {}     // read the reply as JSON (some replies have no body)

  if (res.status === 401 && s) logout();     // 401 = not allowed: our token is no longer valid, so log out
  if (!res.ok) {     // any other error status (400, 403, 404, 409, ...)
    const err = new Error((data && data.detail) || "Request failed (" + res.status + ")");
    err.status = res.status;
    err.code = data && data.code;
    throw err;     // the code that called api() catches this and shows the message
  }
  return data;
}

/* Text to show the user when an api() call failed. */
function errorText(e) {
  return e.status ? e.message : "Cannot reach the server";     // no status means the request never reached the server
}