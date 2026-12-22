"""Usean mallin kiistanalaiset kurssit (mallivertailu.md vaihe 3): LLM k/N -merkki ja mallien
päätökset, Kiistanalaiset-suodatin, näkyminen molemmissa listoissa ja ratkaisu ihmisen päätöksellä."""
import re

import pytest
from playwright.sync_api import expect

from testit.selain.conftest import SLUG

TID = 4
POLKU = "/tutkimukset/kiistat"
RIVI = "#tutkimus-kurssit-rungot tr.kurssi-rivi"
NAPPI = "#s-tutkimus-kurssit .tila-nappi"
PITKA = "openai/erittain-pitka-mallin-nimi-120b · high · T0.7"


@pytest.fixture(autouse=True)
def tutkimus(kantakursori):
    """Kolme mallia: 1 yksimielisesti mukana, 2 (2/3) ja 4 (1/3) kiistoja, 3 yksimielisesti pois."""
    from tietokanta import mallit
    k = kantakursori
    k.execute("INSERT INTO Tutkimus (TID, LuokittelunNimi, Slug, Lukuvuosi, Luokittelukehote, Arviointikehote) "
              "VALUES (%s, 'Kiistatesti', 'kiistat', '2026-2027', 'k', 'a')", (TID,))
    k.execute("INSERT INTO TutkimusKorkeakoulu (TID, KKID) VALUES (%s, 1)", (TID,))
    for i, (nimi, mukaan) in enumerate((("malli-a", {1, 2}), ("<b>malli-b</b>", {1, 2, 4}), (PITKA, {1}))):
        k.execute("INSERT INTO TutkimusMalli (TMID, TID, Malli, Nimi, Jarjestys) VALUES (%s, %s, %s, %s, %s)",
                  (401 + i, TID, nimi, nimi, i))
        mallit.tallenna_llm_luokitukset(TID, {"TMID": 401 + i, "Malli": nimi},
                                        [(kid, kid in mukaan, f"peruste {i} <i>{kid}</i>") for kid in (1, 2, 3, 4)], "t")
    yield k
    k.execute("DELETE FROM Tutkimus WHERE TID = %s", (TID,))


def _kidit(s):
    return s.evaluate("(r) => [...document.querySelectorAll(r)].map((t) => +t.dataset.kid).sort()", RIVI)


def _tayta(s, perustelu="Kuuluu aiheeseen"):
    s.fill("#hitl-nimi", "Liisa")
    s.fill("#hitl-sahkoposti", "l@example.invalid")
    s.fill("#hitl-perustelu", perustelu)
    s.check("input[name='hitl-juurisyy'][value='llm_virhe']")


def _otsikko_ei_peita(s, modaali):
    """Sivun kiinnittyvä taulukon otsikko (position: sticky) ei saa siirtyä modaalin rivien päälle."""
    assert s.evaluate("""(m) => { const t = document.querySelector(`${m} .mallitaulu`);
      return t.querySelector('th').getBoundingClientRect().bottom
        <= t.querySelector('tbody tr').getBoundingClientRect().top + 1; }""", modaali)


def test_kiista_molemmissa_listoissa_ja_omassa_suodattimessa(kayttaja):
    s = kayttaja(f"{POLKU}/kurssit-valittu", RIVI)
    assert _kidit(s) == [1, 2, 4]
    expect(s.locator(f"{RIVI}.kiista")).to_have_count(2)
    expect(s.locator(f"{RIVI}[data-kid='1'] .llm-jakauma")).to_have_text("LLM 3/3")
    expect(s.locator(f"{RIVI}[data-kid='2'] .llm-jakauma")).to_have_text("LLM 2/3")
    expect(s.locator(f"{RIVI}[data-kid='2'] .hyvaksy-nappi")).to_have_count(0)   # ei hyväksyttävää päätöstä
    expect(s.locator(f"{RIVI}[data-kid='1'] .hyvaksy-nappi")).to_have_count(1)
    s.locator(NAPPI, has_text="Hylätty (3)").click()
    s.wait_for_selector(f"{RIVI}[data-kid='3']")
    assert _kidit(s) == [2, 3, 4]
    s.locator(NAPPI, has_text="Kiistanalaiset (2)").click()
    s.wait_for_function("document.getElementById('tutkimus-kurssit-lkm').textContent === '2 kurssia'")
    assert _kidit(s) == [2, 4]
    assert s.evaluate("location.pathname").endswith("/kurssit-kiistanalaiset")
    # Paikannus etsii samasta näkymästä: yksimielinen kurssi ei löydy kiistoista
    haku = "(kid) => haeJson(`/api/tutkimukset/kiistat/luokitukset/paikanna?tila=kiistanalaiset&haku=K10`).then((r) => r.map((k) => k.KID).sort())"
    assert s.evaluate(haku) == [2, 4]


