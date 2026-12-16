/* T1-03: deterministic, sample-qualified descriptive findings; no recommendations. */
(function () {
  "use strict";
  const number = x => typeof x === "number" && Number.isFinite(x);
  const hitterSpecs = [
    ["traditional","woba_fg_weights","wOBA","production","ratio","overall-rates"],
    ["traditional","bb_pct","BB%","discipline","fraction","overall-rates"],
    ["discipline","chase_pct","Chase%","discipline","fraction","discipline-stats"],
    ["discipline","whiff_pct","Whiff%","contact","fraction","discipline-stats"],
    ["discipline","z_contact_pct","Z Contact%","contact","fraction","discipline-stats"],
    ["contact_quality","barrel_pct","Barrel%","damage","fraction","contact-stats"],
    ["contact_quality","hard_hit_pct","Hard Hit%","damage","fraction","contact-stats"],
    ["expected","xwoba","xwOBA","production","ratio","expected-stats"],
    ["bat_tracking","avg_bat_speed","Bat Speed","speed","speed","bat-stats"]
  ];
  const pitcherSpecs = [
    ["k_minus_bb_pct","K% minus BB%","command_results","percent","plate_appearances","BF"],
    ["walk_pct","BB%","command_results","percent","plate_appearances","BF"],
    ["whiff_pct","Whiff%","miss","percent","swings","swings"],
    ["chase_pct","Chase%","chase","percent","out_of_zone","out-of-zone pitches"],
    ["barrel_pct","Barrel%","damage","percent","barrel_classified_count","classified BBE"],
    ["hard_hit_pct","Hard Hit%","damage","percent","batted_balls","BBE"],
    ["xwoba_against","xwOBA Allowed","production","ratio","xwoba_scored_pa","scored PA"]
  ];
  function eligibleRank(rank, sample, minimum, sampleKey, minimumKey) {
    return !!rank && number(rank.percentile) && rank.percentile >= 0 && rank.percentile <= 100 &&
      number(rank.peer_count) && rank.peer_count >= 20 &&
      number(rank[sampleKey]) && number(rank[minimumKey]) &&
      rank[minimumKey] > 0 && rank[sampleKey] >= rank[minimumKey] &&
      number(sample) && number(minimum) && minimum > 0 && sample >= minimum;
  }
  function add(list, candidate) {
    if (!number(candidate.value) || !number(candidate.percentile) ||
        candidate.percentile < 0 || candidate.percentile > 100) return;
    if (candidate.percentile >= 75 || candidate.percentile <= 25) list.push(candidate);
  }
  function hitter(data) {
    const result = [], stats = data?.stats || {}, ranks = data?.percentiles || {};
    for (const [group,key,label,family,format,target] of hitterSpecs) {
      const published = group === "bat_tracking" && stats.published_bat_tracking?.status === "published_full_season";
      const m = published ? stats.published_bat_tracking.metrics?.[key] : stats[group]?.[key];
      const sample = published ? stats.published_bat_tracking.competitive_swings :
        key === "xwoba" && m?.source === "published_baseball_savant" ? m.source_pa : m?.denominator;
      const r = ranks[key];
      if (m?.status !== "ok" || !eligibleRank(r,sample,20,"pa","minimum_pa")) continue;
      add(result,{key,label,family,format,target,value:m.value,percentile:r.percentile,sample,
        unit: key === "avg_bat_speed" ? "competitive swings" : key === "xwoba" && m.source === "published_baseball_savant" ? "source PA" : "metric opportunities"});
    }
    // Family references are calculated before the bucket drilldown. Do not change
    // an already selected bucket or treat type/velocity rows as ranked families.
    if (data?.group_by === "families" && !data.selected_bucket) {
      for (const group of data.groups || []) {
        for (const [kind,key,label,family,format] of [
          ["discipline","whiff_pct","Whiff%","contact","fraction"],
          ["discipline","chase_pct","Chase%","discipline","fraction"],
          ["contact_quality","barrel_pct","Barrel%","damage","fraction"],
          ["expected","xwoba","xwOBA","production","ratio"]
        ]) {
          const m = group[kind]?.[key], r = group.percentiles?.[key];
          if (m?.status !== "ok" || !eligibleRank(r,m.denominator,20,"pa","minimum_pa")) continue;
          add(result,{key,label:group.label.replace(/[-‐‑‒–—]/g," ")+" · "+label,family:"pitch-family:"+group.key,
            format,target:"pitch-performance-section",bucket:group.key,value:m.value,
            percentile:r.percentile,sample:m.denominator,unit:"metric opportunities"});
        }
      }
    }
    return result;
  }
  function pitcher(data) {
    const result = [], overall = data?.overall || {}, ranks = overall.percentiles || {};
    const counts = data?.finding_sample_counts || {};
    for (const [key,label,family,format,den,unit] of pitcherSpecs) {
      const r = ranks[key], sample = counts[den];
      if (!eligibleRank(r,sample,20,"bf","minimum_bf")) continue;
      add(result,{key,label,family,format,target:"overview-heading",value:overall[key],
        percentile:r.percentile,sample,unit});
    }
    // Role cells already enforce their own (40–150 opportunity) minima and
    // comparison cohort. Restrict initial findings to the unfiltered season.
    const roles = data?.pitch_roles;
    const full = Object.keys(data?.query || {}).length === 1 && number(data?.query?.season);
    if (full && roles?.reference_available && roles.season === data.query.season) {
      const names = Object.fromEntries((data.arsenal || []).map(p => [p.pitch_type,p.pitch_name]));
      for (const row of roles.rows || []) {
        if (!["whiff_pct","chase_pct","putaway_pct","run_value_per_100","expected_run_value_per_100"].includes(row.metric)) continue;
        for (const cell of row.cells || []) {
          if (!names[cell.pitch_type] || cell.status !== "qualified" || cell.qualified !== true ||
              !number(cell.peer_count) || cell.peer_count < Math.max(20,roles.minimum_peers || 20) ||
              !number(cell.sample) || !number(cell.minimum) || cell.minimum <= 0 || cell.sample < cell.minimum) continue;
          add(result,{key:row.metric,label:names[cell.pitch_type].replace(/[-‐‑‒–—]/g," ")+" · "+({whiff_pct:"Whiff%",chase_pct:"Chase%",putaway_pct:"PutAway%",run_value_per_100:"RV/100",expected_run_value_per_100:"xRV/100"}[row.metric]),
            family:"pitch-role:"+cell.pitch_type,format:row.metric.endsWith("per_100")?"rate":"percent",
            target:"pitch-roles-heading",pitch:cell.pitch_type,value:cell.display_value ?? cell.value,
            percentile:cell.percentile,sample:cell.sample,unit:"role opportunities"});
        }
      }
    }
    return result;
  }
  function choose(candidates) {
    const select = (positive, minimum = 85, limit = 3, maximum = 15) => {
      const used = new Set(), out = [];
      const sorted = candidates.filter(c => positive ? c.percentile >= minimum : c.percentile <= maximum)
        .sort((a,b) => (positive ? b.percentile-a.percentile : a.percentile-b.percentile) ||
          b.sample-a.sample || a.label.localeCompare(b.label));
      for (const c of sorted) {
        if (used.has(c.family)) continue;
        used.add(c.family);out.push(c);
        if (out.length === limit) break;
      }
      return out;
    };
    const primary = select(true);
    const concerns = select(false);
    return {strengths:primary.length ? primary : select(true,75,1),investigate:concerns.length ? concerns : select(false,85,1,25)};
  }
  function ordinalPercentile(p) {
    const n=Math.round(p),suffix=n%100>=11&&n%100<=13?"th":({1:"st",2:"nd",3:"rd"}[n%10]||"th");
    return n+suffix;
  }
  function format(c) {
    if (c.format === "fraction") return (c.value*100).toFixed(1)+"%";
    if (c.format === "percent") return c.value.toFixed(1)+"%";
    if (c.format === "ratio") return c.value.toFixed(3).replace(/^0\./,".");
    if (c.format === "speed") return c.value.toFixed(1)+" mph";
    return (c.value>0?"+":"")+c.value.toFixed(1);
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports={hitter,pitcher,choose,eligibleRank,format};
    return;
  }
  const section = document.getElementById("player-evaluation-overview");
  if (!section) return;
  const lists = section.querySelectorAll("[data-finding-list]");
  const status = section.querySelector(".player-findings-scope");
  const role = section.dataset.role;
  let pending = null;
  function targetFor(c) {
    if (c.bucket) {
      const row = Array.from(document.querySelectorAll("#pitch-performance-rows tr[data-bucket]")).find(e => e.dataset.bucket === c.bucket);
      return row || document.getElementById(c.target);
    }
    if (c.pitch) {
      const tile = Array.from(document.querySelectorAll("[data-finding-role][data-finding-pitch]")).find(e =>
        e.dataset.findingRole === c.key && e.dataset.findingPitch === c.pitch);
      return tile || document.getElementById(c.target);
    }
    if (role === "hitter") {
      const group = document.getElementById(c.target);
      return Array.from(group?.querySelectorAll("[data-finding-metric]") || []).find(e => e.dataset.findingMetric === c.key) || group;
    }
    return Array.from(document.querySelectorAll("[data-metric]")).find(e => e.dataset.metric === c.key)?.closest(".compact-metric") || document.getElementById(c.target);
  }
  function reveal(target) {
    if (!target) return;
    const parent = target.closest(".dashboard-section");
    if (parent) {
      if (parent.classList.contains("report-nav-collapsed")) parent.querySelector(":scope > .report-nav-collapse")?.click();
      if (parent.classList.contains("is-collapsed")) parent.querySelector(":scope > .section-toggle")?.click();
    }
    const offset = parseFloat(getComputedStyle(parent || target).getPropertyValue("--report-nav-offset")) || 120;
    target.style.scrollMarginTop = offset+"px";
    if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex","-1");
    target.scrollIntoView({block:"start"});
    target.focus({preventScroll:true});
  }
  function render(data) {
    const full = role === "hitter" ? data.is_full_season : Object.keys(data.query || {}).length === 1 && number(data.query?.season);
    status.hidden = !!full;
    status.textContent = full ? "" : "Findings for applied report sample";
    const chosen = choose(role === "hitter" ? hitter(data) : pitcher(data));
    for (const list of lists) {
      list.replaceChildren();
      const rows = chosen[list.dataset.findingList] || [];
      if (!rows.length) {
        const empty=document.createElement("p");empty.className="finding-empty";empty.textContent="No qualified notable finding for this sample.";list.append(empty);
      }
      for (const c of rows) {
        const btn=document.createElement("button");btn.type="button";btn.className="finding-link";
        const label=document.createElement("strong");label.textContent=c.label;
        const details=document.createElement("small");
        details.textContent=format(c)+" · "+ordinalPercentile(c.percentile)+" percentile";
        btn.append(label,details);
        btn.title=(c.bucket?"Focus report on this pitch family; click its table row again to restore the previous sample.":"View supporting statistic without changing report filters.")+" Direction-adjusted percentile (higher is better): "+c.percentile.toFixed(1)+"; "+c.sample.toLocaleString("en-US")+" "+c.unit+(c.percentile>=75&&c.percentile<85?"; secondary strength threshold.":c.percentile>15&&c.percentile<=25?"; secondary investigation threshold.":".");
        btn.addEventListener("click",()=>{
          const target=targetFor(c);
          if (c.bucket && target?.matches("tr[data-bucket]") && !target.classList.contains("selected")) {
            pending={bucket:c.bucket,player:data.player?.mlbam_id,season:data.season};
            target.click();
          }
          reveal(target);
        });
        list.append(btn);
      }
    }
    if (pending && role==="hitter") {
      const wanted=pending;pending=null;
      if (data.player?.mlbam_id===wanted.player && data.season===wanted.season && data.selected_bucket===wanted.bucket) {
        requestAnimationFrame(()=>reveal(targetFor({bucket:wanted.bucket,target:"pitch-performance-section"})));
      }
    }
  }
  function clear() {
    status.hidden=false;
    status.textContent="Loading findings…";
    for (const list of lists) list.replaceChildren();
  }
  window.ReportFindings={render,clear};
})();
