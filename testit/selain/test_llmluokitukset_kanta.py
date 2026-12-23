"""LLM-luokitukset malliasetelmittain oikeaa MySQL:ää vasten (ei selainta): koostus,
kiistat, ihmisen päätösten säilyminen, ehdokkaat ja migraation 028 täyttö.
Ajetaan ./testit/selaintesti.sh:lla (oma kertakäyttökanta)."""
import pytest

from testit.selain.conftest import JUURI, _aja_migraatio

TID = 3
A = {"TMID": 301, "Malli": "a"}
B = {"TMID": 302, "Malli": "b"}


@pytest.fixture
def db(kantakursori):
    """Tutkimus 3, jossa on asetelma A ja viisi meta-läpäissyttä kurssia (KID 1–5 rajauksessa)."""
    k = kantakursori
    k.execute("INSERT INTO Tutkimus (TID, LuokittelunNimi, Slug, Lukuvuosi, Luokittelukehote, Arviointikehote) "
              "VALUES (%s, 'Mallitesti', 'mallitesti', '2026-2027', 'k', 'a')", (TID,))
    k.execute("INSERT INTO TutkimusKorkeakoulu (TID, KKID) VALUES (%s, 1)", (TID,))
    _lisaa_asetelma(k, A, 0)
    k.execute("INSERT INTO Kurssiluokitus (TID, KID, Luokitteluperuste, Malli) "
              "SELECT %s, KID, 'meta: odottaa LLM-seulontaa', '' FROM Kurssi WHERE KID <= 5", (TID,))
    k.execute("INSERT INTO Kurssiluokitus (TID, KID, Mukana, Luokitteluperuste, Malli) "
              "SELECT %s, KID, 0, 'meta: taso', '' FROM Kurssi WHERE KID > 5 AND KKID = 1", (TID,))
    yield k
    k.execute("DELETE FROM Tutkimus WHERE TID = %s", (TID,))


def _lisaa_asetelma(k, asetelma, jarjestys):
    k.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys) VALUES (%s, %s, %s, %s, %s)",
              (asetelma["TMID"], TID, asetelma["Malli"], asetelma["Malli"], jarjestys))


def _tila(k, sarakkeet="Mukana, LlmMukanaLkm, LlmLkm"):
    k.execute(f"SELECT KID, {sarakkeet} FROM Kurssiluokitus WHERE TID = %s AND KID <= 5 ORDER BY KID", (TID,))
    return {r[0]: r[1:] for r in k.fetchall()}


def _paata(asetelma, paatokset, tiiviste="t1"):
    from tietokanta import mallit
    mallit.tallenna_llm_luokitukset(TID, asetelma, [(kid, m, f"{asetelma['Malli']}{kid}")
                                                    for kid, m in paatokset.items()], tiiviste)


def _ehdokkaat(asetelma, tiiviste="t1"):
    from tietokanta import mallit
    kidit = [r["KID"] for r in mallit.hae_luokittelemattomat_kevyet(TID, tiiviste, asetelma["TMID"])]
    assert sum(mallit.laske_luokittelutyo(TID, tiiviste, asetelma["TMID"])) == len(kidit)
    return kidit


def _korjaa(kid, tila):
    from tietokanta import mallit
    mallit.tallenna_hitl_korjaus(TID, kid, tila, "p", "Liisa", "l@example.invalid")


def test_yksi_malli_toimii_kuten_ennen(db):
    from tietokanta import mallit
    assert _ehdokkaat(A) == [1, 2, 3, 4, 5]          # meta-hylätyt eivät ole ehdokkaita
    assert mallit.laske_luokittelutyo(TID, "t1", A["TMID"]) == (5, 0)
    _paata(A, {1: True, 2: True, 3: False, 4: False})
    assert _tila(db) == {1: (1, 1, 1), 2: (1, 1, 1), 3: (0, 0, 1), 4: (0, 0, 1), 5: (None, None, None)}
    assert _tila(db, "Luokitteluperuste, Malli, Kehotetiiviste")[1] == ("a1", "a", "t1")
    assert _ehdokkaat(A) == [5]
    assert mallit.laske_kiistanalaiset(TID) == 0
    # Kehote muuttuu: ihmisen korjaamaa ei ajeta, hyväksytty ajetaan mutta hyväksyntä pitää
    _korjaa(3, True)
    mallit.hyvaksy_luokitus(TID, 1, "Liisa", None)
    assert _ehdokkaat(A, "t2") == [1, 2, 4, 5]
    assert mallit.laske_luokittelutyo(TID, "t2", A["TMID"]) == (1, 3)
    _paata(A, {1: False}, "t2")
    assert _tila(db, "Mukana, KayttajaNimi, LlmMukanaLkm")[1] == (1, "Liisa", 0)


