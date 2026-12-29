# ApexMill OS

Shows a factory its bottleneck, its late orders, and whether a new order can be delivered on time **before** accepting it.
Python + Streamlit + Gemini + SimPy + PM4Py + pandas + SQLite. Main data: the real 4TU production log.

## Hard rules
- Gemini does extraction (RFQ/drawing → `OrderSpec`) and explanations (`LateOrderFacts` → text) only.
  All numbers, predictions and probabilities come from Python, SimPy and PM4Py.
- `contracts.py` and `factory.yaml` are used across modules. Change them with care; add fields, never rename or remove them.
- Prioritise a working end-to-end demo. No new dependencies beyond `requirements.txt` without agreement. Don't rewrite working code.
- Never commit `.env`, `.streamlit/secrets.toml` or API keys. The Gemini key belongs to the app: `GEMINI_API_KEY` in the
  git-ignored `.streamlit/secrets.toml` (copy `secrets.toml.example`), read at startup. No page asks for it.

## Modules
| Path | What it holds |
|---|---|
| `app.py`, `pages/`, `portal/` | Pages, sign-in, roles, customers, order updates, shared UI |
| `factory/` | Simulation, Promise Check, fix testing, backtest, order updates |
| `process_mining/` | Log cleaning, bottleneck, process maps, benchmark |
| `rfq/` | Gemini calls, fix-finding agent, decision rule, app settings |
| `costing/` | App database, demo or real factory mode, product catalogue |
| `data/` | Simulated 300-order history |
| `contracts.py`, `factory.yaml` | Shared data types and the simulated shop's definition |

## Factory and process mining interfaces (use these, don't reimplement)
- `factory.promise.run_promise_check(spec: OrderSpec, n_runs=200, improvements=None) -> SimResult`
  (~1.5–3 s). Improvement keys come from `factory.yaml` `improvements`.
- Unknown materials raise `factory.promise.UnknownMaterialError` (only factory.yaml grades: SS 304 / 316 / 430).
- Real orders already in the factory: `factory.promise.live_order(...)` → pass as `run_promise_check(live_orders=[...])`.
  The Promise Check page does this for every open portal project (`factory.promise_view.portal_live_orders()`,
  reads `portal.store` only), so "orders pushed late" and the late-risk table can name P-1001… projects.
- `factory.promise.today()`: the simulated factory's current date. Default date pickers to it, not the real clock.
- `factory.promise.probability_by(result, date)`, `earliest_safe_date(result, 0.85)`.
- `factory.promise.explanation_facts(spec, result, details)` → dict for Gemini (the Promise Check "why").
- `process_mining.analysis.late_order_facts(order_id, ev, orders, stats)` → `LateOrderFacts` (why a past order was late).
- Streamlit session keys: `st.session_state["order_spec"]` = `OrderSpec` (RFQ page sets it; Promise Check reads it),
  `st.session_state["promise_facts"]` = facts dict (Promise Check sets it; Gemini explainer reads it).
- Two simulated worlds: `data/*.csv` is the 300-order history (Process Map, similar jobs);
  Promise Check uses a fixed backlog of 60 current orders (`factory.promise.existing_orders()`).
- Self-check: `.venv\Scripts\python -m tests.check_factory`. Regenerate data: `python data/generate_history.py`.
- History routes: `data.generate_history.history_orders()` = `make_orders` + `assign_routes` (part-family routes,
  repeat orders skip Engineering Review, planted deviations in `DEVIATIONS`). `factory/impact.py` replays the same
  orders. The Promise Check backlog still uses `make_orders` alone (unchanged).
- Process Mining Lab: engine `process_mining/mining.py` (no Streamlit: `history_log()`/`live_log()`, `LogFilter`,
  `ALGORITHMS` + `discover()` for DFG/Alpha/Heuristics/Inductive (ILP dropped 17 Dec, not benchmarked), `quality()`, `compare_algorithms()`,
  sweeps, `reference_model()` (the SOP as a process tree), `alignment_diagnostics()`,
  `token_replay_diagnostics()`, `timing_deviations()`, `performance_edges()`, `resource_stats()`,
  `handover_network()`, `root_causes()`, `*_to_dot()` renderers). Streamlit glue and caching in
  `process_mining/lab.py`; pages `portal/views/mining_*.py`. Tests: `tests/test_process_mining.py`.
- Benchmark (internal + external validation): `process_mining/benchmark.py`. Generic on any standard log:
  `load_shop()` (working hours), `load_4tu()` (real 4TU job-shop log, clock hours, file in `data/external/`,
  git-ignored, see its README), `stage_stats_generic`, `bottleneck`, `variants`, `dfg_edges`,
  `compare_algorithms` (Alpha / Heuristics / IMf sweeps with soundness), `select_model`, `conformance`,
  `sensitivity`, `validate_shop`, `validate_4tu`. `python -m process_mining.benchmark` writes
  `benchmark_results/` (CSVs, `summary.json`, `BENCHMARK.md`, takes a few minutes); the UI reads them with
  `load_results()`. Tests: `tests/test_benchmark.py`.
