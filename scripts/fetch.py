"""Pull this season's finished matches, availability and transfers from FotMob (+ goal kicks from ESPN).

Everything is cached in data/ so each daily run only fetches what's new.
"""
import json, os, re, sys, time, unicodedata, datetime as dt
import requests
from config import LEAGUES, INTL_SINCE

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "en-GB,en;q=0.9"}
S = requests.Session(); S.headers.update(UA)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
LOG = []
PROBLEMS = []   # anything here makes the run fail, so GitHub emails the owner


def log(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); LOG.append(s)


def get(url, tries=3, delay=0.6, as_json=False):
    for i in range(tries):
        try:
            r = S.get(url, timeout=40)
            time.sleep(delay)
            if r.status_code == 200:
                return r.json() if as_json else r.text
            log("HTTP", r.status_code, url)
        except Exception as e:
            log("ERR", url, e)
        time.sleep(3 * (i + 1))
    return None


PAGE_KEYS = ("general", "header", "content", "table", "fixtures", "fallback", "details", "overview", "matches")


def _walk_dicts(x, depth=0):
    if depth > 60: return
    if isinstance(x, dict):
        yield x
        for v in x.values(): yield from _walk_dicts(v, depth + 1)
    elif isinstance(x, list):
        for v in x: yield from _walk_dicts(v, depth + 1)


def _flight_objects(html):
    """Next.js App Router pages carry their data in self.__next_f.push([1,"..."]) chunks, not __NEXT_DATA__."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,\s*("(?:[^"\\]|\\.)*")\]\)', html, re.S)
    if not chunks: return []
    text = ""
    for c in chunks:
        try: text += json.loads(c)
        except Exception: pass
    objs, dec = [], json.JSONDecoder()
    for line in text.split("\n"):
        m = re.match(r'^[0-9a-zA-Z]+:(.*)$', line)
        body = m.group(1) if m else line
        for i, ch in enumerate(body[:2]):
            if ch in "[{":
                try: objs.append(dec.raw_decode(body[i:])[0]); break
                except Exception: pass
    return objs


def page_props(html, url=""):
    """Page data as a dict. Tries the old __NEXT_DATA__ blob, then the newer App Router flight data."""
    if not html:
        return None
    # FotMob changed the tag's attributes on 24 Nov 2026, so match the id loosely, in any attribute order
    m = re.search(r'<script\b[^>]*\bid=["\']?__NEXT_DATA__["\']?[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            nd = json.loads(m.group(1))
            root = (nd.get("props") or {}).get("pageProps") or nd
            if any(k in root for k in PAGE_KEYS): return root
            # data may now sit one level down (e.g. pageProps.data): take the dict holding most expected keys
            best = None
            for d in _walk_dicts(root):
                hits = sum(1 for k in PAGE_KEYS if k in d)
                if hits and (best is None or hits > best[0]): best = (hits, d)
            if best: return best[1]
            log("WARN __NEXT_DATA__ found but no known keys", url, "| pageProps keys", list(root)[:15] if isinstance(root, dict) else type(root))
        except Exception as e:
            log("WARN __NEXT_DATA__ unreadable", url, repr(e))
    objs = _flight_objects(html)
    if objs:
        best = None
        for d in _walk_dicts(objs):
            hits = sum(1 for k in PAGE_KEYS if k in d)
            if hits and (best is None or hits > best[0]): best = (hits, d)
        if best: return best[1]
    t = re.search(r"<title>(.*?)</title>", html, re.S)
    log("WARN page has no readable data", url, "| bytes", len(html), "| title", (t.group(1).strip()[:80] if t else None),
        "| next_data", "__NEXT_DATA__" in html, "| flight", "__next_f" in html)
    return None


def fm_page(path):
    """FotMob page data, falling back to FotMob's own JSON API when the HTML has nothing readable."""
    url = "https://www.fotmob.com" + path
    pp = page_props(get(url), url)
    if pp: return pp
    api = None
    m = re.match(r"^/leagues/(\d+)/", path)
    if m: api = f"https://www.fotmob.com/api/data/leagues?id={m.group(1)}&ccode3=GBR"
    m = re.match(r"^/matches?/(\d+)", path)
    if m: api = f"https://www.fotmob.com/api/data/matchDetails?matchId={m.group(1)}"
    m = re.match(r"^/teams/(\d+)/", path)
    if m: api = f"https://www.fotmob.com/api/data/teams?id={m.group(1)}&ccode3=GBR"
    if not api: return None
    j = get(api, tries=2, as_json=True)
    if isinstance(j, dict) and j:
        log("used FotMob API fallback", api)
        if m and path.startswith("/teams/"):
            return {"fallback": {f"team-{m.group(1)}": j}}
        return j
    return None


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    stop = {"fc", "afc", "cf", "sc", "ac", "cd", "sl", "sk", "jk", "fk", "as", "ss", "us", "ud", "rc", "rcd", "club",
            "de", "the", "and", "hove", "albion", "united", "utd", "city", "town", "calcio", "1", "04", "05", "1899", "1846", "1907"}
    return " ".join(w for w in s.split() if w not in stop) or s.strip()


