"""Testit arviointi-moduulille."""
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from arviointi import llmarviointi


LLM_VASTAUS = '{"tulokset": [{"id": 1, "vastaukset": ["Kyllä", "Ei"]}, {"id": 2, "vastaukset": ["Ei", "Kyllä"]}]}'

KYSYMYKSET = [
    {"KysID": 10, "TID": 1, "Kysymys": "Liittyykö kurssi kyberturvallisuuteen?",
     "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None},
    {"KysID": 11, "TID": 1, "Kysymys": "Soveltuuko kurssi ESR-hankkeeseen?",
     "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None},
]


@pytest.fixture(autouse=True)
def _kuvaukset_eralle():
    """Arviointi hakee kurssikuvaukset erä kerrallaan (hae_kurssit_idlla)."""
    with patch("tietokanta.mallit.hae_kurssit_idlla",
               side_effect=lambda kidit: [{"KID": k, "KurssiNimi": f"Kurssi {k}", "OpsKuvaus": None}
                                          for k in kidit]) as m:
        yield m

KURSSIT = [
    {"KID": 1, "KurssiNimi": "Tietoturva", "Koodi": "CS100", "Taso": "aine",
     "Oppiaine": "Tietotekniikka", "Opintopisteet": "5", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
    {"KID": 2, "KurssiNimi": "Verkot", "Koodi": "CS200", "Taso": "aine",
     "Oppiaine": "Tietotekniikka", "Opintopisteet": "5", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
]

TUTKIMUS = {"TID": 1, "LuokittelunNimi": "Testi", "Arviointikehote": "Arvioi kyberturvallisuusrelevanssi."}


@pytest.fixture(autouse=True)
def _ei_kirjoita_lokia():
    """Estää testejä kirjoittamasta loki.log:ia työhakemistoon (aja() kirjaa siihen)."""
    with patch("arviointi.llmarviointi._kirjaa"):
        yield


class TestErittelleJson:
    def test_erittele_json_puhdas(self):
        tulos = llmarviointi._erittele_json(LLM_VASTAUS)
        assert len(tulos) == 2
        assert tulos[0]["id"] == 1
        assert tulos[0]["vastaukset"] == ["Kyllä", "Ei"]

    def test_erittele_json_ylimaaraisella_tekstilla(self):
        vastaus = f"Tässä on arviointini:\n```json\n{LLM_VASTAUS}\n```"
        tulos = llmarviointi._erittele_json(vastaus)
        assert len(tulos) == 2

    def test_erittele_json_erilaisella_avaimella(self):
        vastaus = '{"items": [{"id": 42, "vastaukset": ["Kyllä"]}]}'
        tulos = llmarviointi._erittele_json(vastaus)
        assert tulos[0]["id"] == 42

    def test_erittele_json_virheellinen_nostaa_poikkeuksen(self):
        with pytest.raises((ValueError, KeyError)):
            llmarviointi._erittele_json('{"ei_listaa": "tekstiä"}')


class TestPuraVastaus:
    """Malli palauttaa kysymyskohtaisen vastauksen joskus sisäkkäisenä objektina,
    joskus JSON-merkkijonona. Jälkimmäinen putosi aiemmin str()-haaraan, jolloin
    koko JSON tallentui Vastaus-kenttään ja luokka/pisteet/lista jäivät tyhjiksi.
    Tuotannossa näin kävi 1218 vastaukselle 1644:stä (74 %)."""

    def test_luokittelu_objektina(self):
        raw = {"luokka": "Täysin", "perustelu": "Itsenäisesti suoritettavissa."}
        vastaus, pisteet, luokka, lista = llmarviointi.pura_vastaus({"Luokittelu": "luokittelu"}, raw)
        assert (vastaus, luokka) == ("Itsenäisesti suoritettavissa.", "Täysin")

    def test_luokittelu_json_merkkijonona(self):
        raw = '{"luokka": "Täysin", "perustelu": "Itsenäisesti suoritettavissa."}'
        vastaus, pisteet, luokka, lista = llmarviointi.pura_vastaus({"Luokittelu": "luokittelu"}, raw)
        assert (vastaus, luokka) == ("Itsenäisesti suoritettavissa.", "Täysin")

    def test_asteikko_json_merkkijonona(self):
        raw = '{"pisteet": 4, "perustelu": "Sisältää harjoitustöitä."}'
        vastaus, pisteet, luokka, lista = llmarviointi.pura_vastaus({"Luokittelu": "asteikko"}, raw)
        assert (vastaus, pisteet) == ("Sisältää harjoitustöitä.", 4.0)

    def test_lista_json_merkkijonona(self):
        raw = '{"kohdat": ["Luennot", "Harjoitukset"], "perustelu": "Kaksi osaa."}'
        vastaus, pisteet, luokka, lista = llmarviointi.pura_vastaus({"Luokittelu": "lista"}, raw)
        assert (vastaus, lista) == ("Kaksi osaa.", ["Luennot", "Harjoitukset"])

    def test_vapaa_teksti_ei_yrita_jasentaa(self):
        raw = "Kurssi suoritetaan Exam-tenttinä."
        vastaus, *_ = llmarviointi.pura_vastaus({"Luokittelu": "vapaa_teksti"}, raw)
        assert vastaus == "Kurssi suoritetaan Exam-tenttinä."

    LUOKITTELU = {"Luokittelu": "luokittelu", "LuokitteluMaarittely": {"luokat": [
        {"nimi": "Täysin", "kuvaus": "a"}, {"nimi": "Ei lainkaan", "kuvaus": "b"}]}}

    def test_luokka_kanonisoidaan_kirjainkoosta_ja_valilyonneista_riippumatta(self):
        raw = {"luokka": "  ei LAINKAAN ", "perustelu": "Läsnäolo."}
        _, _, luokka, _ = llmarviointi.pura_vastaus(self.LUOKITTELU, raw)
        assert luokka == "Ei lainkaan"

    def test_tuntematon_luokka_sailyy_raakana(self):
        """Dataa ei hävitetä: tuntematon arvo jää sellaisenaan korjattavaksi (korjaus.korjaa_luokat)."""
        _, _, luokka, _ = llmarviointi.pura_vastaus(self.LUOKITTELU, {"luokka": "Ehkä ", "perustelu": "?"})
        assert luokka == "Ehkä "

    def test_aaltosululla_alkava_mutta_viallinen_jsonvastaus_sailyy_tekstina(self):
        raw = '{katkennut'
        vastaus, *_ = llmarviointi.pura_vastaus({"Luokittelu": "luokittelu"}, raw)
        assert vastaus == '{katkennut'

    def test_perassa_pilkku_jasentyy(self):
        """Tuotannossa 6 vastausta päättyi '},' — json.loads hylkäsi ('Extra data')."""
        raw = '{"luokka": "Täysin", "perustelu": "Itsenäisesti suoritettavissa."},'
        vastaus, pisteet, luokka, lista = llmarviointi.pura_vastaus({"Luokittelu": "luokittelu"}, raw)
        assert (vastaus, luokka) == ("Itsenäisesti suoritettavissa.", "Täysin")


ASETELMA = {"TMID": 7, "Malli": "m", "Nimi": "m"}


@pytest.fixture
def aja_ymparisto():
    """Mockaa aja():n DB-, LLM- ja kehote-riippuvuudet oletusarvoilla (2 kurssia ×
    2 kysymystä, ei aiempia vastauksia, eräkoko 5). Testi säätää vain poikkeavan:
    esim. ymp.olemassa.return_value = {...}."""
    with patch("arviointi.llmarviointi.erakoko", return_value=5), \
         patch("arviointi.llmarviointi.mallit.hae_kysymykset", return_value=KYSYMYKSET) as kysymykset, \
         patch("arviointi.llmarviointi.mallit.hae_valitut_kurssit", return_value=KURSSIT) as kurssit, \
         patch("arviointi.llmarviointi.mallit.hae_vastaus_tiivisteet", return_value={}) as olemassa, \
         patch("arviointi.llmarviointi.kutsu.kysy", return_value=LLM_VASTAUS) as kysy, \
         patch("arviointi.llmarviointi.mallit.vaadi_asetelmat", return_value=[ASETELMA]) as asetelmat, \
         patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as aseta, \
         patch("arviointi.llmarviointi.mallit.laske_kiistanalaiset", return_value=0) as kiistat, \
         patch("arviointi.llmarviointi._lue_jarjestelmakehote", return_value="system"):
        yield SimpleNamespace(kiistat=kiistat, asetelmat=asetelmat, kysymykset=kysymykset, kurssit=kurssit, olemassa=olemassa,
                              kysy=kysy, aseta=aseta)


def _tallennetut(mock) -> list[tuple]:
    """aseta_vastaukset-kutsujen rivit: (kysid, kid, vastaus, malli, pisteet, luokka, lista, tiiviste, tmid)."""
    return [r for c in mock.call_args_list for r in c.args[1]]


def _tiiviste(kysymys, jarj="system"):
    return llmarviointi.tiiviste.kysymys(TUTKIMUS["Arviointikehote"], jarj, kysymys)


def _kurssit(n):
    return [{"KID": i, "KurssiNimi": f"K{i}", "Koodi": f"C{i}", "Taso": "aine",
             "Oppiaine": "TT", "Opintopisteet": "5", "Opetusvuosi": "2025", "OpsKuvaus": None}
            for i in range(1, n + 1)]


class TestAja:
    """aja() perustuu hae_valitut_kurssit + hae_vastaus_tiivisteet -tietoihin.
    olemassa={} → mikään kurssi ei ole vielä arvioitu → kaikki kysymykset kysytään.
    """

    def test_aja_kirjoittaa_vastaukset(self, aja_ymparisto):
        assert llmarviointi.aja(TUTKIMUS) == 2
        # 2 kurssit × 2 kysymystä = 4 vastausriviä, kukin tiivisteellä
        rivit = _tallennetut(aja_ymparisto.aseta)
        assert len(rivit) == 4
        assert all(r[7] and len(r[7]) == 64 for r in rivit)

    def test_aja_ohittaa_jo_arvioidut_samalla_tiivisteella(self, aja_ymparisto):
        aja_ymparisto.olemassa.return_value = {
            (kid, k["KysID"]): {"tiiviste": _tiiviste(k), "vastattu": True}
            for kid in (1, 2) for k in KYSYMYKSET
        }
        assert llmarviointi.aja(TUTKIMUS) == 0
        aja_ymparisto.kysy.assert_not_called()
        aja_ymparisto.aseta.assert_not_called()

    def test_aja_kysyy_vain_muuttuneen_kysymyksen(self, aja_ymparisto):
        t10 = _tiiviste(KYSYMYKSET[0])
        aja_ymparisto.olemassa.return_value = {
            (1, 10): {"tiiviste": t10, "vastattu": True},
            (1, 11): {"tiiviste": "vanha", "vastattu": True},
            (2, 10): {"tiiviste": t10, "vastattu": True},
            (2, 11): {"tiiviste": "vanha", "vastattu": True},
        }
        aja_ymparisto.kysy.return_value = \
            '{"tulokset": [{"id": 1, "vastaukset": ["Uusi"]}, {"id": 2, "vastaukset": ["Uusi2"]}]}'
        llmarviointi.aja(TUTKIMUS)
        viesti = aja_ymparisto.kysy.call_args.args[0]
        assert "Soveltuuko" in viesti          # kysymys 11 mukana
        assert "Liittyykö" not in viesti        # kysymys 10 ohitettu
        rivit = _tallennetut(aja_ymparisto.aseta)
        assert len(rivit) == 2 and all(r[0] == 11 for r in rivit)   # vain KysID 11, 2 kurssille

    def test_aja_ilman_kysymyksia_palauttaa_nollan(self, aja_ymparisto):
        aja_ymparisto.kysymykset.return_value = []
        assert llmarviointi.aja(TUTKIMUS) == 0
        aja_ymparisto.kysy.assert_not_called()

    def test_aja_ilman_valittuja_kursseja_palauttaa_nollan(self, aja_ymparisto):
        aja_ymparisto.kurssit.return_value = []
        assert llmarviointi.aja(TUTKIMUS) == 0
        aja_ymparisto.kysy.assert_not_called()

    def test_aja_kutsuu_kysy_json_muodolla(self, aja_ymparisto):
        aja_ymparisto.kurssit.return_value = KURSSIT[:1]
        llmarviointi.aja(TUTKIMUS)
        assert aja_ymparisto.kysy.call_args.kwargs.get("json_muoto") is True

    def test_aja_kutsuu_edistyminen_cb(self, aja_ymparisto):
        tapahtumat = []
        # 2 kurssia + sama kysymysjoukko + eräkoko 5 → 1 erä.
        llmarviointi.aja(TUTKIMUS, lambda n, yht, erä, erat, tilasto: tapahtumat.append((n, yht, erä, erat)))
        # Pre-batch (0 käsitelty) ja post-batch (2 käsitelty) — yhteensä 2 tapahtumaa
        assert tapahtumat == [(0, 2, 1, 1), (2, 2, 1, 1)]

    def test_aja_max_erat_rajaa_yhteen_pyyntoon(self, aja_ymparisto):
        # 7 kurssia, sama kysymysjoukko → eräkoko 5 → 2 erää. max_erat=1 → 1 LLM-pyyntö.
        aja_ymparisto.kurssit.return_value = _kurssit(7)
        aja_ymparisto.kysy.return_value = '{"tulokset": [{"id": 1, "vastaukset": ["a", "b"]}]}'
        tapahtumat = []
        llmarviointi.aja(TUTKIMUS, lambda n, y, e, et, ti: tapahtumat.append(et), max_erat=1)
        assert aja_ymparisto.kysy.call_count == 1
        assert all(et == 1 for et in tapahtumat)  # eräkokonaismäärä näkyy rajattuna

    def test_aja_ilman_max_erat_ajaa_kaikki_erat(self, aja_ymparisto):
        aja_ymparisto.kurssit.return_value = _kurssit(7)
        aja_ymparisto.kysy.return_value = '{"tulokset": [{"id": 1, "vastaukset": ["a", "b"]}]}'
        llmarviointi.aja(TUTKIMUS)
        assert aja_ymparisto.kysy.call_count == 2

    def test_laske_tyomaara_erottaa_uudet_ja_vanhentuneet(self, aja_ymparisto):
        # Kurssi 1: arvioitu mutta kysymys 11 vanha → vanhentunut. Kurssi 2: ei vastauksia → uusi.
        aja_ymparisto.olemassa.return_value = {
            (1, 10): {"tiiviste": _tiiviste(KYSYMYKSET[0]), "vastattu": True},
            (1, 11): {"tiiviste": "vanha", "vastattu": True},
        }
        assert llmarviointi.laske_tyomaara(llmarviointi._selvita_tyot(TUTKIMUS)) == (1, 0, 1)   # uudet, täydennettävät, muuttuneet

    def test_kysymystiivisteet_ei_hae_kursseja_eika_vastauksia(self, aja_ymparisto):
        """Kevyt tiivistehaku käyttää vain hae_kysymykset — ei kurssien/vastausten
        latausta (jota täysi _selvita_tyot tekisi turhaan tiivisteitä varten)."""
        tiivisteet = llmarviointi._kysymystiivisteet(TUTKIMUS)
        assert set(tiivisteet) == {10, 11}                       # KysID:t
        assert all(len(t) == 64 for t in tiivisteet.values())
        aja_ymparisto.kurssit.assert_not_called()
        aja_ymparisto.olemassa.assert_not_called()

    def test_laske_tyomaara_erottaa_taydennyksen(self):
        tieto = {"kysymykset": KYSYMYKSET,
                 "kys_tiiviste": {10: "x10", 11: "x11"},
                 "olemassa": {(1, 10): {"tiiviste": "x10", "vastattu": True}},
                 "tyo": {1: [KYSYMYKSET[1]], 2: list(KYSYMYKSET)}}
        # kurssi 1: kysymys 11 vain puuttuu (10 ajan tasalla) → täydennys; kurssi 2: uusi
        assert llmarviointi.laske_tyomaara([tieto]) == (1, 1, 0)
        assert llmarviointi.laske_tyomaara([tieto, tieto]) == (2, 2, 0)   # vertailu: asetelmien summa

    def test_aja_esilasketulla_tiedolla_ei_hae_kursseja(self, aja_ymparisto):
        """aja(tyot=...) ei kutsu _selvita_tyot:tä → ei hae_valitut_kurssit-latausta."""
        tieto = {"asetelma": ASETELMA, "kysymykset": KYSYMYKSET, "jarjestelma": "system",
                 "kys_tiiviste": {k["KysID"]: _tiiviste(k) for k in KYSYMYKSET},
                 "arviointikehote": TUTKIMUS["Arviointikehote"],
                 "kurssi_kartta": {k["KID"]: k for k in KURSSIT},
                 "olemassa": {}, "tyo": {1: list(KYSYMYKSET), 2: list(KYSYMYKSET)}}
        assert llmarviointi.aja(TUTKIMUS, tyot=[tieto]) == 2
        assert len(_tallennetut(aja_ymparisto.aseta)) == 4          # 2 kurssia × 2 kysymystä
        for m in (aja_ymparisto.kysymykset, aja_ymparisto.kurssit, aja_ymparisto.olemassa):
            m.assert_not_called()


class TestVertailu:
    ASETELMAT = [ASETELMA, {"TMID": 8, "Malli": "n", "Nimi": "n · high"}]

    def test_kukin_asetelma_kysytaan_ja_tallennetaan_omanaan(self, aja_ymparisto):
        aja_ymparisto.asetelmat.return_value = self.ASETELMAT
        edistyminen = []
        assert llmarviointi.aja(TUTKIMUS, lambda n, y, e, et, ti: edistyminen.append((n, y, e, et, ti["malli"]))) == 4
        assert [c.kwargs["asetelma"]["TMID"] for c in aja_ymparisto.kysy.call_args_list] == [7, 8]
        assert {(r[3], r[8]) for r in _tallennetut(aja_ymparisto.aseta)} == {("m", 7), ("n", 8)}
        assert edistyminen == [(0, 4, 1, 2, "m"), (2, 4, 1, 2, "m"), (2, 4, 2, 2, "n · high"), (4, 4, 2, 2, "n · high")]
        # Kurssit haetaan kerran, vastausten tila asetelmittain
        assert aja_ymparisto.kurssit.call_count == 1
        assert [c.args[1]["TMID"] for c in aja_ymparisto.olemassa.call_args_list] == [7, 8]

    def test_yksi_asetelma_kayttaa_lopullisia_vastauksia(self, aja_ymparisto):
        """Ihmisen korjaama pari ohitetaan vain, kun ei vertailla."""
        llmarviointi.aja(TUTKIMUS)
        assert aja_ymparisto.olemassa.call_args.args[1] is None


class TestLuokitteleVirhe:
    def test_tyhja_vastaus(self):
        e = ValueError("LLM palautti tyhjän vastauksen (finish_reason: stop)")
        assert llmarviointi._luokittele_virhe(e) == "tyhja"

    def test_502(self):
        e = RuntimeError("OpenRouter-virhe (502): Upstream error")
        assert llmarviointi._luokittele_virhe(e) == "virhe_502"

    def test_max_tokens_finish_reasonista(self):
        import json as _json
        e = _json.JSONDecodeError("Unterminated string", "doc", 5)
        with patch("arviointi.llmarviointi.kutsu.hae_viimeisin_kaytto",
                   return_value={"finish_reason": "length"}):
            assert llmarviointi._luokittele_virhe(e) == "max_tokens"

    def test_muoto_kun_ei_length(self):
        e = ValueError("Ei JSON-objektia vastauksessa: xyz")
        with patch("arviointi.llmarviointi.kutsu.hae_viimeisin_kaytto",
                   return_value={"finish_reason": "stop"}):
            assert llmarviointi._luokittele_virhe(e) == "muoto"


class TestAjaTilastoJaKeskeytys:
    def test_tilasto_kirjaa_onnistuneet(self, aja_ymparisto):
        tilastot = []
        with patch("arviointi.llmarviointi.kutsu.kysy", return_value=LLM_VASTAUS):
            llmarviointi.aja(TUTKIMUS, lambda n, y, e, et, ti: tilastot.append(dict(ti)))
        assert tilastot[-1]["onnistuneet"] == 2

    def test_tilasto_luokittelee_epaonnistuneen_eran(self, aja_ymparisto):
        tilastot = []
        with patch("arviointi.llmarviointi.kutsu.kysy",
                   side_effect=RuntimeError("OpenRouter-virhe (502): Upstream")):
            llmarviointi.aja(TUTKIMUS, lambda n, y, e, et, ti: tilastot.append(dict(ti)))
        assert tilastot[-1]["virhe_502"] == 2   # 2 kurssia yhdessä erässä
        assert tilastot[-1]["onnistuneet"] == 0

    def test_keskeyta_cb_lopettaa_ennen_eria(self, aja_ymparisto):
        with patch("arviointi.llmarviointi.kutsu.kysy", return_value=LLM_VASTAUS) as mock_kysy:
            arvioitu = llmarviointi.aja(TUTKIMUS, keskeyta_cb=lambda: True)
        assert arvioitu == 0
        mock_kysy.assert_not_called()


KYSYMYKSET_MONITYYPPI = [
    {"KysID": 10, "TID": 1, "Kysymys": "Kuvaile kurssia.",
     "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None},
    {"KysID": 11, "TID": 1, "Kysymys": "Millä tasolla kyber on mukana?",
     "Luokittelu": "luokittelu",
     "LuokitteluMaarittely": {"luokat": [
         {"nimi": "korkea", "kuvaus": "Pääaiheena"},
         {"nimi": "matala", "kuvaus": "Sivuaa"},
     ]}},
    {"KysID": 12, "TID": 1, "Kysymys": "Kuinka hyödyllinen kurssi on (1–3)?",
     "Luokittelu": "asteikko",
     "LuokitteluMaarittely": {"minimi": 1, "maksimi": 3,
                               "pisteet": [{"arvo": 1, "kuvaus": "Ei lainkaan"},
                                           {"arvo": 3, "kuvaus": "Täydellisesti"}]}},
    {"KysID": 13, "TID": 1, "Kysymys": "Mitkä ovat kurssin esitiedot?",
     "Luokittelu": "lista", "LuokitteluMaarittely": {"max_kohdat": 5}},
]


class TestRakennaKysymysteksti:
    def test_vapaa_teksti_on_vain_kysymys(self):
        teksti = llmarviointi._rakenna_kysymysteksti(KYSYMYKSET[:1])
        assert "Kuvaile" not in teksti  # eri kysymys, tarkistetaan muoto
        ks = [{"KysID": 1, "Kysymys": "Kuvaile kurssia.", "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None}]
        teksti = llmarviointi._rakenna_kysymysteksti(ks)
        assert "1. Kuvaile kurssia." in teksti
        assert "luokka" not in teksti.lower()
        assert "pisteet" not in teksti.lower()

    def test_luokittelu_sisaltaa_luokat(self):
        teksti = llmarviointi._rakenna_kysymysteksti([KYSYMYKSET_MONITYYPPI[1]])
        assert "korkea" in teksti
        assert "matala" in teksti
        assert "luokka" in teksti.lower()

    def test_asteikko_sisaltaa_asteikon(self):
        teksti = llmarviointi._rakenna_kysymysteksti([KYSYMYKSET_MONITYYPPI[2]])
        assert "1" in teksti
        assert "3" in teksti
        assert "pisteet" in teksti.lower()
        assert "Ei lainkaan" in teksti

    def test_lista_pyytaa_taulukon(self):
        teksti = llmarviointi._rakenna_kysymysteksti([KYSYMYKSET_MONITYYPPI[3]])
        assert "kohdat" in teksti
        assert "esitiedot" in teksti.lower()
        assert "5" in teksti  # max_kohdat-raja näkyy

    def test_numerot_oikein_sekakysymyksissa(self):
        teksti = llmarviointi._rakenna_kysymysteksti(KYSYMYKSET_MONITYYPPI)
        assert "1." in teksti
        assert "2." in teksti
        assert "3." in teksti
        assert "4." in teksti


class TestTallennaTulokset:
    def test_vapaa_teksti_tallennetaan_sellaisenaan(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 10, "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None}]
            tulokset = [{"id": 1, "vastaukset": ["Hyvä kurssi"]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "testimalli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(10, 1, "Hyvä kurssi", "testimalli", None, None, None, None, 7)])

    def test_luokittelu_purkaa_luokan_ja_perustelun(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 11, "Luokittelu": "luokittelu", "LuokitteluMaarittely": {}}]
            tulokset = [{"id": 1, "vastaukset": [{"luokka": "korkea", "perustelu": "Koska..."}]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "malli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(11, 1, "Koska...", "malli", None, "korkea", None, None, 7)])

    def test_asteikko_purkaa_pisteet_ja_perustelun(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 12, "Luokittelu": "asteikko", "LuokitteluMaarittely": {}}]
            tulokset = [{"id": 1, "vastaukset": [{"pisteet": 4, "perustelu": "Erittäin hyvä"}]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "malli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(12, 1, "Erittäin hyvä", "malli", 4.0, None, None, None, 7)])

    def test_fallback_merkkijono_strukturoidulle(self):
        """LLM palauttaa merkkijonon vaikka odotettiin objektia — tallennetaan sellaisenaan."""
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 11, "Luokittelu": "luokittelu", "LuokitteluMaarittely": {}}]
            tulokset = [{"id": 1, "vastaukset": ["korkea"]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "malli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(11, 1, "korkea", "malli", None, None, None, None, 7)])

    def test_lista_purkaa_kohdat_ja_perustelun(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 13, "Luokittelu": "lista", "LuokitteluMaarittely": {}}]
            tulokset = [{"id": 1, "vastaukset": [
                {"kohdat": ["Matematiikka", "Ohjelmointi"], "perustelu": "Opetussuunnitelman mukaan"}]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "malli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(13, 1, "Opetussuunnitelman mukaan", "malli", None, None, ["Matematiikka", "Ohjelmointi"], None, 7)])

    def test_lista_ei_kohtia_tallentaa_tyhjan_listan(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [{"KysID": 13, "Luokittelu": "lista", "LuokitteluMaarittely": {}}]
            tulokset = [{"id": 1, "vastaukset": [{"kohdat": [], "perustelu": "Ei esitietoja"}]}]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, {"Malli": "malli", "TMID": 7})
        mock_aseta.assert_called_once_with(1, [(13, 1, "Ei esitietoja", "malli", None, None, [], None, 7)])

    def test_useita_kursseja_ja_kysymyksia(self):
        with patch("arviointi.llmarviointi.mallit.aseta_vastaukset") as mock_aseta:
            ks = [
                {"KysID": 10, "Luokittelu": "vapaa_teksti", "LuokitteluMaarittely": None},
                {"KysID": 11, "Luokittelu": "asteikko", "LuokitteluMaarittely": {}},
            ]
            tulokset = [
                {"id": 1, "vastaukset": ["Teksti", {"pisteet": 3, "perustelu": "OK"}]},
                {"id": 2, "vastaukset": ["Toinen", {"pisteet": 5, "perustelu": "Erinomainen"}]},
            ]
            llmarviointi._tallenna_tulokset(1, tulokset, ks, ASETELMA)
        assert len(mock_aseta.call_args.args[1]) == 4



class TestHitlEiYliajeta:
    """Ihmisen korjaamaa vastausta ei ajeta LLM:llä uudelleen edes kehotteen
    muuttuessa — sama sääntö kuin luokittelupuolella (HitlKorjaus-poikkeus).
    HITL-rivillä ei ole kehotetiivistettä, joten ilman tätä se näyttäisi aina
    vanhentuneelta ja ihmisen työ ylikirjoitettaisiin joka ajossa."""

    def test_hitl_vastausta_ei_aja_uudelleen(self):
        tila = {"vastattu": True, "tiiviste": None, "hitl": True}
        assert llmarviointi._tarvitsee_ajon(tila, "uusi-tiiviste") is False

    def test_llm_vastaus_vanhalla_tiivisteella_ajetaan(self):
        tila = {"vastattu": True, "tiiviste": "vanha", "hitl": False}
        assert llmarviointi._tarvitsee_ajon(tila, "uusi") is True

    def test_llm_vastaus_tasmaavalla_tiivisteella_ohitetaan(self):
        tila = {"vastattu": True, "tiiviste": "sama", "hitl": False}
        assert llmarviointi._tarvitsee_ajon(tila, "sama") is False

    def test_tyhja_hitl_rivi_ajetaan_silti(self):
        """Jos korjaus on tyhjä, kysymys on yhä vastaamatta."""
        tila = {"vastattu": False, "tiiviste": None, "hitl": True}
        assert llmarviointi._tarvitsee_ajon(tila, "uusi") is True


def test_selvita_tyot_ei_lataa_kuvauksia():
    """Työmäärä lasketaan KID:istä — kaikkien mukana-kurssien OpsKuvauksia ei vedetä."""
    with patch("arviointi.llmarviointi.mallit.hae_kysymykset", return_value=KYSYMYKSET), \
         patch("arviointi.llmarviointi.mallit.hae_valitut_kurssit", return_value=KURSSIT) as mock_valitut, \
         patch("arviointi.llmarviointi.mallit.hae_vastaus_tiivisteet", return_value={}), \
         patch("arviointi.llmarviointi.mallit.vaadi_asetelmat", return_value=[ASETELMA]), \
         patch("arviointi.llmarviointi._lue_jarjestelmakehote", return_value="system"):
        llmarviointi._selvita_tyot(TUTKIMUS)
    assert mock_valitut.call_args.kwargs["kuvaukset"] is False


def test_aja_estyy_ratkaisemattomista_kiistoista(aja_ymparisto):
    """Mallien erimielisyydet on ratkaistava ennen arviointia; estoa ei voi ohittaa kutsumalla aja():a."""
    aja_ymparisto.kiistat.return_value = 12
    with pytest.raises(ValueError, match="12 kiistanalaista"):
        llmarviointi.aja(TUTKIMUS)
    aja_ymparisto.kysy.assert_not_called()
