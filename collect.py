"""Collect YouTube data for the channel "Soi Chip" into one DuckDB file.

    python collect.py login <client_secret.json>   one-time Google sign-in (read-only scopes)
    python collect.py                              daily run
    python collect.py demo                         same code path against a fake API -> data/demo.duckdb

Every run re-reads the full history and swaps in a new file, so a missed day fills itself in
and a failed run leaves the previous file untouched.
"""
import csv, datetime as dt, json, os, re, sys, time, unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA, TOKEN = ROOT / "data", ROOT / "secrets" / "token.json"
CATALOG, SAMPLE = ROOT / "catalog.csv", ROOT / "catalog.sample.csv"  # the real list stays out of git, the demo only reads the sample
CHANNEL = "Soi Chip"
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
DATA_API = "https://www.googleapis.com/youtube/v3/"
ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2/reports"
PACIFIC = ZoneInfo("America/Los_Angeles")  # YouTube Analytics days start at midnight Pacific time

TABLES = {
    "videos": "video_id VARCHAR, title VARCHAR, format VARCHAR, video_order INT, slug VARCHAR, topic VARCHAR, "
              "published_at TIMESTAMP, publish_day DATE, duration_s INT, public_views BIGINT",
    "channel_daily": "day DATE, views BIGINT, engagedViews BIGINT, estimatedMinutesWatched DOUBLE, "
                     "subscribersGained INT",
    "video_daily": "video_id VARCHAR, day DATE, views BIGINT, engagedViews BIGINT, estimatedMinutesWatched DOUBLE",
    "video_totals": "video_id VARCHAR, views BIGINT, engagedViews BIGINT, estimatedMinutesWatched DOUBLE, "
                    "averageViewPercentage DOUBLE, subscribersGained INT",
    "traffic": "video_id VARCHAR, insightTrafficSourceType VARCHAR, views BIGINT, engagedViews BIGINT, "
               "estimatedMinutesWatched DOUBLE",
    "retention": "video_id VARCHAR, elapsedVideoTimeRatio DOUBLE, audienceWatchRatio DOUBLE, relativeRetentionPerformance DOUBLE",
    "meta": "channel VARCHAR, public_views BIGINT, fetched_at TIMESTAMP, is_demo BOOLEAN",
}


class Stop(Exception):
    """A problem the owner has to act on; the message says what to do."""


def get(session, url, params):
    for attempt in range(5):
        r = session.get(url, params=params, timeout=60)
        if r.status_code == 200:
            return r.json()
        busy = r.status_code in (429, 500, 502, 503, 504) or (r.status_code == 403 and "ateLimitExceeded" in r.text)
        if not busy or attempt == 4:
            raise Stop(f"YouTube trả lỗi {r.status_code} ở {url} {params}:\n{r.text[:1500]}")
        time.sleep(2 ** attempt)


def pages(session, path, params):
    while True:
        r = get(session, DATA_API + path, params)
        yield from r.get("items", [])
        if not r.get("nextPageToken"):
            return
        params = {**params, "pageToken": r["nextPageToken"]}


def report(session, start, end, **params):
    """One Analytics query as a list of dicts. YouTube leaves `rows` out when there is no data."""
    r = get(session, ANALYTICS_API, {"ids": "channel==MINE", "startDate": start, "endDate": end, **params})
    names = [h["name"] for h in r["columnHeaders"]]
    return [dict(zip(names, row)) for row in r.get("rows", [])]


def key(title):
    return unicodedata.normalize("NFC", title).casefold().strip()


def load_catalog(path):
    """title -> (format, order, slug, topic), for both the long video and its Short."""
    if not path.exists():
        raise Stop(f"Chưa có {path.name}. Chép {SAMPLE.name} thành {path.name} rồi ghi tên video của kênh vào đó.")
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            for fmt in ("long", "short"):
                out[key(r[fmt + "_title"])] = (fmt, int(r["order"]), r["slug"], r["topic"])
    return out


def seconds(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso)
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def my_channel(session):
    items = get(session, DATA_API + "channels", {"part": "snippet,contentDetails,statistics", "mine": "true"}).get("items", [])
    names = [c["snippet"]["title"] for c in items]
    if names != [CHANNEL]:
        raise Stop(f"Tài khoản vừa dùng mở kênh {names or 'nào cả'}, không phải '{CHANNEL}'. Đăng nhập lại và chọn đúng kênh.")
    return items[0]


