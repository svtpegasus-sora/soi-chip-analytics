# Soi Chip analytics

A small daily data pipeline and dashboard for Soi Chip, a Vietnamese YouTube channel that publishes long explainers and one Short per explainer.
It answers three questions: which topics deserve more videos, where viewers leave, and whether Shorts bring people to the long videos.

![Charts drawn from invented demo data](docs/demo.png)

*Every number and video title in this picture is invented; no real channel data is in this repository. It is the dashboard's own charts laid out in one image, not a browser screenshot. The dashboard's text is in Vietnamese: 1. How is the channel doing? 2. Which topics deserve more videos? 3. Where do viewers leave? 4. Where do viewers come from? Two more sections compare each Short with its long video and list every video.*

## How the data flows

```
YouTube Data API v3 ──┐
                      ├─ collect.py ── DuckDB file (raw tables + views in models.sql) ── dashboard.py (Streamlit)
YouTube Analytics API ┘       │
                     catalog.csv (topic of each video, and which Short belongs to it)
```

| File | What it does |
|---|---|
| `collect.py` | Signs in (read-only), extracts from both APIs, loads the raw tables, swaps the finished file in |
| `models.sql` | SQL views: first-week views, topic comparison, traffic sources, Short and long video pairs |
| `dashboard.py` | Streamlit page that reads the DuckDB file |
| `demo.py` | A fake YouTube that answers the same requests as the real APIs with invented numbers |
| `test_pipeline.py` | Tests of the pipeline and the dashboard, run by GitHub Actions on every push |

## Design choices

- **Full refresh, atomic swap.** Every run re-reads the whole history and replaces the file only when everything succeeded. A missed day needs no backfill, and a failed run leaves the previous data in place. The channel is small enough (three Analytics requests per video) for this to beat incremental loading.
- **Fair comparison.** Videos are compared on their first week only, and only after YouTube has finished counting that week (Analytics lags 2 to 3 days). Days follow Pacific time, as in the API.
- **Engaged views, not public views.** Public views count from the first frame, including autoplay, so they say little about interest.
- **No conclusion from thin data.** A topic needs three finished videos before the dashboard says anything about it, and topics are compared by median.
- **Testable without credentials.** The demo and the tests run the production code path against the fake API.

## Run the demo

Needs Python 3.12 and no Google account.

```
python -m venv .venv
.venv\Scripts\activate            # Linux and macOS: source .venv/bin/activate
pip install -r requirements.txt
python collect.py demo
streamlit run dashboard.py -- demo
```

Tests: `python -m pytest -q`

## Connect your own channel

1. In a Google Cloud project, enable **YouTube Data API v3** and **YouTube Analytics API**, then create an OAuth client of type **Desktop app** and download its JSON file.
2. Set `CHANNEL` in `collect.py` to your channel's exact name. The sign-in is refused if it opens another channel.
3. Copy `catalog.sample.csv` to `catalog.csv` and list your videos: number, slug, topic, title of the long video, title of its Short. A video that is not in the list still appears, without a topic.
4. Run `python collect.py login client_secret.json` once, then `python collect.py` every day (I use Windows Task Scheduler), and open the page with `streamlit run dashboard.py`.

The program only asks for read-only permissions. `catalog.csv`, the saved sign-in (`secrets/`), the data (`data/`) and `client_secret*.json` are in `.gitignore`.

## License

[MIT](LICENSE)