def test_kiista_ja_ihmisen_ratkaisu(db):
    from tietokanta import mallit
    _lisaa_asetelma(db, B, 1)
    _paata(A, {1: True, 2: True, 3: False, 4: False})
    _paata(B, {1: True, 2: False, 3: False, 4: True})
    assert _tila(db) == {1: (1, 2, 2), 2: (None, 1, 2), 3: (0, 0, 2), 4: (None, 1, 2), 5: (None, None, None)}
    assert _tila(db, "Luokitteluperuste, Malli")[4] == ("a4", "a")    # ensisijaisen perustelu
    assert mallit.laske_kiistanalaiset(TID) == 2
    tilanne = mallit.hae_tutkimuksen_tilanne(TID)
    assert (tilanne["kiistanalaisia"], tilanne["odottaa_llm"], tilanne["hyvaksytty"], tilanne["hyl_llm"]) == (2, 1, 1, 1)
    rivi = next(r for r in mallit.hae_tilastot_yliopistoittain(TID) if r["KKID"] == 1)
    assert (rivi["Kiistanalainen"], rivi["OdottaaLLM"], rivi["LLMKasitelty"]) == (2, 1, 4)
    # Kiista näkyy mukana-, hylätty- ja kiistanalaiset-listoissa, ei odottavissa; määrät täsmäävät
    listat = {t: {r["KID"] for r in mallit.hae_kurssit_luokituksilla(TID, tila=t) if r["KID"] <= 5}
              for t in ("mukana", "odottaa", "hylätty", "kiistanalaiset")}
    assert listat == {"mukana": {1, 2, 4}, "odottaa": {5}, "hylätty": {2, 3, 4}, "kiistanalaiset": {2, 4}}
    assert mallit.hae_tutkimuksen_tilamaarat(TID) == {
        t: len(mallit.hae_kurssit_luokituksilla(TID, tila=t)) for t in listat}
    assert [(p["Nimi"], p["Mukana"], p["Luokitteluperuste"]) for p in mallit.hae_mallien_paatokset(TID, 4)] == [
        ("a", 0, "a4"), ("b", 1, "b4")]
    _korjaa(2, True)
    _korjaa(4, False)
    assert mallit.laske_kiistanalaiset(TID) == 0
    # Mallin uusi päätös päivittää lukumäärät muttei ihmisen ratkaisua
    _paata(B, {2: False, 4: False}, "t2")
    assert _tila(db)[2] == (1, 1, 2) and _tila(db)[4] == (0, 0, 2)


def test_uusi_malli_valmiiseen_tutkimukseen(db):
    """Uusi asetelma ajetaan kaikille, myös ihmisen ratkaisemille (vertailu tarvitsee ne),
    eikä se kumoa ihmisen hyväksyntää tai korjausta."""
    from tietokanta import mallit
    _paata(A, {1: True, 2: True, 3: False, 4: False, 5: False})
    mallit.hyvaksy_luokitus(TID, 1, "Liisa", None)
    _korjaa(3, True)
    assert _ehdokkaat(A) == []
    _lisaa_asetelma(db, B, 1)
    assert _ehdokkaat(B) == [1, 2, 3, 4, 5] and _ehdokkaat(A) == []
    assert mallit.laske_luokittelutyo(TID, "t1", B["TMID"]) == (0, 5)
    _paata(B, {1: False, 2: False, 3: False, 4: False, 5: False})
    assert _tila(db, "Mukana, KayttajaNimi, LlmMukanaLkm") == {
        1: (1, "Liisa", 1), 2: (None, None, 1), 3: (1, None, 0), 4: (0, None, 0), 5: (0, None, 0)}
    # Asetelman poisto koostaa jäljelle jääneistä: kiista raukeaa, ihmisen päätökset pysyvät
    mallit.aseta_asetelmat(TID, [A])
    assert _tila(db, "Mukana, KayttajaNimi, LlmLkm") == {
        1: (1, "Liisa", 1), 2: (1, None, 1), 3: (1, None, 1), 4: (0, None, 1), 5: (0, None, 1)}
    # Ainoankin mallin poisto säilyttää viimeisen lopputuloksen
    mallit.aseta_asetelmat(TID, [])
    assert {kid: t[0] for kid, t in _tila(db).items()} == {1: 1, 2: 1, 3: 1, 4: 0, 5: 0}


