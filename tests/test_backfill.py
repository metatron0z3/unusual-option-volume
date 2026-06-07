from uov_mcp.backfill import release_date_from_variants


def test_release_date_from_variants_accepts_short_year():
    assert release_date_from_variants(["01-02-26"]) == "2026-02-01"


def test_release_date_from_variants_accepts_long_year():
    assert release_date_from_variants(["01-02-2026"]) == "2026-02-01"
