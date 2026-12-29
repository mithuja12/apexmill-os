# Demo script (about 4 minutes)

## Before you start

1. The factory data file is in `data/external/Production_Data.csv` (see the README in that folder).
2. `.streamlit/secrets.toml` has the Gemini key and `DEMO_LOGINS = "on"` (copy `secrets.toml.example`).
3. Start the app: `.venv\Scripts\python -m streamlit run app.py`, then open http://localhost:8501.
4. In a second terminal, run the system check: `.venv\Scripts\python -m portal.syscheck`. Every line should say OK.
5. Sign in as the factory manager and open **Overview**, **Find the bottleneck** and **Can we deliver?** once, so they load quickly in the demo.
   Then sign out.

## The demo

| Time | Page | Do | Say |
|---|---|---|---|
| 0:00 | Sign in | Point at the picture, then click **Factory manager** | "In most factories, work piles up in front of one machine. This app shows the manager which one, and what to do about it." |
| 0:20 | **Overview** | Point at the three numbers at the top | "This is a real machining factory, on 1 April 2012. 12 of its 33 open orders are likely to be late, and 8 are already past their due date." |
| 0:45 | **Overview** | Point at the amber box and the bars | "Lapping is the bottleneck. Orders wait about 3 days there for about 8 hours of work." |
| 1:05 | **Find the bottleneck** | Show the orders that need Lapping next | "These are the 6 open orders that need that station next, with the earliest due date first." |
| 1:30 | **Why orders are late** | Point at the first box | "Orders that need rework are late three times as often: 72%, against 23% for the rest." |
| 1:50 | **Overview**, Help a late order | Choose **Case 61**, click **Find a fix** | "The app tests each change before suggesting it. For this order, doing the rework faster finishes it about 4 days sooner, and no other order is delayed." |
| 2:30 | **Can we deliver?** | Keep **Ballnut**, **25**, **16/04/2012**. Click **Check this order** | "A customer wants 25 ballnuts by 16 April. Should we say yes?" |
| 2:45 | **Can we deliver?** | Read the amber box, then the Why text | "Not by 16 April. There is only a 70% chance. Offer 28 April, when we are at least 85% sure. AI writes this explanation, but every number is calculated from the factory's own records." |
| 3:20 | **Work orders** | Click through the five tabs | "Every order, updates from the shop floor, and who manages what, in one place." |
| 3:30 | Sign out, then **Customer** | Point at the main answer | "The customer sees only their own orders and when to expect them, so they don't have to call. The company names are examples." |
| 3:40 | Any page | Finish | "The manager sees the problem, the reason and the next step, without needing to be a data expert." |

## Questions you may get

- **Is the data real?** Yes. 225 work orders from a real machining factory, January to March 2012 (Levy, 4TU.ResearchData).
- **Where do the due dates come from?** They are estimated from how long each part usually takes, because the records
  don't include them.
- **Can the forecast be trusted?** We tested it on 67 March orders it had not seen. A typical order took 156 hours in the
  forecast and 138 hours in reality. Single orders can still be far off, so use it as a guide, not a guarantee.
- **Does it work without AI?** Yes. Without a Gemini key, the explanations use standard wording and the numbers stay the same.
- **Why not just buy another Lapping machine?** The app can test that under "Would a change in the factory help?". For the
  ballnut order, one more machine makes almost no difference to the chance of finishing on time.

## If something goes wrong

- **A number is different:** read the one on the screen. Updates entered under Work orders change the forecasts.
  To reset them, open **Work orders**, **Update an order**, **Updates entered**, then **Undo all updates**.
- **The AI is slow or offline:** carry on. The app falls back to standard wording.
