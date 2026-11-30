(() => {
  "use strict";
  const el = (id) => document.getElementById("pitch-video-" + id);
  const section = el("section");
  if (!section) return;
  const root = document.getElementById("savant-app");
  const player = el("player");
  let scope = null, page = 1, data = null, selected = -1;
  let listRequest = null, clipRequest = null, generation = 0;

  function stopClip() {
    clipRequest?.abort();
    player.pause();
    player.removeAttribute("src");
    player.load();
    player.hidden = true;
    el("fullscreen").hidden = true;
    el("message").textContent = "";
  }
  function clear() {
    generation++;
    listRequest?.abort();
    stopClip();
    scope = null;
    data = null;
    selected = -1;
    el("review").hidden = true;
    el("rows").replaceChildren();
    el("link").removeAttribute("href");
    el("status").textContent = "Select a pitcher and apply filters.";
  }
  function setScope(pitcher, params) {
    clear();
    const season = params.get("season");
    section.closest("section").hidden = Boolean(season && season !== "2026");
    if (section.closest("section").hidden) return;
    scope = {pitcher, params: new URLSearchParams(params)};
    scope.params.set("season", "2026");
    page = 1;
    if (section.open) load();
  }
  function endpoint() {
    return root.dataset.pitchersUrl.replace(/\/$/, "") + "/" +
      encodeURIComponent(scope.pitcher) + "/videos";
  }
  async function load(auto = false, last = false) {
    if (!scope) return;
    listRequest?.abort();
    stopClip();
    const token = ++generation;
    const controller = new AbortController();
    listRequest = controller;
    el("review").hidden = true;
    el("status").textContent = "Loading linked pitches…";
    const params = new URLSearchParams(scope.params);
    params.set("page", String(page));
    params.set("outcome", el("outcome").value);
    try {
      const response = await fetch(endpoint() + "?" + params, {signal: controller.signal});
      if (!response.ok) throw new Error("Video search failed");
      const result = await response.json();
      if (token !== generation) return;
      data = result;
      el("status").textContent = result.index_ready
        ? result.linked_pitches.toLocaleString() + " linked official pages / " +
          result.matching_pitches.toLocaleString() + " matching pitches"
        : "Video index is not installed for this version. Analytics are unchanged.";
      el("rows").replaceChildren();
      if (!result.pitches.length) return;
      el("review").hidden = false;
      result.pitches.forEach((pitch, index) => {
        const row = document.createElement("tr");
        const values = [pitch.game_date, pitch.inning, pitch.pitch_type,
          pitch.velocity == null ? "—" : pitch.velocity.toFixed(1), pitch.count,
          pitch.batter_side, formatResult(pitch.events || pitch.description)];
        values.forEach((value) => {
          const cell = row.insertCell();
          cell.textContent = value ?? "—";
        });
        const button = document.createElement("button");
        button.type = "button";
        button.className = "text-button";
        button.textContent = "Review";
        button.addEventListener("click", () => select(index, false));
        row.insertCell().append(button);
        el("rows").append(row);
      });
      el("prev-page").disabled = page <= 1;
      el("next-page").disabled = page * result.page_size >= result.linked_pitches;
      select(last ? result.pitches.length - 1 : 0, auto);
    } catch (error) {
      if (token === generation && error.name !== "AbortError") {
        el("status").textContent = "Video review unavailable. Other dashboard sections still work.";
      }
    }
  }
  function formatResult(value) {
    return value ? value.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()) : "—";
  }
  function validClip(value) {
    try {
      const url = new URL(value);
      return url.protocol === "https:" && url.host === "sporty-clips.mlb.com" &&
        !url.username && !url.password && url.pathname.toLowerCase().endsWith(".mp4");
    } catch (_) { return false; }
  }
  async function select(index, auto) {
    if (!data || index < 0 || index >= data.pitches.length) return;
    stopClip();
    selected = index;
    const pitch = data.pitches[index];
    const token = generation;
    el("description").textContent = [pitch.game_date, pitch.pitch_type,
      pitch.velocity == null ? null : pitch.velocity.toFixed(1) + " mph",
      pitch.count, formatResult(pitch.events || pitch.description)].filter(Boolean).join(" · ");
    el("link").href = pitch.video_url;
    el("position").textContent = ((page - 1) * data.page_size + index + 1) +
      " of " + data.linked_pitches;
    el("prev").disabled = index === 0 && page === 1;
    el("next").disabled = index + 1 === data.pitches.length &&
      page * data.page_size >= data.linked_pitches;
    Array.from(el("rows").rows).forEach((row, i) => {
      row.classList.toggle("pitch-video-selected", i === index);
      row.querySelector("button").setAttribute("aria-pressed", String(i === index));
    });
    const activeRow = el("rows").rows[index];
    const wrap = activeRow?.closest(".pitch-video-table-wrap");
    if (activeRow && wrap) {
      const rowBox = activeRow.getBoundingClientRect();
      const wrapBox = wrap.getBoundingClientRect();
      const headerHeight = wrap.querySelector("thead")?.offsetHeight || 0;
      if (rowBox.top < wrapBox.top + headerHeight) {
        wrap.scrollTop += rowBox.top - wrapBox.top - headerHeight;
      } else if (rowBox.bottom > wrapBox.bottom) {
        wrap.scrollTop += rowBox.bottom - wrapBox.bottom;
      }
    }
    if (!data.inline_enabled) return;
    const controller = new AbortController();
    clipRequest = controller;
    el("message").textContent = "Resolving official clip…";
    try {
      const response = await fetch(endpoint() + "/" + encodeURIComponent(pitch.pitch_id) +
        "/clip", {signal: controller.signal, headers: {"X-Video-Review": "1"}});
      const result = response.ok ? await response.json() : {};
      if (controller.signal.aborted || generation !== token || selected !== index) return;
      if (!validClip(result.url)) throw new Error("No inline clip");
      player.src = result.url;
      player.hidden = false;
      el("fullscreen").hidden = false;
      el("message").textContent = "";
      if (auto) player.play().catch(() => {
        el("message").textContent = "Press play to continue.";
      });
    } catch (error) {
      if (!controller.signal.aborted && generation === token && selected === index) {
        el("message").textContent = "Inline clip unavailable; use the official MLB link.";
      }
    }
  }
  function next(auto = false) {
    if (!data) return;
    if (selected + 1 < data.pitches.length) select(selected + 1, auto);
    else if (page * data.page_size < data.linked_pitches) {
      page++;
      load(auto);
    }
  }
  section.addEventListener("toggle", () => {
    if (section.open && scope) load();
    else {
      generation++;
      listRequest?.abort();
      stopClip();
    }
  });
  el("outcome").addEventListener("change", () => { page = 1; load(); });
  el("prev").addEventListener("click", () => {
    if (selected > 0) select(selected - 1, false);
    else if (page > 1) { page--; load(false, true); }
  });
  el("next").addEventListener("click", () => next());
  el("prev-page").addEventListener("click", () => { if (page > 1) { page--; load(); } });
  el("next-page").addEventListener("click", () => {
    if (data && page * data.page_size < data.linked_pitches) { page++; load(); }
  });
  player.addEventListener("ended", () => next(true));
  player.addEventListener("error", () => {
    if (player.hasAttribute("src")) {
      el("message").textContent = "Clip could not play; use the official MLB link.";
    }
  });
  el("fullscreen").addEventListener("click", async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await el("stage").requestFullscreen();
    } catch (_) { /* Browser may refuse fullscreen. */ }
  });
  window.PitchVideo = {clear, setScope};
})();
