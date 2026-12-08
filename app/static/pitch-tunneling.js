"use strict";

(() => {
  const section = document.querySelector("#pitch-tunneling-section");
  if (!section) return;
  const status = section.querySelector("#tunneling-status");
  const summaries = section.querySelector("#tunneling-summaries");
  const frame = section.querySelector("#tunneling-viewer");
  const launch = section.querySelector("#tunneling-launch");
  const metrics = [
    ["xz_distance", "23.8-ft physical separation", "in", 2],
    ["angle_150", "150-ms angular separation", "°", 3],
    ["angle_distance", "23.8-ft angular separation", "°", 3],
    ["mean_150", "Early-flight mean angle", "°", 3],
    ["plate_sep", "Plate separation", "in", 2],
    ["gain", "Late separation gain", "in", 2],
    ["flight_delta", "Flight time differential", "ms", 1],
  ];
  let generation = 0, observer, request, currentKey = "";

  const node = (tag, content, cls) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    el.textContent = content;
    return el;
  };
  const count = n => Number.isInteger(n) ? n.toLocaleString("en-US") : "—";
  const valid = x => typeof x === "number" && Number.isFinite(x);
  function clear() {
    generation++;
    request?.abort();
    currentKey = "";
    observer?.disconnect();
    summaries.replaceChildren();
    frame.hidden = true;
    frame.removeAttribute("src");
    launch.hidden = true;
    launch.removeAttribute("href");
    status.textContent = "";
  }
  frame.addEventListener("load", () => {
    observer?.disconnect();
    if (frame.hidden) return;
    try {
      const doc = frame.contentDocument;
      if (!doc?.body) return;
      const resize = () => {
        const main = doc.querySelector("main");
        if (main && main.getBoundingClientRect().height > 0) frame.style.height = Math.ceil(main.getBoundingClientRect().height) + 12 + "px";
      };
      observer = new ResizeObserver(resize);
      observer.observe(doc.querySelector("main") || doc.body);
      resize();
    } catch (_) { /* Fixed-height iframe remains usable if resizing is blocked. */ }
  });
  function seasonCard(year, row, showYear, medians, filtered, reference) {
    const card = node("div", "", "tunneling-season");
    const coverage = valid(row.coverage_150) ? (100 * row.coverage_150).toFixed(1) + "%" : "—";
    const scope = year + (filtered ? " filtered sample" : " full regular season") + " · " + count(row.pairs) + " consecutive pairs · " + coverage + " 150-ms coverage." + (filtered ? " Filters apply to the second pitch; its actual predecessor is retained. Percentiles withheld for filtered samples." : "");
    card.title = scope;
    card.setAttribute("role", "group");
    card.setAttribute("aria-label", scope);
    if (showYear) card.append(node("h3", year));
    if (filtered) card.append(node("small", "Filtered sample · vs. season", "tunneling-muted tunneling-filtered"));
    const grid = node("div", "", "tunneling-metric-grid");
    for (const [key, label, unit, digits] of metrics) {
      const m = row.metrics?.[key] || {};
      const tile = node("div", "", "tunneling-metric");
      tile.append(node("span", label, "tunneling-muted"));
      tile.append(node("strong", valid(m.value) ? m.value.toFixed(digits) + " " + unit : "—"));
      tile.title = scope + " Valid pairs for this metric: " + count(m.n) + ".";
      tile.tabIndex = 0;
      if (filtered) {
        const ref = reference?.metrics?.[key];
        tile.append(node("small", "Season: " + (valid(ref?.value) ? ref.value.toFixed(digits) + " " + unit : "—"), "tunneling-muted"));
        tile.title += " Season value is this pitcher's unfiltered mean. No filtered league percentile.";
      } else if (["xz_distance", "angle_150", "angle_distance", "mean_150"].includes(key)) {
        const eligible = valid(m.percentile) && m.percentile >= 0 && m.percentile <= 100 &&
          m.n >= 100 && row.metrics?.angle_150?.n >= 100 && m.peer_n >= 20;
        if (eligible) {
          const bar = document.createElement("progress");
          bar.max = 100;
          bar.value = m.percentile;
          bar.setAttribute("aria-label", label + " similarity percentile");
          bar.title = "Higher percentile means smaller observed separation, not greater effectiveness.";
          tile.title += " " + count(m.peer_n) + " qualified peers. Higher similarity percentile means smaller separation, not effectiveness.";
          tile.append(bar, node("small", m.percentile.toFixed(1) + " similarity pct."));
        } else tile.append(node("small", "Similarity pct. —", "tunneling-muted"));
      } else {
        const ref = medians?.[key];
        if (valid(ref?.value) && ref.peer_n >= 20) {
          tile.append(node("small", "MLB median: " + ref.value.toFixed(digits) + " " + unit, "tunneling-muted"));
          tile.title += " MLB median of " + count(ref.peer_n) + " qualified pitcher-season means; larger is not inherently better.";
        } else {
          tile.append(node("small", "MLB median: —", "tunneling-muted"));
        }
      }
      tile.setAttribute("aria-label", label + ". " + tile.textContent + ". " + tile.title);
      grid.append(tile);
    }
    card.append(grid);
    return card;
  }
  async function render(profile) {
    const pitcher = String(profile.pitcher?.mlb_id ?? "");
    const season = String(profile.query?.season ?? "all");
    const filters = new URLSearchParams();
    for (const name of ["team", "pitch_type", "batter_side", "count_group", "balls", "strikes", "home_away", "date_from", "date_to"]) {
      const value = profile.query?.[name];
      if (value != null && value !== "" && (!Array.isArray(value) || value.length)) filters.set(name, Array.isArray(value) ? value.join(",") : String(value));
    }
    const key = pitcher + ":" + season + ":" + filters.toString();
    if (key === currentKey) return;
    clear();
    currentKey = key;
    const token = generation;
    if (!/^\d+$/.test(pitcher) || !["2025", "2026", "all"].includes(season)) {
      status.textContent = "Tunneling data are available for 2025–2026.";
      return;
    }
    status.textContent = filters.size ? "Loading filtered trajectory data…" : "Loading full-season trajectory data…";
    request = new AbortController();
    try {
      const url = new URL(section.dataset.tunnelingUrl.replace("/0/tunneling", "/" + pitcher + "/tunneling"), location.href);
      url.search = filters.toString();
      url.searchParams.set("season", season);
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok) throw new Error("Tunneling request failed");
      const data = await response.json();
      if (token !== generation) return;
      if (data.status !== "ok") {
        status.textContent = data.message || "Tunneling data unavailable.";
        return;
      }
      const filtered = data.scope === "filtered";
      for (const [year, row] of Object.entries(data.seasons).sort()) summaries.append(seasonCard(year, row, season === "all", data.league_medians?.[year], filtered, data.season_reference?.[year]));
      status.textContent = Object.values(data.seasons).some(row => row.pairs > 0) ? "" : "No consecutive-pitch pairs for this selection.";
      if (data.replay_seasons?.length) {
        const replay = new URL(data.embed_url, location.href);
        if (replay.origin !== location.origin) throw new Error("Unexpected visualizer origin");
        replay.search = filters.toString();
        replay.searchParams.set("pitcher", pitcher);
        replay.searchParams.set("season", season);
        replay.searchParams.set("embed", "1");
        if (filtered) replay.searchParams.set("scope", "filtered");
        frame.title = filtered ? "Filtered pitch replay; actual preceding pitch retained for context" : "Interactive pitch tunneling visualizer";
        frame.hidden = false;
        frame.src = replay.href;
        launch.href = replay.href;
        launch.hidden = false;
      }
    } catch (error) {
      if (token !== generation || error.name === "AbortError") return;
      status.textContent = "Tunneling data could not be loaded.";
    }
  }
  window.PitchTunneling = {render, clear};
})();
