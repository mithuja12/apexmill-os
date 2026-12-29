# Setting up the app for a factory

One copy per factory: its own folder or server, its own database, its own logins.

> **Not ready for a real customer yet.** The app still shows the 2012 sample records, with "today" fixed at 1 April 2012.
> Data upload comes next. The sample data may not be used
> commercially (4TU terms of use), so a paid copy must run on the factory's own records. Use these steps to try the logins.

## First start

1. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in:
   ```toml
   GEMINI_API_KEY = "this customer's key"
   SETUP_CODE = "a long code you make up"
   ```
   Leave `DEMO_LOGINS` out. The demo accounts then don't exist, and the app uses its own empty database.
2. Start the app: `.venv\Scripts\python -m streamlit run app.py`
3. Open it, enter the setup code and create the first factory manager.
4. Remove `SETUP_CODE` from the file. It is not needed again.

## Logins

- The factory manager adds people in **Work orders**, **Logins**. Each person gets a one-time password and chooses their own
  when they first sign in.
- To let a customer in, add a login with the role Customer and their company name. Then open the **Customers** tab and give them
  their orders. They see nothing until you do, and never another customer's orders.
- Forgotten password: the factory manager gives a new one-time password in the same place.
- The only factory manager is locked out: on the server, run
  `.venv\Scripts\python -m portal.reset_password <username>`
- Someone leaves: remove their login. They are signed out the next time they open or click anything.
- Five wrong passwords in a row lock a login for 5 minutes.

## Keep safe

- Back up `costing/db/factory.db`. It holds the logins and all updates to orders.
- Before putting the app online, use a host that provides https, so passwords can't be read on the way.
- To keep the database somewhere else, such as a host's permanent disk, set `APEXMILL_DB` to its full path.
