"use strict";
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../../app/static/dashboard-sections.js"), "utf8");
function section(name) {
  const classes = new Set();
  const heading = {querySelector: () => ({textContent: name})};
  return {classes, classList: {toggle: (k, v) => v ? classes.add(k) : classes.delete(k),
    add: k => classes.add(k), contains: k => classes.has(k)},
    querySelector: () => heading, querySelectorAll: () => [],
    append(button) {this.button = button;}};
}
test("report cards start open and collapse independently", () => {
  const cards = [section("Arsenal Performance"), section("Pitch Type Roles")];
  vm.runInNewContext(source, {document: {querySelectorAll: () => cards, createElement: () => ({
    attrs: {}, setAttribute(k,v) {this.attrs[k]=v;}, addEventListener(k,fn) {this.click=fn;},
  })}, requestAnimationFrame: fn => fn(), window: {}});
  const [a,b] = cards;
  assert.equal(a.button.attrs["aria-expanded"], "true");
  assert.equal(b.button.attrs["aria-expanded"], "true");
  a.button.click();
  assert.ok(a.classes.has("is-collapsed"));
  assert.equal(a.button.attrs["aria-label"], "Expand Arsenal Performance");
  assert.equal(b.button.attrs["aria-expanded"], "true");
  b.button.click();
  a.button.click();
  assert.equal(a.button.attrs["aria-expanded"], "true");
  assert.equal(b.button.attrs["aria-expanded"], "false");
});
