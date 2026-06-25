-- =====================================================================
-- 005: merging a provisional market/commodity into a canonical one (admin review queue).
-- Facts are re-pointed where that does not collide with an existing fact of the target;
-- colliding facts stay on the merged entity (hidden from public lists) and are counted.
-- =====================================================================
SET search_path = pdd, public;

CREATE FUNCTION rebuild_summaries_for(p_market_ids int[], p_commodity_ids int[]) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM daily_price_summaries
    WHERE market_id = ANY(p_market_ids) OR commodity_id = ANY(p_commodity_ids);
    DELETE FROM monthly_price_summaries
    WHERE market_id = ANY(p_market_ids) OR commodity_id = ANY(p_commodity_ids);

    INSERT INTO daily_price_summaries (arrival_date, market_id, commodity_id, min_price, max_price,
                                       avg_modal_price, median_modal_price, variety_count, record_count, price_unit_id)
    SELECT arrival_date, market_id, commodity_id, min(min_price), max(max_price), round(avg(modal_price), 2),
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY modal_price)::numeric, 2),
           count(DISTINCT variety_id), count(*), min(price_unit_id)
    FROM market_prices
    WHERE market_id = ANY(p_market_ids) OR commodity_id = ANY(p_commodity_ids)
    GROUP BY 1, 2, 3;

    INSERT INTO monthly_price_summaries (month_start, market_id, commodity_id, min_price, max_price, avg_modal_price,
                                         median_modal_price, stddev_modal_price, reporting_days, price_unit_id)
    SELECT date_trunc('month', arrival_date)::date, market_id, commodity_id, min(min_price), max(max_price),
           round(avg(avg_modal_price), 2),
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY avg_modal_price)::numeric, 2),
           round(stddev_samp(avg_modal_price), 2), count(*), min(price_unit_id)
    FROM daily_price_summaries
    WHERE market_id = ANY(p_market_ids) OR commodity_id = ANY(p_commodity_ids)
    GROUP BY 1, 2, 3;
END;
$$;

CREATE FUNCTION merge_market(p_from int, p_into int, OUT moved bigint, OUT conflicts bigint)
LANGUAGE plpgsql AS $$
BEGIN
    IF p_from = p_into THEN RAISE EXCEPTION 'cannot merge a market into itself'; END IF;
    UPDATE market_prices s SET market_id = p_into
    WHERE s.market_id = p_from
      AND NOT EXISTS (SELECT 1 FROM market_prices t WHERE t.market_id = p_into AND t.arrival_date = s.arrival_date
                      AND t.commodity_id = s.commodity_id AND t.variety_id = s.variety_id AND t.grade_id = s.grade_id);
    GET DIAGNOSTICS moved = ROW_COUNT;
    SELECT count(*) INTO conflicts FROM market_prices WHERE market_id = p_from;
    UPDATE market_aliases SET market_id = p_into WHERE market_id = p_from;
    UPDATE markets SET status = 'merged', merged_into = p_into WHERE market_id = p_from;
    UPDATE markets SET status = 'confirmed' WHERE market_id = p_into AND status = 'provisional';
    PERFORM rebuild_summaries_for(ARRAY[p_from, p_into], ARRAY[]::int[]);
END;
$$;

CREATE FUNCTION merge_commodity(p_from int, p_into int, OUT moved bigint, OUT conflicts bigint)
LANGUAGE plpgsql AS $$
BEGIN
    IF p_from = p_into THEN RAISE EXCEPTION 'cannot merge a commodity into itself'; END IF;
    -- varieties of the source commodity are recreated under the target by name
    INSERT INTO varieties (commodity_id, name)
    SELECT p_into, name FROM varieties WHERE commodity_id = p_from ON CONFLICT DO NOTHING;
    UPDATE market_prices s SET commodity_id = p_into,
           variety_id = (SELECT tv.variety_id FROM varieties sv JOIN varieties tv ON tv.name = sv.name
                         AND tv.commodity_id = p_into WHERE sv.variety_id = s.variety_id)
    WHERE s.commodity_id = p_from
      AND NOT EXISTS (SELECT 1 FROM market_prices t JOIN varieties sv ON sv.variety_id = s.variety_id
                      JOIN varieties tv ON tv.variety_id = t.variety_id AND tv.name = sv.name
                      WHERE t.commodity_id = p_into AND t.arrival_date = s.arrival_date
                        AND t.market_id = s.market_id AND t.grade_id = s.grade_id);
    GET DIAGNOSTICS moved = ROW_COUNT;
    SELECT count(*) INTO conflicts FROM market_prices WHERE commodity_id = p_from;
    UPDATE commodity_aliases SET commodity_id = p_into WHERE commodity_id = p_from;
    UPDATE commodities SET status = 'merged', merged_into = p_into WHERE commodity_id = p_from;
    UPDATE commodities SET status = 'confirmed' WHERE commodity_id = p_into AND status = 'provisional';
    PERFORM rebuild_summaries_for(ARRAY[]::int[], ARRAY[p_from, p_into]);
END;
$$;
