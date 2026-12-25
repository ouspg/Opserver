"""LLM-arviointien vastaukset ja ihmisten korjaukset niihin (HITL-B)."""
from tietokanta.yhteys import yhteys
from tietokanta._yhteiset import (
    VASTAUS_PAIVITYS, _hae_arvo, _hae_kaikki, _json, _lisaa_rivit, _pura_json, _rivit_dikteina,
    _suorita, _tutkimus_kurssi_scope, tulosrivi_sql,
)


def _vastattu_sql(v: str = "v") -> str:
    """SQL-ehto: rivillä on jokin vastaus (teksti, luokka, pisteet tai lista)."""
    return (f"(({v}.Vastaus IS NOT NULL AND {v}.Vastaus <> '') OR {v}.Luokka IS NOT NULL"
            f" OR {v}.Pisteet IS NOT NULL OR {v}.Lista IS NOT NULL)")


def sailyta_hyvaksytyt(kursori, ehto: str, params) -> None:
    """Kopioi ihmisen hyväksymät (👍) LLM-vastaukset ihmisen riveiksi, ennen kuin LLM-rivit (alias v)
    korvataan tai poistetaan: hyväksytty vastaus pysyy lopullisena, vaikka malli vastaisi nyt toisin.
    HyvaksyjaNimi jää riville ja erottaa sen korjauksesta. Jos ihminen on jo korjannut vastauksen,
    korjaus riittää. Raakana tallennettua JSONia ei kopioida (arviointi.korjaus korvaa sen)."""
    kursori.execute(
        f"""INSERT IGNORE INTO Vastaukset
                (TID, KysID, KID, Vastaus, Pisteet, Luokka, Lista, KayttajaNimi, Sahkoposti,
                 HyvaksyjaNimi, HyvaksyjaSahkoposti, Aikaleima)
            SELECT v.TID, v.KysID, v.KID, v.Vastaus, v.Pisteet, v.Luokka, v.Lista, v.HyvaksyjaNimi,
                   v.HyvaksyjaSahkoposti, v.HyvaksyjaNimi, v.HyvaksyjaSahkoposti, v.Aikaleima
            FROM Vastaukset v
            WHERE v.Malli IS NOT NULL AND v.HyvaksyjaNimi IS NOT NULL
              AND LEFT(COALESCE(v.Vastaus, ''), 1) <> '{{' AND {ehto}
              AND NOT EXISTS (SELECT 1 FROM Vastaukset h
                              WHERE h.KysID = v.KysID AND h.KID = v.KID AND h.Malli IS NULL)""", params)


def aseta_vastaukset(tid: int, rivit: list[tuple]) -> None:
    """LLM:n vastaukset yhdellä monirivisellä upsertilla.
    rivit: (kysid, kid, vastaus, malli, pisteet, luokka, lista, tiiviste, tmid).

    KayttajaNimi jää tyhjäksi → uniikki_kys_kid_kayttaja_tmid antaa yhden rivin per
    (kysymys, kurssi, malliasetelma), eli uudelleenajo päivittää saman rivin.
    Malli ei koskaan NULL: se erottaa LLM-rivin ihmisen korjauksesta.
    """
    if not rivit:
        return
    with yhteys() as yht:
        with yht.cursor() as kursori:
            sailyta_hyvaksytyt(
                kursori, f"(v.KysID, v.KID, v.TMID) IN ({','.join(['(%s,%s,%s)'] * len(rivit))})",
                [arvo for r in rivit for arvo in (r[0], r[1], r[-1])])
            _lisaa_rivit(
                kursori,
                "INSERT INTO Vastaukset (TID, KysID, KID, Vastaus, Malli, Pisteet, Luokka, Lista, Kehotetiiviste, TMID)",
                [(tid, kysid, kid, vastaus, malli or "", pisteet, luokka, _json(lista), tiiviste, tmid)
                 for kysid, kid, vastaus, malli, pisteet, luokka, lista, tiiviste, tmid in rivit],
                VASTAUS_PAIVITYS,
            )


