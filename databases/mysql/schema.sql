-- MySQL 8.4 version of the core relational model (comparison module).
-- Differences from PostgreSQL are deliberate and documented in README.md.
CREATE DATABASE IF NOT EXISTS pdd CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE pdd;

CREATE TABLE IF NOT EXISTS states (
  state_id SMALLINT PRIMARY KEY, name VARCHAR(120) NOT NULL UNIQUE
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS districts (
  district_id INT PRIMARY KEY, state_id SMALLINT NOT NULL, name VARCHAR(120) NOT NULL,
  UNIQUE KEY ux_district (state_id, name),
  CONSTRAINT fk_district_state FOREIGN KEY (state_id) REFERENCES states (state_id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS markets (
  market_id INT PRIMARY KEY, district_id INT NOT NULL, name VARCHAR(200) NOT NULL,
  UNIQUE KEY ux_market (district_id, name),
  CONSTRAINT fk_market_district FOREIGN KEY (district_id) REFERENCES districts (district_id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS commodities (
  commodity_id INT PRIMARY KEY, name VARCHAR(200) NOT NULL UNIQUE,
  FULLTEXT KEY ft_commodity_name (name)            -- MySQL's built-in text search (vs PostgreSQL pg_trgm)
) ENGINE = InnoDB;

-- InnoDB clusters rows by PRIMARY KEY. Choosing (commodity_id, market_id, arrival_date, price_id) makes the
-- main history query a contiguous range read of the clustered index — a design choice PostgreSQL's heap
-- tables do not have (there, the covering index plays that role).
CREATE TABLE IF NOT EXISTS market_prices (
  price_id BIGINT NOT NULL,
  arrival_date DATE NOT NULL,
  market_id INT NOT NULL,
  commodity_id INT NOT NULL,
  variety VARCHAR(120) NOT NULL,
  grade VARCHAR(60) NOT NULL,
  min_price DECIMAL(12,2) NULL,
  max_price DECIMAL(12,2) NULL,
  modal_price DECIMAL(12,2) NULL,
  quality_flags JSON NOT NULL,
  dataset_version_id BIGINT NOT NULL,
  PRIMARY KEY (commodity_id, market_id, arrival_date, price_id),
  UNIQUE KEY ux_price_id (price_id),
  KEY ix_commodity_date (commodity_id, arrival_date),
  CONSTRAINT ck_prices_positive CHECK ((min_price IS NULL OR min_price > 0) AND (max_price IS NULL OR max_price > 0)
                                       AND (modal_price IS NULL OR modal_price > 0)),
  CONSTRAINT fk_price_market FOREIGN KEY (market_id) REFERENCES markets (market_id),
  CONSTRAINT fk_price_commodity FOREIGN KEY (commodity_id) REFERENCES commodities (commodity_id)
) ENGINE = InnoDB;
-- Note: MySQL does not allow foreign keys on partitioned InnoDB tables. Partitioning this table by year
-- (PARTITION BY RANGE (YEAR(arrival_date))) would require dropping fk_price_market / fk_price_commodity
-- and adding arrival_date to every unique key — a trade-off PostgreSQL does not force.
