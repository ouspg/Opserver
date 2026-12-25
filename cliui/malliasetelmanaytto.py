"""Tutkimuksen malliasetelmien editori (tutkimuslomakkeen Mallit-kenttä).

Asetelma = malli + ajatteluponnistus + lämpötila. Tallennettua asetelmaa ei muokata
(sen tulokset on tuotettu niillä asetuksilla) — muutos = poisto + uusi asetelma.
Ensimmäinen asetelma on ensisijainen. Vain vertailuun tarkoitettu asetelma (VainVertailu) ei
vaikuta tutkimuksen tuloksiin eikä voi olla ensisijainen."""
from cliui.apurit import piirra_otsikko, nayta_viesti, valitse_listasta
from cliui.tekstikentta import lue_teksti
from cliui import asetuksetnaytto
from tietokanta.malliasetelmat import PONNISTUKSET, muodosta_nimi


def esikatselu(asetelmat: list[dict]) -> str:
    if not asetelmat:
        return "(ei malleja)"
    nimet = [nimi(a) for a in asetelmat]
    lisa = f" + {len(nimet) - 1} muuta → vertailu" if len(nimet) > 1 else ""
    return f"{nimet[0]}{lisa}"


def nimi(asetelma: dict) -> str:
    return asetelma.get("Nimi") or muodosta_nimi(
        asetelma["Malli"], asetelma.get("Ajatteluponnistus"), asetelma.get("Lampotila"),
        bool(asetelma.get("VainVertailu")))


def lue_lampotila(teksti: str) -> float | None:
    """'' → None (tarjoajan oletus); muuten luku väliltä 0–2. ValueError muuten."""
    teksti = teksti.strip().replace(",", ".")
    if not teksti:
        return None
    arvo = float(teksti)
    if not 0 <= arvo <= 2:
        raise ValueError("Lämpötilan on oltava väliltä 0–2.")
    return arvo


def _uusi_asetelma(stdscr, olemassa: list[dict]) -> dict | None:
    malli = asetuksetnaytto.valitse_malli(stdscr, "Valitse asetelman malli (Enter)")
    if malli is None:
        return None
    vaihtoehdot = ["(mallin oletus)", *PONNISTUKSET]
    valinta = valitse_listasta(stdscr, f"{malli} — ajatteluponnistus", vaihtoehdot)
    if valinta is None:
        return None
    ponnistus = PONNISTUKSET[valinta - 1] if valinta else None
    piirra_otsikko(stdscr, f"{malli} — lämpötila")
    try:
        lampotila = lue_lampotila(lue_teksti(stdscr, "Lämpötila 0–2 (tyhjä = tarjoajan oletus)", 3))
    except ValueError as e:
        nayta_viesti(stdscr, f"Ei lisätty: {e}")
        return None
    # Ensimmäinen malli tuottaa aina tutkimuksen tulokset; seuraavista kysytään.
    vertailu = 0
    if any(not a.get("VainVertailu") for a in olemassa):
        vertailu = valitse_listasta(stdscr, f"{malli} — käyttö", [
            "Vain vertailu — tutkimuksen tulokset eivät muutu",
            "Vaikuttaa tuloksiin — mallien erimielisyydet odottavat ihmisen päätöstä"])
        if vertailu is None:
            return None
        vertailu = 1 - vertailu
    uusi = {"Malli": malli, "Ajatteluponnistus": ponnistus, "Lampotila": lampotila, "VainVertailu": vertailu}
    if nimi(uusi) in {nimi(a) for a in olemassa}:
        nayta_viesti(stdscr, f"Asetelma {nimi(uusi)} on jo mukana.")
        return None
    return uusi


def _vahvista_poisto(stdscr, asetelma: dict) -> bool:
    """Tallennetun asetelman tulokset poistuvat sen mukana → vahvistus."""
    return not asetelma.get("TMID") or valitse_listasta(
        stdscr, f"Poistetaanko {nimi(asetelma)}?",
        ["Poista asetelma ja kaikki sen LLM-luokitukset ja -arvioinnit; hyväksytyt säilyvät (kun lomake tallennetaan)", "Peruuta"]) == 0


def muokkaa(stdscr, asetelmat: list[dict], _kaikki=None) -> list[dict] | None:
    """Lomakkeen muokkain: palauttaa uuden listan (Valmis) tai None (Esc = ei muutosta)."""
    lista = list(asetelmat or [])
    while True:
        rivit = [f"{'★ ' if i == 0 and not a.get('VainVertailu') else '  '}{nimi(a)}" for i, a in enumerate(lista)]
        rivit += ["[+ Lisää asetelma]", "[Valmis]"]
        valinta = valitse_listasta(
            stdscr, "Malliasetelmat (★ = ensisijainen; useampi = mallivertailu)", rivit)
        if valinta is None:
            return None
        if valinta == len(lista) + 1:
            return lista
        if valinta == len(lista):
            uusi = _uusi_asetelma(stdscr, lista)
            if uusi:
                lista.append(uusi)
                lista.sort(key=lambda a: bool(a.get("VainVertailu")))   # vakaa: vertailumallit lopuksi
            continue
        toiminnot = ["Tee ensisijaiseksi", "Poista", "Takaisin"]
        if lista[valinta].get("VainVertailu"):
            toiminnot.pop(0)
        toiminto = valitse_listasta(stdscr, nimi(lista[valinta]), toiminnot)
        toiminto = None if toiminto is None else toiminnot[toiminto]
        if toiminto == "Tee ensisijaiseksi":
            lista.insert(0, lista.pop(valinta))
        elif toiminto == "Poista" and _vahvista_poisto(stdscr, lista[valinta]):
            lista.pop(valinta)