def test_yhden_mallin_tutkimus_ennallaan(kayttaja):
    s = kayttaja(f"/tutkimukset/{SLUG}/kurssit-valittu", RIVI)
    expect(s.locator("[data-tila='kiistanalaiset']:visible")).to_have_count(0)
    expect(s.locator(".llm-jakauma")).to_have_count(0)
    s.locator(".hitl-nappi").first.click()
    expect(s.locator("#hitl-paatos")).to_be_hidden()
    expect(s.locator("#hitl-perustelu-otsikko")).to_have_text("Perustelu poiketa tekoälyn näkemyksestä")


def test_merkki_avaa_mallien_paatokset_ja_nakyy_muille(kayttaja):
    a, b = (kayttaja(f"{POLKU}/kurssit-kiistanalaiset", RIVI) for _ in range(2))
    a.click(f"{RIVI}[data-kid='4'] .llm-jakauma")
    rivit = a.locator("#modaali .mallitaulu tbody tr")
    expect(rivit).to_have_count(3)
    _otsikko_ei_peita(a, "#modaali")
    expect(rivit.nth(0)).to_have_text(re.compile(r"malli-a\s*Pois\s*peruste 0 <i>4</i>"))
    expect(rivit.nth(1)).to_have_text(re.compile(r"<b>malli-b</b>\s*Mukaan"))   # tekstinä, ei HTML:nä
    b.wait_for_selector(f".llm-jakauma.lomake-auki[data-lomake='mallit:{TID}:4']", timeout=10000)
    a.click("#modaali-sulje")
    b.wait_for_selector(".llm-jakauma.lomake-auki", state="detached", timeout=10000)


def test_ratkaisu_poistaa_kiistan(kayttaja, tutkimus):
    """Valinta on jaettu lomakekenttä: toinen käyttäjä näkee sen, ja tallennus sulkee molemmat."""
    a, b = (kayttaja(f"{POLKU}/kurssit-kiistanalaiset", RIVI) for _ in range(2))
    for s in (a, b):
        s.click(f"{RIVI}[data-kid='4'] .hitl-nappi")
        expect(s.locator("#hitl-ai-perustelu-osio .mallitaulu tbody tr")).to_have_count(3)
        _otsikko_ei_peita(s, "#hitl-modaali")
    _tayta(a)
    a.click("#hitl-laheta")                       # päätös puuttuu → selain ei lähetä
    expect(a.locator("#hitl-modaali")).to_be_visible()
    a.check("input[name='hitl-paatos'][value='1']")
    b.wait_for_function("document.querySelector(\"input[name='hitl-paatos'][value='1']\").checked", timeout=10000)
    a.click("#hitl-laheta")
    for s in (a, b):
        expect(s.locator("#hitl-modaali")).to_be_hidden(timeout=10000)
        s.wait_for_selector(f"{RIVI}[data-kid='4']", state="detached", timeout=10000)
        expect(s.locator(NAPPI, has_text="Kiistanalaiset (1)")).to_be_visible()
    tutkimus.execute("SELECT kl.Mukana, h.UusiTila, h.Juurisyy FROM Kurssiluokitus kl JOIN HitlKorjaus h "
                     "USING (TID, KID) WHERE kl.TID = %s AND kl.KID = 4", (TID,))
    assert tutkimus.fetchall() == [(1, 1, "llm_virhe")]
    # Toinen kiista ratkaistaan pois; ratkaistu rivi näyttää jakauman ja HITL-merkin
    a.click(f"{RIVI}[data-kid='2'] .hitl-nappi")
    expect(a.locator("input[name='hitl-paatos']:checked")).to_have_count(0)   # edellinen valinta ei jää
    _tayta(a)
    a.check("input[name='hitl-paatos'][value='0']")
    a.click("#hitl-laheta")
    expect(a.locator("#tutkimus-kurssit-lkm")).to_have_text("0 kurssia", timeout=10000)
    a.locator(NAPPI, has_text="Hylätty (2)").click()
    expect(a.locator(f"{RIVI}[data-kid='2'] td.perustelu")).to_contain_text("LLM 2/3")
    expect(a.locator(f"{RIVI}[data-kid='2'] .hitl-nappi")).to_have_text("Sisällytä")
    expect(a.locator("[data-tila='kiistanalaiset']:visible")).to_have_count(0)   # kaikki ratkaistu


def test_mobiili(kayttaja):
    s = kayttaja(f"{POLKU}/kurssit-kiistanalaiset", RIVI, leveys=390, korkeus=844)
    rivi = s.locator(RIVI).first
    for osa in (".llm-jakauma", ".hitl-nappi"):
        laatikko = rivi.locator(osa).bounding_box()
        assert laatikko["x"] + laatikko["width"] <= 390
    assert s.evaluate("document.documentElement.scrollWidth") <= 390
    rivi.locator(".llm-jakauma").click()
    s.wait_for_selector("#modaali .mallitaulu")
    assert s.evaluate("""() => { const m = document.querySelector('#modaali');
      return m.scrollWidth <= m.clientWidth && document.querySelector('.mallitaulu').getBoundingClientRect().right
        <= document.querySelector('#modaali .modaali-sisalto').getBoundingClientRect().right; }""")
