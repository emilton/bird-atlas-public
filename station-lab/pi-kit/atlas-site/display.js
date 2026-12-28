"use strict";

(() => {
  const byId = id => document.getElementById(id);
  const audio = byId("audio");
  const station = location.hostname.replace(/\.local$/i, "");
  byId("station").textContent = station;
  document.title = "Bird Atlas · " + station;
  const rows = Array.from({length: 4}, () => {
    const row = byId("bird-row").content.firstElementChild.cloneNode(true);
    row.hidden = true;
    byId("birds").appendChild(row);
    return row;
  });
  const bars = Array.from({length: 24}, () => byId("hours").appendChild(document.createElement("span")));
  let snapshot, selected, current, followTimer, tag, loading = false;

  function setText(id, text) {
    const element = byId(id);
    if (element.textContent !== text) element.textContent = text;
  }

  // The station's calendar and clock can differ from the browser's.
  function twelveHour(time) {
    const [hour, minute] = time.split(":");
    return (hour % 12 || 12) + ":" + minute + (hour < 12 ? " AM" : " PM");
  }

  function portrait(image, code) {
    if (!code || typeof setBirdPortrait !== "function") {
      image.hidden = true;
      image.removeAttribute("src");
      delete image.dataset.code;
      return;
    }
    if (image.dataset.code === code && !image.hidden) return;
    image.onerror = () => {
      image.hidden = true;
      if (image === byId("photo")) image.parentElement.classList.add("scenery");
    };
    setBirdPortrait(image, code, "/birds/atlas/");
    image.dataset.code = code;
  }

  function drawDay() {
    const [time, period] = twelveHour(snapshot.time).split(" ");
    byId("time").textContent = time;
    byId("period").textContent = period;
    byId("date").textContent = new Date(snapshot.date + "T12:00Z").toLocaleDateString("en-US",
      {weekday: "long", month: "long", day: "numeric", timeZone: "UTC"});
    const total = snapshot.hours.reduce((a, b) => a + b, 0);
    byId("total").textContent = total.toLocaleString("en-US");
    byId("unit").textContent = total === 1 ? "detection" : "detections";
    byId("count").textContent = snapshot.speciesCount;
    const peak = Math.max(1, ...snapshot.hours);
    const labels = [];
    bars.forEach((bar, i) => {
      const count = snapshot.hours[i];
      bar.style.height = (100 * count / peak) + "%";
      bar.classList.toggle("zero", !count);
      if (count) labels.push(twelveHour(i + ":00") + ", " + count);
    });
    byId("hours").setAttribute("aria-label", "Detections by hour. " + (labels.join(". ") || "None today"));
  }

  function drawBirds() {
    // Keep the chosen recording in place through a poll, including while playing.
    const bird = selected || snapshot.recent[0];
    if (current && (!bird || current.id !== bird.id || !bird.recorded)) {
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
      byId("play-error").hidden = true;
    }
    current = bird;
    const waiting = snapshot.state === "waiting";
    setText("kind", selected ? "Selected bird" : bird ? "Latest detection" : "Bird activity");
    setText("name", bird ? bird.name : waiting ? "Waiting for recorder" : "All quiet");
    byId("name").classList.toggle("long", byId("name").textContent.length > 22);
    setText("detail", bird ?
      [(bird.yesterday ? "Yesterday, " : "") + twelveHour(bird.time),
        Number.isFinite(bird.confidence) ? Math.round(bird.confidence * 100) + "% confidence" : "",
        bird.recorded ? "" : "No saved clip"].filter(Boolean).join("  ·  ") :
      waiting ? "Activity will appear when the recorder is ready." : "The next bird will appear here.");
    const photo = byId("photo");
    portrait(photo, bird && bird.guide);
    photo.parentElement.classList.toggle("scenery", photo.hidden);
    byId("play").hidden = !bird || !bird.recorded;
    byId("guide").hidden = !bird || !bird.guide;
    if (!byId("guide").hidden) {
      const date = new Date(snapshot.date + "T12:00Z");
      if (bird.yesterday) date.setUTCDate(date.getUTCDate() - 1);
      byId("guide").href = "/birds/atlas/species/" + encodeURIComponent(bird.guide) +
        ".html?activity=station%2Fday&date=" + date.toISOString().slice(0, 10);
    }
    byId("follow").hidden = !selected;
    setText("history-title", selected ? "Recent birds" : "Also heard");
    byId("quiet").hidden = snapshot.recent.length > 1;
    byId("birds").hidden = !byId("quiet").hidden;
    rows.forEach((row, i) => {
      const other = snapshot.recent[i + 1];
      row.hidden = !other;
      if (!other) return;
      row.onclick = () => choose(other.id === bird.id ? null : other);
      row.setAttribute("aria-pressed", String(other.id === bird.id));
      row.querySelector(".bird-name").textContent = other.name;
      row.querySelector("time").textContent = twelveHour(other.time);
      row.querySelector("small").hidden = !other.yesterday;
      portrait(row.querySelector("img"), other.guide);
    });
  }

  function choose(bird) {
    clearTimeout(followTimer);
    selected = bird;
    if (selected) followTimer = setTimeout(() => {
      selected = null;
      if (audio.paused) drawBirds();
    }, 60000);
    drawBirds();
  }
  byId("follow").onclick = () => choose(null);

  function player() {
    byId("play-label").textContent = audio.paused ? "Play call" : "Pause";
    byId("play-icon").setAttribute("href", audio.paused ? "#triangle" : "#pause");
  }
  audio.onplay = audio.onpause = player;
  audio.onended = () => {
    player();
    if (!selected) drawBirds();
  };
  audio.onerror = () => {
    if (audio.hasAttribute("src")) byId("play-error").hidden = false;
    player();
  };
  byId("play").onclick = async () => {
    if (!audio.paused) return audio.pause();
    byId("play-error").hidden = true;
    if (!audio.hasAttribute("src") || audio.error) audio.src = "/api/activity/recordings/" + current.id;
    try { await audio.play(); }
    catch (error) { if (error.name !== "AbortError") byId("play-error").hidden = false; }
  };

  const fullscreen = byId("fullscreen");
  if (document.fullscreenEnabled) {
    fullscreen.hidden = false;
    fullscreen.onclick = async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch { fullscreen.hidden = true; }
    };
    document.addEventListener("fullscreenchange", () => {
      fullscreen.setAttribute("aria-label", document.fullscreenElement ? "Exit full screen" : "Full screen");
      byId("size-icon").setAttribute("href", document.fullscreenElement ? "#collapse" : "#expand");
    });
  }

  async function refresh() {
    if (loading || document.hidden) return;
    loading = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch("/api/activity/display", {
        cache: "no-store", signal: controller.signal, headers: tag ? {"If-None-Match": tag} : {}
      });
      if (response.status === 401) {
        location.replace("/login?next=%2Fdisplay");
        return;
      }
      if (response.status !== 304) {
        if (!response.ok) throw new Error("Station unavailable");
        const next = await response.json();
        if (!snapshot || next.date !== snapshot.date || !next.recent.length) selected = null;
        snapshot = next;
        drawDay();
        if (audio.paused || !snapshot.recent.length) drawBirds();
        tag = response.headers.get("ETag");
      }
      byId("status").textContent = "";
      byId("connection").classList.add("ready");
    } catch {
      byId("connection").classList.remove("ready");
      byId("status").textContent = "Offline · retrying";
      if (!snapshot) {
        byId("name").textContent = "Station unavailable";
        byId("detail").textContent = "Reconnecting automatically…";
        byId("photo").parentElement.classList.add("scenery");
      }
    } finally {
      clearTimeout(timeout);
      loading = false;
    }
  }

  refresh();
  setInterval(refresh, 15000);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) audio.pause();
    else refresh();
  });
  window.addEventListener("online", refresh);
})();
