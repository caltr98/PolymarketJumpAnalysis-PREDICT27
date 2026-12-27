# November snapshot

The two starting files are `markets_final.parquet` and `trades_final.parquet`. Both are read-only inputs for the analysis. Retain the original trade row order. Use the SHA-256 digests in the file index to verify both inputs.

## Market catalog

There is one row per market. `id` is the market identifier. The first and second token identifiers are `token1` and `token2`. When the first outcome won, `verified_outcome` equals 1. It equals 0 when the second outcome won. A missing value leaves the row outside the forecast sample. `end_date` is the scheduled end, which can differ from the actual outcome time and from `closed_time`. The duration group comes from the tags. The first available scheduled date after the sample cutoff may refer to a still-open market.

## Trades

Join `market_id` to the catalog's `id` after casting both to integers. `block_number`, `transaction_hash` and `log_index` identify the chain record. The field `timestamp` records Unix seconds. Prices are dollars per token. To price the first token, use `price` when `nonusdc_side` is token1 and one minus `price` for token2. Use `usd_amount` for the slot weights. `token_amount` is the number of shares. Maker and taker are wallet addresses. The direction fields refer to the traded token.

The field `archive_source` distinguishes the initial archive (766,412,708 rows), its additional October observations (498,118,498), the November extension (128,110,148) and subsequently recovered records (5,644,410). Some source-specific fields are missing for earlier periods. A missing order hash does not imply a separate order.