def jload(p, default=None):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return default


def jsave(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f: json.dump(o, f, ensure_ascii=False, separators=(",", ":"))


# ---------------- FotMob league data ----------------

def find_tables(o):
    """Return the 'all' standings rows (list of team dicts) wherever they sit in the page."""
    out = []
    def walk(x):
        if isinstance(x, dict):
            if "all" in x and isinstance(x["all"], list) and x["all"] and isinstance(x["all"][0], dict) and "pts" in x["all"][0]:
                out.append(x["all"]); return
            for v in x.values(): walk(v)
        elif isinstance(x, list):
            for v in x: walk(v)
    walk(o)
    return out


def league_table(lg):
    pp = fm_page(f"/leagues/{lg['fm']}/overview/{lg['slug']}")
    rows = []
    tables = find_tables(pp.get("table")) if pp else []
    if pp and not tables: tables = find_tables(pp)
    for t in tables:
        rows.extend(t)
    seen, res = set(), []
    for r in rows:
        if r["id"] not in seen:
            seen.add(r["id"]); res.append({"id": int(r["id"]), "name": r["name"], "pos": r.get("idx"), "pts": r.get("pts"), "played": r.get("played")})
    return res


def league_fixtures(lg):
    pp = fm_page(f"/leagues/{lg['fm']}/fixtures/{lg['slug']}") or {}
    am = ((pp.get("fixtures") or {}).get("allMatches") or (pp.get("matches") or {}).get("allMatches"))
    if not am:
        for d in _walk_dicts(pp):
            if isinstance(d.get("allMatches"), list) and d["allMatches"]:
                am = d["allMatches"]; break
    return am or []


def scope_teams(lg, table):
    mode = lg["mode"]
    if mode == "all":
        return None
    if mode == "table":
        return {t["id"]: t["name"] for t in table}
    if mode == "top5":
        p = os.path.join(DATA, "locked_teams.json"); locked = jload(p, {})
        if lg["key"] not in locked:
            top = sorted(table, key=lambda t: t["pos"] or 99)[:5]
            locked[lg["key"]] = {"locked_on": dt.date.today().isoformat(), "teams": {str(t["id"]): t["name"] for t in top}}
            jsave(p, locked); log("LOCKED top5", lg["key"], [t["name"] for t in top])
        return {int(k): v for k, v in locked[lg["key"]]["teams"].items()}
    # explicit list of clubs
    res = {}
    for want in mode:
        w = norm(want)
        hit = [t for t in table if w in norm(t["name"]) or norm(t["name"]) in w]
        if hit: res[hit[0]["id"]] = hit[0]["name"]
        else: log("WARN club not found", lg["key"], want)
    return res


# ---------------- Match extraction ----------------

def num(v):
    if v is None: return None
    if isinstance(v, (int, float)): return v
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(v))
    return float(m.group(1)) if m else None


