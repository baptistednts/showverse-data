#!/usr/bin/env python3
"""Cherche les séries qui pourraient compléter un univers ou en former un nouveau.

Usage : python3 tools/discover.py [--index index.json]
Parcourt tout le catalogue TVmaze (environ 4 minutes) et écrit candidates.json, les plus populaires d'abord.
Ce sont des pistes, pas des réponses : chacune doit être vérifiée avant d'entrer dans univers.json.
Une série notée dans data/reviewed.json n'est plus proposée (sauf « later », après 90 jours).
"""
import argparse, datetime, json, re, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FICTION = {"Scripted", "Animation"}
LINK = re.compile(r"spin-?\s?off|sequel|prequel|same universe|shared universe|companion series|"
                  r"follow-?up (series )?to|continuation of|revival of|set in the \S+( \S+)? universe", re.I)
FIELDS = ("id", "name", "type", "language", "premiered", "weight", "summary")


def page(number):
    """Une page du catalogue, None après la dernière."""
    for attempt in range(8):
        try:
            with urllib.request.urlopen(f"https://api.tvmaze.com/shows?page={number}", timeout=30) as r:
                time.sleep(1.2)  # quatre à la fois : sous 20 appels par 10 secondes
                return [{k: s.get(k) for k in FIELDS} for s in json.load(r)]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(3 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(3 * (attempt + 1))
    sys.exit(f"TVmaze ne répond pas (page {number}) : rien n'est écrit.")


def catalogue():
    shows, start = [], 0
    with ThreadPoolExecutor(4) as pool:
        while True:
            pages = list(pool.map(page, range(start, start + 20)))
            shows += [s for p in pages if p for s in p]
            # Deux pages absentes de suite : la fin. Une seule peut être un trou.
            if pages[-1] is None and pages[-2] is None:
                return shows
            start += 20


def closed(reviewed, today):
    """Les séries déjà jugées, à ne plus proposer."""
    limit = (today - datetime.timedelta(days=90)).isoformat()
    return {int(i) for i, r in reviewed.items() if r["decision"] != "later" or r["on"] > limit}


def find(shows, universes, groups, done):
    by_id = {s["id"]: s for s in shows}
    ours = {s["tvmazeId"]: u["id"] for u in universes for s in u["shows"] if s.get("tvmazeId")}
    fiction = [s for s in shows if s["type"] in FICTION]
    # Une même série mère peut avoir des homonymes : on garde la plus connue.
    titles = {}
    for s in sorted(fiction, key=lambda s: s["weight"] or 0):
        titles[s["name"].lower()] = s["id"]
    found = {}

    def add(show_id, reason, related):
        s = by_id.get(show_id)
        if not s or s["type"] not in FICTION or show_id in ours or show_id in done:
            return
        c = found.setdefault(show_id, {k: s[k] for k in FIELDS} | {"reasons": [], "related": [], "universes": []})
        if reason not in c["reasons"]:
            c["reasons"].append(reason)
        for r in related:
            if r != show_id and r in by_id and r not in c["related"]:
                c["related"].append(r)
            if r in ours and ours[r] not in c["universes"]:
                c["universes"].append(ours[r])

    for s in fiction:
        text = re.sub(r"<.*?>", "", s["summary"] or "")
        if LINK.search(text):
            names = re.findall(r"<(?:b|i|em|strong)>(.*?)</", s["summary"])
            add(s["id"], "résumé", [titles[n.lower()] for n in names if n.lower() in titles])
        head = re.split(r":| - | – ", s["name"])[0].strip().lower()
        if head != s["name"].lower() and len(head) > 3 and head in titles:
            add(s["id"], "titre", [titles[head]])
    for g in groups:
        ids = [s["tvmazeId"] for s in g["shows"] if s.get("tvmazeId")]
        if len(ids) <= 40:  # au-delà, un groupe Wikidata mélange tout
            for i in ids:
                add(i, f"Wikidata : {g['name']}", ids)

    result = list(found.values())
    for c in result:
        c["related"] = [{"tvmazeId": i, "title": by_id[i]["name"], "premiered": by_id[i]["premiered"]} for i in c["related"][:8]]
    # D'abord ce qui complète un univers existant, puis le plus populaire.
    result.sort(key=lambda c: (not c["universes"], -(c["weight"] or 0), c["id"]))
    gone = [{"universe": u, "tvmazeId": i} for i, u in ours.items() if i not in by_id]
    return result, gone


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--index", help="catalogue déjà téléchargé, pour les essais")
    args = args.parse_args()
    read = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
    universes = read(ROOT / "v1/univers.json")["universes"]
    reviewed = read(ROOT / "data/reviewed.json")
    groups = read(ROOT / "data/wikidata.json")["universes"]
    shows = read(args.index) if args.index else catalogue()
    if len(shows) < 50_000:
        sys.exit(f"Catalogue incomplet ({len(shows)} séries) : rien n'est écrit.")
    result, gone = find(shows, universes, groups, closed(reviewed, datetime.date.today()))
    (ROOT / "candidates.json").write_text(json.dumps({"gone": gone, "candidates": result},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(shows)} séries lues, {len(result)} pistes, dont {sum(bool(c['universes']) for c in result)} "
          f"pour des univers existants. {len(gone)} de nos séries ont disparu de TVmaze.")


if __name__ == "__main__":
    main()
