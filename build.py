"""Builds the static Top 10 Ranked addon into ./site (served by GitHub Pages).

Source: FlixPatrol worldwide streaming charts (the same source TOP Streaming and TOP X use).
Every platform's Top 10 Movies / Top 10 TV Shows list on flixpatrol.com/top10/streaming/world/
is combined with FlixPatrol-style points (#1 = 10 pts ... #10 = 1 pt) into one global list.
  * Today     = the latest daily chart (job runs every 3 hours).
  * This week = the last full Monday-Sunday week, 7 daily charts summed (changes every Monday).
Backup source if FlixPatrol fails: TMDB trending day / week (needs the TMDB_API_KEY secret).

Each run re-renders every poster with its current rank. Poster paths contain the chart date,
so when the order changes, Stremio and Nuvio fetch the new numbered posters instead of old cached ones.
"""
import datetime as dt, html as htmllib, json, os, re, shutil, sys, time, unicodedata
from urllib.parse import quote

import httpx
import hashlib
from render_nf import render

BASE = os.environ.get("BASE_URL", "https://xenomorph20007.github.io/top10-ranked").rstrip("/")
FP = "https://flixpatrol.com/top10/streaming/world/"
CINEMETA = "https://v3-cinemeta.strem.io"
TMDB_KEY = os.environ.get("TMDB_API_KEY", "").strip()
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}
PREFIX = re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("ADDON_PATH", ""))   # secret path from repo secret
ROOT = "site"
OUT = f"{ROOT}/{PREFIX}" if PREFIX else ROOT
if PREFIX:
    BASE = f"{BASE}/{PREFIX}"
DATA = "data/state.json"     # committed back to the repo: ID cache + current lists

CATALOGS = [
    ("movie", "top10-today-movies", "Top 10 Movies Today", "today"),
    ("series", "top10-today-series", "Top 10 Series Today", "today"),
    ("movie", "top10-week-movies", "Top 10 Movies This Week", "week"),
    ("series", "top10-week-series", "Top 10 Series This Week", "week"),
]
LABEL = {"today": "TODAY", "week": "THIS WEEK"}
client = httpx.Client(headers=UA, timeout=30, follow_redirects=True)
log = []


def get(url, **kw):
    err = None
    for attempt in range(3):
        try:
            r = client.get(url, **kw)
            if r.status_code == 200:
                return r
            if r.status_code == 403 and "flixpatrol" in url:
                raise RuntimeError(f"HTTP 403 (bot check) {url}")
            err = f"HTTP {r.status_code} server={r.headers.get('server')} cf={r.headers.get('cf-mitigated')} body={r.text[:160]!r}"
        except RuntimeError:
            raise
        except Exception as e:  # noqa
            err = repr(e)
        time.sleep(2 + attempt * 4)
    raise RuntimeError(f"{url}: {err}")


