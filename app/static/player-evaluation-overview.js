/* T1-02: compact full-season overview. Independent of selected pitch filters. */
(() => {
  "use strict";
  const section = document.getElementById("player-evaluation-overview");
  if (!section) return;
  const grid = section.querySelector(".player-overview-grid");
  const status = section.querySelector(".player-overview-status");
  const role = section.dataset.role;
  const cache = new Map();
  let currentKey = "", controller = null, generation = 0;
  const order = role === "hitter"
    ? [["wrc_plus","wRC+"],["woba_fg_weights","wOBA"],["xwoba","xwOBA"],["forecast_woba","2027 Proj. wOBA"],["decision_plus","Decision+"],["respected_plus","Respected+"],["contact_rate","cSwing+"],["xwobacon","dSwing+"]]
    : [["era","ERA"],["xera","xERA"],["k_minus_bb_pct","K-BB%"],["stuff_plus","Stuff+"],["location_plus","Location+"],["pitching_plus","Pitching+"]];
  const valid = v => typeof v === "number" && Number.isFinite(v);
  function format(row, value) {
    if (!valid(value)) return "—";
    const digits = Number.isInteger(row.digits) && row.digits >= 0 && row.digits <= 3 ? row.digits : 0;
    let text = value.toFixed(digits);
    if (digits === 3 && value >= 0 && value < 1) text = text.replace(/^0/, "");
    return text + (row.suffix === "%" ? "%" : "");
  }
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function render(rows, season, message) {
    grid.replaceChildren();
    status.textContent = message || season + " · Full Season";
    for (const [key, label] of order) {
      const tile = element("div", "player-overview-metric");
      tile.append(element("small", "", label));
      const matches = rows.filter(row => row.key === key);
      for (const row of matches.length ? matches : [{value:null}]) {
        const line = element("div", "player-overview-line");
        if (row.side === "L" || row.side === "R") line.append(element("span", "player-overview-side", row.side + "HH"));
        const value = element("strong", "", format(row, row.value));
        if (row.source) value.title = row.source;
        line.append(value);
        tile.append(line);
        const old = row.previous;
        if (old && old.season === Number(season) - 1 && valid(old.value) && valid(old.change)) {
          const sign = old.change > 0 ? "+" : old.change < 0 ? "−" : "";
          const delta = format({...row, suffix:""}, Math.abs(old.change));
          const unit = row.suffix === "%" ? " pp" : "";
          tile.append(element("span","player-overview-prior",
            old.season + ": " + format(row, old.value) + " (" + sign + delta + unit + ")"));
        }
      }
      grid.append(tile);
    }
  }
  async function load(playerId, season) {
    const id = Number(playerId), year = Number(season);
    const supported = Number.isSafeInteger(id) && id > 0 && [2025, 2026].includes(year);
    const key = supported ? id + ":" + year : "";
    if (key && currentKey === key) return;
    currentKey = key;
    generation += 1;
    const now = generation;
    controller?.abort();
    controller = null;
    if (!supported) {
      render([], "", "Select one supported season");
      return;
    }
    if (cache.has(key)) {
      render(cache.get(key), year);
      return;
    }
    render([], year, year + " · Loading season overview…");
    controller = new AbortController();
    try {
      const plural = role === "hitter" ? "hitters" : "pitchers";
      const response = await fetch("/api/v1/" + plural + "/" + id + "/evaluation-overview?season=" + year,
        {headers:{Accept:"application/json"}, signal:controller.signal});
      if (!response.ok) throw new Error("Overview unavailable");
      const data = await response.json();
      if (generation !== now) return;
      if (data.player_id !== id || data.season !== year || data.scope !== "full_season" || !Array.isArray(data.metrics))
        throw new Error("Unexpected overview response");
      if (cache.size >= 30) cache.delete(cache.keys().next().value);
      cache.set(key, data.metrics);
      render(data.metrics, year);
    } catch (error) {
      if (generation !== now || error.name === "AbortError") return;
      currentKey = "";
      render([], year, year + " · Season overview unavailable");
    }
  }
  window.PlayerEvaluationOverview = {load};
  if (role === "hitter") window.addEventListener("hitter:profile-ready", event => {
    load(event.detail?.mlbamId, event.detail?.season);
  });
})();
