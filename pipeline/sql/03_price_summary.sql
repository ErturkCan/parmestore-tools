-- One row per tracked listing from price_history (the table tracker.storage writes).
-- Rows without a parsed price are ignored, as they are in the live tracker.
DROP TABLE IF EXISTS price_summary;
CREATE TABLE price_summary AS
WITH observed AS (
    SELECT
        url,
        price,
        fetched_at,
        ROW_NUMBER() OVER (PARTITION BY url ORDER BY fetched_at ASC)  AS first_rank,
        ROW_NUMBER() OVER (PARTITION BY url ORDER BY fetched_at DESC) AS last_rank
    FROM price_history
    WHERE price IS NOT NULL
),
per_url AS (
    SELECT
        url,
        COUNT(*)                                          AS observations,
        MIN(fetched_at)                                   AS first_seen,
        MAX(fetched_at)                                   AS last_seen,
        MIN(price)                                        AS min_price_eur,
        MAX(price)                                        AS max_price_eur,
        ROUND(AVG(price), 2)                              AS avg_price_eur,
        MAX(CASE WHEN first_rank = 1 THEN price END)      AS first_price_eur,
        MAX(CASE WHEN last_rank = 1 THEN price END)       AS latest_price_eur,
        COUNT(DISTINCT price)                             AS distinct_prices
    FROM observed
    GROUP BY url
)
SELECT
    l.listing_id,
    l.sku,
    l.title,
    l.marketplace,
    p.url,
    p.observations,
    p.first_seen,
    p.last_seen,
    p.min_price_eur,
    p.max_price_eur,
    p.avg_price_eur,
    p.first_price_eur,
    p.latest_price_eur,
    ROUND(100.0 * (p.latest_price_eur - p.first_price_eur) / p.first_price_eur, 1) AS change_pct,
    p.distinct_prices,
    l.alert_threshold_eur
FROM per_url AS p
JOIN listings AS l ON l.url = p.url
ORDER BY l.listing_id;
