"""Vertailuajo ("ei muutoksia") oikeaa MySQL:ää vasten: vain vertailuun lisätyn mallin
tulokset tallentuvat, mutta tutkimuksen päätökset, vastaukset ja luvut pysyvät ennallaan.
Ajetaan ./testit/selaintesti.sh:lla (oma kertakäyttökanta)."""
import json

import pytest

from testit.selain.test_vastaukset_kanta import (  # noqa: F401 — db on fixture
    A, B, LISTA, LUOKKA, PISTEET, TID, _korjaa, _rivit, _vastaa, db,
)

V = {**B, "VainVertailu": 1}
TUTKIMUS = {"TID": TID, "Luokittelukehote": "k", "Arviointikehote": "a"}


def _tulokset(k):
    """Kaikki, mitä raportti, WebUI ja CLIUI näyttävät tutkimuksen tuloksina."""
    from raportti import kysymystilastot, llmraportti
    from tietokanta import mallit
    k.execute("SELECT * FROM Kurssiluokitus WHERE TID = %s ORDER BY KID", (TID,))
    return {
        "luokitukset": k.fetchall(),
        "vastaukset": mallit.hae_vastaukset(TID),
        "tiivisteet": mallit.hae_vastaus_tiivisteet(TID),
        "tilastot": kysymystilastot.hae(TID),
        "yliopistot": mallit.hae_tilastot_yliopistoittain(TID),
        "tilanne": mallit.hae_tutkimuksen_tilanne(TID),
        "arvioimattomat": mallit.laske_arvioimattomat(TID),
        "mallit": mallit.hae_kaytetyt_mallit(TID),
        "listat": mallit.hae_lista_arvomaarat(TID, [LISTA]),
        "kiistat": (mallit.laske_kiistanalaiset(TID), mallit.laske_kiistanalaiset_vastaukset(TID),
                    llmraportti.kiistaesto(TID)),
        "paatokset": mallit.hae_mallien_paatokset(TID, 1),
    }


@pytest.fixture
def valmis(db, monkeypatch):
    """HITL tehty: 1 hyväksytty, 2 poistettu, 3 tarkistamaton, 4 lisätty; vertailumalli b mukana.
    LLM (molemmat mallit) päättää ja vastaa kaikesta toisin kuin tutkimuksen tulos."""
    from tietokanta import mallit
    from luokittelu import llmluokittelu
    tiiviste = llmluokittelu.laske_tiiviste(TUTKIMUS)
    mallit.tallenna_llm_luokitukset(TID, A, [(1, True, "p"), (2, True, "p"), (3, True, "p"), (4, False, "p")], tiiviste)
    mallit.hyvaksy_luokitus(TID, 1, "Liisa", None)
    mallit.tallenna_hitl_korjaus(TID, 2, False, "p", "Liisa", "l@example.invalid")
    mallit.tallenna_hitl_korjaus(TID, 4, True, "p", "Liisa", "l@example.invalid")
    _vastaa(A, 1)
    _vastaa(A, 3)                                       # kurssi 4: ensisijainen ei ole vastannut
    _korjaa(1, LUOKKA, luokka="y")
    mallit.hyvaksy_vastaus(TID, 3, PISTEET, "Matti", None)
    db.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys, VainVertailu) "
               "VALUES (%s, %s, 'b', 'b · vertailu', 1, 1)", (V["TMID"], TID))
    kutsut = []

    def kysy(viesti, *a, asetelma, vaihe, **k):
        kidit = [r["id"] for r in json.loads(viesti[viesti.rindex("kurssit:\n") + 9:])]
        kutsut.append((asetelma["Malli"], vaihe, sorted(kidit)))
        if vaihe == "luokittelu":
            return json.dumps([{"id": kid, "mukana": kid in (2, 5), "perustelu": "b"} for kid in kidit])
        return json.dumps({"tulokset": [{"id": kid, "vastaukset": [
            "b", {"luokka": "b", "perustelu": "b"}, {"pisteet": 1, "perustelu": "b"},
            {"kohdat": ["b"], "perustelu": "b"}]} for kid in kidit]})

    monkeypatch.setattr("llm.kutsu.kysy", kysy)
    return db, kutsut


def test_vertailuajo_ei_muuta_tuloksia(valmis):
    from arviointi import llmarviointi
    from luokittelu import llmluokittelu
    from tietokanta import mallit
    k, kutsut = valmis
    ennen = _tulokset(k)

    llmluokittelu.aja(TUTKIMUS, vertailu=True)
    llmarviointi.aja(TUTKIMUS, vertailu=True)
    assert _tulokset(k) == ennen

    # Vertailumalli ajettiin kaikkiin, myös ihmisen ratkaisemiin; tulokset ovat tallessa
    assert {m for m, _, _ in kutsut} == {"b"}
    k.execute("SELECT KID, Mukana FROM LlmLuokitus WHERE TMID = %s AND KID <= 4 ORDER BY KID", (V["TMID"],))
    assert k.fetchall() == [(1, 0), (2, 1), (3, 0), (4, 0)]
    assert {r[0] for r in _rivit(k, "KID", f"TMID = {V['TMID']} AND Luokka = 'b'")} == {1, 3, 4}

    # Idempotentti: toinen ajo ei kysy mitään
    kutsut.clear()
    llmluokittelu.aja(TUTKIMUS, vertailu=True)
    llmarviointi.aja(TUTKIMUS, vertailu=True)
    assert kutsut == []

    # Ihmisen hyväksyntä ei osu vertailumallin riviin, eikä mallin poisto muuta tuloksia
    mallit.hyvaksy_vastaus(TID, 4, LUOKKA, "Liisa", None)
    assert _rivit(k, "KID", f"TMID = {V['TMID']} AND HyvaksyjaNimi IS NOT NULL") == []
    mallit.aseta_asetelmat(TID, [A])
    assert _tulokset(k) == ennen


def test_tavallinen_ajo_ei_aja_vertailumallia(valmis):
    """Vertailumalli ei myöskään tee tutkimuksesta monen mallin tutkimusta: ihmisen korjaamia
    ei ajeta uudelleen ensisijaisella mallilla."""
    from arviointi import llmarviointi
    from luokittelu import llmluokittelu
    _, kutsut = valmis
    llmluokittelu.aja(TUTKIMUS)
    assert all(m == "a" and not {1, 2, 3, 4} & set(kidit) for m, _, kidit in kutsut)
    kutsut.clear()
    llmarviointi.aja(TUTKIMUS)
    assert {m for m, _, _ in kutsut} == {"a"}


def test_vertailu_vaatii_vertailumallin_ja_valintakehotteen(db):
    from luokittelu import llmluokittelu
    with pytest.raises(EnvironmentError, match="vertailu"):
        llmluokittelu.aja(TUTKIMUS, vertailu=True)
    with pytest.raises(EnvironmentError, match="valintakehote"):
        llmluokittelu.aja({**TUTKIMUS, "Luokittelukehote": ""}, vertailu=True)


def test_sama_malli_voi_olla_seka_tutkimuksen_etta_vertailun(db):
    from tietokanta import mallit
    mallit.aseta_asetelmat(TID, [{"Malli": "b", "VainVertailu": True}, A, {"Malli": "a", "VainVertailu": True}])
    assert [(a["Nimi"], a["VainVertailu"]) for a in mallit.hae_asetelmat(TID)] == [
        ("a", 0), ("b · vertailu", 1), ("a · vertailu", 1)]
    assert mallit.vaadi_ensisijainen_asetelma(TID)["TMID"] == A["TMID"]
