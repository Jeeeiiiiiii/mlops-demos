"""One small site with a page per project. Run: streamlit run app.py"""
import streamlit as st

from demos import home

st.set_page_config(page_title="It says OK. Can I believe it?", page_icon=":material/fact_check:", layout="centered")
PAGES = [
    st.Page("demos/fraud_model.py", title="Healthy, and wrong", url_path="fraud"),
    st.Page("demos/release_check.py", title="Release check", url_path="release"),
    st.Page("demos/training_settings.py", title="Training settings", url_path="settings"),
    st.Page("demos/driving_scenes.py", title="Missing scenes", url_path="scenes"),
    st.Page("demos/waiting_jobs.py", title="Waiting GPU jobs", url_path="waiting"),
    st.Page("demos/failed_tests.py", title="Failed AI tests", url_path="failures"),
]
start = st.Page(home.show, title="All projects", url_path="home", default=True)
st.navigation([start, *PAGES], position="top").run()
