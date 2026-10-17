/* Freedonia sign-in. POSTs the key; the server sets the session cookie on success. The key
 * never lands in the URL (tokens in URLs leak into history), and nothing here stores it. */

"use strict";

const form = document.getElementById("gate-form");
const key = document.getElementById("gate-key");
const go = document.getElementById("gate-go");
const err = document.getElementById("gate-error");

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
