/* groups.js - small helpers for the "New group" form in index.html.
   chat.js connects them to the page. */

/* Fills the container with one checkbox per user. */
function fillMemberChoices(container, users) {
  const keep = new Set(selectedMemberIds(container));     // remember which boxes were already ticked so refreshing the list doesn't untick them
  container.textContent = "";     // empty the container first
  users.forEach((u) => {      // for each user, build:  <label><input type="checkbox"> username</label>
    const label = document.createElement("label");
    label.className = "choice";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = u.user_id;      // the box carries the user's id, which we send to the server
    box.checked = keep.has(u.user_id);
    label.appendChild(box);
    label.appendChild(document.createTextNode(" " + u.username));     // createTextNode shows the name as plain text (safe)
    container.appendChild(label);
  });
}

/* Returns the ids of the ticked boxes as numbers, e.g. [2, 5]. */
function selectedMemberIds(container) {
  return Array.from(container.querySelectorAll("input:checked")).map((b) => Number(b.value));
}

/* Unticks every box (used after a group is created). */
function clearMemberChoices(container) {
  container.querySelectorAll("input").forEach((b) => (b.checked = false));
}

/* Asks the server to create a group. The server adds the creator automatically. */
function createGroup(name, memberIds) {
  return api("/groups", { body: { name, member_ids: memberIds } });     // api() is in auth.js
}