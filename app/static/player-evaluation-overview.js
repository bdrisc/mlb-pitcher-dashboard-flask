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

  let reportContext = null, history = {};
  const detailKeys = role === "hitter" ? {
    woba_fg_weights:["traditional","ratio"],bb_pct:["traditional","fraction"],
    chase_pct:["discipline","fraction"],whiff_pct:["discipline","fraction"],
    z_contact_pct:["discipline","fraction"],barrel_pct:["contact_quality","fraction"],
    hard_hit_pct:["contact_quality","fraction"],xwoba:["expected","ratio"]
  } : {k_minus_bb_pct:["","percent"],walk_pct:["","percent"],whiff_pct:["","percent"],
    hard_hit_pct:["","percent"],barrel_pct:["","percent"],xera:["","decimal"],xwoba_against:["","ratio"]};
  function syncHistory() {
    document.querySelectorAll(".performance-prior").forEach(e=>e.remove());
    const d=reportContext;
    if (!d || !currentKey) return;
    const year=role==="hitter"?d.season:d.query?.season;
    const pid=role==="hitter"?d.player?.mlbam_id:d.pitcher?.mlb_id;
    const full=role==="hitter"?d.is_full_season===true:Object.keys(d.query||{}).length===1;
    if(!full||year!==2026||currentKey!==pid+":"+year)return;
    const pitches=role==="hitter"?d.stats?.counts?.pitches:d.sample?.pitches;
    const ranks=role==="hitter"?d.percentiles:d.overall?.percentiles;
    for(const [key,pair] of Object.entries(history)){
      const spec=detailKeys[key],r=ranks?.[key];
      if(!spec||pair?.season!==2025||pair.pitch_rows!==pitches||!valid(pair.current)||!valid(pair.previous)||
         !valid(r?.percentile)||!valid(r?.peer_count)||r.peer_count<20)continue;
      const m=role==="hitter"?d.stats?.[spec[0]]?.[key]:null;
      const value=role==="hitter"?m?.value:d.overall?.[key];
      const source=role==="hitter"?(m?.source||"hitter_analysis"):
        key==="xera"?"savant":key==="xwoba_against"?d.overall?.xwoba_source:"pitcher_profile";
      if(!valid(value)||Math.abs(value-pair.current)>1e-9||source!==pair.source||
         (role==="hitter"&&m?.status!=="ok"))continue;
      const selector=role==="hitter"?"[data-finding-metric]":"[data-metric]";
      const target=Array.from(document.querySelectorAll(selector)).find(e=>
        (role==="hitter"?e.dataset.findingMetric:e.dataset.metric)===key);
      const tile=role==="hitter"?target:target?.closest(".compact-metric");
      if(!tile)continue;
      const kind=spec[1], pct=kind==="fraction"||kind==="percent", scale=kind==="fraction"?100:1;
      const digits=pct?1:kind==="decimal"?2:3;
      const delta=(pair.current-pair.previous)*scale;
      const raw=(pair.previous*scale).toFixed(digits),old=kind==="ratio"?raw.replace(/^0\./,"."):raw;
      const rounded=Number(delta.toFixed(digits)),sign=rounded>0?"+":rounded<0?"−":"";
      const change=Math.abs(rounded).toFixed(digits);
      const line=element("span","performance-prior","2025: "+old+(pct?"%":"")+" ("+sign+change+(pct?" pp":"")+")");
      line.title="Qualified full-season comparison; same player, metric definition and source";
      tile.append(line);
    }
  }

  function selectedPitcherContext(context) {
    if (role !== "pitcher" || !context?.query || !context?.overall) return false;
    return Object.keys(context.query).some(key => key !== "season" && key !== "pitcher");
  }

  function selectedPitcherRows(seasonRows, context) {
    const query = context.query;
    const narrow = Object.keys(query).filter(key => key !== "season" && key !== "pitcher");
    const types = Array.isArray(query.pitch_type) ? query.pitch_type : query.pitch_type ? [query.pitch_type] : [];
    const singlePitch = narrow.length === 1 && narrow[0] === "pitch_type" && types.length === 1;
    const pitch = singlePitch && Array.isArray(context.arsenal)
      ? context.arsenal.find(item => item.pitch_type === types[0]) : null;
    const pa = context.sample?.plate_appearances;
    return order.map(([key, label]) => {
      const benchmark = seasonRows.find(row => row.key === key);
      const row = {
        key, label, value: null, digits: key === "era" || key === "xera" ? 2 : 0,
        source: "No verified value for this exact filtered sample.",
        season_reference: benchmark && valid(benchmark.value) ? benchmark : null,
      };
      if (key === "era" && context.filtered_run_prevention?.scope === "official_complete_appearances") {
        const official = context.filtered_run_prevention;
        row.value = valid(official.era) ? official.era : null;
        row.source = "Official MLB game logs for complete appearances matching date, team and venue filters. " +
          `${official.games} games; ${official.outs} outs; ${official.earned_runs} ER. ` +
          (official.official_only_games ? `${official.official_only_games} official appearance(s) without Statcast pitch rows; ` : "") +
          "No earned runs are attributed to individual pitch types, batter sides or counts.";
      } else if (key === "xera" && context.filtered_run_prevention?.estimates?.scope === "estimated_complete_appearances") {
        const estimate = context.filtered_run_prevention.estimates;
        row.value = valid(estimate.xera) ? estimate.xera : null;
        row.estimated = valid(estimate.xera);
        row.source = estimate.xera_method + ". " + estimate.batters_faced + " BF; " +
          (100 * estimate.xwoba_coverage).toFixed(1) + "% expected outcome coverage. " +
          "Unavailable outside validated model range.";
      } else if (key === "k_minus_bb_pct") {
        row.digits = 1;
        row.suffix = "%";
        row.value = valid(pa) && pa > 0 && valid(context.overall.k_minus_bb_pct)
          ? context.overall.k_minus_bb_pct : null;
        row.source = "K-BB% on plate appearances ending within the selected pitches. " +
          "Not all plate appearances that reached the selected count or pitch type. " +
          (valid(pa) ? `${pa} completed PA${pa < 20 ? " (small sample)" : ""}.` : "");
      } else if (["stuff_plus", "location_plus", "pitching_plus"].includes(key) && pitch) {
        if (valid(pitch[key])) {
          row.value = pitch[key];
          row.source = "Official FanGraphs full-season grade for the selected pitch type. " +
            "Only a pitch-type filter is active; no narrower sample is claimed.";
        } else {
          const family = pitch.fangraphs_family_grades?.[key];
          if (family?.scope === "full_season_slider_family_reference" && valid(family.value)) {
            row.family_reference = family.value;
            row.source = "No independent pitch-type grade; the labeled slider-family reference is separate.";
          }
        }
      }
      return row;
    });
  }

  function render(rows, season, message) {
    const filtered = selectedPitcherContext(reportContext);
    if (filtered) rows = selectedPitcherRows(rows, reportContext);
    grid.replaceChildren();
    status.textContent = message || (filtered ? String(season || "") : season + " · Full Season");
    for (const [key, label] of order) {
      const tile = element("div", "player-overview-metric");
      tile.append(element("small", "", label));
      const matches = rows.filter(row => row.key === key);
      for (const row of matches.length ? matches : [{value:null}]) {
        const line = element("div", "player-overview-line");
        if (row.side === "L" || row.side === "R") line.append(element("span", "player-overview-side", row.side + "HH"));
        const value = element("strong", "", format(row, row.value));
        if (row.source) value.title = row.source;
        if (filtered && row.season_reference) {
          const ref = row.season_reference;
          value.title = (value.title || "") + " Full-season reference: " + format(ref, ref.value) + ".";
        }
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
    syncHistory();
  }
  async function load(playerId, season, context) {
    const id = Number(playerId), year = Number(season);
    const supported = Number.isSafeInteger(id) && id > 0 && [2025, 2026].includes(year);
    const key = supported ? id + ":" + year : "";
    reportContext = context || null;
    if (key && currentKey === key) {
      if (role === "pitcher") {
        const cached = cache.get(key);
        render(cached?.metrics || [], year, cached ? undefined : year + " · Loading season overview…");
      } else { syncHistory(); }
      return;
    }
    history = {};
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
      const cached=cache.get(key);
      history=cached.performance_history||{};
      render(cached.metrics, year);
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
      cache.set(key, data);
      history=data.performance_history||{};
      render(data.metrics, year);
    } catch (error) {
      if (generation !== now || error.name === "AbortError") return;
      currentKey = "";
      render([], year, year + " · Season overview unavailable");
    }
  }
  window.PlayerEvaluationOverview = {load};
  if (role === "hitter") window.addEventListener("hitter:profile-ready", event => {
    load(event.detail?.mlbamId, event.detail?.season, event.detail?.reportData);
  });
})();