def extract_match(pp, lg_key):
    gen, hdr, c = pp["general"], pp["header"], pp["content"]
    teams = hdr["teams"]
    home, away = teams[0], teams[1]
    m = {"id": int(gen["matchId"]), "league": lg_key, "date": hdr["status"]["utcTime"][:10],
         "utc": hdr["status"]["utcTime"], "round": gen.get("leagueRoundName"),
         "home": {"id": int(home["id"]), "name": home["name"], "score": home.get("score")},
         "away": {"id": int(away["id"]), "name": away["name"], "score": away.get("score")}}
    # half-time score
    ev = (((c.get("matchFacts") or {}).get("events") or {}).get("events")) or []
    ht = [e for e in ev if e.get("type") == "Half" and e.get("halfStrShort") == "HT"]
    m["ht"] = [ht[0]["homeScore"], ht[0]["awayScore"]] if ht else None
    # team stats
    ts = {}
    try:
        for g in c["stats"]["Periods"]["All"]["stats"]:
            for s in g.get("stats", []):
                v = s.get("stats")
                if isinstance(v, list) and len(v) == 2 and s.get("title") and s["title"] not in ts:
                    a, b = num(v[0]), num(v[1])
                    if a is not None or b is not None: ts[s["title"]] = [a, b]
    except Exception as e:
        log("WARN no team stats", m["id"], e)
    m["team_stats"] = ts
    # cards per player
    cards = {}
    for e in ev:
        if e.get("type") == "Card":
            pid = (e.get("player") or {}).get("id") or e.get("playerId")
            if pid is None: continue
            k = cards.setdefault(int(pid), {"yc": 0, "rc": 0})
            card = (e.get("card") or "").lower()
            if card == "yellow": k["yc"] += 1
            elif card in ("red",): k["rc"] += 1
            elif "yellowred" in card or "second" in card: k["yc"] += 1; k["rc"] += 1
            else: k["yc"] += 1
    # starters
    starters = set()
    lu = c.get("lineup") or {}
    for side in ("homeTeam", "awayTeam"):
        for p in (lu.get(side) or {}).get("starters") or []:
            starters.add(int(p["id"]))
    # shots
    shots = {}
    for s in ((c.get("shotmap") or {}).get("shots") or []):
        if s.get("isOwnGoal"): continue
        pid = int(s["playerId"]); d = shots.setdefault(pid, {"sh": 0, "sot": 0, "hsot": 0, "osot": 0, "hsh": 0, "osh": 0})
        on = bool(s.get("isOnTarget")) and not s.get("isBlocked")
        head = s.get("shotType") == "Header"; outside = s.get("isFromInsideBox") is False
        d["sh"] += 1; d["sot"] += on; d["hsh"] += head; d["osh"] += outside
        d["hsot"] += on and head; d["osot"] += on and outside
    # players
    players = []
    for p in (c.get("playerStats") or {}).values():
        if not p.get("stats"): continue
        st = {}
        for g in p["stats"]:
            for title, v in (g.get("stats") or {}).items():
                st.setdefault(title, (v.get("stat") or {}).get("value"))
        mins = num(st.get("Minutes played")) or 0
        if mins <= 0: continue
        pid = int(p["id"]); sh = shots.get(pid, {}); cd = cards.get(pid, {})
        players.append({
            "id": pid, "name": p["name"], "team": int(p["teamId"]), "teamName": p.get("teamName"),
            "gk": bool(p.get("isGoalkeeper")), "start": pid in starters, "min": mins,
            "g": num(st.get("Goals")) or 0, "a": num(st.get("Assists")) or 0,
            "sh": sh.get("sh", 0), "sot": sh.get("sot", 0), "hsot": sh.get("hsot", 0), "osot": sh.get("osot", 0),
            "hsh": sh.get("hsh", 0), "osh": sh.get("osh", 0),
            "fc": num(st.get("Fouls committed")) or 0, "fw": num(st.get("Was fouled")) or 0,
            "tk": num(st.get("Tackles")) or 0, "sv": num(st.get("Saves")) or 0,
            "yc": cd.get("yc", 0), "rc": cd.get("rc", 0)})
    m["players"] = players
    return m


# ---------------- ESPN goal kicks ----------------
ESPN_SB = {}


def espn_day(slug, day):
    k = (slug, day)
    if k not in ESPN_SB:
        j = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={day.replace('-', '')}", as_json=True, delay=0.3)
        evs = []
        for e in (j or {}).get("events", []):
            comp = e["competitions"][0]; cs = comp["competitors"]
            h = [x for x in cs if x["homeAway"] == "home"][0]; a = [x for x in cs if x["homeAway"] == "away"][0]
            evs.append({"id": e["id"], "h": h["team"]["displayName"], "a": a["team"]["displayName"], "hid": h["id"], "aid": a["id"]})
        ESPN_SB[k] = evs
    return ESPN_SB[k]


def sim(a, b):
    A, B = set(norm(a).split()), set(norm(b).split())
    if not A or not B: return 0
    j = len(A & B) / len(A | B)
    na, nb = norm(a).replace(" ", ""), norm(b).replace(" ", "")
    if na and nb and (na in nb or nb in na): j = max(j, 0.8)
    return j


