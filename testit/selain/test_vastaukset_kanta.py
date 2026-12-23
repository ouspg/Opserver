"""Arviointivastaukset malliasetelmittain oikeaa MySQL:ää vasten (ei selainta): uniikkiavain,
lopullinen vastaus, kiistat, valmius ja migraation 029 täyttö.
Ajetaan ./testit/selaintesti.sh:lla (oma kertakäyttökanta)."""
import json

import pytest

from testit.selain.conftest import JUURI, _aja_migraatio

TID = 5
A = {"TMID": 501, "Malli": "a"}
B = {"TMID": 502, "Malli": "b"}
TEKSTI, LUOKKA, PISTEET, LISTA = 501, 502, 503, 504   # KysID:t


@pytest.fixture
def db(kantakursori):
    """Tutkimus 5: asetelma A, neljä kysymystä (yksi per tyyppi), kurssit 1–3 mukana, 4 hylätty."""
    k = kantakursori
    k.execute("INSERT INTO Tutkimus (TID, LuokittelunNimi, Slug, Lukuvuosi, Luokittelukehote, Arviointikehote) "
              "VALUES (%s, 'Arviotesti', 'arviotesti', '2026-2027', 'k', 'a')", (TID,))
    k.execute("INSERT INTO TutkimusKorkeakoulu (TID, KKID) VALUES (%s, 1)", (TID,))
    _lisaa_asetelma(k, A, 0)
    k.executemany("INSERT INTO Kysymykset (KysID, TID, Kysymys, Luokittelu) VALUES (%s, %s, 'k', %s)",
                  [(TEKSTI, TID, "vapaa_teksti"), (LUOKKA, TID, "luokittelu"),
                   (PISTEET, TID, "asteikko"), (LISTA, TID, "lista")])
    k.execute("INSERT INTO Kurssiluokitus (TID, KID, Mukana) SELECT %s, KID, KID <= 3 FROM Kurssi WHERE KID <= 4", (TID,))
    yield k
    k.execute("DELETE FROM Tutkimus WHERE TID = %s", (TID,))


def _lisaa_asetelma(k, asetelma, jarjestys):
    k.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys) VALUES (%s, %s, %s, %s, %s)",
              (asetelma["TMID"], TID, asetelma["Malli"], asetelma["Malli"], jarjestys))


def _vastaa(asetelma, kid, luokka="x", pisteet=3, lista=("p", "q"), teksti=None, tiiviste="t1"):
    from tietokanta import mallit
    t, m, tmid = teksti or f"{asetelma['Malli']}{kid}", asetelma["Malli"], asetelma["TMID"]
    mallit.aseta_vastaukset(TID, [
        (TEKSTI, kid, t, m, None, None, None, tiiviste, tmid),
        (LUOKKA, kid, t, m, None, luokka, None, tiiviste, tmid),
        (PISTEET, kid, t, m, pisteet, None, None, tiiviste, tmid),
        (LISTA, kid, t, m, None, None, None if lista is None else list(lista), tiiviste, tmid)])


def _korjaa(kid, kysid, **arvot):
    from tietokanta import mallit
    mallit.tallenna_hitl_vastaus(TID, kid, kysid, "ihminen", "Liisa", "l@example.invalid", **arvot)


def _rivit(k, sarakkeet, ehto="1=1"):
    k.execute(f"SELECT {sarakkeet} FROM Vastaukset WHERE TID = %s AND {ehto} ORDER BY KID, KysID, TMID", (TID,))
    return k.fetchall()


def test_rivi_per_asetelma_ja_ihmisen_upsert(db):
    _lisaa_asetelma(db, B, 1)
    for _ in range(2):   # uudelleenajo ja oman korjauksen päivitys eivät tuplaa rivejä
        _vastaa(A, 1)
        _vastaa(B, 1)
        _korjaa(1, LUOKKA, luokka="y")
    assert _rivit(db, "TMID, Malli, Luokka", f"KysID = {LUOKKA}") == [(None, None, "y"), (501, "a", "x"), (502, "b", "x")]
    assert len(_rivit(db, "VasID")) == 9


