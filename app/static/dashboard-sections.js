(() => {
  "use strict";
  // All report cards start expanded. Preserve independent disclosure state
  // during filter changes without overwriting the children's hidden flags.
  for (const section of document.querySelectorAll("#profile-content > .dashboard-section:not(.pitch-video-section)")) {
    const heading = section.querySelector(":scope > .section-heading");
    if (!heading) continue;
    const title = heading.querySelector("h2")?.textContent.trim() || "section";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "section-toggle";
    const update = collapsed => {
      section.classList.toggle("is-collapsed", collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.setAttribute("aria-label", (collapsed ? "Expand " : "Collapse ") + title);
      button.title = (collapsed ? "Expand " : "Collapse ") + title;
      button.textContent = collapsed ? "+" : "−";
    };
    update(false);
    button.addEventListener("click", () => {
      const collapsed = !section.classList.contains("is-collapsed");
      update(collapsed);
      if (!collapsed) {
        requestAnimationFrame(() => {
          if (section.classList.contains("is-collapsed")) return;
          for (const plot of section.querySelectorAll(".js-plotly-plot")) {
            if (plot._fullLayout && plot.getBoundingClientRect().width > 0) {
              Promise.resolve(window.Plotly?.Plots?.resize(plot)).catch(() => {});
            }
          }
        });
      }
    });
    section.classList.add("has-section-toggle");
    section.append(button);
  }
})();
