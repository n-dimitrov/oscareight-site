#!/usr/bin/env python3
"""OscarEight CLI: Oscar movies (Big 8 categories, 1970 onward) with your watched status.

Stdlib only. Run `oscareight.py login` once to link this machine to your account.
"""

import argparse
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

DEFAULT_API = "https://oscareight-api-389635339946.europe-west3.run.app"
CONFIG_DIR = Path(os.environ.get("OSCAREIGHT_CONFIG_DIR", Path.home() / ".config" / "oscareight"))
CONFIG = CONFIG_DIR / "config.json"
PENDING = CONFIG_DIR / "pending.json"


def die(message: str, code: int = 1):
    print(message, file=sys.stderr)
    sys.exit(code)


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write_private(path: Path, data: dict):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)


def api_base() -> str:
    return (os.environ.get("OSCAREIGHT_API") or read_json(CONFIG).get("api") or DEFAULT_API).rstrip("/")


def api_key() -> str:
    key = os.environ.get("OSCAREIGHT_KEY") or read_json(CONFIG).get("key")
    if not key:
        die("Not connected yet. Run: oscareight.py login", 2)
    return key


def request(method: str, path: str, body=None, key=None, params=None):
    """Return (status, parsed JSON)."""
    url = api_base() + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers = {"Accept": "application/json", "User-Agent": "oscareight-cli/1"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read() or b"{}")
        except ValueError:
            payload = {}
        return e.code, payload
    except urllib.error.URLError as e:
        die(f"Could not reach {api_base()}: {e.reason}")


def call(method: str, path: str, params=None):
    status, data = request(method, path, key=api_key(), params=params)
    if status == 401:
        die("This connection was revoked or is no longer valid. Run: oscareight.py login", 2)
    if status >= 400:
        detail = data.get("detail") if isinstance(data, dict) else data
        die(f"Error {status}: {detail}")
    return data


# ---- linking ----


def cmd_login(args):
    pending = read_json(PENDING) if args.resume else {}
    if args.resume and not pending:
        die("Nothing to resume. Run: oscareight.py login")
    if not pending:
        label = f"{args.label or 'AI agent'} on {socket.gethostname().split('.')[0]}"
        scopes = ["read", "write"] if args.write else ["read"]
        status, data = request("POST", "/cli/device", {"label": label, "scopes": scopes})
        if status != 200:
            die(f"Could not start linking ({status}): {data}")
        pending = {"device_code": data["device_code"], "user_code": data["user_code"], "verify_url": data["verify_url"], "api": api_base()}
        write_private(PENDING, pending)
        print(f"To connect this agent, open the link and check it shows code {data['user_code']}:")
        print(f"  {data['verify_url']}")
        if not args.no_open:
            webbrowser.open(data["verify_url"])
    else:
        print(f"Waiting for you to approve code {pending['user_code']} at {pending['verify_url']}")
    sys.stdout.flush()

    deadline = time.time() + args.timeout
    while True:
        status, data = request("POST", "/cli/device/token", {"device_code": pending["device_code"]})
        if status == 200:
            write_private(CONFIG, {"api": pending["api"], "key": data["key"], "email": data.get("email"), "scopes": data.get("scopes")})
            PENDING.unlink(missing_ok=True)
            access = "can view and mark watched" if "write" in (data.get("scopes") or []) else "view only"
            print(f"Connected to {data.get('email')} ({access}).")
            return
        if status == 403:
            PENDING.unlink(missing_ok=True)
            die("You denied this request. Nothing was connected.")
        if status == 410:
            PENDING.unlink(missing_ok=True)
            die("That code expired after 10 minutes. Run: oscareight.py login")
        if status != 428:
            die(f"Unexpected response {status}: {data}")
        if time.time() >= deadline:
            die("Not approved yet. Approve in the browser, then run: oscareight.py login --resume", 3)
        time.sleep(3)


def cmd_logout(_args):
    CONFIG.unlink(missing_ok=True)
    PENDING.unlink(missing_ok=True)
    print("Disconnected this machine. The key still exists until you disconnect it on oscareight.app under Connected apps.")


# ---- output ----


def short(category: str) -> str:
    return category.removeprefix("Best ")


def movie_line(m: dict) -> str:
    wins = [short(n["category"]) for n in m["nominations"] if n["won"]]
    noms = [short(n["category"]) for n in m["nominations"] if not n["won"]]
    parts = []
    if wins:
        parts.append("WON " + ", ".join(wins))
    if noms:
        parts.append("nom " + ", ".join(noms))
    runtime = f"{m['runtime']}m" if m.get("runtime") else "-"
    rating = f"{m['rating']:.1f}" if m.get("rating") else "-"
    mark = "[x]" if m["watched"] else "[ ]"
    return f"{mark} {m['id']}  {m['title']}  | {runtime} | {rating} | {'; '.join(parts)}"


def emit(args, data, text):
    if args.json:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        print(text)


def cmd_me(args):
    d = call("GET", "/v1/me")
    access = "read and write" if "write" in d["scopes"] else "read-only"
    emit(args, d, f"{d['email']} ({access})\n{d['movies_watched']} of {d['movies_total']} movies watched\n"
                  f"Oscar years {d['years']['from']}-{d['years']['to']}\nCategories: {', '.join(d['categories'])}")


