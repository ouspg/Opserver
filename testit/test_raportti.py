"""Testit raportti-moduulille."""
from unittest.mock import patch, call, ANY
import pytest
from raportti import llmraportti, mittarit

TUTKIMUS = {
    "TID": 1,
    "LuokittelunNimi": "Kyber 2025",
    "Luokittelukehote": "Valitse kyberturvallisuuskurssit.",
    "Arviointikehote": "Arvioi kurssin soveltuvuus.",
    "Raportointikehote": "Raportti ESR-hakua varten.",
    "Tasorajaus": "aine",
    "Oppiainerajaus": "Tietotekniikka",
}

TILASTOT = [
    {
        "KKID": 1, "KouluNimi": "Tampereen yliopisto",
        "KurssiYhteensa": 100, "OdottaaMeta": 10, "MetaHylkaama": 50, "LLMlle": 40,
        "OdottaaLLM": 0, "LLMKasitelty": 40, "LLMHylatty": 28, "MetaHylatty": 50,
        "Mukana": 12, "Hylatty": 78, "HitlLkm": 3, "MukanaTarkistettu": 9,
        "HitlKursseja": 3, "RiittamatonOpas": 2, "LlmVirhe": 1, "TuntematonSyy": 0,
        "LisattyLLM": 1, "LisattyMeta": 1, "PoistettuLLM": 1, "PoistettuMeta": 0,
        "LisattyOpas": 2, "LisattyLlmVirhe": 0, "LisattyTuntematon": 0,
        "PoistettuOpas": 0, "PoistettuLlmVirhe": 1, "PoistettuTuntematon": 0, "Palautettu": 0,
    },
    {
        "KKID": 2, "KouluNimi": "Aalto-yliopisto",
        "KurssiYhteensa": 80, "OdottaaMeta": 0, "MetaHylkaama": 45, "LLMlle": 35,
        "OdottaaLLM": 5, "LLMKasitelty": 30, "LLMHylatty": 22, "MetaHylatty": 45,
        "Mukana": 8, "Hylatty": 67, "HitlLkm": 3, "MukanaTarkistettu": 3,
        "HitlKursseja": 2, "RiittamatonOpas": 0, "LlmVirhe": 0, "TuntematonSyy": 1,
        "LisattyLLM": 1, "LisattyMeta": 0, "PoistettuLLM": 0, "PoistettuMeta": 0,
        "LisattyOpas": 0, "LisattyLlmVirhe": 0, "LisattyTuntematon": 1,
        "PoistettuOpas": 0, "PoistettuLlmVirhe": 0, "PoistettuTuntematon": 0, "Palautettu": 1,
    },
]
# Suppilo: 180 kurssia → 10 odottaa metaa, 95 meta-hylkäämää, 75 LLM:lle
# (5 odottaa, 70 LLM-luokiteltua) → lopullinen mukana 20.
# HITL (viimeisin korjaus per kurssi): nettomuutoksia 4 = lisätty 3 (LLM 2, meta 1)
# + poistettu 1 (LLM); 1 palautettu alkutilaan. LLM-päätöksiä kumottu 3 / 70 (4,3 %),
# meta 1 / 95 (1,1 %). LLM:n alkuperäinen valinta 20 − 3 + 1 = 18. Juurisyyt
# riittämätön opas 2 (50 %), LLM:n virhe 1 (25 %), tuntematon 1 (25 %).

MALLIT = {"seulonta": [("gemini-2.5-flash", 30000), ("gpt-4o-mini", 2000)],
          "arviointi": [("gemini-2.5-pro", 1400)]}

KYSYMYKSET = [
    {"KysID": 10, "TID": 1, "Kysymys": "Liittyykö kurssi kyberturvallisuuteen?"},
    {"KysID": 11, "TID": 1, "Kysymys": "Soveltuuko kurssi ESR-hankkeeseen?"},
]



pytestmark = pytest.mark.usefixtures("oletusasetelma")

