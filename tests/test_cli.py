"""Tests for the CLI transcript export (Member 4)."""
from helpdesk.cli import write_transcript


def test_write_transcript_formats_turns(tmp_path):
    history = [{"role": "user", "text": "my vpn drops"}, {"role": "bot", "text": "Which OS?"}]
    out = write_transcript(history, tmp_path / "sub" / "t.md", "Demo")
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# Demo")
    assert "**User:** my vpn drops" in text
    assert "```\nWhich OS?\n```" in text


def test_write_transcript_empty_history(tmp_path):
    out = write_transcript([], tmp_path / "empty.md")
    assert out.exists() and "# Live session" in out.read_text(encoding="utf-8")