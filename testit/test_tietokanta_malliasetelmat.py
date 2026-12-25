"""Testit tietokanta/malliasetelmat.py:lle (mockattu yhteys)."""
from decimal import Decimal
import pytest
from tietokanta import malliasetelmat as ma


def test_nimi_kertoo_vain_poikkeavat_asetukset():
    assert ma.muodosta_nimi("a/b") == "a/b"
    assert ma.muodosta_nimi("a/b", "low") == "a/b · low"
    assert ma.muodosta_nimi("a/b", None, 0) == "a/b · T0"
    assert ma.muodosta_nimi("a/b", "low", vertailu=True) == "a/b · low · vertailu"
    assert ma.muodosta_nimi("a/b", "high", Decimal("0.70")) == "a/b · high · T0.7"


def test_hae_asetelmat_muuntaa_lampotilan_floatiksi(mock_yhteys):
    _, kursori = mock_yhteys
    kursori.description = [(n,) for n in ("TMID", "Malli", "Lampotila")]
    kursori.fetchall.return_value = [(1, "a/b", Decimal("0.50")), (2, "c/d", None)]
    rivit = ma.hae_asetelmat(5)
    assert rivit[0]["Lampotila"] == 0.5 and isinstance(rivit[0]["Lampotila"], float)
    assert rivit[1]["Lampotila"] is None
    assert "ORDER BY VainVertailu, Jarjestys, TMID" in kursori.execute.call_args.args[0]


def test_vaadi_ensisijainen_ilman_asetelmia_nostaa(mock_yhteys):
    _, kursori = mock_yhteys
    kursori.description = [("TMID",)]
    kursori.fetchall.return_value = []
    with pytest.raises(EnvironmentError, match="Mallit"):
        ma.vaadi_ensisijainen_asetelma(5)


def test_aseta_asetelmat_synkronoi_yhdessa_transaktiossa(mock_yhteys):
    """Säilyvä (TMID) saa vain uuden järjestyksen, uusi lisätään nimen kera,
    listasta puuttuvat poistetaan — kaikki yhdellä yhteydellä."""
    yht, kursori = mock_yhteys
    kursori.rowcount = 0   # mitään ei poistunut → ei koostusta
    ma.aseta_asetelmat(5, [{"TMID": 3, "Malli": "x"},
                           {"Malli": "a/b", "Ajatteluponnistus": "", "Lampotila": 0.0}])
    assert ma.yhteys.call_count == 1
    sailytys, *kutsut = [c.args for c in kursori.execute.call_args_list]
    assert "INSERT IGNORE INTO Vastaukset" in sailytys[0] and sailytys[1] == (5, 3)
    assert "DELETE" in kutsut[0][0] and "NOT IN (%s)" in kutsut[0][0] and kutsut[0][1] == (5, 3)
    assert "UPDATE TutkimusMalli SET Jarjestys" in kutsut[1][0] and kutsut[1][1] == (0, 5, 3)
    assert "INSERT INTO TutkimusMalli" in kutsut[2][0]
    assert kutsut[2][1] == (5, "a/b", None, 0.0, "a/b · T0", 1, False)   # tyhjä ponnistus → NULL


def test_aseta_tyhja_lista_poistaa_kaikki(mock_yhteys):
    _, kursori = mock_yhteys
    kursori.rowcount = 2
    ma.aseta_asetelmat(5, [])
    _, poisto, koostus = kursori.execute.call_args_list
    assert poisto.args == ("DELETE FROM TutkimusMalli WHERE TID = %s AND TMID IS NOT NULL", (5,))
    assert "UPDATE Kurssiluokitus" in koostus.args[0]


def test_kirjaa_llm_kutsu_poimii_ajattelutokenit_ja_kustannuksen(mock_yhteys):
    _, kursori = mock_yhteys
    ma.kirjaa_llm_kutsu(1, 2, "a/b", "arviointi", True, 1500,
                        kaytto={"prompt_tokens": 10, "completion_tokens": 20, "cost": 0.003,
                                "completion_tokens_details": {"reasoning_tokens": 7}},
                        tarjoaja="Groq")
    assert kursori.execute.call_args.args[1] == (1, 2, "a/b", "arviointi", "Groq", 10, 20, 7, 0.003, 1500, True)
