"""Smoke-test the Streamlit app with Streamlit's own AppTest runner (no browser needed)."""
import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402


def test_login_page_renders(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "ui.db"))
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert not at.exception
    assert any("Sign in" in t.label for t in at.tabs)


PAGES = ["pages/1_Add_Material.py", "pages/2_My_Notes.py", "pages/3_Practice_Quiz.py", "pages/4_Performance.py",
         "pages/5_Learning_Plan.py", "pages/6_Settings.py"]


@pytest.fixture
def signed_in(tmp_path, monkeypatch):
    from pathlib import Path

    from config import get_settings
    from database.connection import Database
    from orchestration.orchestrator import Orchestrator

    db = tmp_path / "ui.db"
    monkeypatch.setenv("DATABASE_PATH", str(db))
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    s = get_settings()
    orch = Orchestrator(s, Database(s.database_path))
    uid = orch.repo.create_user("student1", "Student One", "demo1234")
    sample = Path("sample_data/machine_learning_basics.pdf")
    orch.run_full_workflow(uid, orch.ingestion.from_upload(sample.name, sample.read_bytes()),
                           answer_fn=lambda q: {x.question_id: "not sure" for x in q.questions})
    return {"id": uid, "username": "student1", "display_name": "Student One"}


@pytest.mark.parametrize("page", ["app.py"] + PAGES)
def test_every_page_renders_with_data(signed_in, page):
    at = AppTest.from_file("app.py", default_timeout=60)
    at.session_state["user"] = signed_in
    at.run()
    if page != "app.py":
        at.switch_page(page).run()  # navigate inside st.navigation, like clicking the sidebar
    assert not at.exception, at.exception


def test_notes_page_has_no_depth_selector(signed_in):
    from pathlib import Path

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(app_path, default_timeout=60)
    at.session_state["user"] = signed_in
    at.run()
    at.switch_page("pages/2_My_Notes.py").run()
    assert not at.exception, at.exception
    assert all(widget.label != "Depth" for widget in at.selectbox)