def hyvaksy_vastaus(tid: int, kid: int, kysid: int, nimi: str, sahkoposti: str | None) -> None:
    """Ihminen hyväksyy (peukuttaa) LLM:n arviointivastauksen (migraatio_024).

    Vain visuaalinen merkintä LLM-riville; HyvaksyjaNimi IS NULL = ei hyväksytty.
    Oma sarake eikä KayttajaNimi, koska se kuuluu uniikkiavaimeen ja erottaa
    LLM-rivin ('') ihmisten korjauksista. Vertailussa hyväksytään vain näytetty vastaus
    eli ensisijaisimman vastanneen asetelman rivi (sama järjestys kuin hae_vastaukset).
    """
    _suorita(
        f"""UPDATE Vastaukset SET HyvaksyjaNimi = %s, HyvaksyjaSahkoposti = %s
           WHERE TID = %s AND KID = %s AND KysID = %s AND Malli IS NOT NULL AND {tulosrivi_sql('Vastaukset')}
           ORDER BY (SELECT tm.Jarjestys FROM TutkimusMalli tm WHERE tm.TMID = Vastaukset.TMID), TMID
           LIMIT 1""",
        (nimi, sahkoposti or None, tid, kid, kysid),
    )


def hae_raakana_tallennetut_vastaukset(tid: int) -> list[dict]:
    """Vastaukset, joiden teksti on jäänyt raa'aksi JSON-objektiksi ('{...}').

    Syntyi kun malli palautti kysymyskohtaisen vastauksen JSON-merkkijonona:
    jäsentämätön teksti päätyi Vastaus-kenttään ja Luokka/Pisteet/Lista jäivät
    tyhjiksi. Data on tallessa, joten rivit voi korjata jäsentämällä uudelleen
    (arviointi.korjaus) — uutta LLM-ajoa ei tarvita.
    """
    return _hae_kaikki(
        """SELECT v.VasID, v.KysID, v.KID, v.Vastaus, v.Malli, v.Kehotetiiviste, v.TMID
           FROM Vastaukset v
           JOIN Kysymykset ky ON ky.KysID = v.KysID
           WHERE ky.TID = %s AND v.Malli IS NOT NULL AND v.Vastaus LIKE '{%%'""",
        (tid,),
    )


def hae_epakanoniset_luokat(tid: int, sallitut: dict[int, list[str]]) -> list[dict]:
    """Luokittelukysymysten vastausrivit, joiden Luokka ei ole täsmälleen mikään
    sallituista nimistä ({KysID: [nimet]}). Vertailu binäärinä: kannan oletuskollaatio
    (utf8mb4_0900_ai_ci) pitäisi 'ei lainkaan ' -tyyppiset arvot jo sallittuina."""
    if not sallitut:
        return []
    ehdot, params = [], [tid]
    for kysid, nimet in sallitut.items():
        ehdot.append(f"(KysID = %s AND Luokka COLLATE utf8mb4_bin NOT IN ({','.join(['%s'] * len(nimet))}))")
        params += [kysid, *nimet]
    return _hae_kaikki(
        f"""SELECT VasID, KysID, KID, Luokka FROM Vastaukset
            WHERE TID = %s AND Luokka IS NOT NULL AND Luokka <> '' AND ({' OR '.join(ehdot)})""",
        tuple(params),
    )


def paivita_luokat(rivit: list[tuple[str, int]]) -> None:
    """Asettaa Luokka-arvot riveittäin [(luokka, VasID)]. Ei koske muihin kenttiin:
    hyväksyntä ja Aikaleima (ihmisen korjauksen ajankohta) säilyvät."""
    with yhteys() as yht:
        with yht.cursor() as kursori:
            kursori.executemany("UPDATE Vastaukset SET Luokka = %s WHERE VasID = %s", rivit)


