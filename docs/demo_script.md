# Demo script (about 5 minutes)

Before: `streamlit run app.py`. The 4TU file must be in `data/external/Production_Data.csv` (see its README), and the
Gemini key in `.streamlit/secrets.toml`. Check the Process Map header says **225 real work orders**.

| Time | Screen (sidebar name) | Do | Say |
|---|---|---|---|
| 0:00 | Sign-in | Sign in as **fm / fm@2026** | "Before a factory accepts an order, we check whether it can really deliver it." |
| 0:20 | **Process Map** | Point at the KPIs and the red Lapping node | "225 real work orders from a CNC job shop. 65% of all orders on time. Lapping is the bottleneck: 72 h average wait for 8 h of work." |
| 0:50 | **Process Map** | Move the "Hide paths" slider down to 1, then back up | "This is the real spaghetti: 196 paths for 225 orders. Dashed orange lines loop back: inspection sends work back to Turning & Milling 190 times." |
| 1:20 | **Event Log** | Show the KPIs and the log table | "The raw material: one row per step, from 4,543 rows of the real log." |
| 1:40 | **Discovery** | Show the algorithm comparison | "We compared Alpha, Heuristics and Inductive Miner with their settings. Heuristics scores higher but its nets can deadlock; Inductive at noise 0.3 is the best sound model." |
| 2:20 | **Conformance** | Show the top deviations | "Which orders skip or add steps: Laser Marking and Packing are skipped in about 30% of orders." |
| 2:45 | **Variants & Performance** | Show the waiting times | "Where time is lost between steps." |
| 3:00 | **Resources & Root Cause** | Show the root-cause tab | "What makes orders late." |
| 3:20 | **Promise Check** | Part type **Ballnut**, quantity **25**, due **16 Mar 2012**; **Run Promise Check** | "200 simulations of this real factory, built from the same log, loaded with the 49 orders open on 1 Mar 2012." |
| 3:45 | Promise Check result | Read 70% on time, safe date **23 Mar**, decision **Renegotiate** | "70% isn't enough to promise. Offer 23 March instead, and no current order gets pushed late." |
| 4:10 | Promise Check, step 4 | Keep **+1 machine at Lapping** selected | "If we fix the bottleneck that process mining found: 75% on time, and the safe date moves 2 days earlier." |
| 4:30 | **Process Map**, bottom | Scroll to "Can the discovered simulation be trusted?" | "We tested it on 67 March orders it never saw: 156 h simulated vs 138 h real, rank correlation 0.73. And on our simulated shop it finds all 4 planted problems." |

Backup: if the 4TU file is missing, the app falls back to the simulated shop; say so and continue.
Numbers above are from the 17 Dec run; if a screen shows a slightly different number, read the screen.
