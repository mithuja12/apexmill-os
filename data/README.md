Simulated history. Regenerate it with `python data/generate_history.py` (default: 300 orders, seed 2026).
Columns are defined in `contracts.py` (`ORDER_COLUMNS`, `EVENT_LOG_COLUMNS`).

- `orders.csv`: one row per order. `due_date` is a naive sales quote (1.9 × average stage times, rush 1.5 ×,
  no queues or rework), so it shows how often promises are missed. About 33% are on time.
- `event_log.csv`: one row per stage visit (`case_id`, `activity`, `start_time`, `end_time`, `resource`, `is_rework`).
  `resource` is a machine id like `CNC Bending#1`, or `Supplier` / `Vendor` for outside work.

Simulated clock: 16 working hours per calendar day, starting 2026-09-01.
The 4 planted problems (factory.yaml) are visible in the data: press-brake queue, thin-sheet (<= 1.5 mm) rework,
outsourced passivation delay, rush orders jumping the queue.
