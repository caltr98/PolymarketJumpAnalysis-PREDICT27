-- Paid incentives in the form the summary needs. A rebate row is one wallet, one market, one UTC day.
ATTACH 'incentives.duckdb' AS i;
CREATE OR REPLACE TABLE i.rebated AS
SELECT DISTINCT wallet, try_cast(id AS INTEGER) AS market, day
FROM read_parquet('rebates/rows_*.parquet') JOIN '../../00_november/markets_final.parquet' USING (condition_id) WHERE usd > 0;
CREATE OR REPLACE TABLE i.rebate_wallets AS SELECT DISTINCT wallet FROM read_parquet('payouts/paid_*.parquet') WHERE kind = 'MAKER_REBATE' AND usd > 0;
CREATE OR REPLACE TABLE i.reward_wallets AS SELECT DISTINCT wallet FROM read_parquet('payouts/paid_*.parquet') WHERE kind = 'REWARD' AND usd > 0;
CREATE OR REPLACE TABLE i.asked AS SELECT DISTINCT wallet, day FROM read_parquet('rebates/asked_*.parquet');
CREATE OR REPLACE TABLE i.payout_asked AS SELECT DISTINCT wallet FROM read_parquet('payouts/asked_*.parquet');
COPY (SELECT (SELECT count(*) FROM i.asked) AS wallet_days_asked, (SELECT count(*) FROM i.rebated) AS wallet_market_days_rebated, (SELECT count(*) FROM i.payout_asked) AS wallets_asked,
             (SELECT count(*) FROM i.rebate_wallets) AS wallets_with_rebates, (SELECT count(*) FROM i.reward_wallets) AS wallets_with_rewards) TO 'incentive_counts.csv' (HEADER);
