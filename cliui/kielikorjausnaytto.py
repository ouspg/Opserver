"""Kielikorjauksen (#141) muuttamien kurssien merkitseminen uudelleen ajettaviksi."""
from cliui.apurit import kirjoita_rivi, nayta_viesti, piirra_otsikko, valitse_listasta


def merkitse_uudelleenajo(stdscr, tutkimus: dict) -> None:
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
            "Ihmisen päätöksiä, hyväksyntöjä ja vastauksia ei muuteta eikä ajeta.",
            "",
        ])
    if valinta != 0:
        return
    uudelleenajo.merkitse(tutkimus["TID"], luokiteltavat, arvioitavat)
    piirra_otsikko(stdscr, otsikko)
    nayta_viesti(stdscr, "Merkitty. Aja seuraavaksi LLM-luokittelu ja sen jälkeen LLM-arviointi.", 3)
