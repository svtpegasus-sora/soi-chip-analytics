"""Dashboard for data/soi_chip.duckdb.   streamlit run dashboard.py [-- demo]"""
import datetime as dt, sys
from pathlib import Path

import altair as alt, duckdb, pandas as pd, streamlit as st

DATA = Path(__file__).resolve().parent / "data"
DEMO = "demo" in sys.argv[1:]
FILE = DATA / ("demo.duckdb" if DEMO else "soi_chip.duckdb")
NAME = {"long": "Video dài", "short": "Short"}
COLOR = {"long": "#257de0", "short": "#f47230"}
GRAY, INK = "#c9c9c9", "#666666"
DOTS = "replace(datum.label, regexp(',', 'g'), '.')"  # 1.000 the Vietnamese way
SOURCES = {
    "SHORTS": "Lướt trong mục Shorts", "SHORTS_CONTENT_LINKS": "Bấm link trong một Short", "YT_SEARCH": "Tìm kiếm trên YouTube",
    "RELATED_VIDEO": "Đề xuất cạnh video khác", "SUBSCRIBER": "Trang chủ và mục đăng ký", "YT_CHANNEL": "Trang kênh Soi Chip",
    "NO_LINK_OTHER": "Mở thẳng, không rõ từ đâu", "EXT_URL": "Trang web hoặc app khác", "NO_LINK_EMBEDDED": "Video nhúng ở trang khác",
    "PLAYLIST": "Danh sách phát", "NOTIFICATION": "Thông báo của YouTube", "END_SCREEN": "Màn hình kết của video khác",
    "YT_OTHER_PAGE": "Trang khác của YouTube", "HASHTAGS": "Trang hashtag", "SOUND_PAGE": "Trang âm thanh Shorts"}
MIN_VIDEOS, MIN_VIEWS = 3, 100  # MIN_VIDEOS matches topic_stats in models.sql

st.set_page_config("Số liệu Soi Chip", "📊", layout="wide")


@st.cache_data
def load(path, changed):
    with duckdb.connect(path, read_only=True) as db:
        tables = {t: db.sql(f"FROM {t}").df() for t in
                  ("meta", "data_through", "channel_daily", "video_stats", "topic_stats", "traffic_by_format", "daily_by_format", "pairs", "retention")}
    return tables


def num(x):
    return f"{x:,.0f}".replace(",", ".")


def clock(s):
    return f"{int(s) // 60}:{int(s) % 60:02}"


def show(chart, height):
    st.altair_chart(chart.properties(height=height).configure_axis(gridColor="#ececec", domainColor="#d0d0d0", labelColor=INK,
        titleColor=INK, titleFontWeight="normal", labelLimit=260).configure_view(stroke=None), width="stretch")


def bars(df, value, label, color, title, tooltip):
    y = alt.Y(f"{label}:N", sort=None, title=None)
    base = alt.Chart(df).encode(y=y, tooltip=tooltip)
    return base.mark_bar(size=18, cornerRadiusEnd=4).encode(x=alt.X(f"{value}:Q", title=title, axis=alt.Axis(tickCount=4, grid=True, labelExpr=DOTS)), color=color) \
        + base.mark_text(align="left", dx=6, color="#191919").encode(x=f"{value}:Q", text="text:N")


error = DATA / "last_error.txt"
if error.exists() and not DEMO:
    st.error("Lần lấy số liệu gần nhất bị lỗi, số bên dưới là số cũ.\n\n" + error.read_text(encoding="utf-8"), icon="⚠️")
if not FILE.exists():
    st.info("Chưa có số liệu. Chạy collect.py trước, theo README.md.")
    st.stop()

d = load(str(FILE), FILE.stat().st_mtime)
meta, stats, daily = d["meta"].iloc[0], d["video_stats"], d["channel_daily"]
fake = " (dữ liệu giả)" if meta.is_demo else ""
if meta.is_demo:
    st.error("**DỮ LIỆU GIẢ.** Mọi con số trên trang này do máy bịa ra để xem thử giao diện, không phải số của kênh.", icon="🧪")
st.title("Số liệu kênh Soi Chip" + fake)
if daily.empty:
    st.info("YouTube chưa có số liệu ngày nào cho kênh. Thường phải chờ 2 đến 3 ngày sau khi đăng video đầu tiên.")
    st.stop()
