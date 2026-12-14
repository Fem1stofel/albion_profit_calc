-- Albion Profit Calculator — baseline schema (idempotent)
CREATE SCHEMA IF NOT EXISTS albion;
SET search_path TO albion, public;

-- ---------------------------------------------------------------------------
-- Migrations registry
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.schema_migrations (
    version VARCHAR(64) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    note TEXT DEFAULT ''
);

-- ---------------------------------------------------------------------------
-- Locations
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.locations (
    id INT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    region VARCHAR(100) DEFAULT '',
    tax_rate NUMERIC(5, 2) NOT NULL DEFAULT 6.5,
    is_black_zone BOOLEAN NOT NULL DEFAULT FALSE
);

ALTER TABLE albion.locations ADD COLUMN IF NOT EXISTS region VARCHAR(100) DEFAULT '';
ALTER TABLE albion.locations ADD COLUMN IF NOT EXISTS tax_rate NUMERIC(5, 2) DEFAULT 6.5;
ALTER TABLE albion.locations ADD COLUMN IF NOT EXISTS is_black_zone BOOLEAN DEFAULT FALSE;

UPDATE albion.locations SET tax_rate = 6.5 WHERE tax_rate IS NULL;
ALTER TABLE albion.locations ALTER COLUMN tax_rate SET DEFAULT 6.5;
ALTER TABLE albion.locations ALTER COLUMN tax_rate SET NOT NULL;
ALTER TABLE albion.locations ALTER COLUMN is_black_zone SET DEFAULT FALSE;
UPDATE albion.locations SET is_black_zone = FALSE WHERE is_black_zone IS NULL;
ALTER TABLE albion.locations ALTER COLUMN is_black_zone SET NOT NULL;

INSERT INTO albion.locations (id, name, region, tax_rate, is_black_zone) VALUES
    (4, 'Thetford', 'Royal Continent', 6.5, FALSE),
    (5, 'Fort Sterling', 'Royal Continent', 6.5, FALSE),
    (6, 'Martlock', 'Royal Continent', 6.5, FALSE),
    (7, 'Bridgewatch', 'Royal Continent', 6.5, FALSE),
    (8, 'Lymhurst', 'Royal Continent', 6.5, FALSE),
    (9, 'Caerleon', 'Royal Continent', 6.5, FALSE),
    (10, 'Black Market', 'Caerleon', 6.5, FALSE)
ON CONFLICT (id) DO UPDATE
    SET name = EXCLUDED.name,
        region = EXCLUDED.region,
        tax_rate = EXCLUDED.tax_rate,
        is_black_zone = EXCLUDED.is_black_zone;

