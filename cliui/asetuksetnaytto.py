"""LLM-asetukset: uuden tutkimuksen oletusmalli, saatavuustarkistus, mallien selaus.

Tutkimuksen omat mallit ovat malliasetelmia (Tutkimusten hallinta → Mallit)."""
from cliui.apurit import piirra_otsikko, nayta_viesti, valitse_listasta
from cliui.tekstikentta import lue_teksti
from cliui.valikot import toimintovalikko
from llm import kutsu, mallitiedot, asetukset


def nayta(stdscr) -> None:
    def otsikko() -> str:
        malli = kutsu.hae_oletusmalli() or "(ei asetettu)"
        tuoreus = mallitiedot.tuoreus_teksti()
        teksti = f"LLM-asetukset — uuden tutkimuksen oletusmalli: {malli}"
        return teksti + (f"  ·  mallilista {tuoreus}" if tuoreus else "  ·  mallilistaa ei vielä haettu")

    toimintovalikko(stdscr, otsikko, [
        ("Tarkista oletusmallin saatavuus", _tarkista),
        ("Selaa malleja ja vaihda oletusmalli", _selaa_ja_vaihda),
        ("Päivitä mallilista palvelimelta", _paivita_lista),
    ])


def _tarkista(stdscr) -> None:
    piirra_otsikko(stdscr, "Mallin saatavuus")
    stdscr.addstr(3, 0, "Tarkistetaan...")
    stdscr.refresh()
    try:
        malli = kutsu.hae_oletusmalli()
        mallitiedot.tarkista_saatavuus(malli)
    except Exception as e:
        nayta_viesti(stdscr, f"Ei saatavilla: {e}", 4)
        return
    rivit = [f"Malli '{malli}' on saatavilla."]
    varoitus = mallitiedot.muototuki_varoitus(malli)
    if varoitus:
        rivit += ["", f"VAROITUS: {varoitus}"]
    for i, teksti in enumerate(rivit):
        stdscr.addstr(4 + i, 0, teksti)
    nayta_viesti(stdscr, "", 4 + len(rivit) + 1)


def _paivita_lista(stdscr) -> None:
    piirra_otsikko(stdscr, "Mallilista")
    stdscr.addstr(3, 0, "Haetaan...")
    stdscr.refresh()
    try:
        mallit = mallitiedot.hae_mallit(paivita=True)
        nayta_viesti(stdscr, f"Mallilista päivitetty ({len(mallit)} mallia).")
    except Exception as e:
        nayta_viesti(stdscr, f"Haku epäonnistui: {e}")


def _selaa_ja_vaihda(stdscr) -> None:
    valittu = valitse_malli(stdscr, "Valitse uuden tutkimuksen oletusmalli (Enter vaihtaa)")
    if valittu is None:
        return
    asetukset.aseta_malli(valittu)
    nayta_viesti(stdscr, f"Oletusmalli vaihdettu: {valittu}")


def valitse_malli(stdscr, otsikko: str) -> str | None:
    """Suodatettava mallilista palveluntarjoajalta; palauttaa valitun mallin id:n tai None."""
    piirra_otsikko(stdscr, "Selaa malleja")
    suodatin = lue_teksti(stdscr, "Suodata (esim. 'free', 'gpt', tyhjä = kaikki)", 3).strip().lower()
    try:
        mallit = mallitiedot.hae_mallit()
    except Exception as e:
        nayta_viesti(stdscr, f"Mallilistan haku epäonnistui: {e}")
        return None

    if suodatin:
        mallit = [m for m in mallit if suodatin in (m.get("id", "") + " " + m.get("name", "")).lower()]
    if not mallit:
        nayta_viesti(stdscr, "Ei suodatinta vastaavia malleja.")
        return None

    mallit = sorted(mallit, key=lambda m: m.get("id", ""))
    otsikkorivit, rivit = mallitiedot.muotoile_taulukko(mallit)
    tuoreus = mallitiedot.tuoreus_teksti()
    otsikko += f" — lista {tuoreus}" if tuoreus else ""
    valinta = valitse_listasta(stdscr, otsikko, rivit, kiintea_otsikko=otsikkorivit)
    return None if valinta is None else mallit[valinta]["id"]
