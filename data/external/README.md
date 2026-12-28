# External data: 4TU real production log

Used by `process_mining/benchmark.py` for the **external validation benchmark**. Not committed: the 4TU
General Terms of Use apply, so everyone downloads it themselves.

**Dataset:** Levy, D. (2014). *Production Analysis with Process Mining Technology* (dataset).
4TU.ResearchData. DOI [10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399](https://doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399)

## Get it

1. Open the DOI link above and download `data.zip` (1,442,577 bytes, MD5 `46174bf470258f9895dd153c78bc8b61`).
2. Unzip it and put `Production_Data.csv` in this folder: `data/external/Production_Data.csv`.
   (The zip also contains Levy's slides, `MI_-Eng.pdf`, useful for the qualitative cross-check.)
3. Run `python -m process_mining.benchmark` to regenerate `benchmark_results/`.

## What it is

4,543 rows, 225 work orders, Jan–Mar 2012, a precision CNC machining job shop (cable heads, ballnuts,
spur gears, housings, ...), 31 resources (machines / QC stations), 49 workers, 55 raw activity labels.
Columns: Case ID, Activity, Resource, Start Timestamp, Complete Timestamp, Span, Work Order Qty, Part Desc.,
Worker ID, Report Type (S/D/B), Qty Completed, Qty Rejected, Qty for MRB, Rework (Y or empty).

Without the file the benchmark still runs on the simulated shop and skips the external part.
