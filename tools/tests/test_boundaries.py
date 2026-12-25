"""The rule itself, and that the check really finds a mistake."""
from check_boundaries import problems


def test_nobody_crosses_the_line():
    assert problems() == []


def test_a_wrong_import_is_found(tmp_path):
    for folder, code in {"chat": "def f():\n    from reader.media import Qbit", "assistant": "import coder.db", "tools": "from . import x\nimport agent"}.items():
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "a.py").write_text(code)
    assert [p.split(";")[0] for p in problems(tmp_path)] == [
        "chat/a.py:2: chat/ may not import reader", "assistant/a.py:1: assistant/ may not import coder", "tools/a.py:2: tools/ may not import agent"]
