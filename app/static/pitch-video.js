(() => {
  "use strict";
  const el = (id) => document.getElementById("pitch-video-" + id);
  const section = el("section");
  if (!section) return;
  const root = document.getElementById("savant-app");
  const player = el("player");
  const review = el("review");
  const theaterButton = el("fullscreen");
  const inTheater = () => document.fullscreenElement === review;
  // Exact pitch palette used in Arsenal Performance and the dashboard charts.
  const pitchColors = {
    FF: "#d7263d",
    FA: "#d7263d",
    SI: "#f28e2b",
    FC: "#8f2d56",
    SL: "#2f6fed",
    ST: "#6f52c7",
    SV: "#8257e5",
    CU: "#19a974",
    KC: "#178f6b",
    CH: "#e0a100",
    FS: "#00a6a6",
  };
  let scope = null, page = 1, data = null, selected = -1;
  let listRequest = null, clipRequest = null, generation = 0;
  let wasOpen = section.open;

  function stopClip() {
    clipRequest?.abort();
    player.pause();
    player.removeAttribute("src");
    player.load();
    player.hidden = true;
    el("message").textContent = "";
  }
  function clear() {
    generation++;
    listRequest?.abort();
    if (inTheater()) void document.exitFullscreen().catch(() => {});
    theaterButton.hidden = true;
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
    if (section.open) {
      compactHeader();
      load();
    }
  }
  function endpoint() {
    return root.dataset.pitchersUrl.replace(/\/$/, "") + "/" +
      encodeURIComponent(scope.pitcher) + "/videos";
  }
  async function load(auto = false, last = false) {
    if (!scope || !section.open) return;
    listRequest?.abort();
    stopClip();
    data = null;
    selected = -1;
    const token = ++generation;
    const controller = new AbortController();
    listRequest = controller;
    review.hidden = !inTheater();
    el("rows").replaceChildren();
    el("link").removeAttribute("href");
    for (const id of ["prev", "next", "prev-page", "next-page"]) el(id).disabled = true;
    el("status").textContent = "Loading linked pitches…";
    if (inTheater()) el("message").textContent = "Loading linked pitches…";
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
      compactHeader();
      el("rows").replaceChildren();
      theaterButton.hidden = !result.inline_enabled;
      if (!result.pitches.length) {
        if (inTheater()) el("message").textContent = "No linked pitches in this sample.";
        return;
      }
      review.hidden = false;
      result.pitches.forEach((pitch, index) => {
        const row = document.createElement("tr");
        const values = [pitch.game_date, pitch.inning, pitch.pitch_type,
          pitch.velocity == null ? "—" : pitch.velocity.toFixed(1), pitch.count,
          pitch.batter_side, formatResult(pitch.events || pitch.description)];
        values.forEach((value, column) => {
          const cell = row.insertCell();
          cell.textContent = value ?? "—";
          if (column === 2) {
            cell.className = "pitch-video-type";
            const color = pitchColors[pitch.pitch_type_code] || "#64748b";
            cell.style.color = color;
            cell.style.setProperty("--pitch-type-color", color);
          }
        });
        const button = document.createElement("button");
        button.type = "button";
        button.className = "text-button";
        button.textContent = "Review";
        button.addEventListener("click", event => {
          event.stopPropagation();
          select(index, true);
        });
        row.addEventListener("click", () => select(index, true));
        row.insertCell().append(button);
        el("rows").append(row);
      });
      sizeQueue();
      el("prev-page").disabled = page <= 1;
      el("next-page").disabled = page * result.page_size >= result.linked_pitches;
      select(last ? result.pitches.length - 1 : 0, auto);
    } catch (error) {
      if (token === generation && error.name !== "AbortError") {
        el("status").textContent = "Video review unavailable. Other dashboard sections still work.";
        if (inTheater()) el("message").textContent = "Video review unavailable. Exit Theater Mode to retry.";
      }
    }
  }
  // Measure the space reclaimed from the original header, then give only
  // that vertical budget to the normal player. Theater has its own layout.
  function compactHeader() {
    if (!section.open || inTheater()) return;
    const heading = section.querySelector(":scope > summary");
    const filterbar = section.querySelector(":scope > .pitch-video-filterbar");
    if (!heading || !filterbar || section.getBoundingClientRect().width === 0) return;
    const bottom = () => Math.max(heading.getBoundingClientRect().bottom,
      filterbar.getBoundingClientRect().bottom);
    section.classList.toggle("is-compact-header", false);
    const previous = bottom();
    section.classList.toggle("is-compact-header", true);
    const reclaimed = Math.max(0, previous - bottom());
    section.style.setProperty("--video-header-space", Math.floor(reclaimed) + "px");
  }
  player.addEventListener("loadedmetadata", () => {
    if (player.videoWidth && player.videoHeight) {
      section.style.setProperty("--video-aspect", String(player.videoWidth / player.videoHeight));
    }
  });
  window.addEventListener("resize", () => {
    compactHeader();
    sizeQueue();
  });
  function sizeQueue() {
    const rows = Array.from(el("rows").rows).slice(0, inTheater() ? 3 : 5);
    const wrap = rows[0]?.closest(".pitch-video-table-wrap");
    if (!wrap || !rows.length || !section.open) return;
    const header = wrap.querySelector("thead");
    const height = (header?.getBoundingClientRect().height || 0) +
      rows.reduce((total, row) => total + row.getBoundingClientRect().height, 0);
    if (height > 0) {
      const property = inTheater() ? "--theater-queue-height" : "--pitch-queue-height";
      wrap.style.setProperty(property, Math.ceil(height + wrap.offsetHeight - wrap.clientHeight) + "px");
    }
  }
  if (typeof ResizeObserver !== "undefined") {
    const queueObserver = new ResizeObserver(sizeQueue);
    queueObserver.observe(section);
    queueObserver.observe(review);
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
    if (!section.open || !data || index < 0 || index >= data.pitches.length) return;
    stopClip();
    selected = index;
    const pitch = data.pitches[index];
    const token = generation;
    el("description").textContent = [pitch.game_date, pitch.pitch_type,
      pitch.velocity == null ? null : pitch.velocity.toFixed(1) + " mph",
      pitch.count, formatResult(pitch.events || pitch.description)].filter(Boolean).join(" · ");
    el("link").href = pitch.video_url;
    el("position").textContent = ((page - 1) * data.page_size + index + 1) +
      " of " + data.linked_pitches.toLocaleString("en-US");
    el("prev").disabled = index === 0 && page === 1;
    el("next").disabled = index + 1 === data.pitches.length &&
      page * data.page_size >= data.linked_pitches;
    Array.from(el("rows").rows).forEach((row, i) => {
      row.classList.toggle("pitch-video-selected", i === index);
      const button = row.querySelector("button");
      button.setAttribute("aria-pressed", String(i === index));
      button.textContent = i === index ? "Selected" : "Review";
    });
    keepSelectedInView();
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
      el("message").textContent = "";
      if (auto) {
        try { await player.play(); }
        catch (_) {
          if (!controller.signal.aborted && generation === token && selected === index) {
            el("message").textContent = "Press play to continue.";
          }
        }
      }
    } catch (error) {
      if (!controller.signal.aborted && generation === token && selected === index) {
        el("message").textContent = "Inline clip unavailable; use the official MLB link.";
      }
    }
  }
  function keepSelectedInView() {
    const activeRow = el("rows").rows[selected];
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
  }
  function next(auto = false) {
    if (!section.open || !data || selected < 0) return;
    if (selected + 1 < data.pitches.length) select(selected + 1, auto);
    else if (page * data.page_size < data.linked_pitches) {
      page++;
      load(auto);
    }
  }
  section.addEventListener("toggle", () => {
    if (wasOpen === section.open) return;
    wasOpen = section.open;
    if (section.open) {
      compactHeader();
      if (!scope) return;
      if (data && selected >= 0) {
        sizeQueue();
        select(selected, false);
      } else load();
    } else {
      generation++;
      listRequest?.abort();
      stopClip();
    }
  });
  el("outcome").addEventListener("change", () => { page = 1; load(); });
  el("prev").addEventListener("click", () => {
    if (selected > 0) select(selected - 1, true);
    else if (page > 1) { page--; load(true, true); }
  });
  el("next").addEventListener("click", () => next(true));
  el("prev-page").addEventListener("click", () => { if (page > 1) { page--; load(); } });
  el("next-page").addEventListener("click", () => {
    if (data && page * data.page_size < data.linked_pitches) { page++; load(); }
  });
  player.addEventListener("ended", () => {
    if (data?.inline_enabled && player.ended && !player.hidden) next(true);
  });
  player.addEventListener("error", () => {
    if (player.hasAttribute("src")) {
      el("message").textContent = "Clip could not play; use the official MLB link.";
    }
  });
  theaterButton.addEventListener("click", async () => {
    try {
      if (inTheater()) await document.exitFullscreen();
      else if (!document.fullscreenElement && data?.inline_enabled) await review.requestFullscreen();
    } catch (_) { el("message").textContent = "Theater Mode is unavailable in this browser."; }
  });
  document.addEventListener("fullscreenchange", () => {
    theaterButton.textContent = inTheater() ? "Exit Theater Mode" : "Theater Mode";
    theaterButton.setAttribute("aria-pressed", String(inTheater()));
    compactHeader();
    sizeQueue();
    keepSelectedInView();
  });
  window.PitchVideo = {clear, setScope};
})();