def hae_vastaus_tiivisteet(tid: int, asetelma: dict | None = None) -> dict[tuple[int, int], dict]:
    """Palauttaa tutkimuksen vastausten tilan: {(KID, KysID): {tiiviste, vastattu, hitl, lista}}.

    vastattu = True jos vastauksessa on ei-tyhjä teksti, luokka tai pisteet.
    Käytetään tunnistamaan mitkä (kurssi, kysymys) -parit tarvitsevat
    (uudelleen)arvioinnin kehotteen/kysymyksen muututtua.

    hitl = True jos ihminen on korjannut vastauksen. Silloin LLM ei aja sitä
    uudelleen edes kehotteen muuttuessa — sama sääntö kuin luokittelupuolella
    (_luokittelemattomat_ehto sulkee HitlKorjaus-kurssit pois). Ihmisen työtä ei
    ylikirjoiteta, ja riittämättömän opinto-oppaan täydennys säilyy.

    lista = Lista-sarakkeen MD5 (raportin tuoreus: lista-arvojen yhdistäminen
    muuttaa vain sitä, ks. raportti.listanormalisointi).

    Oletuksena lopullinen vastaus: ihmisen rivi, muuten ensisijaisin asetelma.
    asetelma (vertailu): vain sen omalla mallilla tuotetut vastaukset. Ihmisen rivit eivät
    ole mukana, koska mallit ajetaan myös ihmisen korjaamiin (juuri niihin verrataan).
    """
    ehto, params = (f" AND {tulosrivi_sql('v')}", (tid,)) if asetelma is None else (
        " AND v.TMID = %s AND v.Malli = %s", (tid, asetelma["TMID"], asetelma["Malli"]))
    with yhteys() as yht:
        with yht.cursor() as kursori:
            kursori.execute(f"""
                SELECT v.KID, v.KysID, v.Kehotetiiviste, (v.Malli IS NULL) AS Hitl,
                       {_vastattu_sql()} AS Vastattu,
                       MD5(v.Lista) AS ListaTiiviste
                FROM Vastaukset v
                LEFT JOIN TutkimusMalli tm ON tm.TMID = v.TMID
                WHERE v.TID = %s{ehto}
                ORDER BY (v.Malli IS NULL), tm.Jarjestys DESC, v.TMID DESC
            """, params)
            # ORDER BY: viimeinen kirjoittaa edellisten yli → samalla (KID, KysID) -parilla
            # voittaa ihmisen korjaus, muuten ensisijaisin asetelma.
            return {
                (r["KID"], r["KysID"]): {
                    "tiiviste": r["Kehotetiiviste"],
                    "vastattu": bool(r["Vastattu"]),
                    "hitl": bool(r["Hitl"]),
                    "lista": r.get("ListaTiiviste"),
                }
                for r in _rivit_dikteina(kursori)
            }


def hae_vastausten_lkm(kysid: int) -> int:
    return _hae_arvo("SELECT COUNT(*) FROM Vastaukset WHERE KysID = %s", (kysid,))


def poista_vastaukset_kysymykselta(kysid: int) -> None:
    _suorita("DELETE FROM Vastaukset WHERE KysID = %s", (kysid,))


def hae_vastaukset(tid: int, vain_mukana: bool = False, kidit: list[int] | None = None) -> list[dict]:
    """Tutkimuksen vastaukset: sekä LLM:n että ihmisten korjaukset (ei vertailumallien vastauksia).

    Rivin alkuperä: Malli IS NULL → ihmisen korjaus, muuten LLM:n vastaus
    (ks. migraatio_022). Saman (kysymys, kurssi) -parin sisällä ensin ihmisen rivit
    uusin ensin, sitten LLM-rivit ensisijaisin asetelma ensin, jotta esittäjä voi ottaa
    ensimmäisen osuman voittajaksi.

    kidit: vain nämä kurssit (sivutettu näkymä).

    vain_mukana: vain kurssit, jotka ovat nyt mukana (Kurssiluokitus.Mukana = 1).
    HITL:ssä pois käännetyn kurssin vanhat vastaukset jäävät kantaan, mutta
    raportin tilastoihin ne eivät kuulu. Rajaus JOINilla kannassa.
    """
    mukana_join = ("JOIN Kurssiluokitus kl ON kl.TID = v.TID AND kl.KID = v.KID AND kl.Mukana = 1"
                   if vain_mukana else "")
    if kidit is not None and not kidit:
        return []
    kid_ehto = f" AND v.KID IN ({','.join(['%s'] * len(kidit))})" if kidit else ""
    with yhteys() as yht:
        with yht.cursor() as kursori:
            kursori.execute(f"""
                SELECT v.*
                FROM Vastaukset v
                LEFT JOIN TutkimusMalli tm ON tm.TMID = v.TMID
                {mukana_join}
                WHERE v.TID = %s AND {tulosrivi_sql('v')}{kid_ehto}
                ORDER BY v.KID, v.KysID, (v.Malli IS NULL) DESC, tm.Jarjestys, v.TMID, v.Aikaleima DESC
            """, (tid, *(kidit or [])))
            rivit = _rivit_dikteina(kursori)
    return _pura_json(rivit, "Lista")


