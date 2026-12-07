-- Margin per order after VAT, marketplace commission, fulfilment, wholesale and shipping.
-- Per-unit amounts follow margin.calculate.calculate_margin step by step, including
-- where it rounds, and are then multiplied by quantity. Amazon.de orders use German
-- VAT, as calculate_margin does. tests/test_transforms.py checks that both agree.
DROP TABLE IF EXISTS order_margin;
CREATE TABLE order_margin AS
WITH base AS (
    SELECT
        o.order_id,
        o.order_date,
        substr(o.order_date, 1, 7) AS order_month,
        o.listing_id,
        l.sku,
        l.marketplace,
        l.category,
        CASE WHEN l.marketplace = 'amazon_de' THEN 'DE' ELSE o.ship_country END AS vat_country,
        o.quantity,
        o.unit_price_eur,
        l.wholesale_eur,
        l.shipping_eur
    FROM orders AS o
    JOIN listings AS l ON l.listing_id = o.listing_id
),
unit AS (
    SELECT
        b.*,
        ROUND(b.unit_price_eur * f.rate, 2)                         AS unit_fee,
        fc.cost_eur                                                 AS unit_fulfillment,
        ROUND(b.unit_price_eur - b.unit_price_eur / (1 + v.rate), 2) AS unit_vat,
        ROUND(b.unit_price_eur / (1 + v.rate), 2)                   AS unit_price_excl_vat
    FROM base AS b
    JOIN fee_rates AS f ON f.marketplace = b.marketplace AND f.category = b.category
    JOIN fulfillment_costs AS fc ON fc.marketplace = b.marketplace
    JOIN vat_rates AS v ON v.country = b.vat_country
),
unit_margin AS (
    SELECT
        u.*,
        ROUND(ROUND(u.unit_price_excl_vat - u.unit_fee - u.unit_fulfillment, 2)
              - u.wholesale_eur - u.shipping_eur, 2) AS unit_net_margin
    FROM unit AS u
)
SELECT
    order_id,
    order_date,
    order_month,
    listing_id,
    sku,
    marketplace,
    category,
    vat_country,
    quantity,
    unit_price_eur,
    ROUND(quantity * unit_price_eur, 2)                 AS gross_revenue_eur,
    ROUND(quantity * unit_vat, 2)                       AS vat_eur,
    ROUND(quantity * unit_fee, 2)                       AS marketplace_fee_eur,
    ROUND(quantity * unit_fulfillment, 2)               AS fulfillment_eur,
    ROUND(quantity * wholesale_eur, 2)                  AS wholesale_eur,
    ROUND(quantity * shipping_eur, 2)                   AS shipping_eur,
    unit_net_margin,
    ROUND(quantity * unit_net_margin, 2)                AS net_margin_eur,
    ROUND(100.0 * unit_net_margin / unit_price_eur, 1)  AS margin_pct
FROM unit_margin
ORDER BY order_id;
