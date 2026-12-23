"""LLM-tulosten merkitseminen uudelleen ajettaviksi: kaikki tai kielikorjauksen (#141) muuttamat."""
from cliui.apurit import kirjoita_rivi, nayta_viesti, piirra_otsikko, valitse_listasta


_MERKITTY = "Merkitty. Aja seuraavaksi LLM-luokittelu ja sen jälkeen LLM-arviointi."
_SAILYY = "Ihmisen päätökset, hyväksynnät ja vastaukset säilyvät."


def merkitse_kaikki(stdscr, tutkimus: dict) -> None:
    from tietokanta import uudelleenajo
    otsikko = f"Kaikki LLM-ajot uudelleen — {tutkimus['LuokittelunNimi']}"
    luokituksia, vastauksia = uudelleenajo.laske_tulokset(tutkimus["TID"])
    if valitse_listasta(
            stdscr, otsikko, ["Merkitse kaikki uudelleen ajettaviksi (LLM-kuluja vasta ajossa)", "Peruuta"],
            kiintea_otsikko=[
                f"Uudelleen: {luokituksia} luokitusta ja {vastauksia} arviointivastausta (kaikki mallit).",
                _SAILYY,
                "Yhden mallin tutkimuksessa ihmisen korjaamia ei ajeta; vertailussa ajetaan nekin.",
                "Nykyiset tulokset ovat voimassa, kunnes uusi ajo korvaa ne.",
                "",
            ]) != 0:
        return
    uudelleenajo.merkitse_kaikki(tutkimus["TID"])
    piirra_otsikko(stdscr, otsikko)
    nayta_viesti(stdscr, _MERKITTY, 3)


def merkitse_kielikorjaus(stdscr, tutkimus: dict) -> None:
    from llm import kielikorjaus
    from tietokanta import uudelleenajo
    otsikko = f"Kielikorjauksen uudelleenajo — {tutkimus['LuokittelunNimi']}"
    piirra_otsikko(stdscr, otsikko)

    def edistyminen(n, yhteensa):
        kirjoita_rivi(stdscr, 3, f"Verrataan kurssikuvauksia: {n}/{yhteensa}")
        stdscr.refresh()

    kirjoita_rivi(stdscr, 3, "Haetaan ennen korjausta tehdyt LLM-tulokset...")
    stdscr.refresh()
    try:
        luokiteltavat, arvioitavat = kielikorjaus.etsi(tutkimus["TID"], edistyminen)
    except Exception as e:
        nayta_viesti(stdscr, f"Virhe: {e}")
        return
    muuttuneet = len({*luokiteltavat, *arvioitavat})
    if not muuttuneet:
        nayta_viesti(stdscr, "Ei uudelleen ajettavia kursseja (jo merkittyjä ei näytetä).")
        return

    valinta = valitse_listasta(
        stdscr, otsikko, ["Merkitse uudelleen ajettaviksi (LLM-kuluja vasta ajossa)", "Peruuta"],
        kiintea_otsikko=[
            f"LLM sai vajaan kuvauksen {muuttuneet} kurssista (teksti vain ruotsiksi/englanniksi).",
            f"  Luokittelu uudelleen: {len(luokiteltavat)} kurssia",
            f"  Arviointi uudelleen:  {len(arvioitavat)} kurssia (niistä ajetaan mukaan otetut)",
            _SAILYY,
            "",
        ])
    if valinta != 0:
        return
    uudelleenajo.merkitse(tutkimus["TID"], luokiteltavat, arvioitavat)
    piirra_otsikko(stdscr, otsikko)
    nayta_viesti(stdscr, _MERKITTY, 3)
