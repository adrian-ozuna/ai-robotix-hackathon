from reviewer.verify.gate import VERIFICATION_FILENAME, VerificationReport
from reviewer.verify.passrate import main


def write(root, name, **kw):
    (root / name).mkdir()
    (root / name / VERIFICATION_FILENAME).write_text(VerificationReport(**kw).model_dump_json())


def test_table(tmp_path, capsys):
    write(tmp_path, "a", total=4, passed=4, failed=0)
    write(tmp_path, "b", total=4, passed=2, failed=2, by_reason={"unknown_id": 1, "quote_mismatch": 1})
    assert main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "| a | 4 | 4 | 0 | 100.0% | - |" in out
    assert "| b | 4 | 2 | 2 | 50.0% | quote_mismatch ×1, unknown_id ×1 |" in out
    assert "| **All** | 8 | 6 | 2 | 75.0% | quote_mismatch ×1, unknown_id ×1 |" in out


def test_empty(tmp_path, capsys):
    assert main([str(tmp_path)]) == 1
    assert "no 06_verification.json" in capsys.readouterr().out
