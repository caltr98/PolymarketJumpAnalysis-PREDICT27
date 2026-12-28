# A Raise or a Bluff? Reading Price Jumps on Polymarket

[Supplementary material, Tables S1 to S18](05_paper_results/supplementary_material/supplement.pdf) · [Data and attribution](https://huggingface.co/datasets/caltr98/Polymarket) · [Data guide](DATA_GUIDE.md) · [Paper tables](05_paper_results/tables) · [Figure panels](05_paper_results/figures)

The study follows 2,720,052 price jumps in 1,367,215 Polymarket markets through 27 November 2026. A jump improves a forecast if the Brier score falls from the preceding occupied slot to the jump slot. The price of the rising token is identifiable from this rule when the jump slot closes.

The [file index](https://huggingface.co/datasets/caltr98/Polymarket/resolve/main/analyses/PolymarketJumpAnalysis/06_reproduction/file_index.csv) gives the path, size and SHA-256 digest of each research file. Use the [dataset listing](https://huggingface.co/datasets/caltr98/Polymarket/tree/main/analyses/PolymarketJumpAnalysis) to download individual files or archives. The checks below distinguish results that use the small tables, those that need the scored records and those that need the complete trade file. Some execution and incentive checks use additional observations.

## Check the tables and calibration

Run the commands from the repository root with Python 3.11. The first check uses only the standard library. The second requires NumPy, pandas and DuckDB. It recomputes the candidate set on the 920 archived combinations of slot width and price threshold. Six pairs satisfy both axis tests when flat curves are allowed. Three have a knee on each axis.

```sh
python 06_reproduction/check_tables.py
python -m pip install -r 06_reproduction/notebooks/requirements.txt
python 06_reproduction/calibration.py
```

## Check the jump records and reproduce the figures

Download [markets_final.parquet](https://huggingface.co/datasets/caltr98/Polymarket/resolve/main/analyses/PolymarketJumpAnalysis/00_november/markets_final.parquet) to `00_november/` and [jump_records.zip](https://huggingface.co/datasets/caltr98/Polymarket/resolve/main/analyses/PolymarketJumpAnalysis/02_processed_data/jump_records.zip) to the project root. Extract there. The archive includes the directory names and the same small calibration CSVs tracked here.

```sh
python -m zipfile -e jump_records.zip .
python 06_reproduction/check_records.py
cd 06_reproduction/notebooks
jupyter nbconvert --to notebook --execute --ExecutePreprocessor.timeout=600 --output-dir=executed rebuild_summaries.ipynb forecast_accuracy.ipynb circular_returns.ipynb buyer_returns.ipynb
```

The record check joins the catalog to the score file, verifies the timing and politics results, and reconstructs the weighted comparison with smaller movements from the archived strata. The first notebook checks 17 of 28 numerical summaries, 13 in full and four for the pooled rows used in the paper. The other notebooks reproduce the eleven panels of Figures 1 to 7 from the CSVs in [data](06_reproduction/notebooks/data). Their intermediate table layouts reflect the original analysis. Use [the revised table sources](05_paper_results/tables) for the paper.

## Reconstruct prices and jumps

The two [November Parquet files](00_november/README.md) are the starting inputs. Keep the original file order to break timestamp ties. This step requires `00_november/trades_final.parquet`, a 54.84 GB file. The snapshot contains 1,398,285,764 rows. The 5,644,410 rows marked `recovered` entered the reconstruction of economic executions after the price sample was fixed. The pricing sample contains 1,354,803,033 observations in 3,144,890 markets with verified outcomes. See the [record definitions](02_processed_data/README.md).

Use a separate working copy on Linux with g++ supporting C++17. The source reconstruction used Python 3.11, DuckDB 1.5.0, PyArrow 17, NumPy 1.26.4 and pandas. Start with empty working and output directories. Keep the archived jump records for comparison. Retain the published CSVs separately because the summary script writes its own copies.

```sh
mkdir -p 01_consolidated_data 02_processed_data
python 06_reproduction/prepare.py
python 06_reproduction/calibration.py --rebuild
python 06_reproduction/widths.py
python 06_reproduction/summarize_widths.py
python 06_reproduction/render_sensitivity.py
```

The first script projects the verified trades into 64 market partitions. The calibration pools eligible markets for the general rule, then scores disjoint groups. The price reconstruction scripts use four threads in total for DuckDB with an 8 GB memory budget. The calibration runs four single-threaded connections and orders trades within each market before summing. The scripts reuse completed partitions. For a fresh run, start in a clean copy.

The C++ routine constructs occupied slots for the 27 combinations in [Table S18](04_additional_analyses/width_sensitivity/widths.csv). The summary compares the selected rules with the archived jump records if present, and with the historical slot files if available. See the [jump audit](04_additional_analyses/width_sensitivity/jump_audit.csv) and [slot audit](04_additional_analyses/width_sensitivity/slot_audit.csv). The three rules used for scoring are 1,800 seconds and 17 percentage points in general markets, 5 seconds and 16 points for five-minute contracts, and 60 seconds and 19 points for fifteen-minute contracts.

## Reading the results

| Question | Results | Code or inputs |
| --- | --- | --- |
| Do jumps improve forecasts more often than smaller moves? | [Weighted strata](04_additional_analyses/ordinary_price_movements), S12 | [Comparisons](06_reproduction/analysis/comparisons) |
| What changes with the specification? | [1,800 accuracy and 432 circular-return comparisons](04_additional_analyses/sensitivity_analysis), S13, S18 | [Grid](06_reproduction/analysis/settings), [slot prices](06_reproduction/slots.cpp) |
| Does the comparison slot matter? | [Matched slots](04_additional_analyses/slot_activity), S14 | [Circular-return summaries](03_circular_trading/tables), [network code](06_reproduction/analysis/network) |
| Are the outcomes already known? | [Scheduled-end splits](04_additional_analyses/scheduled_market_end), S15 | [Market timing](06_reproduction/analysis/timing). A scheduled end can be the game start. |
| Can a buyer act on the signal? | [Matched purchases](04_additional_analyses/buyer_returns/tables), S16 | [Entry matching](06_reproduction/analysis/buyer_returns). Gross gains exclude fees. A recorded fill need not have been available to an additional buyer. |
| Do prices reverse at settlement? | [Settlement regressions](04_additional_analyses/price_overshooting), S17 | [Regressions](06_reproduction/analysis/price_overshooting) |
| What can produce a repeated counterparty? | [Execution checks](04_additional_analyses/supplement), S2 to S11 | [Execution analysis](06_reproduction/analysis/executions). Wallet matches alone establish neither ownership nor intent. Daily rebates cover a wallet's activity across fills. |

The category labels in the original figures use “short crypto” for markets tagged 5m or 15m. Of 1,285,859 jumps in that group, 4,932 concern commodities. Politics and elections are a subset of non-sports, non-crypto markets. The activity bands use discrete terciles of lifetime pricing counts among traded markets. Each bound includes the value shown.

| Group | Low upper bound | Middle upper bound |
| --- | ---: | ---: |
| Non-sports, non-crypto | 32 | 189 |
| Sports and esports | 3 | 19 |
| Other crypto | 3 | 45 |
| Five- and fifteen-minute markets | 67 | 425 |
| All markets pooled | 8 | 82 |

The [supplement sources](05_paper_results/supplementary_material) compile with pdfLaTeX and the Springer LLNCS class. Run pdfLaTeX twice on `supplement.tex` in that directory.

## Limits of the reconstruction

The [additional analysis sources](06_reproduction/analysis) document individual study stages. Some expect the original stage-specific directory layout, intermediate tables, order records, hardware or historical API responses. The published comparisons include archived results from these stages. The aggregate checks do not rerun every network search or counterparty simulation.

The historical graph archive retains the detector results for all 512 partitions of markets with jumps and all 512 of markets without jumps. The underlying execution graphs are available for all 512 partitions of the former group and only 59 of the latter. The November price file alone does not identify every historical complementary execution. A missing graph partition must never be treated as an empty market. See the [dataset card](https://huggingface.co/datasets/caltr98/Polymarket) for sources and coverage.