- **17 Dec: the REAL 4TU log is the PRIMARY data** (Levy 2014, DOI 10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399,
  `data/external/Production_Data.csv`, git-ignored, never commit). The synthetic shop (`data/*.csv`) is kept only as
  ground truth (planted problems) and as a fallback when the CSV is missing.
  - `process_mining.mining.real_log()` -> (events, cases) in the same shape as `history_log()`; lab source key
    `"4tu"` (default), `"history"` (simulated shop), `"live"`. Process Map has a Real / Simulated toggle (Real default).
  - `factory/promise_4tu.py`: simulation discovered from the log. Capacity = distinct resources per activity, routes =
    real traces of the same part type (variant replay), work = sampled busy hours (per part when >= 10 samples,
    scaled by sqrt(qty / median qty)), non-queue delay = sampled real waits x `delay_factor()` (one parameter,
    calibrated on Jan–Feb orders by median |log error|, tested on March orders: `validate()`).
    `CUTOFF` = 2012-03-01 (train/test split; today is `TODAY`, 2012-04-01, see below); `backlog()` = work orders open that day with their remaining real steps;
    `due_date_rule(part, release)` = release + P75 lead time of the part (all parts if < 5 orders): used everywhere.
    `run_promise_check(spec, n_runs, improvements, details)` returns the usual `SimResult` (~3 s cold);
    `spec.part_name` = a 4TU part type, `material` ignored (use ""). Improvements: `add_bottleneck_machine` (Lapping),
    `add_second_bottleneck_machine`, `faster_rework`. `explanation_facts()` for Gemini.
  - UI: `factory/promise_4tu_view.py`; `pages/3_Promise_Check.py` uses it when the CSV exists, else the shop view.
  - `python -m process_mining.discover_sim` writes `factory_4tu.yaml` (record of the discovered model) and
    `benchmark_results/4tu_sim_validation.csv|json`, `4tu_sim_calibration.csv`. Tests: `tests/test_4tu.py`.
- Shared UI helpers: `portal/ui.py` (`header`, `answer`, `figures`, `bars`, `kpis`, `explain`, `inr`, `nav_cards`, `factory_line`, and for
  mining pages `MiningPage(step).finding(...)`, which fills the 5-step journey rail); theme (fonts, light/dark
  palettes, chart colours) in `.streamlit/config.toml`; logo in `portal/assets/`.

## Run
```
pip install -r requirements.txt
streamlit run app.py
# optional: copy .streamlit/secrets.toml.example to .streamlit/secrets.toml, add the Gemini key, then start the app
```

## App interfaces (use these, don't reimplement)
- `rfq.clock.today()`: one date for the whole app (calls `factory.promise.today()`, falls back to the real date).
- `costing.catalog`: SQLite product catalogue + pricing. `connect()`, `products()`, `match_product()`,
  `merge_features()`, `price(con, features, qty, margin, route) -> Price` (unknown grade raises), `save_quote()`.
  Grades: SS 304 / SS 316 / SS 430 only. DB file `costing/db/apexmill.db` is created on first run (not committed).
- 17 Dec: RFQ extraction and quoting REMOVED (pages/1_RFQ_Quote.py, rfq/extract.py, rfq/samples, rfq/cache).
  `costing/catalog.py` stays only as the portal DB (users, settings). The focus is process mining + Promise Check.
- Promise Check decision and explanation: `rfq.promise_slots.render_verdict(spec, result)` (Accept / Renegotiate /
  Reject: accept if P(on time by requested date) >= 0.85 and no current order pushed late; renegotiate if an
  85%-safe date exists; else reject; `decide()` is the pure rule) and `render_explanation()` (reads `promise_facts`).
- Factory manager navigation (18 Dec, plain-language UI): Today (Overview = landing page, Can we deliver?),
  Improve (Find the bottleneck = `pages/2_Process_Map.py`, Why orders are late = `portal/views/fm_why_late.py`),
  Records (Work orders). 28 Dec: the Process mining section (Discovery, Conformance) was removed from the
  app; the manager only needs the bottleneck. Manager pages use no simulation/mining jargon, diagrams or decoration:
  one main answer (`ui.answer`), key numbers (`ui.figures`), labelled bars (`ui.bars`); amber = bottleneck,
  red = late, green = good. Discovery, Conformance, Event log, Variants and
  performance, Resources and root cause, Validation and backtest (`portal/views/analyst_validation.py`) and
  Simulated shop are kept as files but are not in the sidebar (their content is in the slides).
- `portal.store.event_log(con)`: project-manager updates as an event log in `EVENT_LOG_COLUMNS` format.
- Roles and routing live in `app.py` (`st.navigation`): only the factory manager sees Process Map, Promise Check,
  RFQ / Quote and Process and Optimisation.
