-- Route helpers / extra indexes (safe to re-run via schema_migrations)
SET search_path TO albion, public;

-- Covering-ish index for instant arbitrage joins
CREATE INDEX IF NOT EXISTS idx_orders_sell_by_loc_item
    ON albion.market_orders (location_id, item_id, price)
    WHERE order_type = 'sell' AND price > 0;

CREATE INDEX IF NOT EXISTS idx_orders_buy_by_loc_item
    ON albion.market_orders (location_id, item_id, price)
    WHERE order_type = 'buy' AND price > 0;

-- Snapshot helper: latest scan job
CREATE OR REPLACE VIEW albion.v_latest_scan AS
SELECT *
FROM albion.scan_jobs
ORDER BY id DESC
LIMIT 1;