def espn_supplement(m, slug):
    d0 = dt.date.fromisoformat(m["date"])
    best = None
    for d in (d0, d0 - dt.timedelta(days=1), d0 + dt.timedelta(days=1)):
        for e in espn_day(slug, d.isoformat()):
            sc = sim(m["home"]["name"], e["h"]) + sim(m["away"]["name"], e["a"])
            if best is None or sc > best[0]: best = (sc, e)
        if best and best[0] >= 1.2: break
    if not best or best[0] < 0.9:
        return {"miss": 1}
    e = best[1]; res = {"espn_id": e["id"]}
    for side, tid in (("h", e["hid"]), ("a", e["aid"])):
        j = get(f"https://sports.core.api.espn.com/v2/sports/soccer/leagues/{slug}/events/{e['id']}/competitions/{e['id']}/competitors/{tid}/statistics", as_json=True, delay=0.2)
        vals = {}
        for cat in ((j or {}).get("splits") or {}).get("categories", []):
            for s in cat.get("stats", []):
                vals.setdefault(s["name"], s.get("value"))
        res[side] = {k: vals.get(k) for k in ("goalKicks", "totalThrows", "wonCorners", "foulsSuffered", "fkFoulLost")}
    return res


# ---------------- Availability ----------------

def team_slug(name):
    return re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()).strip("-")


SQUADS = {}   # team id -> player ids currently in the squad (to spot players who have left)


def squad_injuries(team_id, team_name):
    pp = fm_page(f"/teams/{team_id}/squad/{team_slug(team_name)}")
    out = {}
    if not pp: return out
    t = (pp.get("fallback") or {}).get(f"team-{team_id}") or {}
    groups = ((t.get("squad") or {}).get("squad")) or []
    for g in groups:
        for mbr in g.get("members", []):
            if mbr.get("id") is not None: SQUADS.setdefault(team_id, set()).add(int(mbr["id"]))
            if mbr.get("injured") or mbr.get("injury"):
                inj = mbr.get("injury") or {}
                out[int(mbr["id"])] = {"name": mbr.get("name"), "type": "injury", "ret": inj.get("expectedReturn")}
    return out


def next_match_unavailable(match_url):
    pp = fm_page(match_url)
    out, raw = {}, []
    if not pp: return out, raw
    lu = (pp.get("content") or {}).get("lineup") or {}
    for side in ("homeTeam", "awayTeam"):
        for u in (lu.get(side) or {}).get("unavailable") or []:
            raw.append(u)
            un = u.get("unavailability") or {}
            t = str(un.get("type", "") if isinstance(un, dict) else "").lower()
            typ = "suspension" if ("susp" in t or "card" in t) else ("injury" if "injur" in t else (t or "unavailable"))
            ret = un.get("expectedReturn") if isinstance(un, dict) else None
            out[int(u["id"])] = {"name": u.get("name"), "type": typ, "ret": ret}
    return out, raw


# ---------------- Main ----------------

