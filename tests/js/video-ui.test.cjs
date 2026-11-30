"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const root = path.resolve(__dirname, "../..");
const read = p => fs.readFileSync(path.join(root, p), "utf8");

class Element {
  constructor() {
    this.hidden = false;
    this.open = true;
    this.value = "";
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.style = { setProperty(key, value) { this[key] = value; } };
    this.classes = new Set();
    this.classList = { toggle: (key, on) => on ? this.classes.add(key) : this.classes.delete(key) };
    this.playCalls = 0;
    this.ended = false;
  }
  get rows() { return this.children; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  fire(type) { for (const fn of this.listeners[type] || []) fn({stopPropagation() {}}); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  insertCell() { const cell = new Element(); this.append(cell); return cell; }
  querySelector(tag) { return tag === "button" ? this.children.at(-1)?.children[0] : null; }
  closest(tag) { return tag === "section" ? this.outer : tag === ".pitch-video-table-wrap" ? this.wrap : null; }
  setAttribute(key, value) { this.attributes[key] = value; }
  removeAttribute(key) { delete this.attributes[key]; delete this[key]; }
  hasAttribute(key) { return this[key] != null || this.attributes[key] != null; }
  pause() {}
  load() { this.ended = false; }
  play() { this.playCalls++; return Promise.resolve(); }
}
function pitch(n) {
  return { pitch_id: String(n), game_date: "2026-09-09", inning: 1,
    pitch_type: n === 2 ? "Slider" : "Fastball", pitch_type_code: n === 2 ? "SL" : "FF", velocity: 95, count: "0-0", batter_side: "R",
    description: "called_strike", video_url: "https://baseballsavant.mlb.com/sporty-videos?playId=" + n };
}
function harness(inline, pageSize = 2, total = 3) {
  const ids = new Map();
  const el = id => {
    if (!ids.has(id)) ids.set(id, new Element());
    return ids.get(id);
  };
  el("pitch-video-section").outer = new Element();
  el("savant-app").dataset = { pitchersUrl: "/api/v1/pitchers" };
  const calls = [];
  const document = { getElementById: el, createElement: () => new Element(), fullscreenElement: null,
    listeners: {}, addEventListener(type, fn) { this.listeners[type] = fn; },
    async exitFullscreen() { this.fullscreenElement = null; this.listeners.fullscreenchange?.(); },
  };
  el("pitch-video-review").requestFullscreen = async () => {
    document.fullscreenElement = el("pitch-video-review"); document.listeners.fullscreenchange?.();
  };
  const context = { window: { addEventListener() {} }, URL, URLSearchParams, AbortController, document,
    fetch: async url => {
      calls.push(url);
      if (url.endsWith("/clip")) {
        const id = url.split("/").at(-2);
        return {ok: true, json: async () => ({url: "https://sporty-clips.mlb.com/" + id + ".mp4"})};
      }
      const page = new URL(url, "https://example.com").searchParams.get("page");
      return {ok: true, json: async () => ({
        index_ready: true, linked_pitches: total, matching_pitches: total, page_size: pageSize,
        inline_enabled: inline, pitches: Array.from({length: Math.max(0, Math.min(pageSize, total - (Number(page) - 1) * pageSize))}, (_, i) => pitch((Number(page) - 1) * pageSize + i + 1)),
      })};
    },
  };
  vm.runInNewContext(read("app/static/pitch-video.js"), context);
  const get = id => el("pitch-video-" + id);
  context.window.PitchVideo.setScope(2, new URLSearchParams("season=2026&date_from=2026-09-09"));
  return { get, calls, api: context.window.PitchVideo, document };
}
const flush = () => new Promise(resolve => setImmediate(resolve));

test("local row selection plays and end advances across pages", async () => {
  const {get, calls} = harness(true);
  await flush();
  assert.equal(get("position").textContent, "1 of 3");
  assert.equal(get("player").playCalls, 0);
  get("rows").rows[1].fire("click");
  await flush();
  assert.equal(get("position").textContent, "2 of 3");
  assert.equal(get("rows").rows[1].querySelector("button").attributes["aria-pressed"], "true");
  assert.equal(get("player").src, "https://sporty-clips.mlb.com/2.mp4");
  assert.equal(get("player").playCalls, 1);
  get("player").ended = true;
  get("player").fire("ended");
  await flush();
  assert.equal(get("position").textContent, "3 of 3");
  assert.equal(get("player").src, "https://sporty-clips.mlb.com/3.mp4");
  assert.equal(get("player").playCalls, 2);
  assert.equal(get("next").disabled, true);
  assert.ok(calls.some(url => url.includes("date_from=2026-09-09") && url.includes("page=2")));
  get("player").ended = true;
  get("player").fire("ended");
  await flush();
  assert.equal(get("player").playCalls, 2);
});

test("public row selection changes official link but never resolves or plays clips", async () => {
  const {get, calls, api} = harness(false);
  await flush();
  get("rows").rows[1].fire("click");
  await flush();
  assert.equal(get("position").textContent, "2 of 3");
  assert.equal(get("link").href, pitch(2).video_url);
  assert.equal(get("player").hidden, true);
  assert.equal(get("player").playCalls, 0);
  assert.ok(calls.every(url => !url.endsWith("/clip")));
  api.setScope(2, new URLSearchParams("season=2025"));
  assert.equal(get("section").outer.hidden, true);
});

test("count rendering preserves zero and marks missing values unavailable", () => {
  for (const p of ["app/static/savant-card.js", "app/static/savant-card-charts.js"]) {
    const source = read(p);
    const fn = source.match(/function formatCount\(value\)\s*\{[^}]+\}/)[0];
    const format = vm.runInNewContext("(" + fn + ")");
    assert.equal(format(undefined), "—");
    assert.equal(format(null), "—");
    assert.equal(format(NaN), "—");
    assert.equal(format(0), "0");
    assert.equal(format(142075), "142,075");
  }
});

test("video is placed between Arsenal Performance and Pitch Type Roles", () => {
  const html = read("app/templates/savant_card.html");
  const arsenal = html.indexOf('id="arsenal-heading"');
  const video = html.indexOf('{% include "pitch_video.html" %}');
  const roles = html.indexOf('id="pitch-roles-heading"');
  assert.ok(arsenal >= 0 && arsenal < video && video < roles);
});

test("video starts expanded, collapse stops playback and reopen restores selection", async () => {
  const {get, calls} = harness(true);
  await flush();
  get("rows").rows[1].fire("click");
  await flush();
  const section = get("section");
  section.open = false;
  section.fire("toggle");
  assert.equal(get("player").hidden, true);
  section.open = true;
  section.fire("toggle");
  await flush();
  assert.equal(get("position").textContent, "2 of 3");
  assert.equal(get("player").playCalls, 1);
  assert.equal(calls.filter(url => !url.endsWith("/clip")).length, 1);
  const html = read("app/templates/pitch_video.html");
  assert.match(html, /<details id="pitch-video-section" open>/);
  assert.doesNotMatch(html, /No video is stored/);
});

test("theater mode keeps the real queue and player together through selection and page changes", async () => {
  const {get, document} = harness(true);
  await flush();
  assert.equal(get("rows").rows[0].children[2].style.color, "#d7263d");
  assert.equal(get("rows").rows[1].children[2].style.color, "#2f6fed");
  get("fullscreen").fire("click");
  await flush();
  assert.equal(document.fullscreenElement, get("review"));
  assert.equal(get("fullscreen").textContent, "Exit Theater Mode");
  get("rows").rows[1].fire("click");
  await flush();
  get("player").ended = true;
  get("player").fire("ended");
  await flush();
  assert.equal(document.fullscreenElement, get("review"));
  assert.equal(get("review").hidden, false);
  assert.equal(get("position").textContent, "3 of 3");
  get("fullscreen").fire("click");
  await flush();
  assert.equal(document.fullscreenElement, null);
  assert.equal(get("fullscreen").textContent, "Theater Mode");
  assert.equal(get("position").textContent, "3 of 3");
});
test("video pitch colors match the arsenal palette exactly", () => {
  const palette = source => source.match(/const pitchColors = \{[\s\S]*?\n  \};/)[0];
  assert.equal(palette(read("app/static/pitch-video.js")), palette(read("app/static/savant-card.js")));
});

test("normal queue measures five rows and theater measures three, without changing page size", async () => {
  const {get, document} = harness(true, 6, 6);
  await flush();
  const header = {offsetHeight: 20, getBoundingClientRect: () => ({height: 20})};
  const wrap = {style: {setProperty(k,v) {this[k]=v;}}, offsetHeight: 122, clientHeight: 120,
    querySelector: () => header, getBoundingClientRect: () => ({top: 0, bottom: 122}), scrollTop: 0};
  get("rows").rows.forEach((row,i) => {
    row.wrap = wrap;
    row.getBoundingClientRect = () => ({height: 24, top: 20+i*24, bottom: 44+i*24});
  });
  document.listeners.fullscreenchange();
  assert.equal(wrap.style["--pitch-queue-height"], "142px");
  get("fullscreen").fire("click");
  await flush();
  assert.equal(wrap.style["--theater-queue-height"], "94px");
  assert.equal(get("rows").rows.length, 6);
  get("fullscreen").fire("click");
  await flush();
  assert.equal(wrap.style["--pitch-queue-height"], "142px");
});

test("pitcher identity matches the compact hitter layout and distinguishes filtered samples", () => {
  const source = read("app/static/savant-card.js");
  const start = source.indexOf("  function profileSampleLabel(");
  const end = source.indexOf("\n  }", start) + 4;
  const label = vm.runInNewContext("(" + source.slice(start, end).trim() + ")");
  assert.equal(label({season: 2026}), "Season Sample");
  assert.equal(label({season: 2026, date_from: "2026-09-09"}), "Filtered Sample");
  assert.equal(label({season: 2026, balls: 0}), "Filtered Sample");
  assert.equal(label({season: 2025, pitch_type: ["SL"]}), "Filtered Sample");
  assert.equal(label({}), "All Seasons Sample");
  const html = read("app/templates/savant_card.html");
  const hero = html.slice(html.indexOf('<section class="profile-hero"'), html.indexOf('<section class="dashboard-section"'));
  assert.doesNotMatch(hero, /player-monogram/);
  for (const id of ["player-season", "player-id", "sample-flag", "pitcher-name", "throwing-hand", "team-list", "profile-coverage", "sample-pitches", "sample-games", "sample-pa"]) {
    assert.ok(hero.includes('id="' + id + '"'), id);
  }
  assert.doesNotMatch(read("app/templates/base.html"), /class="brand-mark"/);
});
