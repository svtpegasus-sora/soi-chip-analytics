-- Raw tables -> what the dashboard shows. Runs inside every new data file.

-- The last day YouTube has finished counting (it lags 2 to 3 days).
CREATE VIEW data_through AS SELECT max(day) AS day FROM channel_daily;

-- Older videos have had more time to collect views, so videos are only compared on the same window:
-- the publish day (partial) plus 7 full days, and only once that window is completely counted.
CREATE VIEW video_stats AS
SELECT v.*, t.engagedViews AS engaged_views, t.averageViewPercentage AS avg_viewed_pct,
       t.estimatedMinutesWatched / 60 AS watch_hours, t.subscribersGained AS subscribers_gained,
       v.publish_day + 7 <= (SELECT day FROM data_through) AS week_complete,
       CASE WHEN v.publish_day + 7 <= (SELECT day FROM data_through) THEN coalesce(w.engaged, 0) END AS first_week_views
FROM videos v
LEFT JOIN video_totals t USING (video_id)
LEFT JOIN (
    SELECT video_id, sum(engagedViews)::BIGINT AS engaged
    FROM video_daily JOIN videos USING (video_id)
    WHERE day <= publish_day + 7
    GROUP BY video_id
) w USING (video_id);

-- Median, not mean: one lucky video must not make a whole topic look good.
CREATE VIEW topic_stats AS
SELECT format, topic, count(*) AS videos, median(first_week_views) AS median_first_week,
       median(avg_viewed_pct) AS median_viewed_pct,
       CASE WHEN count(*) < 3 THEN 'too_few'
            WHEN any_value(format_median) = 0 THEN 'normal'
            WHEN median(first_week_views) >= 1.5 * any_value(format_median) THEN 'above'
            WHEN median(first_week_views) <= any_value(format_median) / 1.5 THEN 'below'
            ELSE 'normal' END AS verdict
FROM (SELECT *, median(first_week_views) OVER (PARTITION BY format) AS format_median
      FROM video_stats WHERE week_complete)
GROUP BY format, topic;

CREATE VIEW traffic_by_format AS
SELECT format, insightTrafficSourceType AS source, sum(engagedViews)::BIGINT AS engaged_views,
       sum(engagedViews) / sum(sum(engagedViews)) OVER (PARTITION BY format) AS share
FROM traffic JOIN videos USING (video_id)
GROUP BY format, source;

CREATE VIEW daily_by_format AS
SELECT day, format, sum(engagedViews)::BIGINT AS engaged_views
FROM video_daily JOIN videos USING (video_id)
GROUP BY day, format;

-- A long video next to its Short, joined on the order number in catalog.csv.
CREATE VIEW pairs AS
SELECT l.video_order, l.title, l.topic, s.first_week_views AS short_first_week, l.first_week_views AS long_first_week,
       l.engaged_views AS long_total,
       coalesce((SELECT sum(engagedViews)::BIGINT FROM traffic
                 WHERE video_id = l.video_id AND insightTrafficSourceType = 'SHORTS_CONTENT_LINKS'), 0) AS long_from_short_link
FROM video_stats l JOIN video_stats s ON l.video_order = s.video_order AND l.format = 'long' AND s.format = 'short';
