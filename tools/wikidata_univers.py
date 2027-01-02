#!/usr/bin/env python3
"""Finds TV universes in Wikidata, linked by their TVmaze IDs.

Usage: python3 tools/wikidata_univers.py
Writes data/wikidata.json. Never changes univers.json.
The service limits calls: allow up to 10 minutes.
"""
import json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

# Wikidata's official query service, and QLever (University of Freiburg), a public copy. When one refuses, ask the other.
SERVICES = ["https://qlever.dev/api/wikidata", "https://query.wikidata.org/sparql"]
PREFIX = ("PREFIX wd: <http://www.wikidata.org/entity/> "
          "PREFIX wdt: <http://www.wikidata.org/prop/direct/> ")
AGENT = "ShowverseUniverseTest/0.1 (personal iOS app prototype; python-urllib)"
GROUPS = ["media franchise", "takes place in fictional universe", "part of the series"]
LINKS = ["has spin-off"]  # "follows" linked shows that merely follow each other in a time slot
# Groups that are time slots or channel collections, not universes
NOT_A_UNIVERSE = re.compile(r"block|slot|gekij|asadora|taiga|noitamina|drama 10|"
                            r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday).*drama", re.I)
BIG = 25  # a larger universe is probably a mix: needs review


def ask(query):
    """Runs a query, switching service when one is busy. Gives up after about 8 minutes of refusals."""
    for attempt in range(12):
        time.sleep(3)  # both services refuse bursts
        url = SERVICES[attempt % 2] + "?" + urllib.parse.urlencode({"query": PREFIX + query, "format": "json"})
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/sparql-results+json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)["results"]["bindings"]
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as e:
            print(f"  {SERVICES[attempt % 2].split('/')[2]}: {e}", flush=True)
            if attempt % 2:
                time.sleep(75)
    sys.exit("Wikidata is not answering: data/wikidata.json is unchanged.")


def sparql(query):
    return [{k: v["value"].rsplit("/", 1)[-1] for k, v in row.items()} for row in ask(query)]


def properties(labels):
    """Property IDs, looked up by their exact names in one call (nothing is guessed)."""
    values = " ".join(f'"{l}"@en' for l in labels)
    rows = ask(f"SELECT ?p ?l WHERE {{ VALUES ?l {{ {values} }} ?p <http://wikiba.se/ontology#directClaim> ?claim ; "
               "<http://www.w3.org/2000/01/rdf-schema#label> ?l }")
    found = {r["l"]["value"]: r["p"]["value"].rsplit("/", 1)[-1] for r in rows}
    missing = set(labels) - set(found)
    if missing:
        sys.exit(f"Wikidata properties not found: {missing}")
    return found


def names(qids):
    """English names (else French), asked in batches."""
    found, qids = {}, sorted(q for q in qids if re.fullmatch(r"Q\d+", q))
    for i in range(0, len(qids), 300):
        values = " ".join("wd:" + q for q in qids[i:i + 300])
        for row in ask(f"SELECT ?q ?l WHERE {{ VALUES ?q {{ {values} }} ?q "
                       "<http://www.w3.org/2000/01/rdf-schema#label> ?l. "
                       'FILTER(LANG(?l) = "en" || LANG(?l) = "fr") }'):
            q = row["q"]["value"].rsplit("/", 1)[-1]
            if row["l"].get("xml:lang") == "en" or q not in found:
                found[q] = row["l"]["value"]
    return {q: found.get(q, q) for q in qids}


def bad_groups(group_rows, p31):
    """Groups to drop because of their Wikidata name or type, or because they have no name."""
    groups = sorted({r["group"] for r in group_rows})
    classes = []
    for i in range(0, len(groups), 200):
        values = " ".join("wd:" + g for g in groups[i:i + 200] if re.fullmatch(r"Q\d+", g))
        classes += sparql(f"SELECT ?group ?class WHERE {{ VALUES ?group {{ {values} }} ?group wdt:{p31} ?class. }}")
    label = names(set(groups) | {r["class"] for r in classes})
    bad = {g for g in groups if label.get(g, g) == g or NOT_A_UNIVERSE.search(label.get(g, g))}
    bad |= {r["group"] for r in classes if NOT_A_UNIVERSE.search(label.get(r["class"], ""))}
    return bad


def build(group_rows, link_rows):
    """Joins shows that share a group or a direct link (union-find)."""
    parent, show_id, groups = {}, {}, {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a, b):
        parent[find(a)] = find(b)

    for r in group_rows:
        show_id[r["show"]] = r["tvm"]
        join(r["show"], "g:" + r["group"])
        groups.setdefault(r["group"], set()).add(r["show"])
    for r in link_rows:
        show_id[r["a"]], show_id[r["b"]] = r["x"], r["y"]
        join(r["a"], r["b"])

    parts = {}
    for show in show_id:
        parts.setdefault(find(show), set()).add(show)
    result = []
    for shows in parts.values():
        if len(shows) < 2:
            continue
        shared = [(len(m & shows), g) for g, m in groups.items() if m & shows]
        result.append({"group": max(shared)[1] if shared else None, "shows": sorted(shows)})
    return sorted(result, key=lambda u: -len(u["shows"])), show_id


def main():
    print("1/4 Wikidata properties…")
    ids = properties(["TV Maze series ID", "instance of", *GROUPS, *LINKS])
    tvm = ids["TV Maze series ID"]
    group_p = " ".join("wdt:" + ids[l] for l in GROUPS)
    link_p = " ".join("wdt:" + ids[l] for l in LINKS)
    print("2/4 Franchises and universes…")
    group_rows = sparql(f"SELECT DISTINCT ?show ?tvm ?group WHERE {{ VALUES ?rel {{ {group_p} }} "
                        f"?show wdt:{tvm} ?tvm; ?rel ?group. }}")
    print("3/4 Direct links between shows…")
    link_rows = sparql(f"SELECT DISTINCT ?a ?x ?b ?y WHERE {{ VALUES ?rel {{ {link_p} }} "
                       f"?a wdt:{tvm} ?x; ?rel ?b. ?b wdt:{tvm} ?y. }}")
    bad = bad_groups(group_rows, ids["instance of"])
    group_rows = [r for r in group_rows if r["group"] not in bad]
    universes, show_id = build(group_rows, link_rows)
    print("4/4 Names…")
    wanted = {s for u in universes for s in u["shows"]} | {u["group"] for u in universes if u["group"]}
    label = names(wanted)

    def tv_id(show):
        value = show_id[show]
        return int(value) if value.isdigit() else None

    out = [{"name": label.get(u["group"] or u["shows"][0]), "review": len(u["shows"]) > BIG,
            "shows": [{"tvmazeId": tv_id(s), "title": label.get(s), "wikidata": s} for s in u["shows"]]}
           for u in universes]
    here = Path(__file__).resolve().parent.parent / "data"
    (here / "wikidata.json").write_text(
        json.dumps({"source": "Wikidata (CC0)", "universes": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} universes found")


if __name__ == "__main__":
    main()
