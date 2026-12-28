(() => {
  const el = id => document.getElementById(id);
  const button = el("wifi-join"), setup = !!document.querySelector("[data-phone-setup]");
  let timer, joining = false, stationUrl = "http://garden.local";
  const options = () => ({cache: "no-store", ...(typeof AbortSignal !== "undefined" && AbortSignal.timeout ? {signal: AbortSignal.timeout(8000)} : {})});
  function schedule() {
    if (setup) { clearTimeout(timer); timer = setTimeout(refresh, 5000); }
  }
  function address(value) {
    stationUrl = value || stationUrl;
    if (el("station-address")) el("station-address").textContent = stationUrl;
    if (el("setup-station-link")) {
      el("setup-station-link").href = stationUrl + "/";
      el("setup-station-link").textContent = stationUrl + "/";
    }
  }
  async function refresh() {
    try {
      const response = await fetch("/api/wifi", options());
      if (!response.ok) throw Error();
      const data = await response.json();
      const alerts = el("wifi-alerts-next"), link = el("wifi-alerts-link");
      if (alerts && link && data.phoneAlertsUrl) {
        const target = new URL(data.phoneAlertsUrl);
        if (target.protocol === "https:" && !target.username && !target.password) {
          link.href = target.href;
          alerts.hidden = false;
        }
      }
      if (el("station-name") && document.activeElement !== el("station-name")) el("station-name").value = data.stationName || "";
      address(data.stationUrl);
      if (el("station-name-save")) el("station-name-save").disabled = false;
      el("wifi-state").textContent = data.mode === "hotspot" ? "You’re connected directly to Bird Atlas." :
        data.mode === "home" ? "Your station is connected to home Wi-Fi." :
        data.mode === "joining" ? "Your station is joining home Wi-Fi. Switch your phone back to that network." :
        data.mode === "reconnecting" ? "Your station is trying its saved home Wi-Fi. BirdAtlas Wi-Fi returns if it cannot connect." :
        "Your station’s Wi-Fi is starting. Please wait a moment.";
      el("wifi-networks").replaceChildren(...(data.networks || []).map(name => new Option(name, name)));
      if (data.message) el("wifi-result").textContent = data.message;
      if (data.mode === "home" || (data.mode === "hotspot" && data.message && !data.message.startsWith("Joining"))) joining = false;
      button.disabled = joining || !["home", "hotspot"].includes(data.mode);
      if (el("wifi-retry")) el("wifi-retry").hidden = true;
      if (!setup && button.disabled) timer = setTimeout(refresh, 4000);
    } catch {
      el("wifi-state").textContent = joining ? "Switch your phone to home Wi-Fi, then open " + stationUrl + "/. If joining fails, scan the same BirdAtlas QR code and try again." :
        "Your station is reconnecting. Stay nearby and try again in a moment. You can also scan the BirdAtlas QR code to return to setup.";
      if (el("wifi-retry")) el("wifi-retry").hidden = false;
    } finally { schedule(); }
  }
  el("wifi-retry")?.addEventListener("click", refresh);
  el("wifi-show-password")?.addEventListener("change", () => {
    el("wifi-password").type = el("wifi-show-password").checked ? "text" : "password";
  });
  el("wifi-form").addEventListener("submit", async event => {
    event.preventDefault(); button.disabled = true;
    try {
      const response = await (window.birdAtlasSettingsRequest || fetch)("/api/wifi/join", {
        ...options(), method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ssid: el("wifi-ssid").value, password: el("wifi-password").value, hidden: el("wifi-hidden").checked})
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || "Could not save that Wi-Fi network. Please try again.");
      joining = true;
      el("wifi-password").value = "";
      el("wifi-password").type = "password";
      if (el("wifi-show-password")) el("wifi-show-password").checked = false;
      el("wifi-result").textContent = result.message + " If joining fails, scan the same QR code to return to setup.";
      clearTimeout(timer); timer = setTimeout(refresh, 5000);
    } catch (error) {
      button.disabled = false;
      el("wifi-result").textContent = error.name === "TimeoutError" || error.name === "AbortError" ?
        "The station may already be switching networks. Check " + stationUrl + "/ on home Wi-Fi, or rejoin BirdAtlas to try again." : error.message;
    }
  });
  el("station-name-form")?.addEventListener("submit", async event => {
    event.preventDefault();
    const save = el("station-name-save"); save.disabled = true;
    try {
      const response = await (window.birdAtlasSettingsRequest || fetch)("/api/station/name", {
        ...options(), method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({name: el("station-name").value})
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || "The station name could not be saved.");
      el("station-name").value = result.name; address(result.url);
      el("station-name-result").replaceChildren(document.createTextNode("Saved. Open "));
      const link = document.createElement("a"); link.href = result.url + location.pathname; link.textContent = result.url;
      el("station-name-result").append(link, document.createTextNode(" to keep using this station."));
    } catch (error) { el("station-name-result").textContent = error.message; }
    finally { save.disabled = false; }
  });
  async function online() {
    if (!setup) return;
    try {
      const response = await fetch("/api/push/config", options());
      if (!response.ok) throw Error();
      const data = await response.json(), url = new URL(data.origin);
      if (!data.configured || url.protocol !== "https:" || url.username || url.password || url.hostname.endsWith(".invalid")) throw Error();
      el("setup-online-link").href = url.origin + (data.settingsPath || "/birds/atlas/settings.html#push-settings");
      el("setup-online-link").hidden = false;
      el("setup-alert-help").hidden = false;
      el("setup-online-status").textContent = "Your station’s online address is ready to use after it joins home Wi-Fi. Open it to finish phone alerts and save it for visits away from home.";
    } catch {
      el("setup-online-status").textContent = "You can use Bird Atlas locally now. Online access and phone alerts haven’t been activated for this station yet.";
    }
  }
  refresh(); online();
})();
