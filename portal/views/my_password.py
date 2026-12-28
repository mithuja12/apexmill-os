"""Every signed-in user: choose a new password. Shown first, on its own, after a one-time password."""
import streamlit as st

from portal import auth, store, ui

user = auth.require_role("factory_manager", "project_manager")
con = auth.get_con()

if user["must_change"]:
    ui.header("Choose your own password", "You signed in with a one-time password. Choose your own to continue.")
else:
    ui.header("My password", "Change the password you sign in with.")
if st.session_state.get("pw_flash"):
    st.success(st.session_state.pop("pw_flash"))

with st.form("my_password", clear_on_submit=True, width=460):
    current = st.text_input("One-time password" if user["must_change"] else "Current password", type="password",
                            autocomplete="current-password")
    new = st.text_input("New password", type="password", autocomplete="new-password",
                        help=f"At least {store.MIN_PASSWORD} characters. A few unrelated words work well.")
    again = st.text_input("New password again", type="password", autocomplete="new-password")
    if st.form_submit_button("Save new password", type="primary"):
        problem = store.password_problem(new, user["username"])
        checked, message = store.sign_in(con, user["username"], current)
        if checked is None:
            st.error("The current password is not right." if "Wrong" in message else message)
        elif problem:
            st.error(problem)
        elif new != again:
            st.error("The two new passwords are not the same.")
        elif new == current:
            st.error("Choose a password that is different from the current one.")
        else:
            store.set_password(con, user["username"], new)
            auth.remember(store.user(con, user["username"]))
            st.session_state["pw_flash"] = "Your password is changed."
            st.rerun()
