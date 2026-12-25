"""Testit llm/erakutsu.py:lle — jaettu erän kutsu + uusintayritys."""
import json
from unittest.mock import patch
import pytest
from llm import erakutsu


def _jasenna(teksti):
    return json.loads(teksti)


def test_kysy_json_ok_ja_uusinta():
    with patch("llm.erakutsu.kutsu.kysy", return_value='[{"id": 1}]') as kysy:
        assert erakutsu.kysy_json("v", "j", "p", _jasenna, " OHJE", asetelma={"Malli": "m"}, vaihe="luokittelu") == ([{"id": 1}], "ok")
    assert kysy.call_count == 1
    # viallinen JSON tai tyhjä vastaus (kutsu nostaa ValueError) → yksi uusinta ohjeella
    for eka in ("ei jsonia", ValueError("LLM palautti tyhjän vastauksen")):
        with patch("llm.erakutsu.kutsu.kysy", side_effect=[eka, '[{"id": 2}]']) as kysy:
            assert erakutsu.kysy_json("v", "j", "p", _jasenna, " OHJE", asetelma={"Malli": "m"}, vaihe="luokittelu") == ([{"id": 2}], "uusinta")
        assert kysy.call_args.args[0] == "v OHJE"


def test_kysy_json_uusinnan_virhe_nousee():
    with patch("llm.erakutsu.kutsu.kysy", side_effect=["x", "y"]):
        with pytest.raises(json.JSONDecodeError):
            erakutsu.kysy_json("v", "j", "p", _jasenna, " OHJE", asetelma={"Malli": "m"}, vaihe="luokittelu")


def test_rakenna_viesti_hakee_esitietojen_nimet_kerran_erassa():
    """Linkitettyjen esitietojen nimet: yksi kysely koko erälle, ei kurssikohtaisia."""
    def ops(gid):
        return json.dumps({"compulsoryFormalPrerequisites": [
            {"prerequisites": [{"type": "CourseUnit", "courseUnitGroupId": gid}]}]})
    taydet = [{"KID": 1, "KurssiNimi": "A", "OpsKuvaus": ops("g1")},
              {"KID": 2, "KurssiNimi": "B", "OpsKuvaus": ops("g2")}]
    with patch("llm.erakutsu.mallit.hae_kurssit_idlla", return_value=taydet), \
         patch("llm.erakutsu.mallit.hae_kurssinimet_ryhmille",
               return_value={"g1": "T1 Eka", "g2": "T2 Toka"}) as nimet:
        viesti = erakutsu.rakenna_viesti([{"KID": 1}, {"KID": 2}], "KEHOTE ")
    nimet.assert_called_once_with({"g1", "g2"})
    assert "- T1 Eka" in viesti and "- T2 Toka" in viesti
