"""Tests für den commit-msg-Hook (scripts/check-commit-msg.py)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "check_commit_msg", Path(__file__).parent.parent / "scripts" / "check-commit-msg.py"
)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def test_valid_messages():
    assert hook.check("✨ feat(group): Layout pro Buch berücksichtigen") == []
    assert hook.check("♻️ refactor: Zuordnung aufteilen\n\nBody.") == []
    assert hook.check("♻ refactor: ohne Variation Selector") == []
    assert hook.check("Merge branch 'x'") == []


def test_unused_pair_rejected():
    assert hook.check("🌐 feat: Projektsprache Deutsch")
    assert hook.check("✨ chore: falscher Typ zum Emoji")


def test_format_rules():
    assert hook.check("feat: ohne Emoji")
    assert hook.check("📝 docs: mit Punkt.")
    assert hook.check("📝 docs: " + "x" * 70)
    assert hook.check("📝 docs: Betreff\nkeine Leerzeile")


def test_ai_attribution_rejected():
    assert hook.check("📝 docs: Text\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
