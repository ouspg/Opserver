"""Testit llm/kielikorjaus.py:lle — mitkä kurssit kieliketju fi → sv → en (#141) muutti."""
import json

import pytest

from llm import kielikorjaus


def _peppi(sisalto, otsikko=None):
    return {"contentList": [{"title": otsikko or {"valueFi": "Sisältö"}, "content": sisalto}]}


@pytest.mark.parametrize("ops, muuttui", [
    (_peppi({"valueFi": "Suomeksi", "valueSv": "På svenska"}), False),
    (_peppi({"valueFi": None, "valueSv": "På svenska"}), True),
    (_peppi({"valueFi": " ", "valueEn": "In English"}), True),
    (_peppi({"valueFi": "", "valueSv": None}), False),
    (_peppi({"valueFi": "Suomeksi"}, {"valueSv": "Innehåll"}), True),    # pelkkä otsikko
    (_peppi({"valueFi": ""}, {"valueSv": "Innehåll"}), False),           # tyhjä osio jää pois
    ({"contentList": [{"title": None, "content": None}]}, False),
    ({"content": {"fi": "Suomeksi", "sv": "På svenska"}}, False),
    ({"content": {"en": "In English"}}, False),                          # luettiin ennenkin
    ({"content": {"sv": "På svenska", "en": "In English"}}, True),
    ({"content": {"fi": " ", "en": "In English"}}, True),                # tyhjä fi peitti en:n
    ({"name": {"sv": "Namn"}}, False),                                   # ei kuvauksen kenttä
    ({"completionMethods": [{"description": {"sv": "Tentamen"}}]}, True),
    ({"completionMethods": [{"evaluationCriteria": {"sv": "0–5"}}]}, True),
    ({"completionMethods": None}, False),
    (["lista"], False),
])
def test_muuttiko_kieliketju(ops, muuttui):
    assert kielikorjaus.muuttiko_kieliketju(json.dumps(ops)) is muuttui


@pytest.mark.parametrize("ops", [None, "", "Pelkkää tekstiä"])
def test_ei_json_ei_muuttunut(ops):
    assert kielikorjaus.muuttiko_kieliketju(ops) is False


def test_etsi_hakee_jokaisen_kuvauksen_kerran_erissa(monkeypatch):
    haetut = []

    def hae(kidit):
        haetut.append(kidit)
        return [{"KID": k, "OpsKuvaus": json.dumps({"content": {"sv" if k % 2 else "fi": "x"}})} for k in kidit]

    monkeypatch.setattr(kielikorjaus, "_ERA", 2)
    monkeypatch.setattr(kielikorjaus.mallit, "hae_kurssit_idlla", hae)
    monkeypatch.setattr(kielikorjaus.uudelleenajo, "hae_ehdokkaat", lambda tid: ({1, 2, 3}, {3, 4, 5}))
    edistyminen = []
    assert kielikorjaus.etsi(1, lambda *a: edistyminen.append(a)) == ([1, 3], [3, 5])
    assert haetut == [[1, 2], [3, 4], [5]]
    assert edistyminen == [(2, 5), (4, 5), (5, 5)]
