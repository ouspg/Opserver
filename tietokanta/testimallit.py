"""Testierä-taulujen pysyvyys (Kurssiluokitus_testi, Vastaukset_testi).

Erillään oikeiden tulosten funktioista (tietokanta.mallit): testiajot kirjataan
ajotunnuksella (Ajo) ja voidaan poistaa kohdennetusti oikeita tuloksia
koskematta. Ks. migraatio_015.sql.
"""
from tietokanta.yhteys import yhteys
from tietokanta._yhteiset import (
    _hae_kaikki, _hae_sarake, _suorita, _json, VASTAUS_PAIVITYS,
)
from tietokanta.llmluokitukset import tallenna_llm_luokitukset
from tietokanta.vastaukset import sailyta_hyvaksytyt
from tietokanta.malliasetelmat import hae_asetelmat


def _testiajon_asetelma(tid: int, malli: str | None) -> dict:
    """Asetelma, jolle testiajon tulokset siirretään. ValueError, jos malli ei ole enää mukana.

    ponytail: testitaulu ei tiedä ponnistusta/lämpötilaa; saman mallin asetelmista
    valitaan ensimmäinen (testierä ajetaan aina ensisijaisella). TMID testitauluun, jos ei riitä."""
    asetelma = next((a for a in hae_asetelmat(tid) if a["Malli"] == malli), None)
    if asetelma is None:
        raise ValueError(f"Testiajon malli {malli or '?'} ei ole enää tutkimuksen malliasetelmissa.")
    return asetelma


# --- Luokittelun testierät ---

def aseta_testiluokitus(ajo: str, erakoko: int, tid: int, kid: int, mukana: bool | None,
                        perustelu: str, malli: str = "", tiiviste: str | None = None) -> None:
    """Kirjaa yhden kurssin testiluokituksen. Idempotentti (Ajo, TID, KID) -avaimella."""
    _suorita(
        """INSERT INTO Kurssiluokitus_testi
               (Ajo, Erakoko, TID, KID, Mukana, Luokitteluperuste, Malli, Kehotetiiviste)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE Mukana = VALUES(Mukana),
               Luokitteluperuste = VALUES(Luokitteluperuste), Malli = VALUES(Malli),
               Erakoko = VALUES(Erakoko), Kehotetiiviste = VALUES(Kehotetiiviste)""",
        (ajo, erakoko, tid, kid, mukana, perustelu, malli, tiiviste),
    )


def hae_siirrettavat_ajot_luokittelu(tid: int, tiiviste: str) -> list[str]:
    """Testiajot (nykyisellä kehotetiivisteellä), joiden kursseja ei vielä ole
    siirretty varsinaiseen aineistoon samalla tiivisteellä → siirto säästäisi tokeneita.
    Vain ajot, joiden malli on yhä tutkimuksen asetelmissa (muita ei voi siirtää)."""
    return _hae_sarake(
        """SELECT DISTINCT tt.Ajo
           FROM Kurssiluokitus_testi tt
           WHERE tt.TID = %s AND tt.Kehotetiiviste = %s AND tt.Mukana IS NOT NULL
             AND EXISTS (SELECT 1 FROM TutkimusMalli tm WHERE tm.TID = tt.TID AND tm.Malli = tt.Malli)
             AND NOT EXISTS (SELECT 1 FROM LlmLuokitus l
                             WHERE l.TID = tt.TID AND l.KID = tt.KID AND l.Malli = tt.Malli
                               AND l.Kehotetiiviste = tt.Kehotetiiviste)
           ORDER BY tt.Ajo""",
        (tid, tiiviste),
    )


def hae_testiajot_luokittelu(tid: int) -> list[dict]:
    """Tutkimuksen luokittelun testiajot ryhmiteltynä (uusin ensin)."""
    return _hae_kaikki(
        """SELECT Ajo, MIN(Erakoko) AS Erakoko, COUNT(*) AS Rivit,
                  SUM(Mukana = 1) AS Mukana, MIN(Malli) AS Malli, MAX(Luotu) AS Luotu
           FROM Kurssiluokitus_testi WHERE TID = %s
           GROUP BY Ajo ORDER BY Ajo DESC""",
        (tid,),
    )


def poista_testiajo_luokittelu(ajo: str) -> int:
    """Poistaa yhden luokittelun testiajon. Palauttaa poistettujen rivien määrän."""
    return _suorita("DELETE FROM Kurssiluokitus_testi WHERE Ajo = %s", (ajo,), rivimaara=True)


def siirra_testiajo_luokittelu(ajo: str) -> int:
    """Siirtää testiajon luokitukset varsinaiseen aineistoon sen asetelman päätöksinä,
    jolla on testiajon malli. Säilyttää Kehotetiivisteen, joten siirretyt tunnistetaan
    ajantasaisiksi. Palauttaa siirrettyjen kurssien määrän."""
    rivit = _hae_kaikki(
        """SELECT TID, KID, Mukana, Luokitteluperuste, Malli, Kehotetiiviste
           FROM Kurssiluokitus_testi WHERE Ajo = %s AND Mukana IS NOT NULL""",
        (ajo,),
    )
    if not rivit:
        return 0
    tid = rivit[0]["TID"]
    tallenna_llm_luokitukset(tid, _testiajon_asetelma(tid, rivit[0]["Malli"]),
                             [(r["KID"], r["Mukana"], r["Luokitteluperuste"]) for r in rivit],
                             tiiviste=rivit[0]["Kehotetiiviste"])
    return len(rivit)


