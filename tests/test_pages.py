"""Every page starts, says what it should, and survives whatever a visitor clicks or types."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent


def page(name: str) -> AppTest:
    at = AppTest.from_file(str(ROOT / "demos" / f"{name}.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def text(at: AppTest) -> str:
    assert not at.exception, at.exception
    return " ".join(str(e.proto) for e in at.main) + " ".join(m.value for m in at.markdown)


def test_fraud():
    at = page("fraud_model")
    first = text(at)
    assert "of 271 missed" in first and "healthy" in first
    at.button[0].click().run()
    assert text(at) != first                                    # another restart, other made-up numbers
    for option in at.selectbox[0].options:
        at.selectbox[0].select(option).run()
        text(at)


def test_release():
    at = page("release_check")
    assert "Invalid, no scores" in text(at) and "Stays off" in at.error[0].value
    for what, word, live in (("All went well", "Pass", True), ("The AI judge broke down 4 times", "tell", False),
                             ("Changed after the test", "Invalid", False), ("Worse at finding the source", "Fail", False),
                             ("Slightly worse, maybe chance", "A person decides", True)):
        at.button_group[0].set_value(what).run()
        assert word in text(at) and bool(at.success) == live, what
        at.toggle[0].set_value(False).run()
        assert not at.success, "nothing goes live without a signature"
        at.toggle[0].set_value(True).run()


def test_settings():
    at = page("training_settings")
    assert "1 problem" in text(at) and "KeyError" in text(at) and "data.instruction" in text(at)
    for typed in ("", "x = [", "data = 1", "[data]\n", "name = '<script>'", "[data]\nprompt_source = 'fixed'\n[training]\ngpus = 0"):
        at.text_area[0].set_value(typed).run()
        assert "<script>" not in text(at)


def test_scenes():
    at = page("driving_scenes")
    assert "80% found" in text(at) and "Invalid, no score" in text(at)
    at.toggle[0].set_value(True).run()
    assert "63% found" in text(at)
    at.multiselect[0].set_value([]).run()
    assert "Valid: 10 of 10" in text(at)
    at.multiselect[0].set_value([f"scene-0{i}" for i in range(1, 10)]).run()
    at.toggle[0].set_value(False).run()
    assert "Invalid" in text(at) and "1 of 10 scenes" in text(at)


def test_waiting():
    at = page("waiting_jobs")
    seen = set()
    for option in at.selectbox[0].options:
        at.selectbox[0].select(option).run()
        seen |= {w for w in ("Waiting will help", "Waiting won&#x27;t help", "Waiting may help") if w in text(at)}
    assert len(seen) == 3


def test_failures():
    at = page("failed_tests")
    assert "80% passed" in text(at) and "No pass rate yet" in text(at)
    at.button_group[0].set_value(["3 real mistakes"]).run()
    assert "92% passed" in text(at) or "93% passed" in text(at)
    at.button_group[0].set_value([]).run()
    assert "100% passed" in text(at)


def test_the_whole_site_starts():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception, at.exception


def test_the_copied_code_is_unchanged():
    import subprocess
    import sys

    assert subprocess.run([sys.executable, str(ROOT / "tools/sync.py"), "--check"]).returncode == 0
