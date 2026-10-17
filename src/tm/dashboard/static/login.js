/* Freedonia sign-in. POSTs the key; the server sets the session cookie on success. The key
 * never lands in the URL (tokens in URLs leak into history), and nothing here stores it. */

"use strict";

const form = document.getElementById("gate-form");
const key = document.getElementById("gate-key");
const go = document.getElementById("gate-go");
const err = document.getElementById("gate-error");
const show = document.getElementById("gate-show");

show.addEventListener("click", () => {
  const revealed = key.type === "text";
  key.type = revealed ? "password" : "text";
  show.textContent = revealed ? "Show" : "Hide";
  show.setAttribute("aria-pressed", revealed ? "false" : "true");
  show.setAttribute("aria-label", revealed ? "Show the key" : "Hide the key");
  key.focus();
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const supplied = key.value.trim();
  if (!supplied) { key.focus(); return; }
  go.disabled = true;
  err.hidden = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: supplied }),
    });
    if (r.ok) {
      window.location.replace("/");
      return;
    }
    const body = await r.json().catch(() => ({}));
    err.textContent = body.detail || "That key was not accepted.";
    err.hidden = false;
    key.select();
  } catch {
    err.textContent = "Could not reach the local server. Is tools/dashboard.py still running?";
    err.hidden = false;
  } finally {
    go.disabled = false;
  }
});