def test_lopullinen_vastaus_ihminen_sitten_ensisijainen(db):
    from raportti import kysymystilastot
    from tietokanta import mallit
    _lisaa_asetelma(db, B, 1)
    _vastaa(B, 1, luokka="b-luokka", tiiviste="tb")
    _vastaa(A, 1, luokka="a-luokka", tiiviste="ta")
    _vastaa(B, 2, luokka="b-luokka", tiiviste="tb")    # ensisijainen ei ole vastannut
    _korjaa(1, PISTEET, pisteet=5)
    ensimmaiset = {}
    for v in mallit.hae_vastaukset(TID):
        ensimmaiset.setdefault((v["KID"], v["KysID"]), v)
    assert ensimmaiset[1, LUOKKA]["Luokka"] == "a-luokka" and ensimmaiset[2, LUOKKA]["Luokka"] == "b-luokka"
    assert (ensimmaiset[1, PISTEET]["Malli"], ensimmaiset[1, PISTEET]["Pisteet"]) == (None, 5)
    tilat = mallit.hae_vastaus_tiivisteet(TID)
    assert (tilat[1, LUOKKA]["tiiviste"], tilat[2, LUOKKA]["tiiviste"], tilat[1, PISTEET]["hitl"]) == ("ta", "tb", True)
    # Asetelman oma tila: ei ihmisen rivejä eikä toisen mallin vastauksia
    oma = mallit.hae_vastaus_tiivisteet(TID, A)
    assert {kid for kid, _ in oma} == {1} and not oma[1, PISTEET]["hitl"]
    luokat = next(t for t in kysymystilastot.hae(TID) if t["kysid"] == LUOKKA)
    assert luokat["jakauma"] == {"a-luokka": 1, "b-luokka": 1}
    assert {v["KID"] for v in mallit.hae_vastaukset(TID, kidit=[2])} == {2}
    assert mallit.hae_vastaukset(TID, kidit=[]) == []


def test_hyvaksynta_vain_naytetylle_vastaukselle(db):
    from tietokanta import mallit
    _lisaa_asetelma(db, B, 1)
    _vastaa(A, 1)
    _vastaa(B, 1)
    mallit.hyvaksy_vastaus(TID, 1, LUOKKA, "Liisa", None)
    assert _rivit(db, "TMID", "HyvaksyjaNimi IS NOT NULL") == [(501,)]
    db.execute("UPDATE TutkimusMalli SET Jarjestys = 1 - Jarjestys WHERE TID = %s", (TID,))
    mallit.hyvaksy_vastaus(TID, 1, PISTEET, "Liisa", None)
    assert _rivit(db, "KysID, TMID", "HyvaksyjaNimi IS NOT NULL") == [(LUOKKA, 501), (PISTEET, 502)]


@pytest.mark.parametrize("b_vastaus, kiistoja", [
    ({}, 0),
    ({"teksti": "aivan eri perustelu"}, 0),              # vapaa teksti ja perustelut eivät ole kiistoja
    ({"luokka": "y"}, 1),
    ({"luokka": None}, 1),                               # perustelu ilman luokkaa on eri vastaus
    ({"pisteet": 4}, 1),
    ({"lista": ("q", "p", "q")}, 0),                     # järjestys ja toisto eivät ratkaise
    ({"lista": ("p",)}, 1),
    ({"lista": ("p", "q", "r")}, 1),
    ({"lista": ()}, 1),
    ({"luokka": "y", "pisteet": 1, "lista": None}, 3),
])
def test_kiista_kysymystyypeittain(db, b_vastaus, kiistoja):
    from tietokanta import mallit
    _lisaa_asetelma(db, B, 1)
    _vastaa(A, 1)
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == 0   # toinen ei ole vielä vastannut
    _vastaa(B, 1, **b_vastaus)
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == kiistoja


