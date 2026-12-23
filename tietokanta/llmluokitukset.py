"""LLM-luokitukset malliasetelmittain (LlmLuokitus) ja niiden koostaminen lopulliseksi
päätökseksi Kurssiluokitus-tauluun (migraatio_028, mallivertailu.md vaihe 2)."""
from tietokanta.yhteys import yhteys
from tietokanta._yhteiset import _hae_arvo, _hae_kaikki, _lisaa_rivit, _tutkimus_kurssi_scope, kiistanalainen_sql


def _kid_ehto(sarake: str, kidit: list[int] | None) -> tuple[str, list[int]]:
    """AND-ehto KID-listalle; None = ei rajausta."""
    if kidit is None:
        return "", []
    return f" AND {sarake} IN ({','.join(['%s'] * len(kidit))})", list(kidit)


def koosta_luokitukset(kursori, tid: int, kidit: list[int] | None = None) -> None:
    """Koostaa asetelmien päätökset Kurssiluokitus-riveille kutsujan transaktiossa
    (kidit=None: koko tutkimus).

    Yksimielinen päätös → Mukana 1/0, erimielisyys → NULL (kiistanalainen, odottaa ihmistä).
    Peruste, malli ja tiiviste tulevat ensisijaisimmalta vastanneelta asetelmalta.
    Ihmisen ratkaisemista (HITL-korjaus tai hyväksyntä) päivittyvät vain lukumäärät. Korjaus ei
    ole enää voimassa, jos meta-suodatuksen uusinta on nollannut päätöksen (Mukana IS NULL).
    Kun kurssille ei ole enää yhtään LLM-päätöstä (asetelma poistettu), vain lukumäärät
    nollautuvat ja edellinen lopputulos jää voimaan seuraavaan ajoon asti."""
    l_ehto, l_params = _kid_ehto("l.KID", kidit)
    kl_ehto, kl_params = _kid_ehto("kl.KID", kidit)
    pidetaan = "(h.KID IS NOT NULL OR kl.KayttajaNimi IS NOT NULL OR s.KID IS NULL)"
    kursori.execute(
        f"""UPDATE Kurssiluokitus kl
            LEFT JOIN (
                SELECT l.KID, l.Luokitteluperuste, l.Malli, l.Kehotetiiviste,
                       COUNT(*) OVER (PARTITION BY l.KID) AS Lkm,
                       SUM(l.Mukana) OVER (PARTITION BY l.KID) AS MukanaLkm,
                       ROW_NUMBER() OVER (PARTITION BY l.KID ORDER BY tm.Jarjestys, tm.TMID) AS Nro
                FROM LlmLuokitus l JOIN TutkimusMalli tm ON tm.TMID = l.TMID
                WHERE l.TID = %s{l_ehto}
            ) s ON s.KID = kl.KID AND s.Nro = 1
            LEFT JOIN (SELECT DISTINCT hk.KID FROM HitlKorjaus hk
                       JOIN Kurssiluokitus p ON p.TID = hk.TID AND p.KID = hk.KID
                       WHERE hk.TID = %s AND p.Mukana IS NOT NULL) h ON h.KID = kl.KID
            SET kl.LlmLkm = s.Lkm, kl.LlmMukanaLkm = s.MukanaLkm,
                kl.Mukana = IF({pidetaan}, kl.Mukana,
                               CASE s.MukanaLkm WHEN s.Lkm THEN 1 WHEN 0 THEN 0 ELSE NULL END),
                kl.Luokitteluperuste = IF({pidetaan}, kl.Luokitteluperuste, s.Luokitteluperuste),
                kl.Malli = IF({pidetaan}, kl.Malli, s.Malli),
                kl.Kehotetiiviste = IF({pidetaan}, kl.Kehotetiiviste, s.Kehotetiiviste)
            WHERE kl.TID = %s{kl_ehto} AND (s.KID IS NOT NULL OR kl.LlmLkm IS NOT NULL)""",
        (tid, *l_params, tid, tid, *kl_params),
    )


def tallenna_llm_luokitukset(tid: int, asetelma: dict, rivit: list[tuple],
                             tiiviste: str | None = None) -> None:
    """Yhden asetelman päätökset (kid, mukana, perustelu) + koostus samassa transaktiossa,
    joten keskeytynyt ajo ei jätä raakapäätöksiä ja lopullista päätöstä eri tahtiin."""
    if not rivit:
        return
    kidit = [kid for kid, _, _ in rivit]
    kid_ehto, kid_params = _kid_ehto("KID", kidit)
    with yhteys() as yht:
        with yht.cursor() as kursori:
            _lisaa_rivit(
                kursori,
                "INSERT INTO LlmLuokitus (TID, KID, TMID, Mukana, Luokitteluperuste, Malli, Kehotetiiviste)",
                [(tid, kid, asetelma["TMID"], mukana, perustelu, asetelma["Malli"], tiiviste)
                 for kid, mukana, perustelu in rivit],
                """ON DUPLICATE KEY UPDATE Mukana = VALUES(Mukana),
                   Luokitteluperuste = VALUES(Luokitteluperuste), Malli = VALUES(Malli),
                   Kehotetiiviste = VALUES(Kehotetiiviste), Aikaleima = CURRENT_TIMESTAMP""",
            )
            # Meta-suodattamattomalla kurssilla ei ole vielä lopullisen päätöksen riviä.
            _lisaa_rivit(kursori, "INSERT IGNORE INTO Kurssiluokitus (TID, KID)", [(tid, kid) for kid in kidit])
            # Yhden mallin tutkimuksessa uusi päätös ei peri vanhan päätöksen hyväksyntää.
            # Vertailussa hyväksyntä on ihmisen kanta, jota toinen malli ei kumoa.
            kursori.execute(
                f"""UPDATE Kurssiluokitus kl SET KayttajaNimi = NULL, Sahkoposti = NULL
                    WHERE TID = %s{kid_ehto} AND KayttajaNimi IS NOT NULL
                      AND (SELECT COUNT(*) FROM TutkimusMalli tm WHERE tm.TID = %s) = 1
                      AND NOT EXISTS (SELECT 1 FROM HitlKorjaus h WHERE h.TID = kl.TID AND h.KID = kl.KID)""",
                (tid, *kid_params, tid),
            )
            koosta_luokitukset(kursori, tid, kidit)


def hae_mallien_paatokset(tid: int, kid: int) -> list[dict]:
    """Yhden kurssin päätökset asetelmittain, ensisijainen ensin. Malli = rivin todellinen
    malli (vanhalla rivillä voi poiketa asetelmasta, jonka nimi on Nimi)."""
    return _hae_kaikki(
        """SELECT tm.Nimi, l.Malli, l.Mukana, l.Luokitteluperuste
           FROM LlmLuokitus l JOIN TutkimusMalli tm ON tm.TMID = l.TMID
           WHERE l.TID = %s AND l.KID = %s ORDER BY tm.Jarjestys, tm.TMID""",
        (tid, kid),
    )


def laske_kiistanalaiset(tid: int) -> int:
    """Tutkimuksen rajauksen kurssit, joista asetelmat ovat eri mieltä eikä ihminen ole ratkaissut."""
    where, params = _tutkimus_kurssi_scope(tid)
    return int(_hae_arvo(
        f"SELECT COUNT(*) FROM Kurssiluokitus kl JOIN Kurssi k ON k.KID = kl.KID "
        f"WHERE kl.TID = %s AND {kiistanalainen_sql()} AND {where}", (tid, *params)))
