#!/usr/bin/env python3
"""Cherche dans Wikidata des univers de séries, reliés par leurs identifiants TVmaze.

Usage : python3 wikidata_univers.py v1/univers.json
Écrit deux fichiers dans data/ : wikidata.json et rapport-wikidata.md (non publié).
Ne modifie jamais univers.json.
"""
import json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

API = "https://www.wikidata.org/w/api.php"
# QLever (université de Fribourg) : copie publique des données Wikidata, pour les requêtes
SPARQL = "https://qlever.dev/api/wikidata"
PREFIX = ("PREFIX wd: <http://www.wikidata.org/entity/> "
          "PREFIX wdt: <http://www.wikidata.org/prop/direct/> ")
AGENT = "ShowverseUniverseTest/0.1 (personal iOS app prototype; python-urllib)"
GROUPS = ["media franchise", "takes place in fictional universe", "part of the series"]
LINKS = ["has spin-off"]  # "follows" reliait des séries qui se suivent juste dans une case horaire
# Groupes qui sont des cases horaires ou des collections de chaîne, pas des univers
NOT_A_UNIVERSE = re.compile(r"block|slot|gekij|asadora|taiga|noitamina|drama 10|"
                            r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday).*drama", re.I)
BIG = 25  # au-delà, un univers est sans doute un mélange : à relire


def get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": AGENT, "Accept": "application/sparql-results+json, application/json"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.load(r)
            if "error" not in data:
                return data
            # L'API répond parfois 200 avec un message d'erreur (limite d'appels, maintenance)
            print(f"  nouvel essai dans 65 s ({data['error'].get('code')})", flush=True)
            time.sleep(65)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            wait = 10 * (attempt + 1)
            if getattr(e, "code", None) == 429:  # trop d'appels : on attend au moins 1 minute
                after = e.headers.get("Retry-After", "")
                wait = max(int(after) if after.isdigit() else 0, 65)
            print(f"  nouvel essai dans {wait} s ({e})", flush=True)
            time.sleep(wait)
    sys.exit("Le service ne répond pas. Réessaie dans quelques minutes.")


def prop(label):
    """Identifiant d'une propriété, retrouvé par son nom exact (rien n'est deviné)."""
    found = get(API, {"action": "wbsearchentities", "type": "property", "language": "en",
                      "search": label, "limit": 20, "format": "json"})["search"]
    for p in found:
        if p.get("label", "").lower() == label.lower():
            return p["id"]
    sys.exit(f"Propriété Wikidata introuvable : « {label} »")


def sparql(query):
    rows = get(SPARQL, {"query": PREFIX + query})["results"]["bindings"]
    return [{k: v["value"].rsplit("/", 1)[-1] for k, v in row.items()} for row in rows]


def names(qids):
    """Noms anglais (à défaut français), demandés à QLever par paquets."""
    found, qids = {}, sorted(qids)
    for i in range(0, len(qids), 100):
        values = " ".join("<http://www.wikidata.org/entity/" + q + ">" for q in qids[i:i + 100])
        query = (f"SELECT ?q ?l WHERE {{ VALUES ?q {{ {values} }} ?q "
                 "<http://www.w3.org/2000/01/rdf-schema#label> ?l. "
                 'FILTER(LANG(?l) = "en" || LANG(?l) = "fr") }')
        for row in get(SPARQL, {"query": query})["results"]["bindings"]:
            q = row["q"]["value"].rsplit("/", 1)[-1]
            if row["l"].get("xml:lang") == "en" or q not in found:
                found[q] = row["l"]["value"]
        time.sleep(1)
    return {q: found.get(q, q) for q in qids}


def bad_groups(group_rows):
    """Groupes à écarter, d'après leur nom ou leur type dans Wikidata, ou sans nom."""
    groups = sorted({r["group"] for r in group_rows})
    p31, classes = prop("instance of"), []
    for i in range(0, len(groups), 200):
        values = " ".join("wd:" + g for g in groups[i:i + 200] if re.fullmatch(r"Q\d+", g))
        classes += sparql(f"SELECT ?group ?class WHERE {{ VALUES ?group {{ {values} }} ?group wdt:{p31} ?class. }}")
        time.sleep(1)
    label = names(set(groups) | {r["class"] for r in classes})
    bad = {g for g in groups if label.get(g, g) == g or NOT_A_UNIVERSE.search(label.get(g, g))}
    bad |= {r["group"] for r in classes if NOT_A_UNIVERSE.search(label.get(r["class"], ""))}
    return bad, sorted(label.get(g, g) for g in bad)


