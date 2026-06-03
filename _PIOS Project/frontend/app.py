import os
import streamlit as st

st.set_page_config(page_title="PIOS", layout="wide")

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")

st.sidebar.title("PIOS")
st.sidebar.caption(API_BASE_URL)

# Simple routing
page = st.sidebar.selectbox(
    "Navigate",
    [
        "Dashboard",
        "Career Center",
        "Learning Center",
        "Research Center",
        "Knowledge Base",
        "Goals",
        "Job Applications",
        "Analytics",
        "Settings",
    ],
)

if page == "Dashboard":
    st.title("Dashboard")
    st.info("Login required for full functionality. Use Settings to create/login.")

elif page == "Settings":
    st.title("Settings")
    st.caption("JWT auth for a single user initially.")

    with st.form("auth_form"):
        st.write("Create or login")
        username = st.text_input("Username", value="demo")
        password = st.text_input("Password", value="demo123", type="password")
        mode = st.radio("Mode", ["Create User", "Login"], horizontal=True)
        submit = st.form_submit_button("Submit")

    if submit:
        import requests

        try:
            if mode == "Create User":
                r = requests.post(
                    f"{API_BASE_URL}/auth/register",
                    json={"username": username, "password": password},
                    timeout=30,
                )
            else:
                r = requests.post(
                    f"{API_BASE_URL}/auth/login",
                    data={"username": username, "password": password},
                    timeout=30,
                )
            if r.ok:
                data = r.json()
                st.success("Success")
                if "access_token" in data:
                    st.session_state["token"] = data["access_token"]
            else:
                st.error(r.text)
        except Exception as e:
            st.exception(e)

    token = st.session_state.get("token")
    if token:
        st.success("Logged in")

else:
    st.title(page)
    st.warning("Basic UI skeleton. Full CRUD comes from backend APIs.")

