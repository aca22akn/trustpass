from datetime import date

import pytest

import scoring
import sources

TODAY = date(2026, 10, 13)
FRIDGE_RANGE = {"low": 1400, "high": 3500}


def _demo(name):
    for s in sources.load_fixtures()["suppliers"]:
        if s["quote"]["name"] == name:
            return sources.lookup_company(name, TODAY), s["quote"]
    raise KeyError(name)


# SIC fit may come from the LLM ("yes"/"no") or the fallback ("unclear"): bands must hold for all.
@pytest.mark.parametrize("fit", ["yes", "unclear", "no"])
def test_northgate_green(fit):
    c, q = _demo("Northgate Catering Equipment Ltd")
    r = scoring.score_supplier(c, q, fit, FRIDGE_RANGE, TODAY)
    assert r["total"] >= 70 and r["band"] == "green"


@pytest.mark.parametrize("fit", ["yes", "unclear", "no"])
def test_chillpro_amber(fit):
    c, q = _demo("ChillPro Direct Ltd")
    r = scoring.score_supplier(c, q, fit, FRIDGE_RANGE, TODAY)
    assert 40 <= r["total"] <= 69 and r["band"] == "amber"


@pytest.mark.parametrize("fit", ["yes", "unclear", "no"])
def test_frostdeal_red(fit):
    c, q = _demo("FrostDeal UK Ltd")
    r = scoring.score_supplier(c, q, fit, FRIDGE_RANGE, TODAY)
    assert r["total"] < 40 and r["band"] == "red"


def test_frostdeal_flags_are_explained():
    c, q = _demo("FrostDeal UK Ltd")
    sig = {s["signal"]: s for s in scoring.score_supplier(c, q, "no", FRIDGE_RANGE, TODAY)["signals"]}
    assert sig["Status & age"]["points"] == 5
    assert "Too good to be true" in sig["Price sanity"]["reason"]
    assert sig["Payment terms"]["points"] == 0 and "urgency" in sig["Payment terms"]["reason"]
    assert sig["Contact consistency"]["points"] == 0


def test_every_signal_has_points_max_reason():
    c, q = _demo("Northgate Catering Equipment Ltd")
    r = scoring.score_supplier(c, q, "yes", FRIDGE_RANGE, TODAY)
    assert sum(s["max"] for s in r["signals"]) == 100
    assert sum(s["points"] for s in r["signals"]) == r["total"]
    for s in r["signals"]:
        assert set(s) == {"signal", "points", "max", "reason"} and s["reason"]


def test_dissolved_company_scores_zero_status():
    c = {"found": True, "company_name": "OLD CO LTD", "company_status": "dissolved",
         "date_of_creation": "2000-01-01"}
    s = scoring.score_status_age(c, TODAY)
    assert s["points"] == 0 and "dissolved" in s["reason"]


@pytest.mark.parametrize("status", ["liquidation", "administration"])
def test_insolvent_statuses_zero(status):
    c = {"found": True, "company_status": status, "date_of_creation": "2000-01-01"}
    assert scoring.score_status_age(c, TODAY)["points"] == 0


def test_age_bands():
    def age(days):
        from datetime import timedelta
        c = {"found": True, "company_status": "active",
             "date_of_creation": (TODAY - timedelta(days=days)).isoformat()}
        return scoring.score_status_age(c, TODAY)["points"]
    assert (age(30), age(400), age(2000)) == (5, 15, 25)


def test_filing_health():
    assert scoring.score_filing({"found": True})["points"] == 20
    assert scoring.score_filing({"found": True, "accounts_overdue": True})["points"] == 10
    assert scoring.score_filing({"found": True, "accounts_overdue": True,
                                 "confirmation_overdue": True})["points"] == 0
    assert scoring.score_filing({"found": True, "has_insolvency_history": True})["points"] == 0


def test_price_bands():
    assert scoring.score_price(1500, FRIDGE_RANGE)["points"] == 20
    assert scoring.score_price(1000, FRIDGE_RANGE)["points"] == 10   # ~29% below
    assert scoring.score_price(700, FRIDGE_RANGE)["points"] == 0     # 50% below


def test_payment_terms():
    assert scoring.score_payment_terms("Card payment accepted")["points"] == 15
    assert scoring.score_payment_terms("Net 30 on invoice")["points"] == 10
    assert scoring.score_payment_terms("100% bank transfer")["points"] == 0
    assert scoring.score_payment_terms("card, pay today to secure")["points"] == 10


def test_missing_fields_do_not_crash():
    r = scoring.score_supplier(None, {}, "unclear", None, TODAY)
    assert r["band"] == "red"
    assert len(r["signals"]) == 6
    r2 = scoring.score_supplier({"found": True}, {"name": "X", "price": "abc"}, "bogus", None, TODAY)
    assert 0 <= r2["total"] <= 100


def test_not_found_company_without_key(monkeypatch):
    monkeypatch.setenv("CH_API_KEY", "")
    c = sources.lookup_company("Some Unknown Trader Ltd", TODAY)
    assert c["found"] is False and c["source"] == "demo"
    assert scoring.score_status_age(c, TODAY)["points"] == 0


def test_band_thresholds():
    assert scoring.band(70)["band"] == "green"
    assert scoring.band(69)["band"] == "amber"
    assert scoring.band(40)["band"] == "amber"
    assert scoring.band(39)["band"] == "red"
