"""LLM-tulosten merkitseminen uudelleen ajettaviksi, kun kurssin kuvausteksti on muuttunut
mutta kehote ei (#141). Ihmisen päätöksiin, hyväksyntöihin ja vastauksiin ei kosketa."""
from tietokanta.yhteys import yhteys
from tietokanta._yhteiset import _hae_sarake, _tutkimus_kurssi_scope
from tietokanta.llmluokitukset import _kid_ehto

_ERA = 500  # kurssia per UPDATE

# Kieliketju tuli käyttöön viimeistään samassa päivityksessä kuin tämä migraatio, joka myös
# loi LlmLuokitus-rivit vanhoista päätöksistä. Sitä vanhempi tulos on voitu tehdä vanhalla tekstillä.
_RAJAMIGRAATIO = "migraatio_028.sql"


def _raja():
    raja = _hae_sarake("SELECT ajettu FROM _migraatiot WHERE nimi = %s", (_RAJAMIGRAATIO,))
    if not raja:
        raise ValueError(f"{_RAJAMIGRAATIO} puuttuu _migraatiot-taulusta — vanhoja tuloksia ei voi tunnistaa.")
    return raja[0]


def _luokitukset_sql(tid: int, raja) -> tuple[str, str, list]:
    """(taulut, ehto, parametrit): asetelmien vanhat päätökset kursseista, joita ihminen
    ei ole ratkaissut eikä hyväksynyt."""
    scope, sp = _tutkimus_kurssi_scope(tid)
    return ("""LlmLuokitus l JOIN Kurssi k ON k.KID = l.KID
               JOIN Kurssiluokitus kl ON kl.TID = l.TID AND kl.KID = l.KID""",
            f"""l.TID = %s AND l.Aikaleima <= %s AND kl.KayttajaNimi IS NULL
                AND NOT EXISTS (SELECT 1 FROM HitlKorjaus h WHERE h.TID = l.TID AND h.KID = l.KID)
                AND {scope}""",
            [tid, raja, *sp])


def _vastaukset_sql(tid: int, raja) -> tuple[str, str, list]:
    """Vanhat LLM-vastaukset, joita ihminen ei ole hyväksynyt eikä korjannut."""
    return ("""Vastaukset v LEFT JOIN Vastaukset ih
                 ON ih.KysID = v.KysID AND ih.KID = v.KID AND ih.Malli IS NULL""",
            """v.TID = %s AND v.Aikaleima <= %s AND v.Malli IS NOT NULL
               AND v.HyvaksyjaNimi IS NULL AND ih.VasID IS NULL""",
            [tid, raja])


def hae_ehdokkaat(tid: int) -> tuple[set[int], set[int]]:
    """(luokitellut, arvioidut): KID:t, joilla on vanhoja uudelleen ajettavissa olevia tuloksia."""
    raja = _raja()
    joukot = []
    for alias, (taulut, ehto, params) in (("l", _luokitukset_sql(tid, raja)), ("v", _vastaukset_sql(tid, raja))):
        joukot.append(set(_hae_sarake(f"SELECT DISTINCT {alias}.KID FROM {taulut} WHERE {ehto}", params)))
    return joukot[0], joukot[1]


def merkitse(tid: int, luokiteltavat: list[int], arvioitavat: list[int]) -> None:
    """Merkitsee kurssien vanhat LLM-tulokset vanhentuneiksi; tulokset jäävät voimaan
    seuraavaan ajoon asti. Aikaleima siirtyy nykyhetkeen, joten merkittyä ei tarjota enää
    (Vastaukset-rivin aikaleima ei päivity uudelleenajossa). Idempotentti.

    Luokituksen tiivisteeksi '' eikä NULL: yhden mallin tutkimuksessa tiivisteetön päätös kelpaa.
    Testiajojen tiiviste tyhjennetään samalla, ettei vanhalla tekstillä tehtyä testiajoa
    tarjota siirrettäväksi uudelleenajon sijaan."""
    raja = _raja()
    with yhteys() as yht:
        with yht.cursor() as kursori:
            for kidit, alias, tyhja, testitaulu, (taulut, ehto, params) in (
                (luokiteltavat, "l", "", "Kurssiluokitus_testi", _luokitukset_sql(tid, raja)),
                (arvioitavat, "v", None, "Vastaukset_testi", _vastaukset_sql(tid, raja)),
            ):
                for alku in range(0, len(kidit), _ERA):
                    era = kidit[alku:alku + _ERA]
                    kid_ehto, kid_params = _kid_ehto(f"{alias}.KID", era)
                    kursori.execute(
                        f"""UPDATE {taulut} SET {alias}.Kehotetiiviste = %s, {alias}.Aikaleima = CURRENT_TIMESTAMP
                            WHERE {ehto}{kid_ehto}""", (tyhja, *params, *kid_params))
                    kid_ehto, kid_params = _kid_ehto("KID", era)
                    kursori.execute(
                        f"UPDATE {testitaulu} SET Kehotetiiviste = %s WHERE TID = %s AND Luotu <= %s{kid_ehto}",
                        (tyhja, tid, raja, *kid_params))
