"""A fake YouTube with made-up numbers. Answers the same requests as the real APIs, for the demo and the tests."""
import csv, datetime as dt, random
from collect import ANALYTICS_API, PACIFIC, SAMPLE

VN = dt.timezone(dt.timedelta(hours=7))
LONG_MIX = {"YT_SEARCH": 34, "RELATED_VIDEO": 22, "SUBSCRIBER": 18, "SHORTS_CONTENT_LINKS": 6, "NO_LINK_OTHER": 8,
            "YT_CHANNEL": 7, "EXT_URL": 5}
SHORT_MIX = {"SHORTS": 86, "YT_SEARCH": 5, "SUBSCRIBER": 4, "YT_CHANNEL": 3, "NO_LINK_OTHER": 2}
BOOST = {"Bầu trời": 2.4, "Cơ thể": 1.7, "Nhà bếp": .5}  # invented


class Reply:
    status_code = 200
    def __init__(self, body): self.body, self.text = body, str(body)
    def json(self): return self.body


class FakeYouTube:
    def __init__(self, now):
        self.now, self.videos = now, []
        with open(SAMPLE, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        day, rng = dt.date(2026, 12, 23), random.Random(7)
        for r in rows:
            while day.weekday() not in (0, 2, 4):  # Mon, Wed, Fri
                day += dt.timedelta(1)
            for fmt, date, time, length, base in (("long", day, dt.time(18, 50), rng.randint(540, 650), 140),
                                                  ("short", day + dt.timedelta(1), dt.time(11, 50), rng.randint(26, 36), 900)):
                self.videos.append(dict(
                    id=f"demo-{fmt}-{int(r['order']):02}", fmt=fmt, title=r[fmt + "_title"], length=length,
                    at=dt.datetime.combine(date, time, VN), size=base * BOOST.get(r["topic"], 1) * rng.lognormvariate(0, .5),
                    keep=rng.uniform(.3, .5) if fmt == "long" else rng.uniform(.7, 1.05), drop=rng.uniform(.15, .7)))
            day += dt.timedelta(1)

    def days(self, v):
        """Engaged views per finished Pacific day; Analytics is 3 days behind."""
        day, out, rng = v["at"].astimezone(PACIFIC).date(), [], random.Random(v["id"])
        last = self.now.astimezone(PACIFIC).date() - dt.timedelta(3)
        for age in range((last - day).days + 1):
            pull = .25 / (1 + age) ** .9 + .012 if v["fmt"] == "long" else .4 / (1 + age) ** 1.6
            out.append((day + dt.timedelta(age), round(v["size"] * pull * rng.uniform(.7, 1.3))))
        return out

    def get(self, url, params, timeout=None):
        if url == ANALYTICS_API:
            return Reply(self.analytics(params))
        public = [v for v in self.videos if v["at"] <= self.now]
        if url.endswith("/channels"):
            return Reply({"items": [{"snippet": {"title": "Soi Chip"}, "contentDetails": {"relatedPlaylists": {"uploads": "UU"}},
                                     "statistics": {"viewCount": str(sum(map(self.total, public)) * 2)}}]})
        if url.endswith("/playlistItems"):
            start = int(params.get("pageToken", 0))
            more = {"nextPageToken": str(start + 50)} if start + 50 < len(self.videos) else {}
            return Reply({"items": [{"contentDetails": {"videoId": v["id"]}} for v in self.videos[start:start + 50]], **more})
        wanted = params["id"].split(",")
        return Reply({"items": [{
            "id": v["id"], "snippet": {"title": v["title"], "publishedAt": v["at"].astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")},
            "contentDetails": {"duration": f"PT{v['length'] // 60}M{v['length'] % 60}S" if v["length"] >= 60 else f"PT{v['length']}S"},
            "status": {"privacyStatus": "public" if v["at"] <= self.now else "private"},
            "statistics": {"viewCount": str(round(self.total(v) * 1.9))},
        } for v in self.videos if v["id"] in wanted]})

    def total(self, v): return sum(n for _, n in self.days(v))

    def minutes(self, v, n): return n * v["length"] * v["keep"] / 60

    def analytics(self, p):
        names = p["dimensions"].split(",") + p["metrics"].split(",")
        one = p.get("filters", "").removeprefix("video==")
        chosen = [v for v in self.videos if self.days(v) and one in ("", v["id"])]
        rows = []
        if p["dimensions"] == "day":
            by_day = {}
            for v in chosen:
                for d, n in self.days(v):
                    r = by_day.setdefault(d, dict(day=str(d), views=0, engagedViews=0, estimatedMinutesWatched=0,
                                                  subscribersGained=0))
                    r["views"] += round(n * 1.9); r["engagedViews"] += n; r["estimatedMinutesWatched"] += self.minutes(v, n)
                    r["subscribersGained"] += n // 60
            rows = [by_day[d] for d in sorted(by_day)]
        elif p["dimensions"] == "video":
            rows = [dict(video=v["id"], views=round(self.total(v) * 1.9), engagedViews=self.total(v),
                         estimatedMinutesWatched=self.minutes(v, self.total(v)),
                         averageViewPercentage=v["keep"] * 100, subscribersGained=self.total(v) // 60) for v in chosen]
        elif p["dimensions"] == "insightTrafficSourceType":
            for v in chosen:
                for source, pct in (LONG_MIX if v["fmt"] == "long" else SHORT_MIX).items():
                    n = round(self.total(v) * pct / 100)
                    rows.append(dict(insightTrafficSourceType=source, views=round(n * 1.9), engagedViews=n,
                                     estimatedMinutesWatched=self.minutes(v, n)))
        else:
            for v in chosen:
                for i in range(1, 101):
                    x = i / 100
                    y = (1.15 - .35 * min(x / .08, 1)) * (1 - x * (.75 if v["fmt"] == "long" else .3)) - (.09 if x >= v["drop"] else 0)
                    rows.append(dict(elapsedVideoTimeRatio=x, audienceWatchRatio=round(max(y, .02), 4), relativeRetentionPerformance=v["keep"]))
        body = {"kind": "youtubeAnalytics#resultTable", "columnHeaders": [{"name": n} for n in names]}
        return {**body, "rows": [[r[n] for n in names] for r in rows]} if rows else body
