# T1-01 report navigation candidate

Adds the same compact report-section navigation behavior to both detailed Flask reports. Desktop: sticky, horizontally scrollable links; narrow screens: a section selector. Existing site-header height is measured dynamically. Links open existing collapsed sections before jumping to them. Unavailable/hidden sections are excluded. The navigation never changes the analytical sample, filter state, API requests, or metric formulas. Existing pitcher controls and the hitter's video/timing disclosure are reused. Hitter sections lacking controls receive an initially expanded disclosure button; child hidden flags are not rewritten. No percentile bands, charts, typography, team themes, or data packages are changed.

## Acceptance (not yet executed)
- Desktop and narrow-screen standalone and Hub-embedded reports.
- Scroll-to-section with sticky header, keyboard focus, selected section indicator.
- Click every link; collapse and reopen the target (including video and hitter timing).
- Check chart rendering after expansion, unchanged active filters, no extra profile requests.
- Confirm hidden/unavailable sections are excluded and existing approved defaults preserved.
- Check local/full and public editions on isolated review builds before release.

No live deployment or local installation is implied by this branch.