def _arvioimattomat_ehto(tid: int) -> tuple[str, tuple]:
    """FROM+GROUP BY (ja parametrit) mukaan otetuille kursseille, joilta puuttuu
    vielä ei-tyhjiä vastauksia.

    GROUP BY -aggregaatti korreloidun per-rivi-alikyselyn sijaan: aiemmin jokaista
    mukana-kurssia kohti ajettiin oma COUNT-alikysely (O(kurssit) × etälatenssi).
    Nyt kurssit, kysymykset ja vastaukset yhdistetään kertaalleen ja verrataan
    vastattujen kysymysten määrää kysymysten kokonaismäärään.

    Vertailussa (useita asetelmia) jokaisen asetelman on vastattava jokaiseen kysymykseen.
    Muuten riittää mikä tahansa rivi, myös ihmisen.

    Palauttaa fragmentin, joka ryhmittelee k.KID:n mukaan → kutsuja kietoo sen:
    rivihaku `SELECT k.* {ehto}`, lukumäärä `SELECT COUNT(*) FROM (SELECT k.KID {ehto}) t`.
    """
    scope_where, sp = _tutkimus_kurssi_scope(tid)
    where_sql = f"WHERE {scope_where}"
    ehto = f"""
        FROM Kurssi k
        JOIN Kurssiluokitus kl ON k.KID = kl.KID AND kl.TID = %s AND kl.Mukana = 1
        LEFT JOIN Kysymykset ky ON ky.TID = %s
        LEFT JOIN TutkimusMalli tm ON tm.TID = %s AND NOT tm.VainVertailu
        LEFT JOIN Vastaukset v ON v.KID = k.KID AND v.KysID = ky.KysID AND v.Vastaus <> ''
             AND {tulosrivi_sql('v')}
             AND (v.TMID = tm.TMID
                  OR (SELECT COUNT(*) FROM TutkimusMalli WHERE TID = %s AND NOT VainVertailu) <= 1)
        {where_sql}
        GROUP BY k.KID
        HAVING COUNT(DISTINCT v.KysID, COALESCE(tm.TMID, 0)) < COUNT(DISTINCT ky.KysID, COALESCE(tm.TMID, 0))
    """
    return ehto, (tid, tid, tid, tid, *sp)


def laske_arvioimattomat(tid: int) -> int:
    """Arvioimattomien kurssien (mukana, mutta ei vielä kaikkia ei-tyhjiä vastauksia)
    lukumäärä tutkimuksen rajauksessa."""
    ehto, params = _arvioimattomat_ehto(tid)
    return int(_hae_arvo(f"SELECT COUNT(*) FROM (SELECT k.KID {ehto}) t", params))


