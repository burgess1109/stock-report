from pathlib import Path

from stock_report.config import finmind_token, read_env_file


def test_no_env_no_file_is_anonymous():
    assert finmind_token() is None


def test_reads_from_dotenv():
    Path(".env").write_text("FINMIND_TOKEN=abc\n")
    assert finmind_token() == "abc"


def test_env_var_takes_precedence(monkeypatch):
    Path(".env").write_text("FINMIND_TOKEN=abc\n")
    monkeypatch.setenv("FINMIND_TOKEN", "xyz")
    assert finmind_token() == "xyz"


def test_empty_value_is_anonymous():
    Path(".env").write_text("FINMIND_TOKEN=\n")
    assert finmind_token() is None


def test_empty_env_var_falls_back_to_dotenv(monkeypatch):
    Path(".env").write_text("FINMIND_TOKEN=abc\n")
    monkeypatch.setenv("FINMIND_TOKEN", "  ")
    assert finmind_token() == "abc"


def test_comments_quotes_and_export(tmp_path):
    p = tmp_path / "x.env"
    p.write_text('# 註解\n\nexport FINMIND_TOKEN="q t"\nOTHER=1\nbroken line\n')
    assert read_env_file(p) == {"FINMIND_TOKEN": "q t", "OTHER": "1"}


def test_example_file_is_valid_and_empty():
    example = Path(__file__).resolve().parents[1] / ".env.example"
    assert read_env_file(example) == {"FINMIND_TOKEN": ""}