def build(group_rows, link_rows):
    """Réunit les séries qui partagent un groupe ou un lien direct (union-find)."""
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


def compare(ours, found_ids):
    """Pour chacun de nos univers, part des séries que Wikidata regroupe ensemble."""
    rows = []
    for u in ours:
        mine = {int(s["tvmazeId"]) for s in u["shows"]
                if s.get("type", "show") == "show" and s.get("tvmazeId")}
        if len(mine) < 2:
            continue
        best = max((len(mine & ids) for ids in found_ids), default=0)
        name = u["name"]
        rows.append((name.get("fr") or name.get("en") if isinstance(name, dict) else name, best if best >= 2 else 0, len(mine)))
    return rows


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage : python3 wikidata_univers.py v1/univers.json")
    ours = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["universes"]

    print("1/4 Propriétés Wikidata…")
    tvm = prop("TV Maze series ID")
    group_p = " ".join("wdt:" + prop(l) for l in GROUPS)
    link_p = " ".join("wdt:" + prop(l) for l in LINKS)
    print("2/4 Franchises et univers…")
    group_rows = sparql(f"SELECT DISTINCT ?show ?tvm ?group WHERE {{ VALUES ?rel {{ {group_p} }} "
                        f"?show wdt:{tvm} ?tvm; ?rel ?group. }}")
    print("3/4 Liens directs entre séries…")
    link_rows = sparql(f"SELECT DISTINCT ?a ?x ?b ?y WHERE {{ VALUES ?rel {{ {link_p} }} "
                       f"?a wdt:{tvm} ?x; ?rel ?b. ?b wdt:{tvm} ?y. }}")
    bad, bad_names = bad_groups(group_rows)
    group_rows = [r for r in group_rows if r["group"] not in bad]
    universes, show_id = build(group_rows, link_rows)
    print("4/4 Noms…")
    wanted = {s for u in universes for s in u["shows"]} | {u["group"] for u in universes if u["group"]}
    label = names(wanted)

    def tv_id(show):
        value = show_id[show]
        return int(value) if value.isdigit() else None

    out = [{"name": label.get(u["group"] or u["shows"][0]), "review": len(u["shows"]) > BIG,
            "shows": [{"tvmazeId": tv_id(s), "title": label.get(s), "wikidata": s} for s in u["shows"]]}
           for u in universes]
    rows = compare(ours, [{s["tvmazeId"] for s in u["shows"]} for u in out])
    full = sum(1 for _, n, t in rows if n == t)
    part = sum(1 for _, n, t in rows if 0 < n < t)

    here = Path(__file__).resolve().parent.parent / "data"
    (here / "wikidata.json").write_text(
        json.dumps({"source": "Wikidata (CC0)", "universes": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    report = ["# Test Wikidata", "",
              f"- Univers trouvés (au moins 2 séries) : **{len(out)}**, dont {sum(u['review'] for u in out)} à relire (très gros)",
              f"- Séries concernées : **{sum(len(u['shows']) for u in out)}**",
              f"- Sur nos {len(rows)} univers à plusieurs séries : {full} complets, {part} partiels, {len(rows) - full - part} absents",
              "", "## Nos univers", ""]
    report += [f"- {name} : {n}/{total}" for name, n, total in sorted(rows, key=lambda r: r[1] / r[2])]
    report += ["", "## Les 40 plus gros univers trouvés", ""]
    report += [f"- {u['name']} ({len(u['shows'])}) : " + ", ".join(s["title"] or "?" for s in u["shows"][:8])
               for u in out[:40]]
    our_ids = {int(s["tvmazeId"]) for u in ours for s in u["shows"]
               if s.get("type", "show") == "show" and s.get("tvmazeId")}
    new = [u for u in out if not our_ids & {s["tvmazeId"] for s in u["shows"]}]
    report += ["", f"## Univers nouveaux (aucune série en commun avec les nôtres) : {len(new)}", ""]
    report += [f"- {u['name']} ({len(u['shows'])}) : " + ", ".join(s["title"] or "?" for s in u["shows"][:6])
               for u in new[:60]]
    report += ["", f"## Groupes écartés : {len(bad_names)}", "", ", ".join(bad_names[:80])]
    (here / "rapport-wikidata.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report[:6]))


if __name__ == "__main__":
    main()