- 28 Dec, **demo or real factory** (`costing/mode.py`): `DEMO_LOGINS = "on"` in secrets.toml shows the demo accounts and uses
  `costing/db/apexmill.db`; otherwise there are no demo accounts and the app uses `costing/db/factory.db`. First start of a real
  copy needs `SETUP_CODE`. Logins (`portal/store.py`): one-time passwords (`must_change`), lockout after 5 wrong attempts, sessions
  end when a password changes or a login is removed (`stamp`). Setup guide: `docs/customer_setup.md`. Tests: `tests/test_logins.py`;
  `tests/conftest.py` keeps tests on the demo setup.
- 29 Dec: `run_promise_check` uses paired runs too (`_simulate_paired`, one random stream per order), so a rush flag or an
  improvement never looks worse by chance. `simulate()` (validation, backtest) is unchanged. Gemini calls stop after `llm.TIMEOUT_S`.
- Tests: `python -m pytest -q tests/`.
- Gemini key and model: `rfq.llm.api_key()` and `model_name()` read GEMINI_API_KEY / GEMINI_MODEL, which Streamlit loads
  from `.streamlit/secrets.toml`; all Gemini calls must go through `rfq.llm`. `rfq.settings` (`get`/`put`/`delete`, table
  `app_settings`) holds other app settings only. There is no Settings page: the system
  check is a command for whoever runs the app, `python -m portal.syscheck`.
- **Customers** (29 Dec): role `customer` sees only "My orders" (`portal/views/customer_orders.py`). `portal/customers.py` keeps
  which company an order belongs to (`rfq.settings` key `customer_orders`): in the demo the 225 orders are shared between three
  example companies, in a real copy an order has no customer until the factory manager gives it to one (Work orders, Customers
  tab). `customers.split()` picks the only columns a customer may see. Tests: `tests/test_customers.py`.
- Roles (17–18 Dec):
  Project managers see "My Work Orders" (`portal/views/pm_projects.py`): the real 4TU work orders open on the cutoff
  day, assigned to PMs by part type (`factory.promise_4tu_view.pm_of_part`), with P(late) from `open_orders()`
  (shared with the Factory Overview). The factory manager's "Work Orders and Accounts" (`portal/views/fm_projects.py`) lists all 225 4TU work orders, PM workload, part-type reassignment (saved in `rfq.settings` key `pm_part_overrides`) and all logins.
- 18 Dec: **backtest** `factory/backtest_4tu.py` (`python -m factory.backtest_4tu` -> `benchmark_results/4tu_backtest.*`):
  67 real March orders, usual promise (P75 rule) vs ApexMill 85%-safe promise (simulated at each order's release,
  route sampled from its part's history) vs a static P85 rule; censored orders counted late only when certainly late.
  Result: 7 vs 3 vs 3 broken promises; the static rule matches the simulation with fewer extra days (reported as is).
- 18 Dec: **action agent "Find a fix"** on the Factory Overview (`portal/fix_panel.py`). `rfq/agent.find_fix(order_id)`:
  Gemini proposes fixes ONLY from `factory.fixes_4tu.actions()` (prioritise, faster rework, +1 machine at the 1st/2nd
  bottleneck); `fixes_4tu.evaluate()` tests each with paired runs (one random stream per order, `_simulate_crn`, so
  differences are the action, not noise; `promise_4tu.simulate` is unchanged); `rank()` = no side effects first,
  then days saved, then cheaper kind; every single action is always tested, whatever Gemini proposes; Gemini words the recommendation from those numbers (template without a key).
  Tests: `tests/test_agent.py`.
- 18 Dec evening: **today = 1 Apr 2012** (`promise_4tu.TODAY`, the day after the log ends). The open orders
  (`open_ids()`: active in the last week, not ended at Final Inspection/Packing; 33 real orders) are a real forecast;
  their remaining steps come from `remaining_route()` (most common continuation of the same part). `CUTOFF` (1 Mar)
  stays the train/test split, so calibration, validation and the backtest are unchanged. The simulation clock
  (`_h`, `to_date`) starts at TODAY. `open_orders()` now uses paired runs (`fixes_4tu._runs`, 200 runs), so an update
  to one order moves only what it really affects.
- **Updates** (`factory/updates_4tu.py`, table `order_updates_4tu` in the portal DB; the CSV is never changed):
  step finished / sent back for rework / on hold N days, applied in `promise_4tu.backlog()`; every forecast cache
  is keyed on `updates_4tu.version()`. UI: `portal/update_panel.py` on My Work Orders (PMs) and Work orders (FM),
  with a "what changed" summary (Gemini words the before/after numbers; template without a key) and a demo reset
  ("Undo all updates"). Tests: `tests/test_updates.py` (in-memory DB).
