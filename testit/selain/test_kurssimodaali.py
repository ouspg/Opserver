"""Kurssimodaalin kuvaus: Sisun linkitetyt esitiedot nimineen (#143) ja Peppin kieliketju fi → sv → en (#141)."""
import json

import pytest

from testit.selain.conftest import SLUG

KURSSIT = f"/tutkimukset/{SLUG}/kurssit-valittu"
RIVI = "#tutkimus-kurssit-rungot tr.kurssi-rivi"


def _linkit(*ryhmat):
    return [{"prerequisites": [{"type": "CourseUnit", "courseUnitGroupId": g} for g in r]} for r in ryhmat]


@pytest.fixture
def kurssit(kantakursori):
    """Viisi mukana olevaa kurssia korkeakouluittain kuvauksineen; palauttaa alkutilan lopuksi."""
    k = kantakursori
    k.execute("SELECT KID FROM Kurssi WHERE KKID = 1 ORDER BY KID LIMIT 2")
    peppi, peppi_en = [r[0] for r in k.fetchall()]
    k.execute("SELECT KID FROM Kurssi WHERE KKID = 2 ORDER BY KID LIMIT 3")
    sisu, eka, toka = [r[0] for r in k.fetchall()]
    uudet = {
        peppi: {"contentList": [{"title": {"valueFi": "", "valueSv": "Innehåll"},
                                 "content": {"valueFi": " ", "valueSv": "Grunderna i kryptografi", "valueEn": "Basics"}}]},
        peppi_en: {"contentList": [{"title": {"valueFi": "Sisältö"}, "content": {"valueEn": "Only in English"}}]},
        sisu: {"groupId": "g-sisu", "content": {"fi": "", "sv": "Innehåll på svenska", "en": "Content"},
               "prerequisites": {"fi": "<p>Vapaa teksti</p>"},
               "compulsoryFormalPrerequisites": _linkit(["g-eka", "g-puuttuu"], ["g-toka"]),
               "recommendedFormalPrerequisites": _linkit(["g-toka"])},
        eka: {"groupId": "g-eka"}, toka: {"groupId": "g-toka"},
    }
    vanhat = {}
    for kid, ops in uudet.items():
        k.execute("SELECT ku.OpsKuvaus, k.Koodi, k.KurssiNimi FROM Kurssi k JOIN KurssiKuvaus ku ON ku.KID = k.KID "
                  "WHERE k.KID = %s", (kid,))
        vanhat[kid] = k.fetchone()
        k.execute("UPDATE KurssiKuvaus SET OpsKuvaus = %s WHERE KID = %s", (json.dumps(ops), kid))
    k.execute("UPDATE Kurssi SET Koodi = 'E1', KurssiNimi = '<b>Eka</b> & muut' WHERE KID = %s", (eka,))
    k.execute("UPDATE Kurssi SET Koodi = 'T2', KurssiNimi = 'Toka' WHERE KID = %s", (toka,))
    yield {"peppi": peppi, "peppi_en": peppi_en, "sisu": sisu}
    for kid, (ops, koodi, nimi) in vanhat.items():
        k.execute("UPDATE KurssiKuvaus SET OpsKuvaus = %s WHERE KID = %s", (ops, kid))
        k.execute("UPDATE Kurssi SET Koodi = %s, KurssiNimi = %s WHERE KID = %s", (koodi, nimi, kid))


def _kuvaus(s, kid):
    s.evaluate("(kid) => avaaModaali(kid)", kid)
    s.wait_for_selector("#modaali:not(.piilotettu)")
    return s.inner_text("#modaali-teksti .ops-kuvaus")


def test_sisun_linkitetyt_esitiedot(kayttaja, kurssit):
    teksti = _kuvaus(kayttaja(KURSSIT, RIVI), kurssit["sisu"])
    assert "Vapaa teksti" in teksti
    assert """Pakolliset esitietokurssit (yksi vaihtoehdoista riittää):
Vaihtoehto 1:
- E1 <b>Eka</b> & muut
- nimi ei tiedossa (g-puuttuu)
Vaihtoehto 2:
- T2 Toka
Suositellut esitietokurssit:
- T2 Toka""" in teksti
    assert "Innehåll på svenska" in teksti and "Content" not in teksti


def test_peppin_ruotsin_ja_englanninkielinen_kuvaus(kayttaja, kurssit):
    s = kayttaja(KURSSIT, RIVI)
    teksti = _kuvaus(s, kurssit["peppi"])
    assert "Innehåll" in teksti and "Grunderna i kryptografi" in teksti and "Basics" not in teksti
    teksti = _kuvaus(s, kurssit["peppi_en"])
    assert "Sisältö" in teksti and "Only in English" in teksti