through = d["data_through"].day.iloc[0]
fetched = meta.fetched_at + dt.timedelta(hours=7)
st.caption(f"Số liệu tính hết ngày {through:%d/%m/%Y}, lấy về lúc {fetched:%H:%M %d/%m/%Y}. YouTube luôn trả số chậm 2 đến 3 ngày.")
if not DEMO and dt.datetime.now() - fetched.to_pydatetime() > dt.timedelta(days=3):
    st.warning("Đã hơn 3 ngày chưa lấy số mới. Kiểm tra tác vụ chạy hằng ngày trong Task Scheduler.")

# 1. Channel
st.header("1. Kênh đang thế nào?" + fake)
recent, before = (daily[(daily.day > through - dt.timedelta(days=a)) & (daily.day <= through - dt.timedelta(days=b))] for a, b in ((7, 0), (14, 7)))
full = daily.day.min() <= through - dt.timedelta(days=13)  # a comparison needs two whole weeks
cards = st.columns(4)
for card, label, column, scale in ((cards[0], "Lượt xem thực, 7 ngày", "engagedViews", 1), (cards[1], "Giờ xem, 7 ngày", "estimatedMinutesWatched", 60),
                                   (cards[2], "Người đăng ký mới, 7 ngày", "subscribersGained", 1)):
    now, old = recent[column].sum() / scale, before[column].sum() / scale
    card.metric(label, num(now), f"{'+' if now >= old else '-'}{num(abs(now - old))} so với 7 ngày trước đó" if full else None, border=True)
cards[3].metric("Tổng lượt xem công khai đến lúc lấy số", num(meta.public_views), border=True)
st.caption("**Lượt xem thực** (engaged views) chỉ đếm khi người xem ở lại qua khung hình đầu hoặc tự bấm phát. "
           "**Lượt xem công khai** là số ai cũng thấy trên YouTube, tính cả video tự phát khi lướt ngang, nên thường lớn hơn.")
lines = d["daily_by_format"].assign(loai=lambda x: x.format.map(NAME))
show(alt.Chart(lines).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=60, opacity=0)).encode(
    x=alt.X("day:T", title=None, axis=alt.Axis(format="%d/%m", grid=False, tickCount=8)),
    y=alt.Y("engaged_views:Q", title="Lượt xem thực mỗi ngày", axis=alt.Axis(tickCount=4, labelExpr=DOTS)),
    color=alt.Color("loai:N", title=None, scale=alt.Scale(domain=list(NAME.values()), range=list(COLOR.values())), legend=alt.Legend(orient="top")),
    tooltip=[alt.Tooltip("day:T", title="Ngày", format="%d/%m/%Y"), alt.Tooltip("loai:N", title="Loại"), alt.Tooltip("engaged_views:Q", title="Lượt xem thực")]), 240)

# 2. Topics
st.header("2. Nên làm thêm chủ đề nào?" + fake)
st.caption("So lượt xem thực trong 7 ngày đầu của từng video, nên video cũ không được lợi vì đăng sớm. Mỗi thanh là con số ở giữa "
           f"(trung vị) của chủ đề. Thanh xám là chủ đề chưa đủ {MIN_VIDEOS} video, chưa nên kết luận gì.")
