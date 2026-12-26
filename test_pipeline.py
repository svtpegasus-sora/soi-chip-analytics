import datetime as dt

import duckdb, pytest
from streamlit.testing.v1 import AppTest

import collect
from demo import FakeYouTube, Reply

NOW = dt.datetime(2027, 1, 20, 10, tzinfo=dt.UTC)


def build(path, now=NOW, api=None):
    collect.save(collect.fetch(api or FakeYouTube(now), now, is_demo=True), path)
    return duckdb.connect(str(path), read_only=True)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return build(tmp_path_factory.mktemp("d") / "t.duckdb")


def test_only_public_videos_and_all_matched(db):
    assert db.execute("SELECT count(*), count(video_order) FROM videos WHERE format='long'").fetchone() == (12, 12)  # the 13th goes out at 18:50 that evening


def test_short_morning_in_vietnam_is_previous_pacific_day(db):
    # Short 1: 24 Dec 11:50 in Vietnam = 23 Dec 20:50 Pacific, the day YouTube files its first views under
    assert db.execute("SELECT publish_day FROM videos WHERE video_id='demo-short-01'").fetchone()[0] == dt.date(2026, 12, 23)


def test_first_week_is_eight_dates_and_hidden_until_complete(db):
    by_hand = db.execute("""SELECT sum(engagedViews) FROM video_daily WHERE video_id='demo-long-01'
                        AND day BETWEEN '2026-12-23' AND '2026-12-30'""").fetchone()[0]
    assert db.execute("SELECT first_week_views FROM video_stats WHERE video_id='demo-long-01'").fetchone()[0] == by_hand
    # counted through 17 Jan: a video from 11 Jan has only 6 full days
    assert db.execute("SELECT count(*) FROM video_stats WHERE publish_day > '2027-01-10' AND first_week_views IS NOT NULL").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM video_stats WHERE publish_day <= '2027-01-10' AND first_week_views IS NULL").fetchone()[0] == 0


def test_no_verdict_under_three_videos(db):
    assert db.execute("SELECT count(*) FROM topic_stats WHERE (videos < 3) != (verdict = 'too_few')").fetchone()[0] == 0


def test_empty_report_has_no_rows_key():
    class Empty:
        def get(self, *a, **k): return Reply({"columnHeaders": [{"name": "day"}]})
    assert collect.report(Empty(), "2026-12-23", "2026-12-24") == []


def test_failed_run_keeps_old_file(tmp_path):
    file = tmp_path / "t.duckdb"
    build(file).close()
    before = file.read_bytes()

    class Broken(FakeYouTube):
        def analytics(self, p):
            if p["dimensions"] == "elapsedVideoTimeRatio":
                raise collect.Stop("quota")
            return super().analytics(p)
    with pytest.raises(collect.Stop):
        build(file, api=Broken(NOW))
    assert file.read_bytes() == before


def test_wrong_channel_stops():
    class Other(FakeYouTube):
        def get(self, url, params, timeout=None): return Reply({"items": [{"snippet": {"title": "Another channel"}}]})
    with pytest.raises(collect.Stop, match="Another channel"):
        collect.fetch(Other(NOW), NOW)


def test_demo_ignores_the_real_catalog_and_a_real_run_needs_it(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "CATALOG", tmp_path / "catalog.csv")
    with pytest.raises(collect.Stop, match="catalog.sample.csv"):
        collect.fetch(FakeYouTube(NOW), NOW)
    collect.CATALOG.write_text("order,slug,topic,long_title,short_title\n1,x,Real topic,Private title,Private short\n", encoding="utf-8")
    assert {v["topic"] for v in collect.fetch(FakeYouTube(NOW), NOW)["videos"]} == {"Chưa xếp chủ đề"}
    demo = collect.fetch(FakeYouTube(NOW), NOW, is_demo=True)["videos"]
    assert not {"Real topic", "Chưa xếp chủ đề"} & {v["topic"] for v in demo}


def test_retries_when_busy_but_not_on_bad_request(monkeypatch):
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    class Session:
        def __init__(self, *codes): self.codes = list(codes)
        def get(self, *a, **k):
            r = Reply({"ok": 1}); r.status_code = self.codes.pop(0); return r
    assert collect.get(Session(503, 429, 200), "u", {}) == {"ok": 1}
    bad = Session(400, 200)
    with pytest.raises(collect.Stop):
        collect.get(bad, "u", {})
    assert bad.codes == [200]


def test_durations_and_renamed_title():
    assert [collect.seconds(x) for x in ("PT10M6S", "PT31S", "PT1H", "P1DT1S")] == [606, 31, 3600, 86401]
    assert collect.key("Mã QR ") == collect.key("Mã QR")  # same letters, different Unicode form


@pytest.mark.parametrize("day", ["2026-12-26", "2027-01-05", "2027-01-20", "2027-04-20"])
def test_dashboard_opens_at_every_age_of_the_channel(day, tmp_path, monkeypatch):
    """From three days old, when most tables are empty, to four months."""
    now = dt.datetime.fromisoformat(day).replace(hour=10, tzinfo=dt.UTC)
    build(tmp_path / "demo.duckdb", now).close()
    source = (collect.ROOT / "dashboard.py").read_text(encoding="utf-8")
    source = source.replace("Path(__file__).resolve().parent / \"data\"", f"Path({str(tmp_path)!r})").replace('"demo" in sys.argv[1:]', "True")
    app = AppTest.from_string(source, default_timeout=60).run()
    assert not app.exception
    assert "DỮ LIỆU GIẢ" in app.error[0].value
    text = " ".join(x.value for x in app.info)
    assert ("Chưa đủ số liệu để so chủ đề" in text) == (day < "2027-01-20") or day == "2027-01-20"