def test_ihminen_ratkaisee_kiistan_ja_pois_jatetty_kurssi_ei_ole_kiista(db):
    from raportti import llmraportti
    from tietokanta import mallit
    _lisaa_asetelma(db, B, 1)
    _lisaa_asetelma(db, {"TMID": 503, "Malli": "c"}, 2)
    for kid in (1, 2, 4):
        _vastaa(A, kid)
        _vastaa(B, kid, luokka="y")
        _vastaa({"TMID": 503, "Malli": "c"}, kid, luokka="z")   # kolme eri vastausta = yksi kiista
    mallit.aseta_vastaukset(TID, [(LUOKKA, 3, "", "a", None, None, None, "t1", 501),   # tyhjä = ei vastausta
                                  (LUOKKA, 3, "p", "b", None, "y", None, "t1", 502)])
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == 2
    assert "2 kiistanalaista" in llmraportti.kiistaesto(TID)
    mallit.hyvaksy_vastaus(TID, 1, LUOKKA, "Liisa", None)    # hyväksyntä ei valitse oikeaa vastausta
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == 2
    _korjaa(1, LUOKKA, luokka="x")
    _korjaa(2, LUOKKA, luokka="y")
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == 0 and llmraportti.kiistaesto(TID) is None


def test_arvioimattomat_vaativat_kaikki_asetelmat(db):
    from tietokanta import mallit
    assert mallit.laske_arvioimattomat(TID) == 3
    _vastaa(A, 1)
    _vastaa(A, 2)
    db.execute("DELETE FROM Vastaukset WHERE TID = %s AND KID = 2 AND KysID = %s", (TID, LUOKKA))
    assert mallit.laske_arvioimattomat(TID) == 2
    _korjaa(2, LUOKKA, luokka="x")                       # yhden mallin tutkimus: ihmisen rivi riittää
    assert mallit.laske_arvioimattomat(TID) == 1
    _lisaa_asetelma(db, B, 1)
    assert mallit.laske_arvioimattomat(TID) == 3
    _vastaa(B, 1)
    _vastaa(B, 2)
    assert mallit.laske_arvioimattomat(TID) == 2         # kurssilta 2 puuttuu A:n oma vastaus
    # Asetelman poisto vie sen vastaukset, ihmisen rivit säilyvät
    mallit.aseta_asetelmat(TID, [A])
    assert {r[0] for r in _rivit(db, "TMID")} == {None, 501}


def test_ajo_taydentaa_uuden_mallin_myos_ihmisen_korjaamiin(db, monkeypatch):
    """Yhden mallin tutkimuksessa ihmisen korjaamaa ei ajeta; toinen malli lisättynä vain sen
    puuttuvat vastaukset ajetaan, myös ihmisen korjaamiin, eikä ensimmäistä ajeta uudelleen."""
    from arviointi import llmarviointi
    from tietokanta import mallit
    kutsut = []

    def kysy(viesti, *a, asetelma, **k):
        kidit = [rivi["id"] for rivi in json.loads(viesti[viesti.rindex("kurssit:\n") + 9:])]
        kutsut.append((asetelma["Malli"], kidit))
        luokka = {"a": "x", "b": "y"}[asetelma["Malli"]]
        return json.dumps({"tulokset": [{"id": kid, "vastaukset": [
            "t", {"luokka": luokka, "perustelu": "p"}, {"pisteet": 2, "perustelu": "p"},
            {"kohdat": ["p"], "perustelu": "p"}]} for kid in kidit]})

    monkeypatch.setattr("llm.kutsu.kysy", kysy)
    tutkimus = {"TID": TID, "Arviointikehote": "a"}
    for kysid in (TEKSTI, LUOKKA, PISTEET, LISTA):
        _korjaa(1, kysid, luokka="x")
    assert llmarviointi.aja(tutkimus) == 2 and kutsut == [("a", [2, 3])]
    assert llmarviointi.aja(tutkimus) == 0
    _lisaa_asetelma(db, B, 1)
    kutsut.clear()
    assert llmarviointi.laske_tyomaara(llmarviointi._selvita_tyot(tutkimus)) == (4, 0, 0)
    assert llmarviointi.aja(tutkimus) == 4 and kutsut == [("a", [1]), ("b", [1, 2, 3])]
    assert llmarviointi.aja(tutkimus) == 0
    assert mallit.laske_arvioimattomat(TID) == 0
    assert mallit.laske_kiistanalaiset_vastaukset(TID) == 2     # kurssin 1 ihminen on jo ratkaissut