for box, fmt in zip(st.columns(2, gap="large"), NAME):
    with box:
        t = d["topic_stats"].query("format == @fmt").sort_values("median_first_week", ascending=False)
        done = int(t.videos.sum())
        st.subheader(NAME[fmt])
        ok = t[t.verdict != "too_few"]
        if len(ok) < 2:
            st.info(f"**Chưa đủ số liệu để so chủ đề.** Mới có {done} video được đếm trọn 7 ngày đầu. Cần ít nhất 2 chủ đề, mỗi chủ đề {MIN_VIDEOS} video.")
        else:
            up, down = ok[ok.verdict == "above"].topic, ok[ok.verdict == "below"].topic
            if len(up):
                st.success("**Đáng thử thêm:** " + ", ".join(up) + ". Cao hơn mức chung của kênh từ 1,5 lần trở lên.")
            if len(down):
                st.warning("**Đang yếu hơn mức chung:** " + ", ".join(down) + ".")
            if not len(up) and not len(down):
                st.info("Các chủ đề đang ngang nhau, chưa có chủ đề nào nổi bật.")
        if done:
            t = t.assign(text=t.median_first_week.map(num) + t.videos.map(lambda n: f"  ({n} video)" if n < MIN_VIDEOS else ""),
                         du=t.verdict != "too_few")
            show(bars(t, "median_first_week", "topic", alt.condition("datum.du", alt.value(COLOR[fmt]), alt.value(GRAY)), "Lượt xem thực trong 7 ngày đầu",
                      [alt.Tooltip("topic:N", title="Chủ đề"), alt.Tooltip("videos:Q", title="Số video"), alt.Tooltip("median_first_week:Q", title="Lượt xem thực, trung vị"),
                       alt.Tooltip("median_viewed_pct:Q", title="Xem được % video", format=".0f")]), 34 * len(t) + 50)

# 3. Retention
st.header("3. Người xem bỏ đi ở đoạn nào?" + fake)
curves = d["retention"].merge(stats[["video_id", "title", "format", "duration_s", "engaged_views", "video_order", "published_at"]], on="video_id")
if curves.empty:
    st.info("YouTube chưa có đường giữ chân cho video nào. Video cần thêm lượt xem.")
else:
    left, right = st.columns([1, 3])
    fmt = left.radio("Loại", list(NAME), format_func=NAME.get, horizontal=True)
    mine = curves[curves.format == fmt]
    if mine.empty:
        st.info(f"Chưa có đường giữ chân cho {NAME[fmt]} nào.")
    else:
        titles = mine.drop_duplicates("video_id").sort_values("published_at").set_index("video_id").title
        vid = right.selectbox("Video", titles.index, format_func=titles.get)
        one = mine[mine.video_id == vid].sort_values("elapsedVideoTimeRatio")
        length, views = one.duration_s.iloc[0], one.engaged_views.fillna(0).iloc[0]
        others = mine[(mine.video_id != vid) & (mine.engaged_views >= MIN_VIEWS)]
        parts = [one.assign(duong="Video này")]
        if others.video_id.nunique() >= MIN_VIDEOS:
            parts.append(others.groupby("elapsedVideoTimeRatio", as_index=False).audienceWatchRatio.median().assign(duong=f"Mức giữa của các {NAME[fmt]} khác"))
        curve = pd.concat(parts)
        curve["giay"], curve["phut"] = curve.elapsedVideoTimeRatio * length, (curve.elapsedVideoTimeRatio * length).map(clock)
        fall = one[one.elapsedVideoTimeRatio > .05].assign(fall=lambda x: -x.audienceWatchRatio.diff())
        if views < MIN_VIEWS:
            st.info(f"Video này mới có {num(views)} lượt xem thực, đường bên dưới còn thay đổi nhiều. Nên chờ từ {MIN_VIEWS} lượt trở lên.")
        elif fall.fall.max() >= .03:
            worst = fall.loc[fall.fall.idxmax()]
            st.warning(f"**Chỗ rớt mạnh nhất, không tính lúc mở đầu, là quanh {clock(worst.elapsedVideoTimeRatio * length)}.** "
                       f"Khoảng {worst.fall * 100:.0f} trên 100 lượt xem dừng ở đó.")
        else:
            st.success("Đường giảm đều, không có đoạn nào làm người xem bỏ đi hàng loạt.")
        show(alt.Chart(curve).mark_line(strokeWidth=2).encode(
            x=alt.X("giay:Q", title="Thời điểm trong video", scale=alt.Scale(domain=[0, length]),
                    axis=alt.Axis(grid=False, tickCount=10, labelExpr="floor(datum.value/60) + ':' + pad(floor(datum.value%60), 2, '0', 'left')")),
            y=alt.Y("audienceWatchRatio:Q", title="Còn xem", axis=alt.Axis(format=".0%", tickCount=5), scale=alt.Scale(domainMin=0)),
            color=alt.Color("duong:N", title=None, sort=None, scale=alt.Scale(domain=list(curve.duong.unique()), range=[COLOR[fmt], "#8a8a8a"]), legend=alt.Legend(orient="top", labelLimit=400)),
            tooltip=[alt.Tooltip("phut:N", title="Thời điểm"), alt.Tooltip("audienceWatchRatio:Q", title="Còn xem", format=".0%"), alt.Tooltip("duong:N", title="Đường")]), 280)
        versus = one.relativeRetentionPerformance.mean()
        if views >= MIN_VIEWS and pd.notna(versus):
            st.markdown(f"So với các video dài tương đương trên YouTube, video này giữ người xem **{'tốt hơn' if versus > .55 else 'kém hơn' if versus < .45 else 'ngang'} mức giữa**.")
        st.caption("Trên 100% nghĩa là có người xem lại đoạn đó, hay gặp ở Short vì nó tự lặp.")

