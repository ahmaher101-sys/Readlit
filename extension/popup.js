"use strict";

const dot = document.getElementById("dot");
const state = document.getElementById("state");
const send = document.getElementById("send");
const note = document.getElementById("note");

browser.runtime.sendMessage({ cmd: "status" }).then(({ connected }) => {
  dot.classList.toggle("on", connected);
  state.textContent = connected ? "Connected to Readlit" : "Readlit app isn't running";
  send.disabled = !connected;
});

send.addEventListener("click", async () => {
  send.disabled = true;
  await browser.runtime.sendMessage({ cmd: "send_page" });
  note.textContent = "Sent. Readlit is loading the chapter.";
  setTimeout(() => window.close(), 700);
});
