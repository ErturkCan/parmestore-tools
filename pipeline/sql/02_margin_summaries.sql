-- Rollups of order_margin used by the report and the CSV exports.
DROP TABLE IF EXISTS margin_by_month;
CREATE TABLE margin_by_month AS
SELECT
    order_month,
    marketplace,
    COUNT(*)                                                    AS orders,
    SUM(quantity)                                               AS units,
    ROUND(SUM(gross_revenue_eur), 2)                            AS gross_revenue_eur,
    ROUND(SUM(net_margin_eur), 2)                               AS net_margin_eur,
    ROUND(100.0 * SUM(net_margin_eur) / SUM(gross_revenue_eur), 1) AS margin_pct
FROM order_margin
GROUP BY order_month, marketplace
ORDER BY order_month, marketplace;

DROP TABLE IF EXISTS margin_by_category;
CREATE TABLE margin_by_category AS
SELECT
    category,
    COUNT(*)                                                    AS orders,
    SUM(quantity)                                               AS units,
    ROUND(SUM(gross_revenue_eur), 2)                            AS gross_revenue_eur,
    ROUND(SUM(net_margin_eur), 2)                               AS net_margin_eur,
    ROUND(100.0 * SUM(net_margin_eur) / SUM(gross_revenue_eur), 1) AS margin_pct
FROM order_margin
GROUP BY category
ORDER BY net_margin_eur DESC, category;

DROP TABLE IF EXISTS margin_by_listing;
CREATE TABLE margin_by_listing AS
SELECT
    listing_id,
    sku,
    marketplace,
    category,
    COUNT(*)                                                    AS orders,
    SUM(quantity)                                               AS units,
    ROUND(SUM(gross_revenue_eur), 2)                            AS gross_revenue_eur,
    ROUND(SUM(net_margin_eur), 2)                               AS net_margin_eur,
    ROUND(100.0 * SUM(net_margin_eur) / SUM(gross_revenue_eur), 1) AS margin_pct
FROM order_margin
GROUP BY listing_id, sku, marketplace, category
ORDER BY net_margin_eur DESC, listing_id;