-- ---------------------------------------------------------------------------
-- Items
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.items (
    item_id VARCHAR(255) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    name_en VARCHAR(255),
    category VARCHAR(100),
    tier INT NOT NULL DEFAULT 0,
    enchantment INT NOT NULL DEFAULT 0,
    quality VARCHAR(32) NOT NULL DEFAULT 'normal',
    weight NUMERIC(10, 2) NOT NULL DEFAULT 1.0,
    stack_size INT NOT NULL DEFAULT 1,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS name_en VARCHAR(255);
ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS category VARCHAR(100);
ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS enchantment INT DEFAULT 0;
ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS quality VARCHAR(32) DEFAULT 'normal';
ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS stack_size INT DEFAULT 1;
ALTER TABLE albion.items ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();
ALTER TABLE albion.items ALTER COLUMN item_id TYPE VARCHAR(255);
ALTER TABLE albion.items ALTER COLUMN name TYPE VARCHAR(255);

UPDATE albion.items SET enchantment = 0 WHERE enchantment IS NULL;
UPDATE albion.items SET quality = 'normal' WHERE quality IS NULL;
UPDATE albion.items SET stack_size = 1 WHERE stack_size IS NULL;
UPDATE albion.items SET weight = 1.0 WHERE weight IS NULL;
UPDATE albion.items SET tier = 0 WHERE tier IS NULL;
UPDATE albion.items SET updated_at = NOW() WHERE updated_at IS NULL;

ALTER TABLE albion.items ALTER COLUMN enchantment SET DEFAULT 0;
ALTER TABLE albion.items ALTER COLUMN quality SET DEFAULT 'normal';
ALTER TABLE albion.items ALTER COLUMN stack_size SET DEFAULT 1;
ALTER TABLE albion.items ALTER COLUMN weight SET DEFAULT 1.0;
ALTER TABLE albion.items ALTER COLUMN tier SET DEFAULT 0;
ALTER TABLE albion.items ALTER COLUMN updated_at SET DEFAULT NOW();

DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN enchantment SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN quality SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN stack_size SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN weight SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN tier SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.items ALTER COLUMN updated_at SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;

-- ---------------------------------------------------------------------------
-- Market orders
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.market_orders (
    id BIGSERIAL PRIMARY KEY,
    item_id VARCHAR(255) NOT NULL REFERENCES albion.items(item_id) ON DELETE CASCADE,
    location_id INT NOT NULL REFERENCES albion.locations(id) ON DELETE CASCADE,
    order_type VARCHAR(10) NOT NULL,
    price BIGINT NOT NULL DEFAULT 0,
    quantity BIGINT NOT NULL DEFAULT 0,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_market_orders UNIQUE (item_id, location_id, order_type),
    CONSTRAINT market_orders_order_type_check CHECK (order_type IN ('buy', 'sell'))
);

ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS item_id VARCHAR(255);
ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS location_id INT;
ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS order_type VARCHAR(10);
ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS price BIGINT DEFAULT 0;
ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS quantity BIGINT DEFAULT 0;

-- Rename legacy "timestamp" -> observed_at
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'albion' AND table_name = 'market_orders' AND column_name = 'timestamp'
    ) AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'albion' AND table_name = 'market_orders' AND column_name = 'observed_at'
    ) THEN
        ALTER TABLE albion.market_orders RENAME COLUMN "timestamp" TO observed_at;
    END IF;
END $$;

ALTER TABLE albion.market_orders ADD COLUMN IF NOT EXISTS observed_at TIMESTAMPTZ DEFAULT NOW();

-- Harden nulls where safe
DELETE FROM albion.market_orders WHERE item_id IS NULL OR location_id IS NULL OR order_type IS NULL;
UPDATE albion.market_orders SET price = 0 WHERE price IS NULL;
UPDATE albion.market_orders SET quantity = 0 WHERE quantity IS NULL;
UPDATE albion.market_orders SET observed_at = NOW() WHERE observed_at IS NULL;

DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN item_id SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN location_id SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN order_type SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN price SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;
DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN quantity SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;

-- Unique + check (may already exist under another name)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'albion.market_orders'::regclass
          AND contype = 'u'
          AND pg_get_constraintdef(oid) LIKE '%item_id%location_id%order_type%'
    ) THEN
        ALTER TABLE albion.market_orders
            ADD CONSTRAINT uq_market_orders UNIQUE (item_id, location_id, order_type);
    END IF;
EXCEPTION WHEN duplicate_object OR duplicate_table OR unique_violation THEN
    NULL;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'albion.market_orders'::regclass
          AND conname = 'market_orders_order_type_check'
    ) THEN
        ALTER TABLE albion.market_orders
            ADD CONSTRAINT market_orders_order_type_check CHECK (order_type IN ('buy', 'sell'));
    END IF;
EXCEPTION WHEN duplicate_object OR duplicate_table THEN
    NULL;
END $$;

-- Drop accidental duplicate unique index named uq_market_orders if the legacy unique already exists
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'albion.market_orders'::regclass
          AND conname = 'market_orders_item_id_location_id_order_type_key'
    ) AND EXISTS (
        SELECT 1 FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'albion' AND c.relname = 'uq_market_orders'
    ) THEN
        ALTER TABLE albion.market_orders DROP CONSTRAINT IF EXISTS uq_market_orders;
    END IF;
END $$;