def cmd_movies(args):
    watched = getattr(args, "watched_filter", None)
    d = call("GET", "/v1/movies", {
        "year": args.year, "year_from": args.year_from, "year_to": args.year_to,
        "category": args.category, "winners_only": "true" if args.winners else None,
        "watched": watched, "q": args.q, "full": "true" if args.full else None,
        "limit": args.limit,
    })
    lines = [f"{d['total']} movies: {d['watched']} watched, {d['unwatched']} unwatched"
             + (f" (showing {len(d['movies'])})" if len(d["movies"]) < d["total"] else ""),
             "[x]=watched  id  title | runtime | TMDb rating | Oscar results"]
    year = None
    for m in d["movies"]:
        if m["oscar_year"] != year:
            year = m["oscar_year"]
            lines.append(f"\n{year}")
        lines.append(movie_line(m))
        if args.full and m.get("overview"):
            lines.append(f"      {m['overview']}")
    emit(args, d, "\n".join(lines))


def cmd_year(args):
    d = call("GET", f"/v1/years/{args.year}")
    lines = [f"Oscars {d['year']}: {d['movies_watched']} of {d['movies_total']} movies watched"]

    def row(e, tag):
        mark = "[x]" if e["watched"] else "[ ]"
        return f"  {mark} {tag} {e['title']} ({', '.join(e['names'])})  {e['id']}"

    for c in d["categories"]:
        lines.append(f"\n{c['category']}")
        if c["winner"]:
            lines.append(row(c["winner"], "WINNER "))
        lines += [row(n, "nominee") for n in c["nominees"]]
    emit(args, d, "\n".join(lines))


def cmd_movie(args):
    d = call("GET", f"/v1/movies/{urllib.parse.quote(args.id)}")
    emit(args, d, movie_line(d) + (f"\n{d['overview']}" if d.get("overview") else "")
         + "".join(f"\n  {'WON' if n['won'] else 'nom'} {n['category']}: {', '.join(n['names'])}" for n in d["nominations"]))


def cmd_stats(args):
    d = call("GET", "/v1/stats")
    lines = [f"Watched {d['watched']} of {d['total']} movies; {d['winners_watched']} of {d['winners_total']} winners",
             "year  watched/total  winners"]
    lines += [f"{r['year']}  {r['watched']:>2}/{r['total']:<2}  {r['winners_watched']}/{r['winners_total']}" for r in d["years"]]
    emit(args, d, "\n".join(lines))


def cmd_mark(args):
    method = "PUT" if args.cmd == "watch" else "DELETE"
    results = [call(method, f"/v1/watched/{urllib.parse.quote(i)}") for i in args.ids]
    emit(args, results, "\n".join(movie_line(m) for m in results))


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="raw JSON instead of text")

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("login", help="link this machine to your OscarEight account")
    s.add_argument("--write", action="store_true", help="also allow marking movies watched/unwatched")
    s.add_argument("--label", help="agent name shown on the approve screen, e.g. \"Claude Code\"")
    s.add_argument("--no-open", action="store_true", help="do not open the browser")
    s.add_argument("--resume", action="store_true", help="keep waiting for a login started earlier")
    s.add_argument("--timeout", type=int, default=100, help="seconds to wait for approval (default 100)")
    s.set_defaults(func=cmd_login)

    sub.add_parser("logout", help="forget the key on this machine").set_defaults(func=cmd_logout)
    sub.add_parser("me", parents=[common], help="linked account and totals").set_defaults(func=cmd_me)

    def movie_filters(s, watched_filter=None):
        s.add_argument("--year", type=int, help="Oscar year (the film year, e.g. 2024)")
        s.add_argument("--from", dest="year_from", type=int)
        s.add_argument("--to", dest="year_to", type=int)
        s.add_argument("--category", help="picture, director, actor, actress, 'supporting actor', 'supporting actress', 'original screenplay', 'adapted screenplay'")
        s.add_argument("--winners", action="store_true", help="only movies that won (in --category if given)")
        s.add_argument("-q", help="search title and nominee names")
        s.add_argument("--full", action="store_true", help="include overviews")
        s.add_argument("--limit", type=int, default=1000)
        if watched_filter is None:
            g = s.add_mutually_exclusive_group()
            g.add_argument("--watched", dest="watched_filter", action="store_const", const="true")
            g.add_argument("--unwatched", dest="watched_filter", action="store_const", const="false")
            s.set_defaults(func=cmd_movies)
        else:
            s.set_defaults(func=cmd_movies, watched_filter=watched_filter)

    movie_filters(sub.add_parser("movies", parents=[common], help="list movies, each with its watched flag"))
    movie_filters(sub.add_parser("watched", parents=[common], help="movies you have watched"), "true")
    movie_filters(sub.add_parser("unwatched", parents=[common], help="movies you have not watched"), "false")

    s = sub.add_parser("year", parents=[common], help="winner and nominees per category for one year")
    s.add_argument("year", type=int)
    s.set_defaults(func=cmd_year)

    s = sub.add_parser("movie", parents=[common], help="one movie in detail")
    s.add_argument("id")
    s.set_defaults(func=cmd_movie)

    sub.add_parser("stats", parents=[common], help="watched progress per year").set_defaults(func=cmd_stats)

    for name, text in (("watch", "mark movies as watched"), ("unwatch", "mark movies as not watched")):
        s = sub.add_parser(name, parents=[common], help=text + " (needs a key linked with --write)")
        s.add_argument("ids", nargs="+")
        s.set_defaults(func=cmd_mark)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
