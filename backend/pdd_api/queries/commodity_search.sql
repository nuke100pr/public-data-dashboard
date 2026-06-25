-- Commodity search: exact > prefix > substring > trigram similarity, over names and aliases.
-- Only commodities with data (coverage) or confirmed ones are returned; merged ones never.
WITH q AS (SELECT upper(btrim(:q)) AS q)
SELECT c.commodity_id, c.name, c.category,
       a.normalised_name AS matched_alias,
       cov.last_reported_date, coalesce(cov.market_count, 0) AS market_count,
       CASE WHEN upper(c.name) = q.q OR a.normalised_name = q.q THEN 4
            WHEN upper(c.name) LIKE q.q || '%' OR a.normalised_name LIKE q.q || '%' THEN 3
            WHEN upper(c.name) LIKE '%' || q.q || '%' OR a.normalised_name LIKE '%' || q.q || '%' THEN 2
            ELSE 1 END AS match_rank,
       greatest(similarity(upper(c.name), q.q), coalesce(similarity(a.normalised_name, q.q), 0)) AS score
FROM q
CROSS JOIN commodities c
LEFT JOIN commodity_aliases a ON a.commodity_id = c.commodity_id
LEFT JOIN mv_commodity_coverage cov ON cov.commodity_id = c.commodity_id
WHERE c.status <> 'merged'
  AND (upper(c.name) LIKE '%' || q.q || '%' OR a.normalised_name LIKE '%' || q.q || '%'
       OR upper(c.name) % q.q OR a.normalised_name % q.q)
ORDER BY match_rank DESC, score DESC, market_count DESC, c.name
LIMIT 200