-- Ensure observed_at is timestamptz
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'albion'
          AND table_name = 'market_orders'
          AND column_name = 'observed_at'
          AND data_type = 'timestamp without time zone'
    ) THEN
        EXECUTE $sql$
            ALTER TABLE albion.market_orders
            ALTER COLUMN observed_at TYPE timestamp with time zone
            USING observed_at AT TIME ZONE 'UTC'
        $sql$;
    END IF;
END $$;

ALTER TABLE albion.market_orders ALTER COLUMN observed_at SET DEFAULT NOW();
UPDATE albion.market_orders SET observed_at = NOW() WHERE observed_at IS NULL;
DO $$
BEGIN
    ALTER TABLE albion.market_orders ALTER COLUMN observed_at SET NOT NULL;
EXCEPTION WHEN others THEN NULL;
END $$;

-- ---------------------------------------------------------------------------
-- Price history (kept for future charts)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.price_history (
    id BIGSERIAL PRIMARY KEY,
    item_id VARCHAR(255) NOT NULL REFERENCES albion.items(item_id) ON DELETE CASCADE,
    location_id INT NOT NULL REFERENCES albion.locations(id) ON DELETE CASCADE,
    order_type VARCHAR(10) NOT NULL DEFAULT 'sell',
    avg_price BIGINT NOT NULL DEFAULT 0,
    min_price BIGINT NOT NULL DEFAULT 0,
    max_price BIGINT NOT NULL DEFAULT 0,
    volume BIGINT NOT NULL DEFAULT 0,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE albion.price_history ADD COLUMN IF NOT EXISTS order_type VARCHAR(10) DEFAULT 'sell';
UPDATE albion.price_history SET order_type = 'sell' WHERE order_type IS NULL;

-- ---------------------------------------------------------------------------
-- Scan jobs (persistent progress)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS albion.scan_jobs (
    id BIGSERIAL PRIMARY KEY,
    status VARCHAR(32) NOT NULL DEFAULT 'idle',
    total INT NOT NULL DEFAULT 0,
    processed INT NOT NULL DEFAULT 0,
    errors INT NOT NULL DEFAULT 0,
    found_routes INT NOT NULL DEFAULT 0,
    current_item VARCHAR(255) NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    eta_seconds INT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_scan_jobs_status ON albion.scan_jobs (status, updated_at DESC);

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_orders_loc_type ON albion.market_orders (location_id, order_type);
CREATE INDEX IF NOT EXISTS idx_orders_item_loc ON albion.market_orders (item_id, location_id);
CREATE INDEX IF NOT EXISTS idx_orders_type_price ON albion.market_orders (order_type, location_id, price);
CREATE INDEX IF NOT EXISTS idx_orders_loc_type_price_pos
    ON albion.market_orders (location_id, order_type, price)
    WHERE price > 0;
CREATE INDEX IF NOT EXISTS idx_orders_item_type ON albion.market_orders (item_id, order_type);
CREATE INDEX IF NOT EXISTS idx_items_name ON albion.items (name);
CREATE INDEX IF NOT EXISTS idx_items_name_en ON albion.items (name_en);
CREATE INDEX IF NOT EXISTS idx_items_tier ON albion.items (tier);
CREATE INDEX IF NOT EXISTS idx_price_history_item_loc_time
    ON albion.price_history (item_id, location_id, recorded_at DESC);

-- ---------------------------------------------------------------------------
-- Helper views
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW albion.v_market_stats AS
SELECT
    (SELECT COUNT(*) FROM albion.items) AS items_count,
    (SELECT COUNT(*) FROM albion.locations) AS locations_count,
    (SELECT COUNT(*) FROM albion.market_orders WHERE price > 0) AS orders_with_price,
    (SELECT COUNT(*) FROM albion.market_orders WHERE order_type = 'sell' AND price > 0) AS sell_orders,
    (SELECT COUNT(*) FROM albion.market_orders WHERE order_type = 'buy' AND price > 0) AS buy_orders,
    (SELECT COUNT(*) FROM albion.price_history) AS history_rows;

INSERT INTO albion.schema_migrations (version, note)
VALUES ('001_baseline', 'Idempotent baseline schema with scan_jobs / indexes / views')
ON CONFLICT (version) DO NOTHING;
