"use strict";
(() => {
  const settings = window.birdAtlasSettings, menu = document.getElementById("capture-microphone");
  if (!settings || !menu) return;
  const status = document.getElementById("mic-status"), controls = document.getElementById("capture-controls");
  let saved, etag, pending;
  async function load() {
    if (pending) return pending;
    pending = (async () => {
      const response = await fetch("/api/capture/settings", {cache:"no-store", signal:AbortSignal.timeout(8000)});
      const value = await response.json();
      if (!response.ok) throw Error(value.error || "Could not load microphones. Refresh inputs to retry.");
      const draft = saved && menu.value !== saved ? menu.value : value.microphone;
      const options = [new Option("Automatic", "automatic"),
        ...value.inputs.map(input => new Option(input.name, input.id))];
      if (!options.some(option => option.value === draft)) options.push(new Option("Selected microphone (disconnected)", draft));
      menu.replaceChildren(...options); menu.value = draft;
      saved = value.microphone; etag = response.headers.get("ETag"); controls.disabled = false;
      status.textContent = value.inputs.length ? "" : "No microphones connected. Connect one, then refresh inputs.";
    })();
    try { await pending; } finally { pending = null; }
  }
  settings.register("Microphones", {
    changed: () => !!saved && menu.value !== saved,
    async save() {
      const wanted = menu.value;
      const response = await window.birdAtlasSettingsRequest("/api/capture/settings", {method:"POST", cache:"no-store",
        headers:{"Content-Type":"application/json", ...(etag ? {"If-Match":etag} : {})}, body:JSON.stringify({microphone:wanted})});
      const value = await response.json();
      if (!response.ok) throw Error(value.error || "Could not save the microphone.");
      if (value.microphone !== wanted) throw Error("The station did not confirm the selected microphone.");
      saved = wanted; etag = response.headers.get("ETag");
      status.textContent = "Microphone saved. Monitoring uses this input when it resumes.";
      window.dispatchEvent(new Event("bird-atlas-microphones-changed"));
    }
  });
  document.getElementById("scan-mics").onclick = () => load().catch(error => { status.textContent = error.message; });
  load().catch(error => { status.textContent = error.message; });
})();
