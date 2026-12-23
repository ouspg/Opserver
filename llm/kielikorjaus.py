"""Kieliketjun fi → sv → en (#141, PR #147) muuttamien kurssien uudelleenajo.

Kuvausteksti ei kuulu kehotetiivisteeseen, joten ennen ketjua luokitellut ja arvioidut
kurssit eivät ajaudu uudelleen itsestään. Vertailu tehdään kenttä kerrallaan eikä valmiista
tekstistä: kuvauksen muut muotoilumuutokset eivät ole kielikorjausta.
"""
import json

from llm.kurssimuoto import PEPPI_KIELET, SISU_KIELET, _SISU_KENTAT, kieliketju
from tietokanta import mallit, uudelleenajo

_ERA = 500  # kuvausta (ka. 6,3 kB) per tietokantakierros


def _eri_teksti(arvo, vanhat_avaimet, avaimet) -> bool:
    """Lukiko vanha koodi kentästä muun tekstin kuin ketju? Se otti ensimmäisen
    ei-tyhjän merkkijonon, joten pelkkä välilyönti peitti seuraavat kielet."""
    arvo = arvo if isinstance(arvo, dict) else {}
    vanha = next((arvo[a] for a in vanhat_avaimet if arvo.get(a)), "")
    return str(vanha).strip() != kieliketju(arvo, avaimet)


def muuttiko_kieliketju(ops_kuvaus: str | None) -> bool:
    """Muuttuiko LLM:lle menevä kuvaus, kun ketju korvasi Pepin valueFi:n ja Sisun fi → en:n?"""
    try:
        data = json.loads(ops_kuvaus or "")
    except ValueError:
        return False
    if not isinstance(data, dict):
        return False
    if "contentList" in data:
        # Osio ilman sisältöä jää kuvauksesta pois otsikoineen.
        return any(_eri_teksti(osio.get(kentta), ("valueFi",), PEPPI_KIELET)
                   for osio in data["contentList"] if kieliketju(osio.get("content"), PEPPI_KIELET)
                   for kentta in ("title", "content"))
    kentat = [data.get(avain) for avain, _ in _SISU_KENTAT]
    for tapa in data.get("completionMethods") or []:
        kentat += [tapa.get("description"), tapa.get("evaluationCriteria")]
    return any(_eri_teksti(kentta, ("fi", "en"), SISU_KIELET) for kentta in kentat)


def etsi(tid: int, edistyminen_cb=None) -> tuple[list[int], list[int]]:
    """(luokiteltavat, arvioitavat): KID:t, joiden kuvaus muuttui ja joilla on ennen
    korjausta tehtyjä LLM-tuloksia (ks. uudelleenajo.hae_ehdokkaat)."""
    luokitellut, arvioidut = uudelleenajo.hae_ehdokkaat(tid)
    kidit = sorted(luokitellut | arvioidut)
    muuttuneet = []
    for alku in range(0, len(kidit), _ERA):
        era = kidit[alku:alku + _ERA]
        muuttuneet += [k["KID"] for k in mallit.hae_kurssit_idlla(era) if muuttiko_kieliketju(k["OpsKuvaus"])]
        if edistyminen_cb:
            edistyminen_cb(alku + len(era), len(kidit))
    return ([k for k in muuttuneet if k in luokitellut], [k for k in muuttuneet if k in arvioidut])
