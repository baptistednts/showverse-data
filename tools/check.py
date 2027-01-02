#!/usr/bin/env python3
"""Rejects a univers.json the app would misread, or that would make someone lose something.

Usage: python3 tools/check.py [old.json] [--max-new N] [--allow ID ...]
Without an argument, compares with the published version (origin/main). Exit code 1 = do not publish.
--max-new raises the limit on added universes, only for a catch-up Baptiste asked for.
--allow lists the shows and universes Baptiste asked to remove or move. Everything else stays where it is.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "v1" / "univers.json"
LANGUAGES = ("fr", "en", "es")
MAX_NEW = 30  # more than that is probably a mistake: publish in several batches


def published():
    """The online version, or None if there is none yet."""
    r = subprocess.run(["git", "show", "origin/main:v1/univers.json"], cwd=FILE.parent, capture_output=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def is_show(s):
    return s.get("type", "show") == "show"


def check_universe(u, errors):
    name = u.get("id") or "(no id)"
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", u.get("id") or ""):
        errors.append(f"{name}: id missing or malformed")
    if not u.get("name"):
        errors.append(f"{name}: name missing")
    for where, text in [("name", u.get("name")), ("description", u.get("description"))]:
        if isinstance(text, dict) and not text.get("fr"):
            errors.append(f"{name}: {where} has no French text")
    if not u.get("description"):
        errors.append(f"{name}: description missing")
    items = u.get("shows") or []
    for field in ("storyOrder", "releaseOrder"):
        orders = [s.get(field) for s in items]
        if not all(type(o) is int for o in orders) or sorted(orders) != list(range(1, len(items) + 1)):
            errors.append(f"{name}: {field} has a gap or a duplicate {orders}")
    for s in items:
        if not s.get("title"):
            errors.append(f"{name}: a title is missing")
        if s.get("type", "show") not in ("show", "movie"):
            errors.append(f"{name}: unknown type {s['type']!r}")
        # The app skips a show without an ID: tolerated in old universes, rejected in new ones.
        if is_show(s) and type(s.get("tvmazeId")) not in (int, type(None)):
            errors.append(f"{name}: {s.get('title')} has a malformed TVmaze ID")


def check_new(u, errors):
    """Rules for added universes: at least two series, three languages."""
    for s in u["shows"]:
        if is_show(s) and not s.get("tvmazeId"):
            errors.append(f"{u['id']}: {s.get('title')} has no TVmaze ID")
    if sum(map(is_show, u["shows"])) < 2:
        errors.append(f"{u['id']}: new universe with fewer than two series")
    if not isinstance(u["description"], dict) or any(not u["description"].get(l) for l in LANGUAGES):
        errors.append(f"{u['id']}: description needed in French, English and Spanish")


def check(new, old, max_new=MAX_NEW, allowed=()):
    errors = []
    universes = new.get("universes") or []
    for u in universes:
        check_universe(u, errors)
    ids = [u.get("id") for u in universes]
    shows = [s["tvmazeId"] for u in universes for s in u["shows"] if is_show(s) and s.get("tvmazeId")]
    errors += [f"{i}: duplicate universe id" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    errors += [f"show {i}: listed twice" for i in sorted({i for i in shows if shows.count(i) > 1}, key=str)]
    for f in new.get("franchises", []):
        errors += [f"franchise {f['id']}: unknown universe {m['universe']}" for m in f["members"] if m["universe"] not in ids]
    if type(new.get("revision")) is not int:
        errors.append("revision missing: the app would not know the list has changed")
    if errors or old is None:
        return errors

    before = {u["id"]: u for u in old["universes"]}
    added = [u for u in universes if u["id"] not in before]
    for u in added:
        check_new(u, errors)
    if len(added) > max_new:
        errors.append(f"{len(added)} universes added at once (maximum {max_new})")
    # Phones store followed universes and ticked episodes under these ids.
    errors += [f"{i}: universe removed, it would vanish for people who follow it"
               for i in before if i not in ids and i not in allowed]
    # Once in a universe, a show stays there for good, unless Baptiste says otherwise.
    home = {s["tvmazeId"]: u["id"] for u in universes for s in u["shows"] if is_show(s) and s.get("tvmazeId")}
    for u in old["universes"]:
        for s in u["shows"]:
            i = s.get("tvmazeId")
            if not is_show(s) or not i or str(i) in allowed or home.get(i) == u["id"]:
                continue
            errors.append(f"show {i}: moved from {u['id']} to {home[i]}" if i in home else f"show {i}: removed from {u['id']}")
    same = {k: v for k, v in new.items() if k != "revision"} == {k: v for k, v in old.items() if k != "revision"}
    if not same and new["revision"] <= old.get("revision", 0):
        errors.append(f"revision must be higher than {old.get('revision', 0)}")
    return errors


def main():
    args = argparse.ArgumentParser()
    args.add_argument("old", nargs="?")
    args.add_argument("--max-new", type=int, default=MAX_NEW)
    args.add_argument("--allow", nargs="+", default=[], metavar="ID")
    args = args.parse_args()
    new = json.loads(FILE.read_text(encoding="utf-8"))
    old = json.loads(Path(args.old).read_text(encoding="utf-8")) if args.old else published()
    errors = check(new, old, args.max_new, args.allow)
    if errors:
        print("\n".join(errors))
        sys.exit(f"{len(errors)} error(s): do not publish.")
    print(f"OK: revision {new['revision']}, {len(new['universes'])} universes.")


if __name__ == "__main__":
    main()
