"use strict";
(() => {
  const mode = window.birdAtlasMode, settings = window.birdAtlasSettings;
  if (!mode || mode.hub || !settings) return;
  const $ = id => document.getElementById(id);
  const section = $("thermal-settings"), controls = $("thermal-controls");
  const enabled = $("thermal-enabled"), target = $("thermal-target"), note = $("thermal-state");
  let saved, etag, available = false;
  const draft = () => ({enabled: enabled.checked, target_c: target.valueAsNumber});
  const isEmbedded = () => (window.birdAtlasModeDraft?.() || mode.read()).embedded;
  function render() {
    section.hidden = !available || !isEmbedded();
    controls.disabled = section.hidden;
    target.disabled = !enabled.checked || section.hidden;
  }
  enabled.onchange = render;
  window.addEventListener("bird-atlas-mode-draft", render);
  window.addEventListener("bird-atlas-mode", render);
  settings.register("Temperature control", {
    changed: () => available && !!saved && isEmbedded() && JSON.stringify(draft()) !== saved,
    validate() {
      if (!isEmbedded()) throw Error("Temperature control is available only in Embedded mode.");
      if (!Number.isFinite(target.valueAsNumber) || target.valueAsNumber < 45 || target.valueAsNumber > 80)
        throw Error("Choose a target temperature from 45 to 80 °C.");
    },
    async save() {
      const wanted = draft();
      const response = await window.birdAtlasSettingsRequest("/api/thermal", {method:"POST", cache:"no-store",
        headers:{"Content-Type":"application/json", ...(etag ? {"If-Match":etag} : {})}, body:JSON.stringify(wanted)});
      let value;
      try { value = await response.json(); } catch {}
      if (!response.ok) throw Error(value?.error || "Could not save temperature settings.");
      if (value.enabled !== wanted.enabled || value.target_c !== wanted.target_c)
        throw Error("The station did not confirm the temperature settings. Reload before trying again.");
      saved = JSON.stringify(wanted); etag = response.headers.get("ETag");
      note.textContent = enabled.checked ? "Temperature control enabled." : "Temperature control off.";
    }
  });
  (async () => {
    await mode.ready;
    const response = await fetch("/api/thermal", {cache:"no-store", signal:AbortSignal.timeout(8000)});
    if (!response.ok) return;
    const value = await response.json();
    available = value.supported === true;
    if (!available) return;
    enabled.checked = value.enabled; target.value = value.target_c;
    saved = JSON.stringify(draft()); etag = response.headers.get("ETag");
    note.textContent = value.runtime?.state || "";
    render();
  })().catch(() => { section.hidden = true; });
})();
