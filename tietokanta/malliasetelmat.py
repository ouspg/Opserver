"""Tutkimuskohtaiset malliasetelmat (malli + ajatteluponnistus + lämpötila) ja
LLM-kutsujen kirjanpito (migraatio_027, mallivertailu.md vaihe 1)."""
from tietokanta.yhteys import yhteys
from tietokanta._yhteiset import _hae_kaikki, _suorita
from tietokanta.llmluokitukset import koosta_luokitukset
from tietokanta.vastaukset import sailyta_hyvaksytyt

PONNISTUKSET = ("minimal", "low", "medium", "high")


def muodosta_nimi(malli: str, ponnistus: str | None = None, lampotila: float | None = None) -> str:
    """Asetelman näyttönimi; kertoo vain oletuksesta poikkeavat asetukset."""
    osat = [malli]
    if ponnistus:
        osat.append(ponnistus)
    if lampotila is not None:
        osat.append(f"T{float(lampotila):g}")
    return " · ".join(osat)


def _normalisoi(rivi: dict) -> dict:
    """Decimal → float, jotta asetelma kulkee sellaisenaan JSON-pyyntöön."""
    if rivi.get("Lampotila") is not None:
        rivi["Lampotila"] = float(rivi["Lampotila"])
    return rivi


def hae_asetelmat(tid: int) -> list[dict]:
    """Tutkimuksen asetelmat, ensisijainen ensin."""
    rivit = _hae_kaikki(
        """SELECT TMID, TID, Malli, Ajatteluponnistus, Lampotila, Nimi, Jarjestys
           FROM TutkimusMalli WHERE TID = %s ORDER BY Jarjestys, TMID""",
        (tid,),
    )
    return [_normalisoi(r) for r in rivit]


def vaadi_asetelmat(tid: int) -> list[dict]:
    """Asetelmat, ensisijainen ensin; virhe jos tutkimukselle ei ole valittu mallia."""
    asetelmat = hae_asetelmat(tid)
    if not asetelmat:
        raise EnvironmentError(
            "Tutkimukselle ei ole valittu LLM-mallia — lisää malli tutkimuksen "
            "asetuksissa (Tutkimusten hallinta → Muokkaa tutkimusta → Mallit).")
    return asetelmat


def vaadi_ensisijainen_asetelma(tid: int) -> dict:
    return vaadi_asetelmat(tid)[0]


def aseta_asetelmat(tid: int, asetelmat: list[dict]) -> None:
    """Synkronoi tutkimuksen asetelmat listaan (järjestys = listan järjestys).

    TMID:llinen rivi säilyy (vain järjestys päivittyy — asetukset ovat lukittuja,
    muutos = uusi asetelma); TMID:tön lisätään; listasta puuttuvat poistetaan
    tuloksineen (CASCADE; ihmisen hyväksymät vastaukset säilyvät), ja luokitukset koostetaan jäljelle jääneistä.
    Yksi yhteys = yksi transaktio.
    """
    with yhteys() as yht:
        with yht.cursor() as kursori:
            sailyvat = [a["TMID"] for a in asetelmat if a.get("TMID")]
            poistuvat = f"TMID NOT IN ({','.join(['%s'] * len(sailyvat))})" if sailyvat else "TMID IS NOT NULL"
            sailyta_hyvaksytyt(kursori, f"v.TID = %s AND v.{poistuvat}", (tid, *sailyvat))
            kursori.execute(f"DELETE FROM TutkimusMalli WHERE TID = %s AND {poistuvat}", (tid, *sailyvat))
            if kursori.rowcount:
                koosta_luokitukset(kursori, tid)
            for jarjestys, a in enumerate(asetelmat):
                if a.get("TMID"):
                    kursori.execute(
                        "UPDATE TutkimusMalli SET Jarjestys = %s WHERE TID = %s AND TMID = %s",
                        (jarjestys, tid, a["TMID"]),
                    )
                else:
                    ponnistus = a.get("Ajatteluponnistus") or None
                    lampotila = a.get("Lampotila")
                    kursori.execute(
                        """INSERT INTO TutkimusMalli (TID, Malli, Ajatteluponnistus, Lampotila, Nimi, Jarjestys)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        (tid, a["Malli"], ponnistus, lampotila,
                         muodosta_nimi(a["Malli"], ponnistus, lampotila), jarjestys),
                    )


def kopioi_asetelmat(kursori, lahde_tid: int, uusi_tid: int) -> None:
    """Kopioi asetelmat toiseen tutkimukseen (monistus) kutsujan transaktiossa."""
    kursori.execute(
        """INSERT INTO TutkimusMalli (TID, Malli, Ajatteluponnistus, Lampotila, Nimi, Jarjestys)
           SELECT %s, Malli, Ajatteluponnistus, Lampotila, Nimi, Jarjestys
           FROM TutkimusMalli WHERE TID = %s ORDER BY Jarjestys, TMID""",
        (uusi_tid, lahde_tid),
    )


def kirjaa_llm_kutsu(tid: int, tmid: int | None, malli: str, vaihe: str, onnistui: bool,
                     kesto_ms: int, kaytto: dict | None = None, tarjoaja: str | None = None) -> None:
    """Yksi LlmKutsu-rivi. kaytto = OpenAI-yhteensopiva usage-objekti
    (OpenRouter lisää cost- ja reasoning-tiedot)."""
    kaytto = kaytto or {}
    ajattelu = (kaytto.get("completion_tokens_details") or {}).get("reasoning_tokens")
    _suorita(
        """INSERT INTO LlmKutsu (TID, TMID, Malli, Vaihe, Tarjoaja, TokenitSisaan, TokenitUlos,
                                 TokenitAjattelu, Kustannus, KestoMs, Onnistui)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (tid, tmid, malli, vaihe, tarjoaja, kaytto.get("prompt_tokens"),
         kaytto.get("completion_tokens"), ajattelu, kaytto.get("cost"), kesto_ms, onnistui),
    )

