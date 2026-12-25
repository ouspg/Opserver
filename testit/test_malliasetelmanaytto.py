"""Testit CLIUI:n malliasetelmaeditorille (curses-kutsut stubattu)."""
from unittest.mock import patch
import pytest
from cliui import malliasetelmanaytto as man


def test_lue_lampotila():
    assert man.lue_lampotila("") is None
    assert man.lue_lampotila(" 0,7 ") == 0.7
    assert man.lue_lampotila("0") == 0.0
    for kelvoton in ("3", "-1", "kuuma"):
        with pytest.raises(ValueError):
            man.lue_lampotila(kelvoton)


def test_esikatselu_kertoo_vertailusta():
    assert man.esikatselu([]) == "(ei malleja)"
    assert man.esikatselu([{"Malli": "a/b"}]) == "a/b"
    assert man.esikatselu([{"Malli": "a/b"}, {"Malli": "a/b", "Ajatteluponnistus": "high"}]) == \
        "a/b + 1 muuta → vertailu"


def _aja(valinnat, asetelmat, malli="c/d", lampotila=""):
    valinnat = iter(valinnat)
    with patch.object(man, "valitse_listasta", side_effect=lambda *a, **k: next(valinnat)), \
         patch.object(man.asetuksetnaytto, "valitse_malli", return_value=malli), \
         patch.object(man, "lue_teksti", return_value=lampotila), \
         patch.object(man, "piirra_otsikko"), patch.object(man, "nayta_viesti"):
        return man.muokkaa(None, asetelmat)


def test_lisays_ponnistuksella_ja_lampotilalla():
    # 1 asetelma → indeksi 1 = Lisää; ponnistus 2 = "low"; käyttö 1 = vaikuttaa tuloksiin; 3 = Valmis
    tulos = _aja([1, 2, 1, 3], [{"TMID": 1, "Malli": "a/b"}], lampotila="0")
    assert tulos == [{"TMID": 1, "Malli": "a/b"},
                     {"Malli": "c/d", "Ajatteluponnistus": "low", "Lampotila": 0.0, "VainVertailu": 0}]


def test_sama_asetelma_ei_tule_kahdesti():
    tulos = _aja([1, 0, 1, 2], [{"TMID": 1, "Malli": "c/d"}])   # 0 = mallin oletusponnistus
    assert tulos == [{"TMID": 1, "Malli": "c/d"}]


def test_vertailumalli_sama_malli_sallitaan_eika_se_voi_olla_ensisijainen():
    alku = [{"TMID": 1, "Malli": "c/d"}]
    tulos = _aja([1, 0, 0, 3], alku)                   # käyttö 0 = vain vertailu
    assert [man.nimi(a) for a in tulos] == ["c/d", "c/d · vertailu"] and tulos[1]["VainVertailu"] == 1
    assert _aja([1, 0, 2], tulos) == alku              # vertailumallin toiminto 0 = Poista
    # Tutkimuksen oma malli menee vertailumallien eteen, ja ensimmäinen on aina tutkimuksen oma
    assert [a["VainVertailu"] for a in _aja([1, 0, 3], [tulos[1]])] == [0, 1]


def test_ensisijaiseksi_ja_poisto():
    alku = [{"TMID": 1, "Malli": "a"}, {"TMID": 2, "Malli": "b"}, {"TMID": 3, "Malli": "c"}]
    # valitse c → Tee ensisijaiseksi; valitse (nyt 2.) a → Poista + vahvistus; Valmis (indeksi 3)
    assert [a["TMID"] for a in _aja([2, 0, 1, 1, 0, 3], alku)] == [3, 2]


def test_poiston_voi_perua_ja_tallentamaton_poistuu_kysymatta():
    alku = [{"TMID": 1, "Malli": "a"}, {"Malli": "b"}]
    assert _aja([0, 1, 1, 3], alku) == alku            # Poista → Peruuta → Valmis
    assert _aja([1, 1, 2], alku) == alku[:1]           # ei tuloksia → ei vahvistusta


def test_esc_ei_muuta():
    assert _aja([None], [{"TMID": 1, "Malli": "a"}]) is None
