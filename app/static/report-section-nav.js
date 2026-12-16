/* T1-01: shared section navigation; never changes report filters or data. */
(() => {
  "use strict";
  const root = document.querySelector("#hitter-app #profile, #savant-app #profile-content");
  if (!root || root.querySelector(".report-section-nav")) return;
  const hitter = !!root.closest("#hitter-app");
  const labels = {
    "overview-section": "Performance", "overview-heading": "Performance",
    "pitch-performance-section": "Pitch Performance", "platoon-section": "Platoon Splits",
    "visualizations-section": "Visualizations", "private-swing-timing": "Swing Timing",
    "pitch-video-heading": "Video", "contact-space-section": "Batted Ball Explorer",
    "projection-lab-section": "Projection Lab", "arsenal-heading": "Arsenal",
    "pitch-roles-heading": "Pitch Roles", "pitch-tunneling-section": "Tunneling",
    "transition-heading": "Sequencing", "pitch-pair-heading": "Pitch Pairs",
    "inning-changes-heading": "Inning Changes", "charts-heading": "Shape & Command",
    "location-heatmaps-heading": "Location Heatmaps",
    "location-performance-heading": "Location Performance",
    "splits-heading": "Platoon Splits", "tto-heading": "Times Through the Order",
    "player-evaluation-overview": "Overview"
  };
  const sections = Array.from(root.children).filter(s => s.matches("section.dashboard-section"));
  const entries = sections.flatMap((section, index) => {
    const heading = section.querySelector(".section-heading h2");
    if (!heading) return [];
    const key = section.id || heading.id;
    const label = labels[key] || labels[heading.id] || heading.textContent.trim();
    if (!label) return [];
    if (!section.id) {
      let id = "report-section-" + (heading.id || index + 1);
      while (document.getElementById(id)) id += "-section";
      section.id = id;
    }
    section.classList.add("report-nav-target");
    if (hitter && !section.querySelector(":scope > details, :scope > .section-toggle, :scope > .section-heading [aria-expanded]")) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "report-nav-collapse";
      const setOpen = (open) => {
        section.classList.toggle("report-nav-collapsed", !open);
        button.textContent = open ? "−" : "+";
        button.setAttribute("aria-expanded", String(open));
        button.setAttribute("aria-label", (open ? "Collapse " : "Expand ") + label);
        button.title = button.getAttribute("aria-label");
      };
      section.classList.add("report-nav-collapsible");
      section.append(button);
      setOpen(true);
      button.addEventListener("click", () => {
        const open = section.classList.contains("report-nav-collapsed");
        setOpen(open);
        if (open) requestAnimationFrame(() => window.dispatchEvent(new Event("resize")));
      });
    }
    return [{section, heading, label}];
  });
  if (!entries.length) return;
  const nav = document.createElement("nav");
  nav.className = "report-section-nav";
  nav.setAttribute("aria-label", "Report sections");
  const links = document.createElement("div");
  links.className = "report-section-links";
  const mobile = document.createElement("label");
  mobile.className = "report-section-select";
  mobile.append("Jump to section");
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Jump to report section");
  mobile.append(select);
  const header = document.querySelector(".site-header");
  let queued = false;
  function offset() {
    const style = header && getComputedStyle(header);
    const sticky = style && (style.position === "sticky" || style.position === "fixed");
    const height = sticky && header.getClientRects().length ? header.getBoundingClientRect().height : 0;
    nav.style.setProperty("--report-nav-top", Math.ceil(height) + "px");
    root.style.setProperty("--report-nav-offset", Math.ceil(height + nav.getBoundingClientRect().height + 12) + "px");
  }
  function visible(entry) {
    return !entry.section.hidden && getComputedStyle(entry.section).display !== "none";
  }
  function activate(entry) {
    for (const item of entries) {
      if (item === entry) item.link.setAttribute("aria-current", "location");
      else item.link.removeAttribute("aria-current");
    }
    if (entry) select.value = entry.section.id;
  }
  function openSection(section) {
    const details = section.querySelector(":scope > details");
    if (details && !details.open) details.open = true;
    if (section.classList.contains("is-collapsed")) section.querySelector(":scope > .section-toggle")?.click();
    if (section.classList.contains("report-nav-collapsed")) section.querySelector(":scope > .report-nav-collapse")?.click();
    const ownToggle = section.querySelector(":scope > .section-heading button[aria-expanded='false']");
    if (ownToggle && ownToggle.id === "pst-toggle") ownToggle.click();
  }
  function jump(entry) {
    if (!entry || !visible(entry)) return;
    openSection(entry.section);
    offset();
    activate(entry);
    entry.section.scrollIntoView({block: "start"});
    if (!entry.heading.hasAttribute("tabindex")) entry.heading.setAttribute("tabindex", "-1");
    entry.heading.focus({preventScroll: true});
  }
  function update() {
    queued = false;
    offset();
    if (root.hidden || !root.getClientRects().length) return;
    const available = entries.filter(visible);
    for (const entry of entries) {
      const show = available.includes(entry);
      entry.link.hidden = !show;
      entry.option.hidden = !show;
      entry.option.disabled = !show;
    }
    nav.hidden = !available.length;
    if (!available.length) return;
    const line = nav.getBoundingClientRect().bottom + 24;
    let active = available[0];
    for (const entry of available) {
      if (entry.section.getBoundingClientRect().top <= line) active = entry;
    }
    activate(active);
  }
  function schedule() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(update);
    }
  }
  for (const entry of entries) {
    const link = document.createElement("a");
    link.href = "#" + entry.section.id;
    link.textContent = entry.label;
    link.addEventListener("click", event => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      jump(entry);
    });
    const option = document.createElement("option");
    option.value = entry.section.id;
    option.textContent = entry.label;
    entry.link = link;
    entry.option = option;
    links.append(link);
    select.append(option);
  }
  select.addEventListener("change", () => jump(entries.find(entry => entry.section.id === select.value)));
  nav.append(links, mobile);
  root.insertBefore(nav, root.firstChild);
  window.addEventListener("scroll", schedule, {passive: true});
  window.addEventListener("resize", schedule, {passive: true});
  const observer = new MutationObserver(schedule);
  observer.observe(root, {attributes: true, attributeFilter: ["hidden", "class"]});
  for (const entry of entries) {
    observer.observe(entry.section, {attributes: true, attributeFilter: ["hidden", "class", "style"]});
    entry.section.querySelector(":scope > details")?.addEventListener("toggle", schedule);
  }
  if (typeof ResizeObserver !== "undefined") {
    const resize = new ResizeObserver(schedule);
    resize.observe(nav);
    if (header) resize.observe(header);
  }
  schedule();
})();
