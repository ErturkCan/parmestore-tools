-- Listings whose latest observed price is at or below their alert threshold.
-- Same rule as tracker.alerts.check_threshold: price <= threshold.
DROP TABLE IF EXISTS price_alerts;
CREATE TABLE price_alerts AS
SELECT
    listing_id,
    sku,
    title,
    marketplace,
    latest_price_eur,
    alert_threshold_eur,
    ROUND(alert_threshold_eur - latest_price_eur, 2) AS below_threshold_eur,
    last_seen
FROM price_summary
WHERE alert_threshold_eur > 0
  AND latest_price_eur <= alert_threshold_eur
ORDER BY listing_id;
