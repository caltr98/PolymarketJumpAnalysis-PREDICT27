EXECUTION = """
CREATE TEMP TABLE execution AS
SELECT market, block_number, log_index, ts, maker_h AS maker, taker_h AS taker, shares AS amt, d_maker,
  CASE WHEN complement IS NULL OR (NOT complement AND maker_token IS NULL) THEN 4
       WHEN complement AND signed_maker_buy THEN 2 WHEN complement THEN 3
       WHEN maker_token=1 THEN 0 ELSE 1 END::UTINYINT AS kind,
  count(*) FILTER (WHERE usable)::BIGINT AS pricing_rows,
  coalesce(sum(usd) FILTER (WHERE usable),0)::DOUBLE AS pricing_usd
FROM (SELECT *, CASE WHEN signed_maker_buy=(maker_token=1) THEN shares ELSE -shares END AS d_maker
      FROM read_parquet('tape/bucket={b}/*.parquet') WHERE status='ok' AND market%512={n}) GROUP BY ALL
"""

CHECKS = [
    "SELECT count(*) FROM (SELECT market,block_number,log_index FROM execution GROUP BY ALL HAVING count(*)!=1)",
    """SELECT count(*) FROM execution WHERE amt IS NULL OR d_maker IS NULL OR amt<=0 OR amt>=1125899906842624
       OR abs(d_maker)!=amt OR ts IS NULL OR pricing_usd<0 OR NOT isfinite(pricing_usd)""",
]

WALLETS = """
CREATE TEMP TABLE wallets AS SELECT h, address, (row_number() OVER (ORDER BY address)-1)::INTEGER AS wallet_id
FROM (SELECT maker AS h FROM execution WHERE market IN (SELECT market FROM cohort)
      UNION SELECT taker FROM execution WHERE market IN (SELECT market FROM cohort)) JOIN dict USING (h)
"""

OUTPUT = """
SELECT market, ts, CASE WHEN d_maker<0 THEN m.wallet_id ELSE t.wallet_id END AS src,
  CASE WHEN d_maker<0 THEN t.wallet_id ELSE m.wallet_id END AS dst, amt, kind, x.pricing_rows>0 AS anchorable,
  block_number::UBIGINT AS block_number, log_index::UINTEGER AS log_index, pricing_usd, x.pricing_rows, d_maker<0 AS maker_is_src,
  CASE d.duration WHEN 5 THEN 5 WHEN 15 THEN 60 ELSE 1800 END::INTEGER AS width
FROM execution x JOIN cohort USING (market) JOIN wallets m ON maker=m.h JOIN wallets t ON taker=t.h
LEFT JOIN duration d USING (market)
ORDER BY market, block_number, log_index
"""


