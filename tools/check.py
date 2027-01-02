#!/usr/bin/env python3
"""Refuse un univers.json que l'app lirait mal, ou qui ferait perdre quelque chose à quelqu'un.

Usage : python3 tools/check.py [ancien.json]
Sans argument, compare avec la version publiée (origin/main). Code de sortie 1 = ne pas publier.
"""
import json, re, subprocess, sys
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "v1" / "univers.json"
LANGUAGES = ("fr", "en", "es")
MAX_NEW = 30  # au-delà, c'est sans doute une erreur : à publier en plusieurs fois


def published():
    """La version en ligne, ou None si elle n'existe pas encore."""
    r = subprocess.run(["git", "show", "origin/main:v1/univers.json"], cwd=FILE.parent, capture_output=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def is_show(s):
    return s.get("type", "show") == "show"


def check_universe(u, errors):
    name = u.get("id") or "(sans id)"
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", u.get("id") or ""):
        errors.append(f"{name} : identifiant absent ou mal écrit")
    if not u.get("name"):
        errors.append(f"{name} : nom manquant")
    for where, text in [("nom", u.get("name")), ("description", u.get("description"))]:
        if isinstance(text, dict) and not text.get("fr"):
            errors.append(f"{name} : {where} sans français")
    if not u.get("description"):
        errors.append(f"{name} : description manquante")
    items = u.get("shows") or []
    for field in ("storyOrder", "releaseOrder"):
        orders = [s.get(field) for s in items]
        if not all(type(o) is int for o in orders) or sorted(orders) != list(range(1, len(items) + 1)):
            errors.append(f"{name} : {field} avec un trou ou un doublon {orders}")
    for s in items:
        if not s.get("title"):
            errors.append(f"{name} : un titre manque")
        if s.get("type", "show") not in ("show", "movie"):
            errors.append(f"{name} : type inconnu {s['type']!r}")
        # L'app ignore une série sans identifiant : toléré pour les anciens univers, refusé pour les nouveaux.
        if is_show(s) and type(s.get("tvmazeId")) not in (int, type(None)):
            errors.append(f"{name} : {s.get('title')} a un identifiant TVmaze mal écrit")


def check_new(u, errors):
    """Règles des univers ajoutés : deux séries au moins, trois langues."""
    for s in u["shows"]:
        if is_show(s) and not s.get("tvmazeId"):
            errors.append(f"{u['id']} : {s.get('title')} sans identifiant TVmaze")
    if sum(map(is_show, u["shows"])) < 2:
        errors.append(f"{u['id']} : nouvel univers avec moins de deux séries")
    if not isinstance(u["description"], dict) or any(not u["description"].get(l) for l in LANGUAGES):
        errors.append(f"{u['id']} : description à écrire en français, anglais et espagnol")


def check(new, old, max_new=MAX_NEW):
    errors = []
    universes = new.get("universes") or []
    for u in universes:
        check_universe(u, errors)
    ids = [u.get("id") for u in universes]
    shows = [s["tvmazeId"] for u in universes for s in u["shows"] if is_show(s) and s.get("tvmazeId")]
    errors += [f"{i} : identifiant d'univers en double" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    errors += [f"série {i} : présente deux fois" for i in sorted({i for i in shows if shows.count(i) > 1}, key=str)]
    for f in new.get("franchises", []):
        errors += [f"franchise {f['id']} : univers inconnu {m['universe']}" for m in f["members"] if m["universe"] not in ids]
    if type(new.get("revision")) is not int:
        errors.append("revision manquante : l'app ne saurait pas que la liste a changé")
    if errors or old is None:
        return errors

    before = {u["id"]: u for u in old["universes"]}
    added = [u for u in universes if u["id"] not in before]
    for u in added:
        check_new(u, errors)
    if len(added) > max_new:
        errors.append(f"{len(added)} univers ajoutés d'un coup (maximum {max_new})")
    # Les univers suivis et les épisodes cochés sont enregistrés avec ces identifiants sur les iPhone.
    errors += [f"{i} : univers supprimé, il disparaîtrait chez ceux qui le suivent" for i in before if i not in ids]
    old_shows = {s["tvmazeId"] for u in old["universes"] for s in u["shows"] if is_show(s) and s.get("tvmazeId")}
    errors += [f"série {i} : supprimée" for i in sorted(old_shows - set(shows))]
    same = {k: v for k, v in new.items() if k != "revision"} == {k: v for k, v in old.items() if k != "revision"}
    if not same and new["revision"] <= old.get("revision", 0):
        errors.append(f"revision doit dépasser {old.get('revision', 0)}")
    return errors


def main():
    new = json.loads(FILE.read_text(encoding="utf-8"))
    old = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else published()
    # Avant la première publication numérotée, l'ajout des 164 univers est voulu.
    first = old is not None and "revision" not in old
    errors = check(new, old, max_new=10**6 if first else MAX_NEW)
    if errors:
        print("\n".join(errors))
        sys.exit(f"{len(errors)} erreur(s) : ne pas publier.")
    print(f"Correct : révision {new['revision']}, {len(new['universes'])} univers.")


if __name__ == "__main__":
    main()