class TestTilastoTaulukko:
    def test_sisaltaa_yliopiston_nimen(self):
        tulos = mittarit.tilasto_taulukko(TILASTOT)
        assert "Tampereen yliopisto" in tulos
        assert "Aalto-yliopisto" in tulos

    def test_sisaltaa_lukuarvot(self):
        tulos = mittarit.tilasto_taulukko(TILASTOT)
        assert "100" in tulos
        assert "12" in tulos
        assert "3" in tulos


class TestSuppilo:
    def test_summaa_yliopistot(self):
        assert mittarit.suppilo(TILASTOT) == {
            "kursseja": 180, "odottaa_meta": 10, "meta_hylkaama": 95, "llm_lle": 75,
            "odottaa_llm": 5, "llm_kasitelty": 70, "llm_hylatty": 50, "mukana": 20,
            "hylatty": 145, "kiistanalaisia": 0,
        }

    def test_kiistat_naytetaan_vain_kun_niita_on(self):
        assert "eri mieltä" not in mittarit.keskeiset_luvut_teksti(TILASTOT)
        kiistalla = [{**TILASTOT[0], "Kiistanalainen": 4}, *TILASTOT[1:]]
        assert "eri mieltä, odottaa ihmisen päätöstä: 4\n" in mittarit.keskeiset_luvut_teksti(kiistalla)

    def test_taulukko_erottelee_meta_ja_llm(self):
        tulos = mittarit.tilasto_taulukko(TILASTOT)
        for otsikko in ("Meta-hylk.", "LLM:lle", "LLM-hyl.", "Odottaa", "Mukana*"):
            assert otsikko in tulos
        assert "* lopullinen mukana-lista HITL:n jälkeen" in tulos

    def test_kehotteet_nimeavat_suppilon_luvut(self):
        """Kaikki osiot käyttävät samoja yksiselitteisiä nimiä samoille luvuille."""
        for viesti in llmraportti.rakenna_viestit(TUTKIMUS, TILASTOT, KYSYMYKSET).values():
            assert "Meta-suodatuksen hylkäämät (sääntöpohjainen taso-/oppiainerajaus, ei LLM): 95" in viesti
            assert "LLM:n seulomat kurssit (meta-suodatuksen läpäisseet): 75" in viesti
            assert "LLM:n luokittelemia: 70" in viesti
            assert "LLM:n alkuperäinen valinta: 18" in viesti
            assert "Lopullinen mukana-lista (HITL:n jälkeen): 20" in viesti
            assert "LLM käsitteli 180" not in viesti

    def test_kurssit_kertoo_hitl_kattavuuden(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "Ihminen on tarkistanut (hyväksynyt tai korjannut) 12 / 20 lopullisen mukana-listan kurssia" in viesti
        assert "Hylättyjä kursseja ei ole käyty järjestelmällisesti läpi" in viesti
        assert "väärien poisjättöjen määrää" in viesti

    def test_hitl_nimittaja_on_llm_luokitellut(self):
        """Käsin muutettujen osuus lasketaan LLM:n luokittelemista, ei kaikista kursseista."""
        assert mittarit.hitl_mittarit(TILASTOT)["llm_kasitelty"] == 70


class TestJarjestelmakehote:
    def test_kiellot(self):
        teksti = llmraportti._lue_jarjestelmakehote()
        assert '"otos"' in teksti and '"edustava"' in teksti
        assert "suhteutettuna" in teksti
        assert "Jokainen väite nojaa kehotteessa annettuun lukuun" in teksti
        assert "vain kerran, johdannossa" in teksti
        assert '"pääosin tarkka"' in teksti

    def test_taulukko_suhteuttaa_mukana_seulotuista(self):
        """Yliopistovertailu vain suhteutettuna: mukana-osuus LLM:n seulomista."""
        tulos = mittarit.tilasto_taulukko(TILASTOT)
        assert "Mukana-%" in tulos
        assert "30.0" in tulos      # 12 / 40
        assert "22.9" in tulos      # 8 / 35

    def test_taustavaite_vain_johdannossa(self):
        viestit = llmraportti.rakenna_viestit(TUTKIMUS, TILASTOT, KYSYMYKSET)
        assert "esitä se tässä osiossa" in viestit["johdanto"]
        for osio in ("kurssit", "arvioinnit"):
            assert "Älä toista johdannon taustaväitettä" in viestit[osio]


class TestRakennaViestiJohdanto:
    def test_sisaltaa_tutkimuksen_nimen(self):
        viesti = llmraportti._rakenna_johdanto_viesti(TUTKIMUS, TILASTOT)
        assert "Kyber 2025" in viesti

    def test_sisaltaa_raportointikehot(self):
        viesti = llmraportti._rakenna_johdanto_viesti(TUTKIMUS, TILASTOT)
        assert "ESR-hakua varten" in viesti

    def test_sisaltaa_yliopistojen_maaran(self):
        viesti = llmraportti._rakenna_johdanto_viesti(TUTKIMUS, TILASTOT)
        assert "2" in viesti  # 2 yliopistoa

    def test_sisaltaa_kurssien_kokonaisluvun(self):
        viesti = llmraportti._rakenna_johdanto_viesti(TUTKIMUS, TILASTOT)
        assert "180" in viesti  # 100 + 80

    def test_sisaltaa_mukana_luvun(self):
        viesti = llmraportti._rakenna_johdanto_viesti(TUTKIMUS, TILASTOT)
        assert "20" in viesti  # 12 + 8


    def test_menetelmatiedot(self):
        """Mallit tallennetuista vastauksista (ei .env-oletus), lukuvuosi, korkeakoulut, rajaukset."""
        tutkimus = dict(TUTKIMUS, Lukuvuosi="2026-2027")
        viesti = llmraportti._rakenna_johdanto_viesti(tutkimus, TILASTOT)
        assert "Lukuvuosi: 2026-2027" in viesti
        assert "Korkeakoulut (2): Tampereen yliopisto, Aalto-yliopisto" in viesti
        assert "Seulonnan (LLM-luokittelu) mallit: gemini-2.5-flash (30000 kurssia), gpt-4o-mini (2000 kurssia)" in viesti
        assert "Arvioinnin mallit: gemini-2.5-pro (1400 vastausta)" in viesti
        assert "Tasorajaus: aine" in viesti and "Oppiainerajaus: Tietotekniikka" in viesti
        assert "menetelmäkappale" in viesti


class TestRakennaViestiKurssit:
    def test_sisaltaa_valintakehotteen(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "Valitse kyberturvallisuuskurssit" in viesti

    def test_sisaltaa_tasorajauksen(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "aine" in viesti

    def test_sisaltaa_tilastotaulukon(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "Tampereen yliopisto" in viesti

    def test_sisaltaa_hitl_summan(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "4" in viesti  # 3 + 1 käsin muutettua kurssia

    def test_sisaltaa_kasin_muutos_osuuden(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "LLM:n päätöksiä kumottu: 3 / 70 LLM:n luokittelemasta kurssista (4.3 %" in viesti
        assert "Meta-suodatuksen päätöksiä kumottu: 1 / 95 meta-suodatuksen hylkäämästä (1.1 %)" in viesti

    def test_sisaltaa_hitl_suunnan(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "Ihminen lisäsi mukaan: 3 (LLM:n hylkäämiä 2, meta-suodatuksen hylkäämiä 1)" in viesti
        assert "Ihminen poisti: 1 (LLM:n valitsemia 1, meta-suodatuksen 0)" in viesti
        assert "palautettu alkutilaan (ei nettomuutosta): 1" in viesti
        assert "LLM:n alkuperäinen valinta: 18" in viesti
        assert "Lopullinen mukana-lista (HITL:n jälkeen): 20" in viesti
        assert "liian tiukka" in viesti and "liian salliva" in viesti

    def test_sisaltaa_juurisyyjakauman(self):
        viesti = llmraportti._rakenna_kurssit_viesti(TUTKIMUS, TILASTOT)
        assert "Riittämätön opinto-opas" in viesti
        assert "50.0" in viesti  # 2 / 4 korjauksista riittämätön opas
        assert "LLM:n väärinymmärrys" in viesti
        assert "25.0" in viesti  # 1 / 4 korjauksista LLM:n virhe


class TestHitlMittarit:
    def test_laskee_osuudet(self):
        m = mittarit.hitl_mittarit(TILASTOT)
        assert m["llm_kasitelty"] == 70
        assert m["muutettu"] == 4
        assert m["llm_kumottu"] == 3 and round(m["llm_kumottu_pros"], 1) == 4.3
        assert m["meta_kumottu"] == 1 and round(m["meta_kumottu_pros"], 1) == 1.1
        assert m["opas"] == 2 and round(m["opas_pros"], 1) == 50.0
        assert m["llm_virhe"] == 1 and round(m["llm_virhe_pros"], 1) == 25.0
        assert m["tuntematon"] == 1

    def test_suunta_ja_kumottu_vaihe(self):
        m = mittarit.hitl_mittarit(TILASTOT)
        assert (m["lisatty"], m["lisatty_llm"], m["lisatty_meta"]) == (3, 2, 1)
        assert (m["poistettu"], m["poistettu_llm"], m["poistettu_meta"]) == (1, 1, 0)
        assert m["palautettu"] == 1 and m["korjattuja"] == 5
        assert (m["lisatty_opas"], m["lisatty_llm_virhe"], m["lisatty_tuntematon"]) == (2, 0, 1)
        assert (m["poistettu_opas"], m["poistettu_llm_virhe"], m["poistettu_tuntematon"]) == (0, 1, 0)

    def test_llm_alkuperainen_valinta(self):
        """Lopullinen mukana − ihmisen lisäämät + ihmisen poistamat."""
        m = mittarit.hitl_mittarit(TILASTOT)
        assert m["mukana"] == 20 and m["llm_alkuperainen"] == 18

    def test_suoraan_paatetyt_eivat_ole_llm_valintoja(self):
        """Ihmisen suoraan mukaan ottama LLM:ää odottanut kurssi ei ole LLM:n valinta (#114)."""
        m = mittarit.hitl_mittarit([{**r, "Suoraan": 2, "SuoraanMukana": 1} if r["KKID"] == 1 else r
                                    for r in TILASTOT])
        assert m["suoraan"] == 2 and m["llm_alkuperainen"] == 17
        assert "suoraan: 2" in mittarit.hitl_yhteenveto_teksti(m)

    def test_nolla_muutosta_ei_jaa_nollalla(self):
        m = mittarit.hitl_mittarit([{"LLMKasitelty": 0}])
        assert m["llm_kumottu_pros"] == 0.0 and m["meta_kumottu_pros"] == 0.0
        assert m["opas_pros"] == 0.0


class TestRaporttiTiiviste:
    """raporttitiiviste() hashaa lähdeaineiston, josta raportti koottiin."""

    def _tiiviste(self, tutkimus=TUTKIMUS, tilastot=TILASTOT, kysymykset=KYSYMYKSET,
                  vastaus_tila=None, kommentit=None):
        with patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet",
                   return_value=vastaus_tila or {}), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset",
                   return_value=kommentit or []):
            return llmraportti.raporttitiiviste(tutkimus, tilastot, kysymykset)

    def test_palauttaa_64_merkkia_hexia(self):
        t = self._tiiviste()
        assert len(t) == 64 and all(c in "0123456789abcdef" for c in t)

    def test_deterministinen(self):
        assert self._tiiviste() == self._tiiviste()

    def test_muuttuu_kun_tilastot_muuttuu(self):
        muutettu = [{**TILASTOT[0], "Mukana": 999}, TILASTOT[1]]
        assert self._tiiviste() != self._tiiviste(tilastot=muutettu)

    def test_muuttuu_kun_suppilo_muuttuu(self):
        """Meta-suodatuksen uudelleenajo siirtää kursseja meta-hylätyistä LLM:lle."""
        muutettu = [dict(TILASTOT[0], MetaHylkaama=49, LLMlle=41), TILASTOT[1]]
        assert self._tiiviste() != self._tiiviste(tilastot=muutettu)

    def test_muuttuu_kun_hitl_suunta_muuttuu(self):
        muutettu = [dict(TILASTOT[0], LisattyLLM=0, PoistettuLLM=2), TILASTOT[1]]
        assert self._tiiviste() != self._tiiviste(tilastot=muutettu)

    def test_muuttuu_kun_juurisyy_muuttuu(self):
        muutettu = [{**TILASTOT[0], "RiittamatonOpas": 3, "TuntematonSyy": 0}, TILASTOT[1]]
        assert self._tiiviste() != self._tiiviste(tilastot=muutettu)

    def test_muuttuu_kun_raportointikehote_muuttuu(self):
        toinen = {**TUTKIMUS, "Raportointikehote": "Aivan eri ohje."}
        assert self._tiiviste() != self._tiiviste(tutkimus=toinen)

    def test_muuttuu_kun_arviointien_tila_muuttuu(self):
        a = self._tiiviste(vastaus_tila={})
        b = self._tiiviste(vastaus_tila={(1, 10): {"tiiviste": "x", "vastattu": True}})
        assert a != b

    def test_muuttuu_kun_lista_arvot_muuttuvat(self):
        """Lista-arvojen yhdistäminen muuttaa vain listan sisältöä (ei kehotetiivistettä)."""
        a = self._tiiviste(vastaus_tila={(1, 10): {"tiiviste": "x", "vastattu": True, "lista": "m1"}})
        b = self._tiiviste(vastaus_tila={(1, 10): {"tiiviste": "x", "vastattu": True, "lista": "m2"}})
        assert a != b

    def test_muuttuu_kun_korjaus_lisataan(self):
        a = self._tiiviste(kommentit=[])
        b = self._tiiviste(kommentit=[{"KID": 1, "KysID": 10, "Vastaus": "Uusi",
                                      "Luokka": "Täysin", "Pisteet": None,
                                      "KayttajaNimi": "Testi"}])
        assert a != b


@pytest.fixture(autouse=True)
def _hitl_maara():
    """Arvioinnit-osion korjausmäärä on COUNT-kysely; oletuksena 0."""
    with patch("raportti.llmraportti.mallit.laske_hitl_vastaukset", return_value=0) as m, \
         patch("raportti.llmraportti.mallit.laske_arvioimattomat", return_value=0), \
         patch("tietokanta.mallit.hae_vastaukset", return_value=[]), \
         patch("raportti.llmraportti.mallit.hae_kaytetyt_mallit", return_value=MALLIT):
        yield m


class TestRakennaViestiArvioinnit:
    def test_sisaltaa_arviointikehot(self):
        viesti = llmraportti._rakenna_arvioinnit_viesti(TUTKIMUS, KYSYMYKSET, TILASTOT)
        assert "Arvioi kurssin soveltuvuus" in viesti

    def test_sisaltaa_kysymykset(self):
        viesti = llmraportti._rakenna_arvioinnit_viesti(TUTKIMUS, KYSYMYKSET, TILASTOT)
        assert "Liittyykö kurssi kyberturvallisuuteen" in viesti
        assert "Soveltuuko kurssi ESR-hankkeeseen" in viesti

    def test_sisaltaa_korjausten_maaran(self):
        with patch("raportti.llmraportti.mallit.laske_hitl_vastaukset", return_value=27) as laske:
            viesti = llmraportti._rakenna_arvioinnit_viesti(TUTKIMUS, KYSYMYKSET, TILASTOT)
        assert "27" in viesti
        laske.assert_called_once_with(TUTKIMUS["TID"])   # COUNT, ei rivinoutoa


    def test_arvioitujen_maara_on_lopullinen_mukana_lista(self):
        """Arvioitujen kurssien joukko = nykyiset mukana-kurssit (sama kuin
        tilastorajapinnan jakaumat); keskeneräiset arvioinnit kerrotaan erikseen."""
        with patch("raportti.llmraportti.mallit.laske_arvioimattomat", return_value=3) as laske:
            viesti = llmraportti._rakenna_arvioinnit_viesti(TUTKIMUS, KYSYMYKSET, TILASTOT)
        assert "Arvioitavat kurssit = lopullinen mukana-lista (HITL:n jälkeen): 20" in viesti
        assert "joista arviointi kesken: 3" in viesti
        laske.assert_called_once_with(TUTKIMUS["TID"])


    def test_sisaltaa_jakaumat_ja_ei_paateltavissa(self):
        """Sama laskenta kuin tilastorajapinnassa (kysymystilastot), mukana-kurssit."""
        kys = [{"KysID": 2, "Kysymys": "Joustavuus?", "Luokittelu": "luokittelu", "LuokitteluMaarittely": {
            "luokat": [{"nimi": "Täysin", "kuvaus": "etänä"}, {"nimi": "ei voi päätellä", "kuvaus": "?"}]}}]
        vs = [{"KysID": 2, "KID": k, "Vastaus": "p", "Luokka": l}
              for k, l in [(1, "Täysin"), (2, "täysin"), (3, "ei voi päätellä"), (4, "Täysin")]]
        with patch("tietokanta.mallit.hae_vastaukset", return_value=vs) as hae:
            viesti = llmraportti._rakenna_arvioinnit_viesti(TUTKIMUS, kys, TILASTOT)
        hae.assert_called_once_with(TUTKIMUS["TID"], vain_mukana=True)
        assert "- Täysin: 3 (75.0 %)" in viesti
        assert 'Ei pääteltävissä opinto-oppaasta ("ei voi päätellä"): 1 (25.0 %)' in viesti
        assert "pääviesti" in viesti
        assert "vahvempi näyttö" in viesti and "riittämättömyyden" in viesti


class TestAja:
    @pytest.fixture(autouse=True)
    def kiistat(self):
        with patch("raportti.llmraportti.mallit.laske_kiistanalaiset_vastaukset", return_value=0) as m:
            yield m

    def test_aja_estyy_ratkaisemattomista_kiistoista(self, kiistat):
        kiistat.return_value = 4
        with patch("raportti.llmraportti.kutsu.kysy") as kysy, pytest.raises(ValueError, match="4 kiistanalaista"):
            llmraportti.aja(TUTKIMUS)
        kysy.assert_not_called()

    def test_aja_generoi_kaikki_osiot(self):
        with patch("raportti.llmraportti.mallit.hae_tilastot_yliopistoittain", return_value=TILASTOT), \
             patch("raportti.llmraportti.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset", return_value=[]), \
             patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet", return_value={}), \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus"), \
             patch("raportti.llmraportti.mallit.aseta_raportti_osio") as mock_aseta, \
             patch("raportti.llmraportti.kutsu.kysy", return_value="LLM-teksti") as mock_kysy, \
             patch("raportti.llmraportti._lue_jarjestelmakehote", return_value="jarj"):
            lkm = llmraportti.aja(TUTKIMUS)

        assert lkm == 3
        assert mock_kysy.call_count == 3
        assert mock_aseta.call_count == 3
        # Tarkista että kaikki osioavaimet tallennettiin
        avaimet = [c.args[1] for c in mock_aseta.call_args_list]
        assert avaimet == ["johdanto", "kurssit", "arvioinnit"]

    def test_aja_tallentaa_llm_tekstin(self):
        with patch("raportti.llmraportti.mallit.hae_tilastot_yliopistoittain", return_value=TILASTOT), \
             patch("raportti.llmraportti.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset", return_value=[]), \
             patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet", return_value={}), \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus"), \
             patch("raportti.llmraportti.mallit.aseta_raportti_osio") as mock_aseta, \
             patch("raportti.llmraportti.kutsu.kysy", return_value="Generoitu teksti"), \
             patch("raportti.llmraportti._lue_jarjestelmakehote", return_value="jarj"):
            llmraportti.aja(TUTKIMUS)

        mock_aseta.assert_any_call(1, "johdanto", "Generoitu teksti", laskentatiiviste=ANY)

    def test_aja_kirjoittaa_laskentatiivisteen_jokaiseen_osioon(self):
        with patch("raportti.llmraportti.mallit.hae_tilastot_yliopistoittain", return_value=TILASTOT), \
             patch("raportti.llmraportti.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset", return_value=[]), \
             patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet", return_value={}), \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus") as mock_tuoreus, \
             patch("raportti.llmraportti.mallit.aseta_raportti_osio") as mock_aseta, \
             patch("raportti.llmraportti.kutsu.kysy", return_value="teksti"), \
             patch("raportti.llmraportti._lue_jarjestelmakehote", return_value="jarj"):
            llmraportti.aja(TUTKIMUS)

        tiivisteet = [c.kwargs["laskentatiiviste"] for c in mock_aseta.call_args_list]
        assert len(tiivisteet) == 3
        assert all(len(t) == 64 for t in tiivisteet)
        assert len(set(tiivisteet)) == 1  # sama tiiviste jokaiseen osioon
        # Tuoreus siemennetään samalla generoinnin signatuurilla → tuore raportti
        # näyttää heti "ajan tasalla".
        mock_tuoreus.assert_called_once_with(TUTKIMUS["TID"], tiivisteet[0])

    def test_aja_kutsuu_edistyminen_cb(self):
        tapahtumat = []
        def edistyminen(n, yht, avain):
            tapahtumat.append((n, yht, avain))

        with patch("raportti.llmraportti.mallit.hae_tilastot_yliopistoittain", return_value=TILASTOT), \
             patch("raportti.llmraportti.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset", return_value=[]), \
             patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet", return_value={}), \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus"), \
             patch("raportti.llmraportti.mallit.aseta_raportti_osio"), \
             patch("raportti.llmraportti.kutsu.kysy", return_value="teksti"), \
             patch("raportti.llmraportti._lue_jarjestelmakehote", return_value="jarj"):
            llmraportti.aja(TUTKIMUS, edistyminen)

        # 3 osio-callbackia + 1 "valmis"
        assert len(tapahtumat) == 4
        assert tapahtumat[0] == (0, 3, "johdanto")
        assert tapahtumat[3] == (3, 3, "valmis")

    def test_aja_on_idempotentti(self):
        """Toinen ajo ylikirjoittaa olemassa olevat osiot."""
        with patch("raportti.llmraportti.mallit.hae_tilastot_yliopistoittain", return_value=TILASTOT), \
             patch("raportti.llmraportti.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
             patch("raportti.llmraportti.mallit.hae_hitl_vastaukset", return_value=[]), \
             patch("raportti.llmraportti.mallit.hae_vastaus_tiivisteet", return_value={}), \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus"), \
             patch("raportti.llmraportti.mallit.aseta_raportti_osio") as mock_aseta, \
             patch("raportti.llmraportti.kutsu.kysy", return_value="teksti"), \
             patch("raportti.llmraportti._lue_jarjestelmakehote", return_value="jarj"):
            llmraportti.aja(TUTKIMUS)
            llmraportti.aja(TUTKIMUS)

        # Kumpikin ajo tallentaa 3 osiota — ei estä uudelleenajoa
        assert mock_aseta.call_count == 6


class TestKoostaTilanne:
    """koosta_tilanne: raportin tuoreustiedot status-näkymiin (CLIUI + WebUI)."""

    TUTKIMUS_T = {"TID": 1, "LuokittelunNimi": "Testi"}

    def _tila(self, avaimet_ja_tiivisteet):
        return [{"OsioAvain": a, "Aikaleima": aika, "Laskentatiiviste": t}
                for a, aika, t in avaimet_ja_tiivisteet]

    def _koosta(self, tila, tuoreustieto, hitl=0, kommentit=0):
        """Ajaa koosta_tilanteen mockatuilla DB-hauilla. Keskeistä: koosta_tilanne
        EI enää laske raporttitiivistettä — se lukee tuoreuden tallennettuna
        (hae_raportti_tuoreus). Vartija varmistaa ettei raskasta laskentaa kutsuta."""
        with patch("raportti.llmraportti.mallit.hae_raportti_tila", return_value=tila), \
             patch("raportti.llmraportti.mallit.hae_raportti_tuoreus", return_value=tuoreustieto), \
             patch("raportti.llmraportti.mallit.laske_hitl_korjaukset_jalkeen", return_value=hitl), \
             patch("raportti.llmraportti.mallit.laske_hitl_vastaukset", return_value=kommentit), \
             patch("raportti.llmraportti.raporttitiiviste",
                   side_effect=AssertionError("koosta_tilanne ei saa laskea tiivistettä")):
            return llmraportti.koosta_tilanne(self.TUTKIMUS_T)

    def test_ei_generoitu(self):
        with patch("raportti.llmraportti.mallit.hae_raportti_tila", return_value=[]):
            tulos = llmraportti.koosta_tilanne(self.TUTKIMUS_T)
        assert tulos == {"generoitu": False}

    def test_ajan_tasalla_kun_tiiviste_tasmaa(self):
        tila = self._tila([
            ("johdanto", "2026-07-15 10:00:00", "abc"),
            ("kurssit", "2026-07-15 10:00:05", "abc"),
            ("arvioinnit", "2026-07-15 10:00:10", "abc"),
        ])
        tulos = self._koosta(
            tila, {"Signatuuri": "abc", "Tarkistettu": "2026-07-15 12:00:00"})
        assert tulos["generoitu"] is True
        assert tulos["tuoreus"] == "ajan_tasalla"
        assert tulos["tarkistettu"] == "2026-07-15 12:00:00"
        assert tulos["puuttuu"] == []
        assert tulos["generoitu_aika"] == "2026-07-15 10:00:00"  # varhaisin

    def test_vanhentunut_kun_tiiviste_eroaa(self):
        tila = self._tila([("johdanto", "2026-07-15 10:00:00", "vanha")])
        tulos = self._koosta(
            tila, {"Signatuuri": "uusi", "Tarkistettu": "2026-07-15 12:00:00"},
            hitl=2, kommentit=1)
        assert tulos["tuoreus"] == "vanhentunut"
        assert tulos["tarkistettu"] == "2026-07-15 12:00:00"
        assert tulos["hitl_jalkeen"] == 2
        assert tulos["arviokorjaukset_jalkeen"] == 1

    def test_tuntematon_kun_generointitiiviste_puuttuu(self):
        """Ennen tuoreusseurantaa generoitu raportti (Laskentatiiviste NULL)."""
        tila = self._tila([("johdanto", "2026-07-15 10:00:00", None)])
        tulos = self._koosta(tila, {"Signatuuri": "x", "Tarkistettu": "2026-07-15 12:00:00"})
        assert tulos["tuoreus"] == "tuntematon"
        assert tulos["tarkistettu"] is None

    def test_tuntematon_kun_tuoreutta_ei_viela_laskettu(self):
        """Generoitu tiiviste on, mutta taustatarkistus ei ole vielä ajanut."""
        tila = self._tila([("johdanto", "2026-07-15 10:00:00", "abc")])
        tulos = self._koosta(tila, None)
        assert tulos["tuoreus"] == "tuntematon"
        assert tulos["tarkistettu"] is None

    def test_puuttuva_osio_listataan(self):
        tila = self._tila([
            ("johdanto", "2026-07-15 10:00:00", "abc"),
            ("kurssit", "2026-07-15 10:00:05", "abc"),
        ])
        tulos = self._koosta(
            tila, {"Signatuuri": "abc", "Tarkistettu": "2026-07-15 12:00:00"})
        assert tulos["puuttuu"] == ["arvioinnit"]


class TestPaivitaTuoreus:
    """paivita_tuoreus: raskas tiivistelaskenta + tallennus (taustalle)."""

    def test_laskee_ja_tallentaa_signatuurin(self):
        with patch("raportti.llmraportti.raporttitiiviste", return_value="sig123") as mock_tiiviste, \
             patch("raportti.llmraportti.mallit.tallenna_raportti_tuoreus") as mock_tallenna:
            sig = llmraportti.paivita_tuoreus({"TID": 7, "LuokittelunNimi": "T"})
        assert sig == "sig123"
        mock_tiiviste.assert_called_once()
        mock_tallenna.assert_called_once_with(7, "sig123")


def test_jarjestelmakehote_luetaan_kehotetiedostosta():
    from raportti import llmraportti, mittarit
    assert llmraportti._lue_jarjestelmakehote().strip()
