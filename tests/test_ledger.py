from givingmap import ledger


def test_record_sums_within_a_month_and_a_new_month_starts_at_zero(tmp_path):
    path = tmp_path / "spend.json"
    assert ledger.month_total(path, "2026-12") == 0
    assert ledger.record(path, "2026-12", 6.38) == 6.38
    assert ledger.record(path, "2026-12", 1.5) == 7.88
    assert ledger.month_total(path, "2027-01") == 0
    assert ledger.record(path, "2027-01", 0.25) == 0.25
    assert ledger.month_total(path, "2026-12") == 7.88
