# ApexMill OS

A web app that helps a factory manager answer three questions:

- **What is holding up the factory?** It finds the station where orders wait longest.
- **Which orders will be late?** It forecasts a finish date for every open order, and tests ways to speed up a late one.
- **Can we accept this new order?** It gives the chance of delivering on time, and a safer date to offer if that chance is low.

It runs on a real production log: 225 work orders from a precision machining factory, January to March 2012.

![Overview page: 12 of 33 open orders are likely to be late, and Lapping is the bottleneck](docs/screenshots/overview.png)

## What it does

**Can we deliver?** Enter a part, a quantity and a date. The app simulates the order alongside all the work already in the
factory, 200 times, and recommends whether to accept, offer a later date, or refuse.

![Delivery check: a 69% chance by 16 April, so offer 2 May instead](docs/screenshots/can-we-deliver.png)

**Find the bottleneck.** See the average wait at each station and the open orders that need the slowest one next.

![Bottleneck page: orders wait 3 days at Lapping for about 8 hours of work](docs/screenshots/bottleneck.png)

**Help a late order.** The app tests four basic changes, such as moving the order to the front or adding a machine, plus
any combinations the AI suggests. It shows the days saved and which other orders would be delayed.

**Why orders are late.** Compares late and on-time orders. For example, 72% of orders that needed rework were late, against
23% of the rest.

**Work orders.** Project managers record finished steps, rework and holds, and every forecast updates.

**My orders, for customers.** A customer signs in and sees only their own orders: progress, due date and expected date.
They don't see machines, workers, internal notes or other customers.

## How it works

1. **Process mining** (PM4Py, pandas) turns the raw log into the real routes, waiting times and work times at each station.
2. **Simulation** (SimPy) replays the factory using those routes and times, and gives a range of finish dates rather than
   one guess.
3. **Fixes are compared fairly.** Each order draws the same random times with and without a change, so the difference comes
   from the change and not from luck.
4. **AI** (Gemini) suggests which fixes to test and writes the explanations. Every number comes from the simulation. Without
   an API key, the app uses standard wording and still works.

Sign-in has three roles (factory manager, project manager and customer), one-time passwords for new accounts, a lockout after five wrong attempts, and hashed passwords.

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
git clone https://github.com/mithuja12/mavik-smart_manufacturing_platform.git
cd mavik-smart_manufacturing_platform
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
```

1. Download the dataset and save it as `data/external/Production_Data.csv`. The steps are in
   [data/external/README.md](data/external/README.md).
2. In `.streamlit/secrets.toml`, remove the `#` in front of `DEMO_LOGINS = "on"`. A Gemini key is optional.
3. Start the app, open http://localhost:8501 and choose a demo account:

```powershell
.venv\Scripts\python -m streamlit run app.py
```

To run the tests:

```powershell
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q tests/
```

## Where things are

| Folder | What is in it |
|---|---|
| `app.py`, `pages/`, `portal/` | The app: pages, sign-in, accounts and order updates |
| `factory/` | The simulation, delivery check, fix testing and backtest |
| `process_mining/` | Turning the log into routes, waits and the bottleneck |
| `rfq/` | The Gemini calls and the AI fix finder |
| `benchmark_results/` | Saved test results |
| `tests/` | Automated tests |

## Credits

- Built by [mithuja12](https://github.com/mithuja12) and Bhoomika S. It began as a two-person hackathon project.
- Data: Levy, D. (2014). *Production Analysis with Process Mining Technology* (dataset). 4TU.ResearchData.
  [doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399](https://doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399).
  It is not included here. Download it from the source, under its terms of use.