# 4. Traffic
st.header("4. Người xem đến từ đâu?" + fake)
for box, fmt in zip(st.columns(2, gap="large"), NAME):
    with box:
        st.subheader(NAME[fmt])
        t = d["traffic_by_format"].query("format == @fmt and engaged_views > 0").sort_values("share", ascending=False).head(8)
        if t.empty:
            st.info("Chưa có số liệu nguồn xem.")
            continue
        t = t.assign(nguon=t.source.map(lambda s: SOURCES.get(s, s)), text=t.share.map(lambda x: f"{x * 100:.0f}%" if x >= .01 else "dưới 1%"), pct=t.share * 100)
        show(bars(t, "pct", "nguon", alt.value(COLOR[fmt]), "% lượt xem thực",
                  [alt.Tooltip("nguon:N", title="Nguồn"), alt.Tooltip("engaged_views:Q", title="Lượt xem thực"), alt.Tooltip("source:N", title="Tên trong API")]), 34 * len(t) + 50)

# 5. Pairs
st.header("5. Short có kéo người sang video dài không?" + fake)
pairs = d["pairs"].dropna(subset=["long_total"]).sort_values("video_order")
if pairs.empty:
    st.info("Chưa có cặp Short và video dài nào cùng có số liệu.")
else:
    link, total = pairs.long_from_short_link.sum(), pairs.long_total.sum()
    st.markdown(f"**{num(link)} trên {num(total)} lượt xem thực của video dài** đến từ việc bấm link trong một Short"
                + (f", tức khoảng {link / total * 100:.0f}%." if total else "."))
    st.caption("YouTube chỉ đếm link \"Video liên quan\" gắn trên Short. Người xem Short rồi tự tìm vào kênh thì không nằm trong số này.")
    st.dataframe(pairs[["video_order", "title", "topic", "short_first_week", "long_first_week", "long_from_short_link"]], hide_index=True, height=300, column_config={
        "video_order": "Số", "title": st.column_config.TextColumn("Video dài", width="large"), "topic": "Chủ đề", "short_first_week": "Short, 7 ngày đầu",
        "long_first_week": "Video dài, 7 ngày đầu", "long_from_short_link": "Video dài, đến từ link trong Short"})

# 6. Everything
st.header("6. Tất cả video" + fake)
table = stats.sort_values("published_at", ascending=False).assign(loai=stats.format.map(NAME), dang=stats.published_at + dt.timedelta(hours=7))
st.dataframe(table[["dang", "loai", "title", "topic", "public_views", "engaged_views", "first_week_views", "avg_viewed_pct", "watch_hours", "subscribers_gained"]],
             hide_index=True, column_config={
    "dang": st.column_config.DatetimeColumn("Đăng lúc", format="DD/MM/YYYY HH:mm"), "loai": "Loại", "title": st.column_config.TextColumn("Tên", width="large"), "topic": "Chủ đề",
    "public_views": "Lượt xem công khai", "engaged_views": "Lượt xem thực", "first_week_views": "7 ngày đầu", "avg_viewed_pct": st.column_config.NumberColumn("Xem được % video", format="%.0f%%"),
    "watch_hours": st.column_config.NumberColumn("Giờ xem", format="%.1f"), "subscribers_gained": "Đăng ký mới"})
lost = stats[stats.video_order.isna()]
if len(lost):
    st.caption(f"{len(lost)} video chưa có trong catalog.csv nên chưa xếp chủ đề, thường do tên trên YouTube đã đổi: " + "; ".join(lost.title))
