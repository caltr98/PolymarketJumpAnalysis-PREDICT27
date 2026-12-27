# Data guide

The [dataset](https://huggingface.co/datasets/caltr98/PolymarketJumpAnalysis/tree/main) is being released in stages. See [the reproduction instructions](README.md) for the compact analysis. A file listed here may still be in transit. Each ZIP contains paths relative to the project root and can be unpacked independently. Do not concatenate ZIPs. The order of rows inside the original trade file matters.

## Data flow

| Directory or archive | Unit and use |
| --- | --- |
| [00_november](00_november/README.md) | Catalog rows identify markets by `id`. Join the trade file on `market_id` after casting both fields to integers. Keep `archive_source` to distinguish fills recovered for the network from the earlier price observations. |
| 01_consolidated_data | `verified_markets.parquet` contains 5,779,675 distinct markets with a verified binary outcome, including those without usable trades. Each record gives the market, outcome, topic and duration in minutes. A duration of zero denotes the general group. |
| [02_processed_data](02_processed_data/README.md) | `jump_records.zip` contains the calibration, scores, market activity, exposure flags, settlement entries and wallet counts. Join on `jump_id` within these records. Use `market`, width and slot closing time across specifications. |
| 02_processed_data/pricing_observations | Projection of trades in 64 partitions by market ID. The original row number resolves ties. The dollar price of token 1 equals `price` when `first_token` is true and `1-price` otherwise. `usd` is the slot weight. `entry_ok` identifies candidates for the later purchase of at least one share. |
| 02_processed_data/slot_records.zip | The 512 archived `slots` partitions contain 76,013,229 occupied slot records under the selected rules. The archive also includes end dates and market additions. |
| 02_processed_data/width_slots | The rebuilt slots contain 242,301,459 records across the three widths in each duration group. A stamp at a slot's close belongs to the following slot. Empty intervals contribute to the gap but have no price. |
| 03_circular_trading/frame and detector | The frame relates occupied slots to their predecessors. Detector outputs classify economic executions and slots. A wallet can have zero net exposure after a sequence without any participant intending to trade with itself. |
| 03_circular_trading/circular_comparisons_01.zip | Anchors, control observations, earlier and replayed prices, roles, same-address matches and input tables. The set of eligible jumps varies with the control definition. |
| 03_circular_trading/network_masks.zip | Per-partition control pairs, execution memberships and slot flags, including the additional classifiable slots. |
| 03_circular_trading/execution_graphs and recovered_intermediates | Economic executions, market identifiers and wallet mappings. Graphs for 453 of the 512 partitions of markets without jumps were unavailable. Use the complete detector labels when reproducing pooled rates. |
| 04_additional_analyses/buyer_and_event_inputs_01.zip | Original per-jump purchases, aggregates, event outcomes and buyer timing. The archive distinguishes participation in a jump from trading after its identification. |
| 04_additional_analyses/buyer_returns | Later matched-entry comparisons. The partitioned purchase input preserves all 81,980,897 archived rows. One purchase may be the first to satisfy several minimum waits. |
| 04_additional_analyses/sensitivity_records.zip | Recomputed movements reaching the lowest tested threshold at each width, including prices, time, activity, settlement and the two post-close entry measures. |
| 04_additional_analyses/order_execution | Execution and timing checks. `order_audit/known` and `order_audit/bench` hold 131,093,959 and 118,019,265 rows, respectively. Earlier records may lack order identifiers. |
| 04_additional_analyses/counterparty_randomizations | Decoded inputs, positions, price direction and matching, including order roles. These historical inputs supplement the November files. The execution sample begins on 28 April 2026 at 11:00 UTC. |
| 04_additional_analyses/market_makers | Execution histories, maker-day requests, daily rebate observations, and matched endpoints. A request can return zero payments. Compare the `asked` and `rows` records to distinguish a zero from an unobserved day. The joined requests cover all 2,332,991 distinct maker-days and all 121,416,198 fills in the matched endpoint sample. |
| [05_paper_results](05_paper_results) | Table sources, numerical summaries, figure panels and supplementary material. |
| [06_reproduction](06_reproduction) | Checks, score reconstruction, figure notebooks and source code for the individual additional analyses. |

## Units and comparison sets

Prices are dollars per share. For a price $p$ and a binary outcome $y$, the Brier score is $(p-y)^2$. The change equals the jump score minus the preceding score. A positive reduction in Table 1 corresponds to a negative change. Figure 7c pools classifiable slots. Table S14 gives each eligible jump equal weight and varies how the control is selected.

In [widths.csv](04_additional_analyses/width_sensitivity/widths.csv), durations are minutes, widths are seconds, and thresholds are percentage points. The `improved_pct` and `brier_change` columns describe all jumps in the row. The `first_cents` and `next_cents` columns use only adjacent jumps with qualifying purchases. The first permits any later purchase, while the second requires one in the immediately following slot. Each prices one share, before fees, held to settlement. Fields prefixed by `n_` count contributing jumps and `markets_` count distinct markets. The 95% interval extends one `margin_` to either side of the estimate. Blank margins indicate fewer than two markets. A missing purchase is never assigned zero gain.

## Binary execution files

The archived binary tables store consecutive packed, little-endian records without a header. Values in the identifier columns can be hashes or local indices. Use each table's key definition when joining across stages. Lengths below refer to the uncompressed record in bytes. Structs and field order are defined in [records.h](06_reproduction/analysis/executions/records.h), [the NumPy fill type](06_reproduction/analysis/executions/tests/recount_types.py), [the maker comparison](06_reproduction/analysis/executions/market_makers/code/matched.cpp) and [the NumPy comparison type](06_reproduction/analysis/executions/market_makers/code/matched_io.py).

| File under the execution analysis | Record | Bytes | Records |
| --- | --- | ---: | ---: |
| `counterparty_randomizations/input/*.bin` | Fill before validation | 108 | 621,903,979 |
| `counterparty_randomizations/clean/*.bin` | Fill after validation | 108 | 621,903,979 |
| `counterparty_randomizations/native/records*.bin` | Native | 22 | 651,419,117 |
| `counterparty_randomizations/native/tx.bin` | Tx | 16 | 73,068,988 |
| `counterparty_randomizations/meta.bin` | Meta | 16 | 2,319,963 |
| `counterparty_randomizations/adjacent.bin` | Market and slot close | 8 | 1,096,827 |
| `market_makers/comparison/endpoints/*.bin` | Endpoint | 8 | 3,249,881 |
| `market_makers/comparison/*.bin` | Observation | 70 | 121,416,198 |

The fields `bl` and `li` denote block number and log index. The signed exposure depends on the side and direction of the fill. The field `q` in the fill record is quantity in millionths of a share. A value of 20,000 is 0.02 shares. The prior liquidity counts in the maker comparisons exclude trades against the focal taker when indicated. Controls may recur across pairs.

The [additional analysis sources](06_reproduction/analysis) retain scripts specific to individual stages. Run the execution scripts with the corresponding data directory as the working directory. Several historical programs expect a particular intermediate state, large memory or GPU support. Use a disposable working copy for regeneration. No upstream archive download is required for the compact checks.