# --- Arvioinnin testierät ---

def aseta_testivastaus(ajo: str, erakoko: int, tid: int, kysid: int, kid: int, vastaus: str,
                       malli: str = "", pisteet: float | None = None, luokka: str | None = None,
                       lista: list | None = None, tiiviste: str | None = None) -> None:
    """Kirjaa yhden (kysymys, kurssi) -testivastauksen. Idempotentti (Ajo, KysID, KID) -avaimella."""
    lista_json = _json(lista)
    _suorita(
        """INSERT INTO Vastaukset_testi
               (Ajo, Erakoko, TID, KysID, KID, Vastaus, Malli, Pisteet, Luokka, Lista, Kehotetiiviste)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE Vastaus = VALUES(Vastaus), Malli = VALUES(Malli),
               Erakoko = VALUES(Erakoko), Pisteet = VALUES(Pisteet), Luokka = VALUES(Luokka),
               Lista = VALUES(Lista), Kehotetiiviste = VALUES(Kehotetiiviste)""",
        (ajo, erakoko, tid, kysid, kid, vastaus, malli, pisteet, luokka, lista_json, tiiviste),
    )


def hae_siirrettavat_ajot_arviointi(tid: int, tiivisteet: list[str]) -> list[str]:
    """Testiajot, joiden vastauksia (nykyisillä kysymystiivisteillä) ei vielä ole
    siirretty varsinaiseen Vastaukset-tauluun → siirto säästäisi tokeneita.
    Vain ajot, joiden malli on yhä tutkimuksen asetelmissa (muita ei voi siirtää)."""
    if not tiivisteet:
        return []
    paikat = ",".join(["%s"] * len(tiivisteet))
    return _hae_sarake(
        f"""SELECT DISTINCT vt.Ajo
            FROM Vastaukset_testi vt
            LEFT JOIN Vastaukset v
              ON v.KysID = vt.KysID AND v.KID = vt.KID AND v.Kehotetiiviste = vt.Kehotetiiviste
                 AND v.Malli = vt.Malli
            WHERE vt.TID = %s AND vt.Kehotetiiviste IN ({paikat}) AND v.VasID IS NULL
              AND EXISTS (SELECT 1 FROM TutkimusMalli tm WHERE tm.TID = vt.TID AND tm.Malli = vt.Malli)
            ORDER BY vt.Ajo""",
        (tid, *tiivisteet),
    )


def hae_testiajot_arviointi(tid: int) -> list[dict]:
    """Tutkimuksen arvioinnin testiajot ryhmiteltynä (uusin ensin)."""
    return _hae_kaikki(
        """SELECT Ajo, MIN(Erakoko) AS Erakoko, COUNT(*) AS Vastauksia,
                  COUNT(DISTINCT KID) AS Kursseja, MIN(Malli) AS Malli, MAX(Luotu) AS Luotu
           FROM Vastaukset_testi WHERE TID = %s
           GROUP BY Ajo ORDER BY Ajo DESC""",
        (tid,),
    )


def poista_testiajo_arviointi(ajo: str) -> int:
    """Poistaa yhden arvioinnin testiajon. Palauttaa poistettujen rivien määrän."""
    return _suorita("DELETE FROM Vastaukset_testi WHERE Ajo = %s", (ajo,), rivimaara=True)


def siirra_testiajo_arviointi(ajo: str) -> int:
    """Siirtää testiajon vastaukset varsinaiseen Vastaukset-tauluun (upsert) sen
    asetelman vastauksiksi, jolla on testiajon malli. Säilyttää Kehotetiivisteen, joten siirretyt tunnistetaan ajantasaisiksi.
    Palauttaa siirrettyjen vastausten määrän."""
    ajot = _hae_kaikki(
        "SELECT TID, MIN(Malli) AS Malli, COUNT(*) AS Lkm FROM Vastaukset_testi WHERE Ajo = %s GROUP BY TID", (ajo,))
    if not ajot:
        return 0
    asetelma = _testiajon_asetelma(ajot[0]["TID"], ajot[0]["Malli"])
    with yhteys() as yht:
        with yht.cursor() as kursori:
            sailyta_hyvaksytyt(
                kursori, "v.TMID = %s AND (v.KysID, v.KID) IN (SELECT KysID, KID FROM Vastaukset_testi WHERE Ajo = %s)",
                (asetelma["TMID"], ajo))
            kursori.execute(
                """INSERT INTO Vastaukset
                       (TID, KysID, KID, Vastaus, Malli, Pisteet, Luokka, Lista, Kehotetiiviste, TMID)
                   SELECT TID, KysID, KID, Vastaus, Malli, Pisteet, Luokka, Lista, Kehotetiiviste, %s
                   FROM Vastaukset_testi WHERE Ajo = %s
                   """ + VASTAUS_PAIVITYS,
                (asetelma["TMID"], ajo),
            )
    return ajot[0]["Lkm"]