def laske_kiistanalaiset_vastaukset(tid: int) -> int:
    """Montako (kurssi, kysymys) -paria odottaa ihmistä, koska malliasetelmien vastaukset
    eroavat eikä ihmisen riviä ole. Vain nyt mukana olevat kurssit.

    Ero kysymystyypin mukaan: eri luokka, eri pisteet tai eri listajoukko (järjestys ja
    toisto eivät ratkaise). Vapaa teksti ei ole koskaan kiista. Vastaamatta jättänyt
    asetelma ei tee kiistaa. Listat vertaillaan tallennettuina, eli kirjoitusasuerot
    katoavat vasta lista-arvojen yhdistämisessä (raportti.listanormalisointi)."""
    lista_v, lista_e = "COALESCE(v.Lista, JSON_ARRAY())", "COALESCE(e.Lista, JSON_ARRAY())"
    return int(_hae_arvo(
        f"""SELECT COUNT(DISTINCT v.KID, v.KysID)
            FROM Vastaukset v
            JOIN Vastaukset e ON e.KysID = v.KysID AND e.KID = v.KID AND e.TMID > v.TMID
            JOIN Kysymykset ky ON ky.KysID = v.KysID
            JOIN Kurssiluokitus kl ON kl.TID = v.TID AND kl.KID = v.KID AND kl.Mukana = 1
            WHERE v.TID = %s AND {_vastattu_sql("v")} AND {_vastattu_sql("e")}
              AND {tulosrivi_sql("v")} AND {tulosrivi_sql("e")}
              AND CASE ky.Luokittelu
                    WHEN 'luokittelu' THEN NOT (v.Luokka <=> e.Luokka)
                    WHEN 'asteikko' THEN NOT (v.Pisteet <=> e.Pisteet)
                    WHEN 'lista' THEN NOT (JSON_CONTAINS({lista_v}, {lista_e})
                                           AND JSON_CONTAINS({lista_e}, {lista_v}))
                    ELSE 0 END
              AND NOT EXISTS (SELECT 1 FROM Vastaukset h
                              WHERE h.KysID = v.KysID AND h.KID = v.KID AND h.Malli IS NULL)""",
        (tid,)))


# --- HITL-vastaukset (ihmisen korjaukset arviointeihin) ---

def tallenna_hitl_vastaus(tid: int, kid: int, kysid: int, vastaus: str,
                          nimi: str, sahkoposti: str, pisteet: float | None = None,
                          luokka: str | None = None, lista: list | None = None,
                          juurisyy: str | None = None) -> None:
    """Ihmisen korjaama vastaus samaan tauluun kuin LLM:n vastaus (migraatio_022).

    Malli ja Kehotetiiviste jäävät NULLiksi — se erottaa HITL-rivin LLM-rivistä.
    Sama korjaaja päivittää oman aiemman korjauksensa (uniikki_kys_kid_kayttaja_tmid),
    eri korjaajien rivit säilyvät erillisinä. Aikaleima päivittyy korjatessa.
    """
    lista_json = _json(lista)
    _suorita(
        """INSERT INTO Vastaukset
               (TID, KysID, KID, Vastaus, Pisteet, Luokka, Lista,
                KayttajaNimi, Sahkoposti, Juurisyy, Malli, Kehotetiiviste)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, NULL)
           ON DUPLICATE KEY UPDATE
               Vastaus = VALUES(Vastaus), Pisteet = VALUES(Pisteet),
               Luokka = VALUES(Luokka), Lista = VALUES(Lista),
               Sahkoposti = VALUES(Sahkoposti), Juurisyy = VALUES(Juurisyy),
               HyvaksyjaNimi = NULL, HyvaksyjaSahkoposti = NULL,
               Aikaleima = CURRENT_TIMESTAMP""",
        (tid, kysid, kid, vastaus, pisteet, luokka, lista_json,
         nimi, sahkoposti, juurisyy),
    )


def hae_hitl_vastaukset(tid: int) -> list[dict]:
    """Ihmisten korjaamat vastaukset tälle tutkimukselle (uusin ensin)."""
    with yhteys() as yht:
        with yht.cursor() as kursori:
            kursori.execute(
                """SELECT KID, KysID, Vastaus, Pisteet, Luokka, Lista,
                          KayttajaNimi, Sahkoposti, Juurisyy, Aikaleima
                   FROM Vastaukset
                   WHERE TID = %s AND Malli IS NULL
                   ORDER BY Aikaleima DESC""",
                (tid,),
            )
            rivit = _rivit_dikteina(kursori)
    return _pura_json(rivit, "Lista")
