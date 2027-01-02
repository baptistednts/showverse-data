#!/usr/bin/env python3
"""Gives each universe a `poster`, so that the app can show it before the universe is opened.

Usage: python3 tools/posters.py
Takes the TVmaze image of the first released series that has one. Universes that already have a poster are skipped.
"""
import json, sys, time, urllib.error, urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "v1" / "univers.json"


def image(show_id):
    """The show's image, None if it has none or no longer exists."""
    for attempt in range(6):
        try:
            with urllib.request.urlopen(f"https://api.tvmaze.com/shows/{show_id}", timeout=30) as r:
                time.sleep(0.4)  # TVmaze allows 20 calls per 10 seconds
                return (json.load(r).get("image") or {}).get("original")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
        time.sleep(4 * (attempt + 1))
    sys.exit(f"TVmaze is not answering (show {show_id}): nothing written.")


def main():
    text = FILE.read_text(encoding="utf-8")
    data = json.loads(text)
    missing = []
    for u in data["universes"]:
        if u.get("poster"):
            continue
        for s in sorted(u["shows"], key=lambda s: s["releaseOrder"]):
            if s.get("tvmazeId") and (url := image(s["tvmazeId"])):
                u["poster"] = url
                break
        else:
            missing.append(u["id"])
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2 if text.startswith('{\n  "') else 1) + "\n", encoding="utf-8")
    print(f"{len(data['universes']) - len(missing)} posters. Without any: {', '.join(missing) or 'none'}")


if __name__ == "__main__":
    main()
