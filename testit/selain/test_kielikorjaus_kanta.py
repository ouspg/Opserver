"""Kielikorjauksen (#141) uudelleenajo oikeaa MySQL:ää vasten (ei selainta): vain muuttuneet
kurssit ajetaan uudelleen ja ihmisen päätökset säilyvät. Ajetaan ./testit/selaintesti.sh:lla."""
import json

import pytest

from llm import kielikorjaus
from tietokanta import mallit, testimallit, uudelleenajo

TID = 4
A = {"TMID": 401, "Malli": "a"}
B = {"TMID": 402, "Malli": "b"}
VANHA, RAJA = "2026-10-01 12:00:00", "2026-12-22 12:00:00"
RUOTSI = json.dumps({"contentList": [{"title": {"valueFi": "Sisältö"}, "content": {"valueSv": "På svenska"}}]})
SUOMI = json.dumps({"contentList": [{"title": {"valueFi": "Sisältö"}, "content": {"valueFi": "Suomeksi"}}]})


@pytest.fixture
def db(kantakursori):
    """Tutkimus 4: kurssit 1–6 mukana mallilla A ja kahteen kysymykseen vastattu ennen korjausta.
    Kurssi 6 on suomeksi, muut vain ruotsiksi. Kurssin 2 ihminen on korjannut, kurssin 3 hyväksynyt;
    kurssin 4 ensimmäisen vastauksen ihminen on korjannut, kurssin 5 hyväksynyt."""
    k = kantakursori
    k.execute("SELECT KID, OpsKuvaus FROM KurssiKuvaus WHERE KID <= 6")
    kuvaukset = k.fetchall()
    k.executemany("UPDATE KurssiKuvaus SET OpsKuvaus = %s WHERE KID = %s",
                  [(SUOMI if kid == 6 else RUOTSI, kid) for kid in range(1, 7)])
    k.execute("CREATE TABLE IF NOT EXISTS _migraatiot (nimi VARCHAR(64) PRIMARY KEY, "
              "ajettu DATETIME DEFAULT CURRENT_TIMESTAMP)")   # tuotannossa asenna luo tämän
    k.execute("REPLACE INTO _migraatiot (nimi, ajettu) VALUES ('migraatio_028.sql', %s)", (RAJA,))
    k.execute("INSERT INTO Tutkimus (TID, LuokittelunNimi, Slug, Lukuvuosi, Luokittelukehote, Arviointikehote) "
              "VALUES (%s, 'Kielitesti', 'kielitesti', '2026-2027', 'k', 'a')", (TID,))
    k.execute("INSERT INTO TutkimusKorkeakoulu (TID, KKID) VALUES (%s, 1)", (TID,))
    k.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys) VALUES (%s, %s, 'a', 'a', 0)",
              (A["TMID"], TID))
    k.executemany("INSERT INTO Kysymykset (KysID, TID, Kysymys) VALUES (%s, %s, 'q')", [(901, TID), (902, TID)])
    _luokittele(A, range(1, 7))
    mallit.aseta_vastaukset(TID, [(q, kid, "llm", "a", None, None, None, "v1", A["TMID"])
                                  for q in (901, 902) for kid in range(1, 7)])
    mallit.tallenna_hitl_korjaus(TID, 2, False, "p", "Liisa", "l@example.invalid")
    mallit.hyvaksy_luokitus(TID, 3, "Liisa", None)
    mallit.tallenna_hitl_vastaus(TID, 4, 901, "ihminen", "Liisa", "l@example.invalid")
    mallit.hyvaksy_vastaus(TID, 5, 901, "Liisa", None)
    _vanhenna(k)
    yield k
    k.execute("DELETE FROM Tutkimus WHERE TID = %s", (TID,))
    k.execute("DELETE FROM _migraatiot WHERE nimi = 'migraatio_028.sql'")
    k.executemany("UPDATE KurssiKuvaus SET OpsKuvaus = %s WHERE KID = %s", [(t, kid) for kid, t in kuvaukset])


def _luokittele(asetelma, kidit, mukana=True):
    mallit.tallenna_llm_luokitukset(TID, asetelma, [(kid, mukana, "p") for kid in kidit], "t1")


def _vanhenna(k):
    for taulu in ("LlmLuokitus", "Vastaukset"):
        k.execute(f"UPDATE {taulu} SET Aikaleima = %s WHERE TID = %s", (VANHA, TID))


def _ehdokkaat(asetelma):
    return [r["KID"] for r in mallit.hae_luokittelemattomat_kevyet(TID, "t1", asetelma["TMID"]) if r["KID"] <= 6]


