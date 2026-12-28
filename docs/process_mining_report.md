# Process mining on a real job shop (report section)

All numbers come from `process_mining/benchmark.py` and `process_mining/discover_sim.py` (Python + PM4Py + SimPy).
Full tables: `benchmark_results/BENCHMARK.md` and the CSVs next to it. Figures: `docs/figures/`.

## Data
- **Real log (primary):** 4TU "Production Analysis with Process Mining Technology" (Levy 2014,
  DOI 10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399). A precision CNC machining job shop, Jan–Mar 2012.
- **Preprocessing:** 4,543 rows → 2,462 stage visits for 225 work orders. 55 raw labels → 27 activities
  (machine numbers stripped, setup and production reports of the same step merged into one visit, 2,081 rows merged).
  Rework = the Rework flag or an activity named Rework / Fix. Waiting and working times are in clock hours
  (the shift calendar is not in the data). 22 cases start and 35 end at the log boundary; they are kept and checked
  in the sensitivity analysis.
- **Ground truth (internal validation):** the same pipeline runs on our simulated sheet-metal shop (300 orders,
  12 stages), where the problems are planted. There, Inductive Miner (noise 0.2) scores F1 0.962 (fitness 0.982,
  precision 0.942), the bottleneck found is CNC Bending, and the pipeline rediscovers **all 4 planted problems
  and all 3 planted route deviations**. This shows the method finds what is really there before we apply it to
  real data where the truth is unknown.

## Discovery: which model, and how we judge it
**Quality measures** (token-based replay, PM4Py):
- **Fitness:** can the model replay what the log shows? (1 = every step of every case fits)
- **Precision:** does the model allow only what was seen? (low = a "flower" model that allows almost anything)
- **F1:** harmonic mean of fitness and precision, our single ranking score.
- **Generalization:** will the model fit future cases, not just these?
- **Simplicity:** how readable the net is (fewer arcs and nodes per activity = higher).
- **Soundness:** the net can always finish, with no deadlocks (checked with Woflan; Inductive Miner is sound by construction).

**Selection rule:** highest F1 among sound models with simplicity ≥ 0.6; ties go to fewer arcs.

| Algorithm | Setting | Fitness | Precision | F1 | Sound | Verdict |
|---|---|---|---|---|---|---|
| Alpha Miner | none | 0.113 | 0.576 | 0.189 | no | Fails: cannot handle loops, rework and noise |
| Heuristics Miner | dependency 0.5 | 0.927 | 0.593 | 0.724 | no | Rejected: unsound |
| Heuristics Miner | dependency 0.7 | 0.955 | 0.472 | 0.632 | no | Rejected: unsound |
| Heuristics Miner | dependency 0.9 | 0.774 | 0.731 | 0.752 | no | Best F1, but unsound: replay unreliable |
| Inductive Miner (IMf) | noise 0.0 | 1.000 | 0.153 | 0.266 | yes | Flower model: fits everything, allows too much |
| Inductive Miner (IMf) | noise 0.1 | 0.991 | 0.301 | 0.462 | yes | |
| Inductive Miner (IMf) | noise 0.2 | 0.919 | 0.495 | 0.644 | yes | Runner-up: same F1, more arcs (170) |
| **Inductive Miner (IMf)** | **noise 0.3** | **0.893** | **0.504** | **0.644** | **yes** | **Chosen** (156 arcs, simplicity 0.600, generalization 0.752) |
| Inductive Miner (IMf) | noise 0.4 | 0.946 | 0.290 | 0.444 | yes | Too much filtered: precision drops |

**What the parameters do:** the Inductive Miner noise threshold drops infrequent paths before building the model,
trading fitness for precision (0.0 = keep everything). The Heuristics Miner dependency threshold keeps only arcs
with a strong A→B dependency; higher = fewer, stronger arcs. Alpha Miner has no parameters. The DFG view uses a
frequency filter (min path count 1 / 3 / 5 / 10) for readability only.

![Algorithm comparison on the 4TU log](figures/algorithms_4tu.png)

## Findings
- **The process is not standard.** 196 variants for 225 orders; the most common path covers only 4% of orders.
- **Bottleneck: Lapping.** 72.4 h average wait (P90 268 h) for 8.1 h of work. It stays the bottleneck across
  minimum-visit thresholds (10 / 30 / 50), time windows and boundary cleanup.
- **Rework is expensive.** Grinding Rework waits 115 h on average; 593 parts were rejected; inspection sends work
  back from Turning & Milling Q.C. to Turning & Milling 190 times.

![Process map of the 4TU shop (paths taken at least 8 times; red = bottleneck, dashed = loops back)](figures/process_map_4tu.png)

## Conformance
The 4TU data has no documented procedure, so orders are checked against the chosen discovered model
(conformance here measures how regular the shop is, not compliance with an SOP).
- **Alignments** (A* search, exact: they say which step was skipped or added): 199 of 225 orders aligned;
  **26 orders could not be aligned within the time limit** (the longest trace has 96 steps) and are left out.
  Average trace fitness **0.80**; 28% of the aligned orders fit the model exactly.
- **Token replay** (fast, approximate: says how much fits, not which step deviates): log fitness **0.893**.
  Alignments are lower because they count every deviation exactly; that is why we use them for diagnosis.
- Most frequent deviations: Laser Marking, Turning & Milling, Turning & Milling Q.C. and Packing skipped
  (26–31% of aligned orders); Grinding Rework as an unexpected step (10%).

## From mining to Promise Check
The Promise Check simulation is discovered from this log (`factory/promise_4tu.py`, record in `factory_4tu.yaml`):
capacity = distinct machines per activity, routes = real traces of the same part type, work times = sampled
reported work, waiting = sampled real waits × one calibrated delay factor. It was calibrated on orders before
1 Mar 2012 and tested on the **67 orders released after it**, never used in calibration: median lead time
**156 h simulated vs 138 h real**, rank correlation **0.73**. Per part type: Cable Head −4%, Bearing −5%,
Ballnut +48%. Good enough to rank risk and compare options, so Promise Check reports a probability and an
85%-safe date rather than one exact day.

![Discovered simulation vs real lead times](figures/sim_validation_4tu.png)

## Limitations
- Clock hours only (no shift calendar), so waits include nights and weekends.
- No due dates or prices in the data; due date = release + P75 lead time of the part type.
  Under this rule 65% of all 225 orders are on time (70% of the orders finished before 1 Mar 2012).
- No planned routing, so conformance measures how regular the shop is, not compliance with an SOP.
- 26 long orders are left out of the alignment results (time limit).
- Small part types (Piston, Spring, Spur Gear) have few orders and large simulation errors.
- ILP Miner was not benchmarked (team decision) and is not offered in the app.
