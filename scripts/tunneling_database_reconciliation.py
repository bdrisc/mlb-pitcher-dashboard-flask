"""Read-only full-season identity reconciliation: canonical shards vs local PostgreSQL.

One ordered COPY stream, one shard at a time. No database writes, downloads,
recalculation, or row promotion. Output is an audit, not a corrected dataset.
"""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import subprocess

PIN = "106f8ee0509a08effbc6fe8651e51a9619a5604a5fc617a95629321e5355a464"
SQL = """COPY (
 SELECT g.season,p.pitcher_id,p.game_pk,p.at_bat_number,p.pitch_number,
        g.game_date,g.game_type,p.batter_id,p.pitch_type,p.batter_side,
        p.balls,p.strikes,p.description
 FROM pitches p JOIN games g ON g.game_pk=p.game_pk
 WHERE g.season IN (2025,2026)
 ORDER BY g.season,p.pitcher_id,p.game_pk,p.at_bat_number,p.pitch_number
) TO STDOUT WITH (FORMAT CSV)"""
FIELDS = ("game_date","batter","pitch_type","stand","balls","strikes","description")


def require(test, message):
    if not test:
        raise ValueError(message)


def normal(v):
    return "" if v is None else str(v)


def source_rows(site, shard):
    path = site / "assets" / "pitches" / str(shard["season"]) / (str(shard["pitcher"]) + ".json.gz")
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == shard["gzip_sha256"], "Shard hash mismatch: " + str(path))
    data = json.loads(gzip.decompress(raw))
    require(data["schema"] == "tunneling-export-1" and len(data["rows"]) == shard["rows"], "Shard schema/count mismatch")
    require(len(set(data["fields"])) == len(data["fields"]), "Duplicate shard fields")
    pos = {k: data["fields"].index(k) for k in (*FIELDS,"game_pk","at_bat_number","pitch_number","game_year","pitcher","game_type")}
    result = {}
    for row in data["rows"]:
        require(int(row[pos["game_year"]]) == shard["season"] and int(row[pos["pitcher"]]) == shard["pitcher"], "Shard identity mismatch")
        require(row[pos["game_type"]] == "R", "Nonregular source row")
        key = tuple(int(row[pos[k]]) for k in ("game_pk","at_bat_number","pitch_number"))
        require(key not in result, "Duplicate source key")
        result[key] = tuple(normal(row[pos[k]]) for k in FIELDS)
    return result


def database_groups(reader):
    for key, group in groupby(reader, key=lambda r: (int(r[0]), int(r[1]))):
        regular, other = {}, Counter()
        for r in group:
            require(len(r) == 13, "Unexpected PostgreSQL COPY shape")
            if r[6] != "R":
                other[r[6] or "(null)"] += 1
                continue
            pitch = tuple(map(int, r[2:5]))
            require(pitch not in regular, "Duplicate PostgreSQL key")
            regular[pitch] = (r[5], *r[7:13])
        yield key, regular, other


def compare_group(source, database, nonregular):
    sk, dk = set(source), set(database)
    missing, extra, common = sk-dk, dk-sk, sk&dk
    fields = Counter()
    changed = 0
    for key in common:
        differences = [k for k,a,b in zip(FIELDS, source[key], database[key]) if a != b]
        if differences:
            changed += 1
            fields.update(differences)
    counts = {
        "canonical_rows": len(sk), "database_regular_rows": len(dk),
        "database_nonregular_rows": sum(nonregular.values()),
        "matched_keys": len(common), "canonical_only": len(missing),
        "database_only": len(extra), "matched_keys_with_field_differences": changed,
    }
    if not (missing or extra or changed or nonregular):
        return counts, None
    sg, dg = Counter(k[0] for k in sk), Counter(k[0] for k in dk)
    mg, eg = Counter(k[0] for k in missing), Counter(k[0] for k in extra)
    dates = {k[0]: v[0] for k,v in database.items()}
    dates.update({k[0]: v[0] for k,v in source.items()})
    games = [{"game_pk": g, "date": dates[g], "canonical_rows": sg[g],
              "database_regular_rows": dg[g], "canonical_only": mg[g], "database_only": eg[g]}
             for g in sorted(mg.keys() | eg.keys(), key=lambda g: (dates[g], g))]
    detail = {**counts, "canonical_games": len(sg), "database_regular_games": len(dg),
              "canonical_date_range": [min(v[0] for v in source.values()), max(v[0] for v in source.values())] if source else None,
              "database_date_range": [min(v[0] for v in database.values()), max(v[0] for v in database.values())] if database else None,
              "nonregular_game_types": dict(nonregular), "field_differences": dict(fields),
              "game_differences": games,
              "canonical_only_key_examples": sorted(missing)[:5],
              "database_only_key_examples": sorted(extra)[:5]}
    return counts, detail


