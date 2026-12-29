# ApexMill OS

**[Try the live demo](https://apexmill-os.streamlit.app)**: choose a demo account on the sign-in page. If the app is asleep, wake
it and give it a minute.

A web app that helps a factory manager answer three questions:

- **What is holding up the factory?** It finds the station where orders wait longest.
- **Which orders will be late?** It forecasts a finish date for every open order, and tests ways to speed up a late one.
- **Can we accept this new order?** It gives the chance of delivering on time, and a safer date to offer if that chance is low.

It runs on a real production log: 225 work orders from a precision machining factory, January to March 2012.

**Built with:** Python, Streamlit, PM4Py (process mining), SimPy (simulation), pandas, SQLite and Google Gemini.

![Overview page: 12 of 33 open orders are likely to be late, and Lapping is the bottleneck](docs/screenshots/overview.png)

## Who uses it

| Role | What they see |
|---|---|
| Factory manager | Everything: overview, delivery check, bottleneck, causes of delay, all work orders, customers and logins |
| Project manager | Their own open orders, with a form to record finished steps, rework and holds |
| Customer | Only their own orders: progress, due date and expected date |

The factory manager creates every account. New accounts get a one-time password and must choose their own. Five wrong
attempts lock a login for five minutes, passwords are stored hashed, and each page checks the user's role.

## What it does

**Can we deliver?** Enter a part, a quantity and a date. The app simulates the order alongside all the work already in the
factory, 200 times, and recommends whether to accept, offer a later date, or refuse.

![Delivery check: a 70% chance by 16 April, so offer 28 April instead](docs/screenshots/can-we-deliver.png)

**Find the bottleneck.** See the average wait at each station and the open orders that need the slowest one next.

![Bottleneck page: orders wait 3 days at Lapping for about 8 hours of work](docs/screenshots/bottleneck.png)

**Help a late order.** The app tests four basic changes, such as moving the order to the front or adding a machine, plus
any combinations the AI suggests. It shows the days saved and which other orders would be delayed.

**Why orders are late.** Compares late and on-time orders. For example, 72% of orders that needed rework were late, against
23% of the rest.

**Work orders.** Project managers record finished steps, rework and holds, and every forecast updates.

**My orders, for customers.** The factory manager chooses which orders belong to which customer. Customers never see
machines, workers, internal notes or other customers' orders.

## The data

The log comes from a precision machining factory that makes parts such as ballnuts, cable heads and spur gears.

| | |
|---|---|
| Period | January to March 2012 |
| Work orders | 225, of which 33 were still open when the log ended |
| Raw rows | 4,543, cleaned into 2,462 station visits |
| Activities | 27, after merging machine numbers and spelling variants (55 before) |
| Machines and check stations | About 30 |

What the log shows:

- **Lapping is the bottleneck.** Orders wait 72 hours there on average, for about 8 hours of work.
- **Orders spend most of their time waiting:** 84% waiting, 16% being worked on.
- **There is no standard route.** The 225 orders took nearly 200 different paths through the factory.

## How it works

1. **Process mining** (PM4Py, pandas) turns the raw log into the real routes, waiting times and work times at each station.
   The bottleneck is the regular station with the longest average wait. Rework stations are reported separately.
2. **Simulation** (SimPy) replays the factory using those routes and times. The number of machines, the work times and the
   waits all come from the log. Running it 200 times gives a range of finish dates rather than one guess.
3. **The delivery check** recommends accepting an order when it has at least an 85% chance of being on time and delays no
   other order. Otherwise it offers the earliest date that is 85% safe, or advises against the order if there is none.
4. **Fixes are compared fairly.** Each order draws the same random times with and without a change, so the difference comes
   from the change and not from luck. Fixes that delay no other order are ranked first, then by days saved.
5. **AI** (Gemini) suggests which fixes to test and writes the explanations. Every number comes from the simulation. Without
   an API key, the app uses standard wording and still works.
6. **Updates** from the shop floor are stored in SQLite, never in the original log, and every forecast is worked out again.

The process mining methods and results are in [docs/process_mining_report.md](docs/process_mining_report.md).

## How well it works

The model learned from January and February orders and was tested on 67 orders from March.

| How the delivery date was promised | Broken promises, out of 67 | Extra days quoted (median) |
|---|---|---|
| Usual rule: the part's typical lead time (75th percentile) | 7 | – |
| ApexMill: the date the simulation is 85% sure of | 3 | 9.2 |
| Simple rule: 85th percentile lead time | 3 | 6.4 |

**The simple rule did as well as the simulation, with fewer extra days.** What the simulation adds is the ability to test
changes and to show the effect on other orders, which a fixed rule cannot do.

A typical order took 156 hours in the simulation and 138 hours in reality. Single orders can be much further off, so the
forecasts are a guide and not a guarantee.

## Limits

- The log has no customers. The company names in the demo are examples, and the orders are shared out between them.
- The log has no due dates, so they are estimated from each part's usual lead time.
- 22 of the 67 test orders may not have been finished when the log ended. They count as broken promises only when they were
  certainly late.
- The app works only with this dataset, and "today" is fixed at 1 April 2012, the day after the log ends.
- It has not been used in a working factory.

## Run it

You need Python 3.13 (the version it was tested with). These commands are for Windows PowerShell.

```powershell
git clone https://github.com/mithuja12/apexmill-os.git
cd apexmill-os
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
```

1. In `.streamlit/secrets.toml`, remove the `#` in front of `DEMO_LOGINS = "on"`. A Gemini key is optional.
2. Start the app, open http://localhost:8501 and choose a demo account. The first start downloads the dataset from
   4TU.ResearchData (1.4 MB). If that fails, see [data/external/README.md](data/external/README.md).

```powershell
.venv\Scripts\python -m streamlit run app.py
```

To run the tests (start the app once first, so the dataset is there):

```powershell
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q tests/
```

To check that the data, forecasts and AI connection all work:

```powershell
.venv\Scripts\python -m portal.syscheck
```

## Where things are

| Folder | What is in it |
|---|---|
| `app.py`, `pages/`, `portal/` | The app: pages, sign-in, accounts, customers and order updates |
| `factory/` | The simulation, delivery check, fix testing and backtest |
| `process_mining/` | Turning the log into routes, waits and the bottleneck |
| `rfq/` | The Gemini calls, the AI fix finder and the accept or refuse rule |
| `costing/` | The app's database, and the demo or real factory setting |
| `data/` | A simulated factory with known problems, used to test the process mining |
| `benchmark_results/` | Saved test results |
| `docs/` | Process mining report, demo script and setup guide |
| `tests/` | Automated tests |

## Data source

Levy, D. (2014). *Production Analysis with Process Mining Technology* (dataset). 4TU.ResearchData.
[doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399](https://doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399)

The dataset is not included here. The demo downloads it from the source. Its
[terms of use](https://doi.org/10.4121/resource:terms_of_use) require credit to the author and allow non-commercial use only.
