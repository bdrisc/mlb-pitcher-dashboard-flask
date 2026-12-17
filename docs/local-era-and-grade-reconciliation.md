# Local overview ERA and pitch-grade reconciliation

Local-only ERA cache: run `python -m flask --app app:create_app published sync-era --season 2025` and repeat for 2026. The MLB Stats API season endpoint uses all players, MLB sport, regular season, pagination, unique MLBAM IDs, and earned-run/out reconciliation. No network requests occur in profile rendering. The instance directory is gitignored. Undefined ERA (no recorded outs) remains unavailable. Year-over-year ERA comparison eligibility for the new cache is at least 50 IP in each season, separate from whether ERA is displayed. Existing public evidence and production behavior remain intact. The existing all-regular-season sample gate remains intact.

Pitch grades: exact provider grades remain unchanged; unresolved SL/ST/SV references are displayed with † and explicit family scope. Family references remain separate from exact API grade fields, are never counted as extra pitches, and are independent of date/count/hand filters. No dominant-pitch proxy or unsupported CU/KC/FS/FO remap is introduced.

Run targeted tests before local launch. Confirm acquisition totals and the Pfaadt overview, and review an SL/ST pitcher with and without a pitch filter. No deployment or data migration required.
