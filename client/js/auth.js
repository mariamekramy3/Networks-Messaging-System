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

function saveSession(token, username) {     /* save the login information in the browser's sessionStorage, under a key called "session"o */
  try {
    sessionStorage.setItem("session", JSON.stringify({         /* JSON.stringify() converts a JavaScript object into a JSON string. Opposite of JSON.parse(). */
        token: token,
        username: username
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