def run_intl(lg, status):
    """All national-team competitions into one store (data/*/INTL). Competitions not started yet are skipped quietly."""
    t0 = time.time(); log("=====", lg["key"])
    mdir = os.path.join(DATA, "matches", lg["key"])
    table, upcoming, new, failed, seen_any = [], [], 0, 0, False
    for part in lg["parts"]:
        sub = dict(part, key=lg["key"], mode="all")
        fixtures = league_fixtures(sub)
        fixtures = [f for f in fixtures if ((f.get("status") or {}).get("utcTime") or "") >= INTL_SINCE]
        log("part", part["name"], "fixtures since", INTL_SINCE, len(fixtures))
        if not fixtures: continue
        seen_any = True
        try: table += league_table(sub)
        except Exception as e: log("WARN table", part["name"], repr(e))
        for f in fixtures:
            st = f.get("status") or {}
            if st.get("cancelled"): continue
            h, a = int(f["home"]["id"]), int(f["away"]["id"])
            if not st.get("finished"):
                upcoming.append({"id": int(f["id"]), "utc": st.get("utcTime"), "started": bool(st.get("started")), "comp": part["name"],
                                 "home": {"id": h, "name": f["home"]["name"]}, "away": {"id": a, "name": f["away"]["name"]}})
                continue
            p = os.path.join(mdir, f"{f['id']}.json")
            if os.path.exists(p): continue
            pp = fm_page(f"/match/{f['id']}")
            if not pp: log("WARN match page failed", f.get("pageUrl")); failed += 1; continue
            try:
                m = extract_match(pp, lg["key"])
            except Exception as e:
                log("WARN extract failed", f.get("pageUrl"), repr(e)); failed += 1; continue
            if m["id"] != int(f["id"]) or not m["players"]:
                log("WARN skipped", f["id"]); continue
            m["comp"] = part["name"]
            m["espn"] = espn_supplement(m, part["espn"])
            jsave(p, m); new += 1
    if not seen_any:
        # every competition came back empty: the source failed, so keep yesterday's tables/fixtures/availability
        PROBLEMS.append(f"{lg['key']}: no international competition returned any fixtures")
        log("KEEPING previous table/fixtures/availability for", lg["key"])
        status[lg["key"]] = {"new_matches": 0, "problem": True, "at": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"}
        jsave(os.path.join(DATA, "status.json"), status)
        return
    if failed >= 3 and failed >= 0.3 * (new + failed):
        PROBLEMS.append(f"{lg['key']}: {failed} of {new + failed} new match pages could not be read")
    # availability only for nations playing in the next 10 days (squad pages for 150+ nations would take too long)
    soon = dt.datetime.utcnow() + dt.timedelta(days=10)
    teams_needed, avail = set(), {}
    for f in sorted(upcoming, key=lambda x: x["utc"] or ""):
        try: ko = dt.datetime.fromisoformat(f["utc"].replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception: continue
        if ko > soon: break
        if f["home"]["id"] in teams_needed and f["away"]["id"] in teams_needed: continue
        u, _ = next_match_unavailable(f"/match/{f['id']}"); avail.update(u)
        teams_needed.update({f["home"]["id"], f["away"]["id"]})
    names = {t["id"]: t["name"] for t in table}
    for f in upcoming: names.setdefault(f["home"]["id"], f["home"]["name"]); names.setdefault(f["away"]["id"], f["away"]["name"])
    for tid in teams_needed:
        for pid, v in squad_injuries(tid, names.get(tid, str(tid))).items():
            avail.setdefault(pid, v)
    jsave(os.path.join(DATA, "availability", f"{lg['key']}.json"),
          {"updated": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z", "players": {str(k): v for k, v in avail.items()}, "squads": {}})
    seen, tab = set(), []
    for t in table:
        if t["id"] not in seen: seen.add(t["id"]); tab.append(t)
    jsave(os.path.join(DATA, "tables", f"{lg['key']}.json"), tab)
    jsave(os.path.join(DATA, "fixtures", f"{lg['key']}.json"), sorted(upcoming, key=lambda x: x["utc"] or ""))
    status[lg["key"]] = {"new_matches": new, "cached": len(os.listdir(mdir)) if os.path.isdir(mdir) else 0,
                         "run_seconds": round(time.time() - t0), "at": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"}
    log(lg["key"], status[lg["key"]])
    jsave(os.path.join(DATA, "status.json"), status)


def run(keys):
    status = jload(os.path.join(DATA, "status.json"), {})
    for lg in LEAGUES:
        if keys and lg["key"] not in keys: continue
        if lg.get("parts"):
            run_intl(lg, status); continue
        t0 = time.time(); log("=====", lg["key"])
        table = league_table(lg)
        if not table:
            log("WARN no table", lg["key"]); PROBLEMS.append(f"{lg['key']}: league table came back empty")
        scope = scope_teams(lg, table)
        fixtures = league_fixtures(lg)
        log("fixtures", len(fixtures), "table", len(table), "scope", None if scope is None else list(scope.values()))
        if not fixtures:
            PROBLEMS.append(f"{lg['key']}: fixture list came back empty")
        mdir = os.path.join(DATA, "matches", lg["key"])
        new = failed = 0
        for f in fixtures:
            st = f.get("status") or {}
            if not st.get("finished") or st.get("cancelled"): continue
            h, a = int(f["home"]["id"]), int(f["away"]["id"])
            if scope is not None and lg["mode"] == "table" and (h not in scope or a not in scope): continue
            p = os.path.join(mdir, f"{f['id']}.json")
            if os.path.exists(p): continue
            pp = fm_page(f"/match/{f['id']}")
            if not pp: log("WARN match page failed", f["pageUrl"]); failed += 1; continue
            try:
                m = extract_match(pp, lg["key"])
            except Exception as e:
                log("WARN extract failed", f["pageUrl"], repr(e)); failed += 1; continue
            if m["id"] != int(f["id"]):
                log("WARN wrong match returned", f["id"], m["id"]); failed += 1; continue
            if not m["players"]:
                log("WARN no player stats yet", f["pageUrl"]); continue
            m["espn"] = espn_supplement(m, lg["espn"])
            jsave(p, m); new += 1
        if failed >= 3 and failed >= 0.3 * (new + failed):
            PROBLEMS.append(f"{lg['key']}: {failed} of {new + failed} new match pages could not be read")
        # retry ESPN for earlier misses (max 3 tries)
        for fn in os.listdir(mdir) if os.path.isdir(mdir) else []:
            p = os.path.join(mdir, fn); m = jload(p)
            if m and m.get("espn", {}).get("miss") and m["espn"]["miss"] < 3:
                r = espn_supplement(m, lg["espn"])
                if r.get("miss"): r["miss"] = m["espn"]["miss"] + 1
                m["espn"] = r; jsave(p, m)
        if not table or not fixtures:
            # keep yesterday's table, fixtures and injury list rather than overwrite them with nothing
            log("KEEPING previous table/fixtures/availability for", lg["key"])
            status[lg["key"]] = {"new_matches": new, "problem": True, "at": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"}
            jsave(os.path.join(DATA, "status.json"), status)
            continue
        # availability: next fixture per scope team + squad pages
        avail, raw_un = {}, []
        teams_needed = set(scope) if scope is not None else {t["id"] for t in table}
        done_next = set()
        for f in fixtures:
            st = f.get("status") or {}
            if st.get("finished") or st.get("cancelled") or st.get("started"): continue
            h, a = int(f["home"]["id"]), int(f["away"]["id"])
            if (h in teams_needed and h not in done_next) or (a in teams_needed and a not in done_next):
                u, raw = next_match_unavailable(f"/match/{f['id']}"); avail.update(u); raw_un.extend(raw)
                done_next.update({h, a})
            if teams_needed <= done_next: break
        names = {t["id"]: t["name"] for t in table}
        for tid in teams_needed:
            for pid, v in squad_injuries(tid, names.get(tid, str(tid))).items():
                avail.setdefault(pid, v)
        jsave(os.path.join(DATA, "availability", f"{lg['key']}.json"),
              {"updated": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z", "players": {str(k): v for k, v in avail.items()},
               "squads": {str(t): sorted(SQUADS[t]) for t in teams_needed if len(SQUADS.get(t, ())) >= 15}})
        jsave(os.path.join(DATA, "debug", f"unavailable_{lg['key']}.json"), raw_un[:50])
        jsave(os.path.join(DATA, "tables", f"{lg['key']}.json"), table)
        upcoming = []
        for f in fixtures:
            st = f.get("status") or {}
            if st.get("finished") or st.get("cancelled"): continue
            h, a = int(f["home"]["id"]), int(f["away"]["id"])
            if lg["mode"] == "table" and scope is not None and (h not in scope or a not in scope): continue
            upcoming.append({"id": int(f["id"]), "utc": st.get("utcTime"), "started": bool(st.get("started")),
                             "home": {"id": h, "name": f["home"]["name"]}, "away": {"id": a, "name": f["away"]["name"]}})
        jsave(os.path.join(DATA, "fixtures", f"{lg['key']}.json"), upcoming)
        status[lg["key"]] = {"new_matches": new, "cached": len(os.listdir(mdir)) if os.path.isdir(mdir) else 0,
                             "run_seconds": round(time.time() - t0), "at": dt.datetime.utcnow().isoformat(timespec="minutes") + "Z"}
        log(lg["key"], status[lg["key"]])
        jsave(os.path.join(DATA, "status.json"), status)
    os.makedirs(os.path.join(DATA, "logs"), exist_ok=True)
    with open(os.path.join(DATA, "logs", ("_".join(keys) or "all") + ".txt"), "w") as f: f.write("\n".join(LOG[-3000:]))
    if PROBLEMS:
        print("PROBLEMS:\n" + "\n".join(PROBLEMS))
        sys.exit(1)


if __name__ == "__main__":
    run(sys.argv[1:])