def _ihmisen_tyo(k):
    tulos = []
    for sql in ("SELECT KID, Mukana, KayttajaNimi, Luokitteluperuste FROM Kurssiluokitus WHERE TID = %s AND KID IN (2, 3)",
                "SELECT * FROM HitlKorjaus WHERE TID = %s",
                "SELECT * FROM Vastaukset WHERE TID = %s AND (Malli IS NULL OR HyvaksyjaNimi IS NOT NULL)"):
        k.execute(sql + " ORDER BY 1, 2", (TID,))
        tulos.append(k.fetchall())
    return tulos


def test_vain_muuttuneet_ajetaan_ja_ihmisen_tyo_sailyy(db):
    ennen = _ihmisen_tyo(db)
    assert _ehdokkaat(A) == []
    luokiteltavat, arvioitavat = kielikorjaus.etsi(TID)
    assert (luokiteltavat, arvioitavat) == ([1, 4, 5], [1, 2, 3, 4, 5])

    for _ in range(2):   # toinen painallus samoilla kursseilla ei muuta mitään
        uudelleenajo.merkitse(TID, luokiteltavat, arvioitavat)
        assert _ehdokkaat(A) == [1, 4, 5]
        db.execute("SELECT KID, KysID FROM Vastaukset WHERE TID = %s AND Malli IS NOT NULL "
                   "AND Kehotetiiviste IS NULL ORDER BY KID, KysID", (TID,))
        assert db.fetchall() == [(1, 901), (1, 902), (2, 901), (2, 902), (3, 901), (3, 902), (4, 902), (5, 902)]
        assert kielikorjaus.etsi(TID) == ([], [])
        assert _ihmisen_tyo(db) == ennen
    # Vanha tulos on voimassa uudelleenajoon asti
    db.execute("SELECT COUNT(*) FROM Kurssiluokitus WHERE TID = %s AND KID <= 6 AND Mukana = 1", (TID,))
    assert db.fetchone() == (5,)

    _luokittele(A, luokiteltavat, mukana=False)
    mallit.aseta_vastaukset(TID, [(902, kid, "uusi", "a", None, None, None, "v1", A["TMID"]) for kid in (1, 4, 5)])
    assert _ehdokkaat(A) == [] and kielikorjaus.etsi(TID) == ([], [])
    assert _ihmisen_tyo(db) == ennen


def test_vertailussa_merkitaan_kaikkien_mallien_paatokset(db):
    db.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys) VALUES (%s, %s, 'b', 'b', 1)",
               (B["TMID"], TID))
    _luokittele(B, range(1, 7))
    _vanhenna(db)
    uudelleenajo.merkitse(TID, *kielikorjaus.etsi(TID))
    assert _ehdokkaat(A) == _ehdokkaat(B) == [1, 2, 3, 4, 5]   # myös ihmisen ratkaisemat


def test_arviointi_ajaa_merkityt_mukana_olevat(db):
    from arviointi import llmarviointi
    tutkimus = next(t for t in mallit.hae_tutkimukset() if t["TID"] == TID)
    for kysid, tiiviste in llmarviointi._kysymystiivisteet(tutkimus).items():
        db.execute("UPDATE Vastaukset SET Kehotetiiviste = %s WHERE KysID = %s AND Malli IS NOT NULL", (tiiviste, kysid))
    assert llmarviointi.laske_tyomaara(llmarviointi._selvita_tyot(tutkimus)) == (0, 0, 0)
    uudelleenajo.merkitse(TID, *kielikorjaus.etsi(TID))
    assert llmarviointi.laske_tyomaara(llmarviointi._selvita_tyot(tutkimus)) == (0, 0, 4)   # 1, 3, 4, 5; ihminen poisti 2:n


def test_korjauksen_jalkeen_tehtya_ei_tarjota(db):
    db.execute("UPDATE LlmLuokitus SET Aikaleima = '2026-12-22 12:00:01' WHERE TID = %s AND KID = 1", (TID,))
    assert kielikorjaus.etsi(TID)[0] == [4, 5]


def test_vanhaa_testiajoa_ei_tarjota_siirrettavaksi(db):
    testimallit.aseta_testiluokitus("ajo4", 5, TID, 1, True, "p", "a", "t1")
    testimallit.aseta_testivastaus("ajo4", 5, TID, 901, 1, "v", "a", tiiviste="v1")
    for taulu in ("Kurssiluokitus_testi", "Vastaukset_testi"):
        db.execute(f"UPDATE {taulu} SET Luotu = %s WHERE TID = %s", (VANHA, TID))
    uudelleenajo.merkitse(TID, *kielikorjaus.etsi(TID))
    assert testimallit.hae_siirrettavat_ajot_luokittelu(TID, "t1") == []
    assert testimallit.hae_siirrettavat_ajot_arviointi(TID, ["v1"]) == []


def test_puuttuva_rajamigraatio_kerrotaan(db):
    db.execute("DELETE FROM _migraatiot WHERE nimi = 'migraatio_028.sql'")
    with pytest.raises(ValueError, match="migraatio_028"):
        kielikorjaus.etsi(TID)