def test_testiajon_siirto_mallin_asetelmalle(db):
    from tietokanta import testimallit
    _lisaa_asetelma(db, B, 1)
    for ajo, malli in (("arvioB", "b"), ("arvioX", "poistettu/malli")):
        testimallit.aseta_testivastaus(ajo, 5, TID, LUOKKA, 1, "p", malli, luokka="x", tiiviste="t1")
    assert testimallit.hae_siirrettavat_ajot_arviointi(TID, ["t1"]) == ["arvioB"]
    assert testimallit.siirra_testiajo_arviointi("arvioB") == 1
    assert _rivit(db, "TMID, Malli, Luokka, Kehotetiiviste") == [(502, "b", "x", "t1")]
    assert testimallit.hae_siirrettavat_ajot_arviointi(TID, ["t1"]) == []
    with pytest.raises(ValueError, match="poistettu/malli"):
        testimallit.siirra_testiajo_arviointi("arvioX")
    assert testimallit.siirra_testiajo_arviointi("ei-ole") == 0


def test_migraatio_029_tayttaa_asetelman(db):
    _lisaa_asetelma(db, B, 1)
    db.executemany("INSERT INTO Vastaukset (TID, KysID, KID, Vastaus, Malli, KayttajaNimi) VALUES (%s, %s, %s, 'v', %s, %s)",
                   [(TID, TEKSTI, 1, "b", ""), (TID, TEKSTI, 2, "vanha/malli", ""), (TID, TEKSTI, 3, "", ""),
                    (TID, TEKSTI, 1, None, "Liisa")])
    sql = (JUURI / "tietokanta/migraatio_029.sql").read_text()
    for _ in range(2):   # idempotentti
        _aja_migraatio(db, sql)
        assert _rivit(db, "KID, TMID, Malli") == [(1, None, None), (1, 502, "b"), (2, 501, "vanha/malli"), (3, 501, "")]


def _lopulliset(tid=TID):
    """{(KID, KysID): (Vastaus, Luokka, Pisteet, Lista)} kuten raportti ja WebUI ne näkevät."""
    from tietokanta import mallit
    tulos = {}
    for v in mallit.hae_vastaukset(tid):
        tulos.setdefault((v["KID"], v["KysID"]), (v["Vastaus"], v["Luokka"], v["Pisteet"], v["Lista"]))
    return tulos


