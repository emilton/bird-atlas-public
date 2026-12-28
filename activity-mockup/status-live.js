"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const button = $("live-feed"), menu = $("live-microphone"), controls = $("live-controls");
  const message = $("live-message"), clock = $("live-clock"), volume = $("live-volume");
  const runtime = window.birdAtlasMode;
  if (!button || !runtime) return;
  const prefix = runtime.hub ? "/api/microphones" : "/api/live";
  let live, password, replace = false, loading = 0;
  const dialog = document.createElement("dialog");
  dialog.setAttribute("aria-labelledby", "live-password-title");
  dialog.innerHTML = '<form method="dialog"><h2 id="live-password-title">Station live feed</h2><label for="live-password">Settings password</label><input id="live-password" type="password" autocomplete="current-password" required><p id="live-password-error" role="status"></p><div class="actions"><button value="continue">Continue</button><button type="button" class="secondary" id="live-cancel">Cancel</button></div></form>';
  document.body.append(dialog);
  $("live-cancel").onclick = () => dialog.close("cancel");
  function askPassword(retry) {
    $("live-password").value = "";
    $("live-password-error").textContent = retry ? "Incorrect password. Try again." : "";
    dialog.returnValue = "";
    return new Promise(resolve => {
      dialog.addEventListener("close", () => {
        const value = dialog.returnValue === "continue" ? $("live-password").value : null;
        $("live-password").value = "";
        resolve(value);
      }, {once:true});
      dialog.showModal(); $("live-password").focus();
    });
  }
  function headers() {
    return {"Content-Type":"application/json", ...(password ? {"X-Bird-Atlas-Password":password} : {})};
  }
  async function grant(session) {
    while (live === session) {
      const response = await fetch(prefix + "/listen", {method:"POST", cache:"no-store",
        headers:headers(), body:JSON.stringify({id:session.id, replace}), signal:session.abort.signal});
      if (response.status === 401) {
        const value = await askPassword(!!password);
        if (value === null) throw Error("Live feed canceled.");
        password = btoa(String.fromCharCode(...new TextEncoder().encode(value)));
        continue;
      }
      let result;
      try { result = await response.json(); } catch {}
      if (!response.ok) {
        replace = response.status === 409;
        throw Error(result?.error || "Could not open the live microphone.");
      }
      if (!new RegExp("^" + prefix + "/live/[A-Za-z0-9_-]{32}$").test(result?.url))
        throw Error("The station returned an invalid live feed.");
      session.token = result.url.split("/").pop();
      return result.url;
    }
  }
  function release(session) {
    if (!session.token) return;
    fetch(prefix + "/stop", {method:"POST", headers:headers(), keepalive:true,
      body:JSON.stringify({id:session.id, token:session.token})}).catch(() => {});
  }
  function stop(note = "Live feed stopped.") {
    const session = live;
    live = null;
    if (session) {
      clearTimeout(session.timeout);
      session.abort.abort();
      session.context.close().catch(() => {});
      release(session);
    }
    if (dialog.open) dialog.close("cancel");
    button.textContent = replace ? "▶ Restart live feed" : "▶ Live feed";
    button.setAttribute("aria-pressed", "false");
    menu.disabled = false;
    volume.parentElement.hidden = true;
    clock.textContent = "";
    message.textContent = note;
  }
  function deadline(session, ms) {
    clearTimeout(session.timeout);
    session.timeout = setTimeout(() => { if (live === session) stop("Live audio stopped responding. Press Live feed to reconnect."); }, ms);
  }
  async function stream(session) {
    const url = await grant(session);
    if (live !== session) { release(session); return; }
    replace = false;
    const response = await fetch(url, {cache:"no-store", headers:{Accept:"audio/L16"}, signal:session.abort.signal});
    if (!response.ok || !response.headers.get("Content-Type")?.toLowerCase().startsWith("audio/l16;"))
      throw Error("The station could not stream live audio.");
    const reader = response.body.getReader(), packet = new Uint8Array(4800), samples = new DataView(packet.buffer);
    const context = session.context;
    let used = 0, next = 0, played = 0;
    try {
      while (live === session) {
        const {value, done} = await reader.read();
        if (done) throw Error("Live feed ended. Press Live feed to reconnect.");
        for (let offset = 0; offset < value.length;) {
          const size = Math.min(packet.length - used, value.length - offset);
          packet.set(value.subarray(offset, offset + size), used); offset += size; used += size;
          if (used < packet.length) continue;
          used = 0;
          if (next - context.currentTime > .8) continue;
          const buffer = context.createBuffer(1, 2400, 24000), channel = buffer.getChannelData(0);
          for (let i = 0; i < 2400; i++) channel[i] = samples.getInt16(i * 2, false) / 32768;
          const source = context.createBufferSource(); source.buffer = buffer; source.connect(session.gain);
          source.onended = () => {
            source.disconnect();
            if (live !== session) return;
            played += 2400;
            message.textContent = "Listening to " + session.name + ".";
            const seconds = Math.floor(played / 24000);
            clock.textContent = "Live · " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
            deadline(session, 12000);
          };
          if (next < context.currentTime + .01) next = context.currentTime + .15;
          source.start(next); next += buffer.duration;
        }
      }
    } finally { reader.releaseLock(); }
  }
  button.onclick = async () => {
    if (live) { stop(); return; }
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) { message.textContent = "This browser does not support live audio playback."; return; }
    const session = {id:menu.value, name:menu.selectedOptions[0].text, context:new Audio(), abort:new AbortController()};
    live = session;
    session.gain = session.context.createGain(); session.gain.connect(session.context.destination);
    session.gain.gain.value = Number(volume.value) / 100;
    button.textContent = "■ Stop feed"; button.setAttribute("aria-pressed", "true");
    menu.disabled = true; volume.parentElement.hidden = false;
    message.textContent = "Opening " + session.name + "…";
    deadline(session, 45000);
    try { await session.context.resume(); await stream(session); }
    catch (error) { if (live === session) stop(error.message || "Live audio is unavailable."); }
  };
  volume.oninput = () => live?.gain.gain.setTargetAtTime(Number(volume.value) / 100, live.context.currentTime, .02);
  menu.onchange = () => { replace = false; stop(""); };
  window.addEventListener("pagehide", () => { stop(""); password = undefined; });
  document.addEventListener("visibilitychange", () => { if (document.hidden && live) stop(); });
  window.addEventListener("bird-atlas-mode", () => { stop(live ? "Live feed stopped." : ""); load().catch(error => { message.textContent = error.message; }); });
  async function load() {
    const sequence = ++loading;
    button.disabled = true;
    await runtime.ready;
    const response = await fetch(prefix + "/settings", {cache:"no-store"});
    if (!response.ok) throw Error("Could not load live microphones. Refresh to retry.");
    const inputs = (await response.json()).filter(input => input.connected && !input.restricted && input.saved);
    if (sequence !== loading) return;
    let wanted = new URLSearchParams(location.search).get("mic");
    try { wanted ||= sessionStorage.getItem("bird-atlas-selected-microphone"); } catch {}
    menu.replaceChildren(...inputs.map(input => new Option(input.name, input.id)));
    if (inputs.some(input => input.id === wanted)) menu.value = wanted;
    controls.hidden = !inputs.length;
    $("live-microphone-label").hidden = inputs.length < 2;
    volume.parentElement.hidden = true;
    button.disabled = !inputs.length;
    if (!inputs.length) message.textContent = "No microphone is connected.";
  }
  load().catch(error => { message.textContent = error.message; });
})();