def fetch(session, now, is_demo=False):
    channel, catalog = my_channel(session), load_catalog(SAMPLE if is_demo else CATALOG)
    uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in
           pages(session, "playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": 50})]
    t = {name: [] for name in TABLES}
    for i in range(0, len(ids), 50):
        batch = {"part": "snippet,contentDetails,statistics,status", "id": ",".join(ids[i:i + 50])}
        for v in get(session, DATA_API + "videos", batch).get("items", []):
            if v["status"]["privacyStatus"] != "public":  # scheduled videos have no viewers yet
                continue
            title, stats = v["snippet"]["title"], v["statistics"]
            fmt, order, slug, topic = catalog.get(
                key(title), ("short" if "#shorts" in title.lower() else "long", None, None, "Chưa xếp chủ đề"))
            at = dt.datetime.fromisoformat(v["snippet"]["publishedAt"])
            t["videos"].append(dict(
                video_id=v["id"], title=title, format=fmt, video_order=order, slug=slug, topic=topic,
                published_at=at.astimezone(dt.UTC).replace(tzinfo=None), publish_day=at.astimezone(PACIFIC).date(),
                duration_s=seconds(v["contentDetails"]["duration"]), public_views=int(stats.get("viewCount", 0))))
    if not t["videos"]:
        raise Stop("Kênh chưa có video công khai nào.")

    end = now.astimezone(PACIFIC).date()
    first = min(v["publish_day"] for v in t["videos"])
    t["channel_daily"] = report(session, first, end, dimensions="day", sort="day",
        metrics="views,engagedViews,estimatedMinutesWatched,subscribersGained")
    # shortcut: this report returns at most 200 videos, split it by video filter when the channel has more
    t["video_totals"] = [{"video_id": r.pop("video"), **r} for r in report(
        session, first, end, dimensions="video", sort="-views", maxResults=200,
        metrics="views,engagedViews,estimatedMinutesWatched,averageViewPercentage,subscribersGained")]
    for n, v in enumerate(t["videos"], 1):
        vid, one = v["video_id"], {"filters": f"video=={v['video_id']}"}
        print(f"\r{n}/{len(t['videos'])} video", end="", flush=True)
        for table, params in {
            "video_daily": dict(dimensions="day", metrics="views,engagedViews,estimatedMinutesWatched"),
            "traffic": dict(dimensions="insightTrafficSourceType", metrics="views,engagedViews,estimatedMinutesWatched"),
            "retention": dict(dimensions="elapsedVideoTimeRatio", metrics="audienceWatchRatio,relativeRetentionPerformance"),
        }.items():
            t[table] += [{"video_id": vid, **r} for r in report(session, v["publish_day"], end, **one, **params)]
    print()
    t["meta"] = [dict(channel=CHANNEL, public_views=int(channel["statistics"].get("viewCount", 0)),
                      fetched_at=now.astimezone(dt.UTC).replace(tzinfo=None), is_demo=is_demo)]
    return t


def save(tables, path):
    """Build a complete new file, then swap it in, so readers never see half a run."""
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with duckdb.connect(str(tmp)) as db:
        for name, columns in TABLES.items():
            db.execute(f"CREATE TABLE {name} ({columns})")
            if tables[name]:
                rows = pd.DataFrame(tables[name], columns=[c.split()[0] for c in columns.split(", ")])
                db.execute(f"INSERT INTO {name} SELECT * FROM rows")
        db.execute((ROOT / "models.sql").read_text(encoding="utf-8"))
    for attempt in range(10):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # Windows: the dashboard is reading the file right now
            time.sleep(1)
    raise Stop(f"Không thay được {path}: có chương trình khác đang mở file này. Đóng nó rồi chạy lại.")


def login(client_file):
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"  # an unticked permission is reported below instead of crashing
    from google.auth.transport.requests import AuthorizedSession
    from google_auth_oauthlib.flow import InstalledAppFlow
    creds = InstalledAppFlow.from_client_secrets_file(client_file, SCOPES).run_local_server(port=0, prompt="consent")
    missing = set(SCOPES) - set(creds.granted_scopes or creds.scopes)
    if missing:
        raise Stop("Chưa tích đủ quyền trên màn hình Google. Chạy lại và tích cả hai ô.")
    my_channel(AuthorizedSession(creds))
    TOKEN.parent.mkdir(exist_ok=True)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    print(f"Đã đăng nhập kênh {CHANNEL}. Giờ chạy: python collect.py")


def google_session():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials
    if not TOKEN.exists():
        raise Stop("Chưa đăng nhập. Chạy: python collect.py login <file client_secret.json>")
    return AuthorizedSession(Credentials.from_authorized_user_file(TOKEN, SCOPES))


def main(args):
    if args[:1] == ["login"] and len(args) == 2:
        return login(args[1])
    if args[:1] == ["demo"]:
        from demo import FakeYouTube
        now = dt.datetime.fromisoformat(args[1] if len(args) > 1 else "2027-03-05").replace(hour=10, tzinfo=dt.UTC)
        return save(fetch(FakeYouTube(now), now, is_demo=True), DATA / "demo.duckdb")
    if args:
        raise Stop(__doc__)
    save(fetch(google_session(), dt.datetime.now(dt.UTC)), DATA / "soi_chip.duckdb")
    print("Xong.")


if __name__ == "__main__":
    if sys.stdout:  # None under pythonw.exe, which the scheduled task uses
        sys.stdout.reconfigure(encoding="utf-8")
    from google.auth.exceptions import RefreshError
    error_file = DATA / "last_error.txt"  # the dashboard shows this, since a scheduled run has no window
    try:
        main(sys.argv[1:])
        if sys.argv[1:2] != ["demo"]:
            error_file.unlink(missing_ok=True)
    except Exception as e:
        text = "Google không nhận đăng nhập cũ nữa. Chạy lại: python collect.py login <file client_secret.json>" \
            if isinstance(e, RefreshError) else str(e) if isinstance(e, Stop) else f"{type(e).__name__}: {e}"
        DATA.mkdir(exist_ok=True)
        error_file.write_text(f"{dt.datetime.now():%Y-%m-%d %H:%M} {text}", encoding="utf-8")
        sys.exit(text)