def test_metasuodatus_poistaa_llm_paatokset(db):
    from tietokanta import mallit
    _paata(A, {1: True, 2: True})
    mallit.aseta_luokitukset(TID, [(1, None, "meta: odottaa LLM-seulontaa")])
    assert _tila(db)[1] == (None, None, None) and _tila(db)[2] == (1, 1, 1)
    assert 1 in _ehdokkaat(A) and 2 not in _ehdokkaat(A)


def test_metasuodatus_ei_koske_ihmisen_paatoksiin(db):
    """Meta-suodatuksen uusinta ("Kaikki") säilyttää korjaukset, hyväksynnät ja mallien
    päätökset niistä; muut kurssit palaavat LLM-jonoon."""
    from tietokanta import mallit
    _paata(A, {1: False, 2: True, 3: True})
    _korjaa(1, True)
    mallit.hyvaksy_luokitus(TID, 2, "Liisa", None)
    ennen = _tila(db, "Mukana, KayttajaNimi, Luokitteluperuste, LlmLkm")
    mallit.aseta_luokitukset(TID, [(1, None, "meta: odottaa LLM-seulontaa"), (2, False, "meta: taso"),
                                   (3, None, "meta: odottaa LLM-seulontaa")])
    jalkeen = _tila(db, "Mukana, KayttajaNimi, Luokitteluperuste, LlmLkm")
    assert (jalkeen[1], jalkeen[2]) == (ennen[1], ennen[2]) and jalkeen[3][0] is None
    assert _ehdokkaat(A) == [3, 4, 5]


def test_testiajon_siirto_mallin_asetelmalle(db):
    from tietokanta import testimallit
    _lisaa_asetelma(db, B, 1)
    for ajo, malli in (("ajoB", "b"), ("ajoX", "poistettu/malli")):
        testimallit.aseta_testiluokitus(ajo, 5, TID, 1, True, "p", malli, "t1")
    assert testimallit.hae_siirrettavat_ajot_luokittelu(TID, "t1") == ["ajoB"]
    assert testimallit.siirra_testiajo_luokittelu("ajoB") == 1
    db.execute("SELECT TMID, KID, Mukana, Kehotetiiviste FROM LlmLuokitus WHERE TID = %s", (TID,))
    assert db.fetchall() == [(B["TMID"], 1, 1, "t1")]
    assert testimallit.hae_siirrettavat_ajot_luokittelu(TID, "t1") == []
    with pytest.raises(ValueError, match="poistettu/malli"):
        testimallit.siirra_testiajo_luokittelu("ajoX")


def test_migraatio_028_tayttaa_vanhat_paatokset(db):
    _korjaa(2, True)
    _korjaa(2, False)
    _korjaa(5, True)                                    # LLM:ää odottanut, ihminen päätti suoraan
    for kid, mukana, malli, tiiviste, peruste in ((1, 1, "a", "t1", "x"), (2, 0, "vanha/malli", "t1", "x"),
                                                  (3, 0, "vanha/malli", None, "x"),
                                                  (4, 1, "", "t1", "Valittu meta-tietojen perusteella")):
        db.execute("UPDATE Kurssiluokitus SET Mukana = %s, Malli = %s, Kehotetiiviste = %s, Luokitteluperuste = %s "
                   "WHERE TID = %s AND KID = %s", (mukana, malli, tiiviste, peruste, TID, kid))
    sql = (JUURI / "tietokanta/migraatio_028.sql").read_text()
    for _ in range(2):   # idempotentti
        _aja_migraatio(db, sql)
        db.execute("SELECT KID, TMID, Mukana, Malli FROM LlmLuokitus WHERE TID = %s ORDER BY KID", (TID,))
        # Kurssi 2: ensimmäinen korjaus lisäsi sen → tekoäly oli hylännyt
        assert db.fetchall() == [(1, 301, 1, "a"), (2, 301, 0, "vanha/malli"), (3, 301, 0, "vanha/malli")]
    assert _tila(db) == {1: (1, 1, 1), 2: (0, 0, 1), 3: (0, 0, 1), 4: (1, None, None), 5: (1, None, None)}
    # Yhden mallin tutkimus ei aja vanhoja uudelleen; vertailussa vain oman mallin tulokset kelpaavat
    assert _ehdokkaat(A) == [4]
    _lisaa_asetelma(db, B, 1)
    assert _ehdokkaat(A) == [2, 3, 4, 5]