# ---------------------------------------------------------------- FlixPatrol
def _text(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


HEAD_RE = re.compile(r"TOP (?:10 )?(Movies|TV Shows) on (.+?) on ([A-Z][a-z]+ \d{1,2}, \d{4})")
LINK_RE = re.compile(r'<a[^>]*href="(?:https://flixpatrol\.com)?/title/([^"/]+)/"[^>]*>(.*?)</a>', re.S)


def parse_world(page):
    heads = [(m.start(), m.end(), HEAD_RE.search(_text(m.group(1))))
             for m in re.finditer(r"<h[1-6][^>]*>(.*?)</h[1-6]>", page, re.S)]
    out, date = {"movie": [], "series": []}, None
    for i, (start, end, hm) in enumerate(heads):
        if not hm:
            continue
        stop = heads[i + 1][0] if i + 1 < len(heads) else len(page)
        seen, rows = {}, []
        for lm in LINK_RE.finditer(page, end, stop):
            slug, name = lm.group(1), _text(lm.group(2))
            if slug not in seen:
                seen[slug] = len(rows)
                rows.append([slug, name])
            elif name and not rows[seen[slug]][1]:
                rows[seen[slug]][1] = name
            if len(rows) >= 10 and all(r[1] for r in rows):
                break
        rows = [r for r in rows[:10] if r[1]]
        if rows:
            out["movie" if hm.group(1) == "Movies" else "series"].append(rows)
            date = date or dt.datetime.strptime(hm.group(3), "%B %d, %Y").date().isoformat()
    return date, out


def combine(lists_by_type):
    res = {}
    for typ, lists in lists_by_type.items():
        pts, best, name, order = {}, {}, {}, {}
        for rows in lists:
            for rank, (slug, nm) in enumerate(rows, 1):
                pts[slug] = pts.get(slug, 0) + 11 - rank
                best[slug] = min(best.get(slug, 99), rank)
                name.setdefault(slug, nm)
                order.setdefault(slug, len(order))
        top = sorted(pts, key=lambda s: (-pts[s], best[s], order[s]))[:15]   # spares for unmatched titles
        res[typ] = [{"slug": s, "name": name[s], "points": pts[s]} for s in top]
    return res


def _norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def resolve(ids, typ, slug, name):
    key = f"{typ}:{slug}"
    if key in ids:
        return ids[key]
    ym = re.search(r"-(\d{4})$", slug)
    year = ym.group(1) if ym and 1900 < int(ym.group(1)) < 2100 else None
    q = re.sub(r"\s*\((?:International Cut|[^)]*Version)\)", "", name)
    val = None
    try:
        metas = get(f"{CINEMETA}/catalog/{typ}/top/search={quote(q)}.json").json().get("metas", [])
        def score(im):
            i, m = im
            return ((_norm(m.get("name", "")) == _norm(q)) * 2
                    + bool(year and str(m.get("releaseInfo", "")).startswith(year)), -i)
        if metas:
            best = max(enumerate(metas), key=score)[1]
            if str(best.get("id", "")).startswith("tt"):
                val = {"id": best["id"], "name": best.get("name", name),
                       "poster": best.get("poster"), "year": str(best.get("releaseInfo", ""))}
    except Exception as e:  # noqa
        log.append(f"cinemeta {name}: {e}")
    if val:
        ids[key] = val
    else:
        log.append(f"no IMDb match: {typ} {name}")
    return val


def to_metas(ids, combined):
    out = {}
    for typ, items in combined.items():
        metas = []
        for it in items:
            m = resolve(ids, typ, it["slug"], it["name"])
            if m and all(x["id"] != m["id"] for x in metas):
                metas.append(m)
            if len(metas) == 10:
                break
        out[typ] = metas
    return out


def week_bounds(latest):
    d = dt.date.fromisoformat(latest)
    end = d - dt.timedelta(days=(d.weekday() + 1) % 7)   # most recent Sunday <= d
    return end - dt.timedelta(days=6), end


def flixpatrol(state):
    ids = state.setdefault("ids", {})
    page = get(FP).text
    date, lists = parse_world(page)
    if not date or not lists["movie"]:
        heads = [_text(h)[:80] for h in re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", page, re.S)][:12]
        raise RuntimeError(f"FlixPatrol page had no Top 10 tables (len={len(page)}, headings={heads})")
    state["today"] = {"date": date, "source": "FlixPatrol", **to_metas(ids, combine(lists))}
    log.append(f"today {date}: {len(lists['movie'])} movie lists, {len(lists['series'])} TV lists")
    start, end = week_bounds(date)
    key = f"{start}_{end}"
    if state.get("week", {}).get("key") == key and state["week"].get("movie"):
        log.append(f"week {key}: unchanged")
        return
    agg, days = {"movie": [], "series": []}, 0
    for i in range(7):
        day = (start + dt.timedelta(days=i)).isoformat()
        try:
            _, l = parse_world(get(f"{FP}{day}/").text)
            agg["movie"] += l["movie"]; agg["series"] += l["series"]; days += 1
        except Exception as e:  # noqa
            log.append(f"week day {day}: {e}")
        time.sleep(1.5)
    if days >= 4:
        state["week"] = {"key": key, "date": end.isoformat(), "source": "FlixPatrol",
                         **to_metas(ids, combine(agg))}
        log.append(f"week {key}: built from {days} days")


# ---------------------------------------------------------------- TMDB backup
def tmdb(state, periods):
    auth = {"Authorization": f"Bearer {TMDB_KEY}"} if len(TMDB_KEY) > 40 else {}
    params = {} if auth else {"api_key": TMDB_KEY}
    iso = dt.date.today().isocalendar()
    wkey = f"tmdb-{iso[0]}-W{iso[1]:02d}"
    for period in periods:
        window = "day" if period == "today" else "week"
        if period == "week" and state.get("week", {}).get("key") == wkey and state["week"].get("movie"):
            log.append("week: TMDB list for this week already built")
            continue
        res = {"date": dt.date.today().isoformat(), "source": "TMDB"}
        for typ, kind in (("movie", "movie"), ("series", "tv")):
            items = get(f"https://api.themoviedb.org/3/trending/{kind}/{window}",
                        params=params, headers=auth).json().get("results", [])
            metas = []
            for it in items:
                ex = get(f"https://api.themoviedb.org/3/{kind}/{it['id']}/external_ids",
                         params=params, headers=auth).json()
                if ex.get("imdb_id"):
                    pp = it.get("poster_path")
                    metas.append({"id": ex["imdb_id"], "tmdb": it["id"], "name": it.get("title") or it.get("name"),
                                  "poster": f"https://image.tmdb.org/t/p/w780{pp}" if pp else None,
                                  "year": (it.get("release_date") or it.get("first_air_date") or "")[:4]})
                if len(metas) == 10:
                    break
            res[typ] = metas
        if period == "week":
            res["key"] = wkey
            monday = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
            res["date"] = monday.isoformat()
        state[period] = res
        log.append(f"{period}: TMDB trending ({window}) used")


# ---------------------------------------------------------------- output
GENRE_SHORT = {"Science Fiction": "Sci-Fi", "Sci-Fi & Fantasy": "Sci-Fi", "Action & Adventure": "Action",
               "War & Politics": "War", "TV Movie": "TV Movie", "Documentary": "Documentary"}


def _days_ago(date_str):
    try:
        return (dt.date.today() - dt.date.fromisoformat(date_str[:10])).days
    except Exception:
        return None


def enrich(m, typ):
    """Adds genre, IMDb rating and a 'new' badge. Badges are worked out fresh on every run."""
    info = {}
    kind = "movie" if typ == "movie" else "tv"
    auth = {"Authorization": f"Bearer {TMDB_KEY}"} if len(TMDB_KEY) > 40 else {}
    params = {} if auth else {"api_key": TMDB_KEY}
    # IMDb rating + genre from Cinemeta (Stremio's own metadata service)
    try:
        cm = get(f"{CINEMETA}/meta/{typ}/{m['id']}.json").json().get("meta", {})
        r = cm.get("imdbRating")
        if r and str(r).replace(".", "", 1).isdigit():
            info["rating"] = f"{float(r):.1f}"
        if cm.get("genres"):
            info["genre"] = GENRE_SHORT.get(cm["genres"][0], cm["genres"][0])
    except Exception as e:  # noqa
        log.append(f"cinemeta meta {m['name']}: {e}")
    if not TMDB_KEY:
        return info
    try:
        tid = m.get("tmdb")
        if not tid:
            f = get(f"https://api.themoviedb.org/3/find/{m['id']}", params={**params, "external_source": "imdb_id"},
                    headers=auth).json()
            res = f.get("movie_results" if kind == "movie" else "tv_results") or []
            tid = res[0]["id"] if res else None
        if not tid:
            return info
        extra = {"append_to_response": "release_dates"} if kind == "movie" else {}
        dd = get(f"https://api.themoviedb.org/3/{kind}/{tid}", params={**params, **extra}, headers=auth).json()
        if "genre" not in info and dd.get("genres"):
            g = dd["genres"][0]["name"]
            info["genre"] = GENRE_SHORT.get(g, g)
        if kind == "tv":
            first = _days_ago(dd.get("first_air_date") or "")
            last = dd.get("last_episode_to_air") or {}
            season_start = None
            for se in dd.get("seasons") or []:
                if se.get("season_number") == last.get("season_number"):
                    season_start = _days_ago(se.get("air_date") or "")
            last_ep = _days_ago(last.get("air_date") or "")
            if first is not None and 0 <= first <= 60:
                info["badge"] = "New Series"
            elif season_start is not None and 0 <= season_start <= 45 and (last.get("season_number") or 0) > 1:
                info["badge"] = "New Season"
            elif last_ep is not None and 0 <= last_ep <= 10:
                info["badge"] = "New Episodes"
        else:
            digital = [r.get("release_date", "") for c in (dd.get("release_dates") or {}).get("results", [])
                       for r in c.get("release_dates", []) if r.get("type") == 4]
            dig = min((x for x in (_days_ago(d) for d in digital) if x is not None and x >= 0), default=None)
            rel = _days_ago(dd.get("release_date") or "")
            if dig is not None and dig <= 30:
                info["badge"] = "Now Streaming"
            elif rel is not None and 0 <= rel <= 45:
                info["badge"] = "New"
        if not m.get("poster") and dd.get("poster_path"):
            m["poster"] = f"https://image.tmdb.org/t/p/w780{dd['poster_path']}"
    except Exception as e:  # noqa
        log.append(f"tmdb details {m['name']}: {e}")
    return info


def poster_src(m):
    urls = [m.get("poster"), f"https://images.metahub.space/poster/large/{m['id']}/img",
            f"https://images.metahub.space/poster/medium/{m['id']}/img"]
    for u in urls:
        if not u:
            continue
        try:
            r = client.get(u)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                return r.content
        except Exception:
            pass
    return None


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def site(state):
    shutil.rmtree(ROOT, ignore_errors=True)
    os.makedirs(OUT)
    open(f"{ROOT}/.nojekyll", "w").close()
    if PREFIX:
        with open(f"{ROOT}/index.html", "w") as f:
            f.write("<!doctype html><title>404</title>Not found")
    shutil.copy("logo.png", f"{OUT}/logo.png")
    open(f"{OUT}/.nojekyll", "w").close()
    def manifest(code, base):
        cats = [c for c, on in zip(CATALOGS, code) if on == "1"]
        return {
            "id": "community.top10.ranked", "version": "1.2.0", "name": "Top 10 Ranked",
            "description": "Global Daily and Weekly Top 10 movies and series with numbered 1-10 posters. "
                           "Ranked by TMDB worldwide trending. Tap Configure to choose which lists show.",
            "logo": f"{BASE}/logo.png", "resources": ["catalog"], "types": ["movie", "series"],
            "idPrefixes": ["tt"],
            "catalogs": [{"type": t, "id": i, "name": n, "extra": []} for t, i, n, _ in cats],
            "behaviorHints": {"configurable": True, "configurationRequired": False},
        }
    catalog_files = {}
    info_cache = {}
    cards = []
    for typ, cid, name, period in CATALOGS:
        data = state.get(period, {})
        stamp = re.sub(r"[^0-9-]", "", data.get("date", "x"))
        metas = []
        for rank, m in enumerate(data.get(typ, []), 1):
            key = f"{typ}:{m['id']}"
            if key not in info_cache:
                info_cache[key] = enrich(m, typ)
            info = info_cache[key]
            h = hashlib.md5(json.dumps(info, sort_keys=True).encode()).hexdigest()[:6]
            rel = f"posters/{period}/{stamp}/{typ}-{rank:02d}-{m['id']}-{h}.jpg"
            src = poster_src(m)
            if src:
                os.makedirs(os.path.dirname(f"{OUT}/{rel}"), exist_ok=True)
                with open(f"{OUT}/{rel}", "wb") as f:
                    f.write(render(src, rank, info))
                url = f"{BASE}/{rel}"
            else:
                url = m.get("poster")
                log.append(f"poster missing: {m['name']}")
            metas.append({"id": m["id"], "type": typ, "name": m["name"], "poster": url,
                          "posterShape": "poster", "releaseInfo": m.get("year", ""),
                          "genres": [info["genre"]] if info.get("genre") else [],
                          "imdbRating": info.get("rating", ""),
                          "description": f"#{rank} worldwide {'today' if period == 'today' else 'this week'}"
                                         + (f" \u00b7 {info['badge']}" if info.get("badge") else "")})
            cards.append((name, typ, rank, rel if src else None, m["name"]))
        catalog_files[f"catalog/{typ}/{cid}.json"] = {"metas": metas, "cacheMaxAge": 3 * 3600}

    # every on/off combination gets its own folder: c1010/manifest.json etc. (1 = shown)
    redirect = f'<!doctype html><meta http-equiv="refresh" content="0;url={BASE}/configure/">'
    for n in range(1, 16):
        code = format(n, "04b")
        d = f"{OUT}/c{code}"
        write(f"{d}/manifest.json", manifest(code, f"{BASE}/c{code}"))
        for rel, obj in catalog_files.items():
            write(f"{d}/{rel}", obj)
        os.makedirs(f"{d}/configure", exist_ok=True)
        with open(f"{d}/configure/index.html", "w") as f:
            f.write(redirect)
    write(f"{OUT}/manifest.json", manifest("1111", BASE))          # original link = all four
    for rel, obj in catalog_files.items():
        write(f"{OUT}/{rel}", obj)

    host = BASE.split("://", 1)[1]
    def rows(name, typ):
        imgs = "".join(f'<img loading=lazy src="{BASE}/{r}" alt="#{k} {htmllib.escape(n)}">'
                       for nm, t, k, r, n in cards if nm == name and t == typ and r)
        return f"<h2>{name.split(' ', 1)[1]}</h2><div class=row>{imgs}</div>"
    css = """body{margin:0;background:#0c1410;color:#eef4ef;font:16px/1.5 system-ui,sans-serif;padding:24px max(4vw,16px)}
h1{font-size:36px;margin:0}h2{font-size:22px;margin:28px 0 10px}.m{color:#9db0a4}
a.b,button.b{display:inline-block;background:#b6f23a;color:#0c1410;font-weight:700;border:0;border-radius:10px;padding:14px 18px;margin:10px 8px 0 0;text-decoration:none;font-size:16px}
code{display:block;background:#13201a;border:1px solid #22362b;padding:12px;border-radius:8px;word-break:break-all;margin-top:12px}
.row{display:flex;gap:10px;overflow-x:auto}.row img{height:240px;border-radius:8px}
label.t{display:flex;align-items:center;justify-content:space-between;gap:16px;background:#13201a;border:1px solid #22362b;border-radius:12px;padding:16px;margin:10px 0;max-width:520px;font-weight:600}
label.t input{appearance:none;width:52px;height:30px;border-radius:15px;background:#33443a;position:relative;flex:none;cursor:pointer}
label.t input:after{content:"";position:absolute;top:3px;left:3px;width:24px;height:24px;border-radius:50%;background:#eef4ef;transition:left .15s}
label.t input:checked{background:#b6f23a}label.t input:checked:after{left:25px;background:#0c1410}
.warn{color:#ff9b8a}"""
    toggles = "".join(f'<label class=t>{htmllib.escape(n)}<input type=checkbox checked data-i={k}></label>'
                      for k, (_, _, n, _) in enumerate(CATALOGS))
    configure = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Top 10 Ranked - Configure</title><style>{css}</style>
<h1>Top 10 Ranked</h1>
<p class=m>Switch on the lists you want on your home screen, then install or copy the link.</p>
{toggles}
<p class="warn" id=none hidden>Turn at least one list on.</p>
<div id=act><a class=b id=inst href="#">Install in Stremio</a><button class=b id=copy>Copy link for Nuvio</button>
<code id=url></code></div>
<p class=m>To change your choice later: remove the addon, then install it again with the new link.</p>
<script>
const base={json.dumps(BASE)},host={json.dumps(host)};
const boxes=[...document.querySelectorAll("input[data-i]")];
function upd(){{const code=boxes.map(b=>b.checked?"1":"0").join("");const none=code==="0000";
document.getElementById("none").hidden=!none;document.getElementById("act").hidden=none;
const p=code==="1111"?"":"/c"+code;document.getElementById("url").textContent=base+p+"/manifest.json";
document.getElementById("inst").href="stremio://"+host+p+"/manifest.json";}}
boxes.forEach(b=>b.addEventListener("change",upd));upd();
document.getElementById("copy").onclick=e=>{{navigator.clipboard.writeText(document.getElementById("url").textContent);e.target.textContent="Copied";setTimeout(()=>e.target.textContent="Copy link for Nuvio",1500)}};
</script></html>"""
    os.makedirs(f"{OUT}/configure", exist_ok=True)
    with open(f"{OUT}/configure/index.html", "w", encoding="utf-8") as f:
        f.write(configure)
    body = "".join(rows(n, t) for t, _, n, _ in CATALOGS)
    page = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Top 10 Ranked</title><style>{css}</style>
<h1>Top 10 Ranked</h1>
<p class=m>Daily: {state.get('today',{}).get('date','?')} &middot; Weekly: week of {state.get('week',{}).get('date','?')} &middot; source {state.get('today',{}).get('source','')}</p>
<a class=b href="{BASE}/configure/">Choose lists &amp; install</a>{body}</html>"""
    with open(f"{OUT}/index.html", "w", encoding="utf-8") as f:
        f.write(page)


def main():
    try:
        with open(DATA) as f:
            state = json.load(f)
    except Exception:
        state = {}
    try:
        flixpatrol(state)
    except Exception as e:  # noqa
        log.append(f"FlixPatrol failed: {e}")
        stale = [p for p in ("today", "week")
                 if state.get(p, {}).get("source") != "FlixPatrol" or not state.get(p, {}).get("movie")]
        if not TMDB_KEY:
            log.append("TMDB_API_KEY secret is not set")
        if TMDB_KEY and stale:
            try:
                tmdb(state, stale)
            except Exception as e2:  # noqa
                log.append(f"TMDB failed: {e2}")
    os.makedirs("data", exist_ok=True)
    write("data/last_run.json", {"time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "log": log})
    if not (state.get("today", {}).get("movie") or state.get("week", {}).get("movie")):
        print("\n".join(log)); sys.exit("no data from any source")
    state["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    state["log"] = log[-40:]
    write(DATA, state)
    site(state)
    print("\n".join(log))


if __name__ == "__main__":
    main()