def run(site):
    raw = (site / "assets/manifest.json").read_bytes()
    require(sha256(raw).hexdigest() == PIN, "Unexpected canonical manifest")
    manifest = json.loads(raw)
    shards = {(r["season"],r["pitcher"]):r for r in manifest["files"]}
    require(len(shards)==len(manifest["files"])==1741, "Unexpected shard population")
    cohort = json.loads(Path("data/public_release_2026_top100.json").read_text(encoding="utf-8"))
    public = {(2026,r["mlbam_id"]) for r in cohort["cohort"]}
    require(len(public)==100, "Unexpected public cohort")
    command = ["docker","compose","-f","docker-compose.yml","exec","-T","-e",
               "PGOPTIONS=-c default_transaction_read_only=on","database",
               "psql","-X","-q","-v","ON_ERROR_STOP=1","-U","postgres","-d",
               "mlb_pitch_intelligence","-c",SQL]
    totals = defaultdict(Counter)
    details = []
    with subprocess.Popen(command,stdout=subprocess.PIPE,text=True,encoding="utf-8") as proc:
        try:
            stream = iter(database_groups(csv.reader(proc.stdout)))
            current = next(stream,None)
            pending = iter(sorted(shards))
            key = next(pending,None)
            while key is not None or current is not None:
                dbkey = current[0] if current else None
                selected = min(k for k in (key,dbkey) if k is not None)
                source = source_rows(site,shards[selected]) if key==selected else {}
                if dbkey==selected:
                    _, database, other = current
                    current=next(stream,None)
                else:
                    database,other={},Counter()
                counts, detail=compare_group(source,database,other)
                for scope in [str(selected[0])] + (["public2026"] if selected in public else []):
                    totals[scope].update(counts)
                    totals[scope]["pitcher_seasons"]+=1
                    totals[scope]["canonical_pitcher_seasons"]+=bool(source)
                    totals[scope]["database_regular_pitcher_seasons"]+=bool(database)
                    totals[scope]["pitcher_seasons_with_differences"]+=detail is not None
                if detail is not None:
                    details.append({"season":selected[0],"pitcher":selected[1],"public2026":selected in public,**detail})
                if key==selected:
                    key=next(pending,None)
            require(proc.wait()==0,"PostgreSQL COPY failed")
        except BaseException:
            proc.kill()
            raise
    require(sum(totals[y]["canonical_rows"] for y in ("2025","2026"))==1424023,"Unexpected canonical row total")
    require(totals["public2026"]["canonical_rows"]==259110,"Unexpected public pitch total")
    return {"status":"DIFFERENCES_FOUND" if details else "EXACT_IDENTITY_AND_SELECTED_FIELD_MATCH",
            "scope":"local read-only reconciliation, not hosted Neon",
            "manifest_sha256":PIN,"totals":{k:dict(v) for k,v in totals.items()},
            "fields_compared":list(FIELDS),"discrepancies":details,
            "limitations":["Exact natural keys and selected identity/filter fields only; no tracking-coefficient or derived metric parity claimed.",
                           "Nonregular database rows reported separately. Source correctness and recency not inferred from row counts."]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report=run(a.site)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    alcantara=next((r for r in report["discrepancies"] if r["season"]==2026 and r["pitcher"]==645261),None)
    print(json.dumps({"status":report["status"],"totals":report["totals"],"alcantara_2026":alcantara},indent=2))
    print("Report:",a.output)
