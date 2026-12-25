"""Testit llm/kurssimuoto.py:lle — kurssin kuvauksen muotoilu promptiin.

Keskeinen vaatimus (laadunvarmistus): kuvausta EI saa katkaista — mallin täytyy
saada käyttöönsä kaikki opinto-oppaassa näkyvä tieto.
"""
import json
from pathlib import Path

from llm import kurssimuoto


class TestKuvausTekstina:
    def test_tyhja_kuvaus_palauttaa_tyhjan(self):
        assert kurssimuoto.kuvaus_tekstina(None) == ""
        assert kurssimuoto.kuvaus_tekstina("") == ""

    def test_jasentaa_contentlistin_otsikko_ja_sisalto(self):
        ops = json.dumps({"contentList": [
            {"title": {"valueFi": "Sisältö"}, "content": {"valueFi": "Kryptografian perusteet."}},
            {"title": {"valueFi": "Osaamistavoitteet"}, "content": {"valueFi": "Opiskelija osaa X."}},
        ]})
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Sisältö: Kryptografian perusteet." in teksti
        assert "Osaamistavoitteet: Opiskelija osaa X." in teksti

    def test_sivuuttaa_tyhjat_osiot(self):
        ops = json.dumps({"contentList": [
            {"title": {"valueFi": "Sisältö"}, "content": {"valueFi": "Jotain."}},
            {"title": {"valueFi": "Tyhjä"}, "content": {"valueFi": "   "}},
        ]})
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Tyhjä" not in teksti

    def test_ei_katkaise_pitkaa_kuvausta(self):
        """Kriittinen: koko kuvauksen täytyy päästä mallille (ei 800-merkin rajaa)."""
        pitka = "A" * 5000
        ops = json.dumps({"contentList": [
            {"title": {"valueFi": "Sisältö"}, "content": {"valueFi": pitka}},
        ]})
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert pitka in teksti
        assert len(teksti) >= 5000

    def test_ei_json_palauttaa_raa_an_tekstin_kokonaan(self):
        raaka = "Ei JSON-muodossa. " + "B" * 2000
        assert kurssimuoto.kuvaus_tekstina(raaka) == raaka

    def test_jasentaa_sisu_kori_rakenteen(self):
        """Sisu (KORI) course-unit: tekstikentät monikielisinä, HTML riisuttuna."""
        ops = json.dumps({
            "code": "TIES001",
            "outcomes": {"fi": "<p>Opiskelija osaa kryptografian perusteet.</p>"},
            "content": {"fi": "Symmetrinen ja epäsymmetrinen salaus."},
            "prerequisites": {"fi": ""},
            "tweetText": {"fi": "Johdatus salaukseen"},
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Osaamistavoitteet: Opiskelija osaa kryptografian perusteet." in teksti
        assert "Sisältö: Symmetrinen ja epäsymmetrinen salaus." in teksti
        assert "Tiivistelmä: Johdatus salaukseen" in teksti
        assert "<p>" not in teksti          # HTML riisuttu
        assert "Esitiedot" not in teksti    # tyhjä kenttä jätetään pois

    def test_sisu_kayttaa_englantia_jos_suomi_puuttuu(self):
        ops = json.dumps({"content": {"en": "Basics of cryptography."}})
        assert "Sisältö: Basics of cryptography." in kurssimuoto.kuvaus_tekstina(ops)

    def test_sisu_kayttaa_ruotsia_ennen_englantia(self):
        ops = json.dumps({"content": {"sv": "Grunderna i kryptografi.", "en": "Basics."}})
        assert "Sisältö: Grunderna i kryptografi." in kurssimuoto.kuvaus_tekstina(ops)

    def test_peppi_kieliketju_fi_sv_en_osioittain(self):
        """Åbo Akademi: osioiden sisältö vain ruotsiksi (tai englanniksi), otsikot suomeksi."""
        ops = json.dumps({"contentList": [
            {"title": {"valueFi": "Sisältö", "valueSv": "Innehåll"},
             "content": {"valueFi": "", "valueSv": "Kryptografi.", "valueEn": "Cryptography."}},
            {"title": {"valueFi": "", "valueEn": "Objectives"},
             "content": {"valueFi": "", "valueSv": "", "valueEn": "Student knows X."}},
            {"title": {"valueFi": "Kielet"}, "content": {"valueFi": "ruotsi", "valueSv": "svenska"}},
        ]})
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Sisältö: Kryptografi." in teksti
        assert "Objectives: Student knows X." in teksti
        assert "Kielet: ruotsi" in teksti

    def test_sisu_ilman_tekstikenttia_palauttaa_tyhjan(self):
        # Aidosti kuvaukseton Sisu-kurssi (riittämätön opinto-opas) → tyhjä, ei raaka JSON
        ops = json.dumps({"code": "X", "credits": {"min": 5}, "outcomes": None})
        assert kurssimuoto.kuvaus_tekstina(ops) == ""

    def test_sisu_lisaa_suoritustavat(self):
        """completionMethods (jo tallennettu KORI-data) → 'Suoritustavat'-osio."""
        ops = json.dumps({
            "content": {"fi": "Salausoppi."},
            "completionMethods": [{
                "studyType": "DEGREE_STUDIES",
                "description": {"fi": "<p>Luento-opetus ja lopputentti.</p>"},
                "evaluationCriteria": {"fi": "Hyväksytty edellyttää 50 % pisteistä."},
            }],
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Suoritustavat:" in teksti
        assert "Luento-opetus ja lopputentti." in teksti
        assert "Arviointi: Hyväksytty edellyttää 50 % pisteistä." in teksti
        assert "<p>" not in teksti  # HTML riisuttu

    def test_sisu_merkitsee_avoimen_yliopiston_suoritustavan(self):
        """studyType=OPEN_UNIVERSITY_STUDIES → eksplisiittinen avoimen yo:n merkintä (ESR-signaali)."""
        ops = json.dumps({
            "completionMethods": [{
                "studyType": "OPEN_UNIVERSITY_STUDIES",
                "description": {"fi": "Verkkokurssi, jatkuva ilmoittautuminen."},
            }],
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Avoimen yliopiston suoritustapa: kyllä" in teksti
        assert "avoin yliopisto" in teksti

    def test_sisu_tutkintokurssi_ei_merkitse_avointa_yliopistoa(self):
        ops = json.dumps({
            "completionMethods": [{
                "studyType": "DEGREE_STUDIES",
                "description": {"fi": "Luento-opetus."},
            }],
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Avoimen yliopiston suoritustapa" not in teksti

    def test_sisu_sivuuttaa_tekstittomat_suoritustavat(self):
        """Suoritustapa ilman kuvausta/kriteereitä ei tuota tyhjää 'Suoritustavat'-osiota..."""
        ops = json.dumps({
            "content": {"fi": "Salausoppi."},
            "completionMethods": [{"studyType": "DEGREE_STUDIES", "description": {"fi": ""}}],
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Suoritustavat:" not in teksti

    def test_sisu_avoin_yliopisto_merkitaan_vaikka_kuvaus_puuttuu(self):
        """...mutta avoimen yo:n signaali säilyy, vaikka kuvausteksti puuttuisi."""
        ops = json.dumps({
            "content": {"fi": "Salausoppi."},
            "completionMethods": [{"studyType": "OPEN_UNIVERSITY_STUDIES", "description": {"fi": ""}}],
        })
        teksti = kurssimuoto.kuvaus_tekstina(ops)
        assert "Avoimen yliopiston suoritustapa: kyllä" in teksti


# Helsingin Sisusta kaapattu TKT20021 (lyhennetty): ryhmän sisällä kaikki kurssit, ryhmät vaihtoehtoja.
LINKITETTY = (Path(__file__).parent / "fixtures/sisu_kurssi_esitiedot.json").read_text(encoding="utf-8")
NIMET = {"hy-CU-117375151": "MAT11001 Johdatus yliopistomatematiikkaan",
         "hy-CU-118023867": "TKT10002 Ohjelmoinnin perusteet",
         "hy-CU-132986295": "TKT10008 Tietorakenteet ja algoritmit I",
         "hy-CU-128548227": "BSCS1001 Introduction to Programming"}


class TestLinkitetytEsitiedot:
    def test_pakolliset_vaihtoehdot_ja_suositellut_vapaan_tekstin_peraan(self):
        teksti = kurssimuoto.kuvaus_tekstina(LINKITETTY, NIMET)
        assert teksti == """Esitiedot: Programming skills in one or more languages (Python recommended)
Pakolliset esitietokurssit (yksi vaihtoehdoista riittää):
Vaihtoehto 1:
- MAT11001 Johdatus yliopistomatematiikkaan
- TKT10002 Ohjelmoinnin perusteet
- TKT10008 Tietorakenteet ja algoritmit I
Vaihtoehto 2:
- BSCS1001 Introduction to Programming
- nimi ei tiedossa (otm-3454f318-e121-49c6-aeea-624631b40438)
- nimi ei tiedossa (otm-e613777c-82ce-43bb-88b8-b06106dd1224)
- nimi ei tiedossa (otm-57c44b9a-a374-40f6-88bc-a93781cb2cc6)
Suositellut esitietokurssit:
- TKT10002 Ohjelmoinnin perusteet
- MAT11001 Johdatus yliopistomatematiikkaan
- TKT10008 Tietorakenteet ja algoritmit I"""

    def test_ilman_vapaata_tekstia_ja_nimia_linkki_nakyy_silti(self):
        ops = json.dumps({"compulsoryFormalPrerequisites": [
            {"prerequisites": [{"type": "CourseUnit", "courseUnitGroupId": "g1"}]}]})
        assert kurssimuoto.kuvaus_tekstina(ops) == \
            "Esitiedot: Pakolliset esitietokurssit:\n- nimi ei tiedossa (g1)"

    def test_ryhma_idt_kerataan_koko_erasta(self):
        toinen = json.dumps({"recommendedFormalPrerequisites": [
            {"prerequisites": [{"type": "CourseUnit", "courseUnitGroupId": "g1"}]}]})
        peppi = json.dumps({"contentList": []})
        idt = kurssimuoto.esitietojen_ryhma_idt(
            [{"OpsKuvaus": o} for o in (LINKITETTY, toinen, peppi, None, "pelkkää tekstiä")])
        assert idt == {*NIMET, "otm-3454f318-e121-49c6-aeea-624631b40438",
                       "otm-e613777c-82ce-43bb-88b8-b06106dd1224",
                       "otm-57c44b9a-a374-40f6-88bc-a93781cb2cc6", "g1"}


class TestKurssiJsonPromptiin:
    def test_rakentaa_kentat_ja_taydellisen_kuvauksen(self):
        pitka = "C" * 3000
        ops = json.dumps({"contentList": [
            {"title": {"valueFi": "Sisältö"}, "content": {"valueFi": pitka}},
        ]})
        kurssi = {"KID": 42, "KurssiNimi": "Kyberturvallisuus", "Koodi": "TIE101",
                  "Taso": "perus", "Oppiaine": "Tietotekniikka", "Opintopisteet": "3–5", "OpsKuvaus": ops}
        tulos = kurssimuoto.kurssi_json_promptiin(kurssi)
        assert tulos["opintopisteet"] == "3–5"
        assert tulos["id"] == 42
        assert tulos["nimi"] == "Kyberturvallisuus"
        assert tulos["koodi"] == "TIE101"
        assert tulos["taso"] == "perus"
        assert tulos["oppiaine"] == "Tietotekniikka"
        assert pitka in tulos["kuvaus"]

    def test_puuttuvat_kentat_tyhjiksi(self):
        kurssi = {"KID": 1, "KurssiNimi": "X", "OpsKuvaus": None}
        tulos = kurssimuoto.kurssi_json_promptiin(kurssi)
        assert tulos["koodi"] == ""
        assert tulos["taso"] == ""
        assert tulos["oppiaine"] == ""
        assert tulos["opintopisteet"] == ""
        assert tulos["kuvaus"] == ""


class TestSiivoaTulokset:
    """Torju hallusinoidut/väärät id:t, säilytä vain erän kurssit."""

    def test_suodattaa_vieraan_idn(self):
        raaka = [{"id": 1, "vastaukset": []}, {"id": 999, "vastaukset": []}]
        assert kurssimuoto.siivoa_tulokset(raaka, {1, 2}) == [{"id": 1, "vastaukset": []}]

    def test_normalisoi_merkkijono_idn(self):
        tulos = kurssimuoto.siivoa_tulokset([{"id": "2", "vastaukset": []}], {1, 2})
        assert tulos == [{"id": 2, "vastaukset": []}]

    def test_ohittaa_puuttuvan_tai_kelvottoman_idn(self):
        raaka = [{"vastaukset": []}, {"id": None, "vastaukset": []}, {"id": "abc"}]
        assert kurssimuoto.siivoa_tulokset(raaka, {1, 2}) == []