@pytest.mark.parametrize("vertailu", [False, True])
def test_kaikki_uudelleen_sailyttaa_ihmisen_tyon(db, vertailu):
    """Koko ketju: kaikki merkitään, mallit päättävät ja vastaavat toisin, ihmisen työ pysyy."""
    from tietokanta import mallit, uudelleenajo
    asetelmat = [A, B] if vertailu else [A]
    if vertailu:
        _lisaa_asetelma(db, B, 1)
    for a in asetelmat:
        mallit.tallenna_llm_luokitukset(TID, a, [(kid, True, "p") for kid in (1, 2, 3)], "t1")
        for kid in (1, 2, 3):
            _vastaa(a, kid)
    mallit.tallenna_hitl_korjaus(TID, 1, True, "p", "Liisa", "l@example.invalid")
    mallit.hyvaksy_luokitus(TID, 2, "Liisa", None)
    _korjaa(1, LUOKKA, luokka="y")
    for kysid in (TEKSTI, LUOKKA, PISTEET, LISTA):
        mallit.hyvaksy_vastaus(TID, 2, kysid, "Matti", None)
    ennen, korjauksia = _lopulliset(), mallit.laske_hitl_vastaukset(TID)

    assert uudelleenajo.laske_tulokset(TID) == (3 * len(asetelmat), 12 * len(asetelmat))
    uudelleenajo.merkitse_kaikki(TID)
    assert _lopulliset() == ennen                       # vanhat voimassa ajoon asti
    for a in asetelmat:
        ehdokkaat = {r["KID"] for r in mallit.hae_luokittelemattomat_kevyet(TID, "t1", a["TMID"])}
        assert {2, 3} <= ehdokkaat and (1 in ehdokkaat) is vertailu
        tilat = mallit.hae_vastaus_tiivisteet(TID, a if vertailu else None)
        assert all(t["tiiviste"] is None for t in tilat.values())

    for _ in range(2):                                  # toinenkaan ajo ei hävitä mitään
        for a in asetelmat:
            mallit.tallenna_llm_luokitukset(TID, a, [(kid, False, "uusi") for kid in (1, 2, 3)], "t1")
            for kid in (1, 2, 3):
                _vastaa(a, kid, luokka="uusi", pisteet=1, lista=("z",), teksti="uusi")
    db.execute("SELECT KID, Mukana FROM Kurssiluokitus WHERE TID = %s AND KID <= 3 ORDER BY KID", (TID,))
    assert db.fetchall() == [(1, 1), (2, 1), (3, 0)]
    jalkeen = _lopulliset()
    assert all(jalkeen[avain] == ennen[avain] for avain in [(1, LUOKKA)] + [(2, q) for q in (TEKSTI, LUOKKA, PISTEET, LISTA)])
    assert jalkeen[1, TEKSTI][0] == jalkeen[3, TEKSTI][0] == "uusi"
    assert mallit.laske_hitl_vastaukset(TID) == korjauksia      # säilytetty hyväksyntä ei ole korjaus
    assert _rivit(db, "COUNT(*)", "KID = 2 AND Malli IS NOT NULL AND Luokka = 'uusi' GROUP BY KID, KysID, TMID") == [(1,)] * len(asetelmat)
    # Oma korjaus korvaa säilytetyn hyväksynnän
    mallit.tallenna_hitl_vastaus(TID, 2, LUOKKA, "k", "Matti", "m@example.invalid", luokka="korjattu")
    assert _lopulliset()[2, LUOKKA][1] == "korjattu" and mallit.laske_hitl_vastaukset(TID) == korjauksia + 1


def test_asetelman_poisto_ja_testiajon_siirto_sailyttavat_hyvaksytyn(db):
    from tietokanta import mallit, testimallit
    _lisaa_asetelma(db, B, 1)
    for kid in (1, 2):
        _vastaa(A, kid)
        mallit.hyvaksy_vastaus(TID, kid, LUOKKA, "Liisa", None)
    testimallit.aseta_testivastaus("ajo5", 5, TID, LUOKKA, 1, "v", "a", luokka="uusi", tiiviste="t1")
    assert testimallit.siirra_testiajo_arviointi("ajo5") == 1
    assert _rivit(db, "KID, Malli, Luokka", f"KysID = {LUOKKA} AND KID = 1") == [(1, None, "x"), (1, "a", "uusi")]
    mallit.aseta_asetelmat(TID, [B])
    assert _rivit(db, "KID, KayttajaNimi, Luokka") == [(1, "Liisa", "x"), (2, "Liisa", "x")]


def test_sailytetty_hyvaksynta_nakyy_hyvaksyntana(db, kayttaja):
    from tietokanta import mallit
    _vastaa(A, 1)
    mallit.hyvaksy_vastaus(TID, 1, TEKSTI, "Liisa", None)
    _vastaa(A, 1, teksti="uusi vastaus")
    _korjaa(2, TEKSTI)
    s = kayttaja("/tutkimukset/arviotesti/arvioinnit", "#tutkimus-arvioinnit-sisalto tr.kurssi-rivi")
    for kid, teksti in ((1, "👍 Hyväksynyt Liisa"), (2, "Korjannut Liisa")):
        assert s.inner_text(f"tr.kurssi-rivi[data-kid='{kid}'] .arvio-korjaaja") == teksti
    assert "uusi vastaus" in s.inner_text("tr.kurssi-rivi[data-kid='1']")   # mallin uusi vastaus rinnalla
