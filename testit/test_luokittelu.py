"""Testit luokittelu-moduulille."""
import json
from contextlib import contextmanager
from unittest.mock import patch, MagicMock
import pytest
from luokittelu import metasuodatus, llmluokittelu



pytestmark = pytest.mark.usefixtures("oletusasetelma")

@contextmanager
def _aseta_riveittain(kohde, mallilla=True):
    """Patchaa aseta_luokitukset / tallenna_llm_luokitukset ja purkaa erän rivikohtaisiksi kutsuiksi
    rivi(tid, kid, mukana, perustelu[, malli, tiiviste=]), jotta testit voivat
    tarkastella yksittäisiä päätöksiä."""
    rivi = MagicMock()
    def pura(tid, rivit, malli="", tiiviste=None):
        for kid, mukana, perustelu in rivit:
            if mallilla:
                rivi(tid, kid, mukana, perustelu, malli, tiiviste=tiiviste)
            else:
                rivi(tid, kid, mukana, perustelu)
    def pura_llm(tid, asetelma, rivit, tiiviste=None):
        pura(tid, rivit, asetelma["Malli"], tiiviste)
    with patch(kohde, side_effect=pura_llm if kohde.endswith("tallenna_llm_luokitukset") else pura) as erat:
        rivi.erat = erat
        yield rivi


# --- metasuodatus ---

class TestMetasuodatus:
    KURSSIT = [
        {"KID": 1, "KKID": 1, "KurssiNimi": "Ohjelmointi 1", "Taso": "perus", "Oppiaine": "Tietotekniikka", "Opetusvuosi": "2025-2026"},
        {"KID": 2, "KKID": 1, "KurssiNimi": "Kvanttimekaniikka", "Taso": "aine", "Oppiaine": "Fysiikka", "Opetusvuosi": "2025-2026"},
        {"KID": 3, "KKID": 1, "KurssiNimi": "Tietoverkot", "Taso": "aine", "Oppiaine": "Tietotekniikka", "Opetusvuosi": "2025-2026"},
    ]
    TUTKIMUS = {"TID": 1, "LuokittelunNimi": "Testi", "Lukuvuosi": "2025-2026",
                "Tasorajaus": "aine", "Oppiainerajaus": "Tietotekniikka"}

    def _aja(self, tutkimus, kurssit, jo_luokitellut, korkeakoulut=(1,), kohde="uudet"):
        """Rajaus (korkeakoulut + lukuvuosi) tehdään SQL:ssä (hae_meta_ehdokkaat);
        mock palauttaa rajauksen kurssit luokituksineen, kuten LEFT JOIN."""
        luok = {l["KID"]: l for l in jo_luokitellut}
        ehdokkaat = [{**k, "Luokiteltu": k["KID"] in luok,
                      "Mukana": luok.get(k["KID"], {}).get("Mukana"),
                      "Luokitteluperuste": luok.get(k["KID"], {}).get("Luokitteluperuste")}
                     for k in kurssit] if korkeakoulut else None
        with patch("luokittelu.metasuodatus.mallit.hae_meta_ehdokkaat", return_value=ehdokkaat), \
             _aseta_riveittain("luokittelu.metasuodatus.mallit.aseta_luokitukset", mallilla=False) as mock_aseta:
            tulos = metasuodatus.aja(tutkimus, kohde=kohde)
        return tulos, mock_aseta

    def test_taso_suodatus(self):
        assert metasuodatus._taso_ok({"Taso": "aine"}, "perus,aine") is True
        assert metasuodatus._taso_ok({"Taso": "yleis"}, "perus,aine") is False
        assert metasuodatus._taso_ok({"Taso": "aine"}, None) is True

    def test_oppiaine_suodatus(self):
        assert metasuodatus._oppiaine_ok({"Oppiaine": "Tietotekniikka"}, "Tieto") is True
        assert metasuodatus._oppiaine_ok({"Oppiaine": "Fysiikka"}, "Tieto") is False
        assert metasuodatus._oppiaine_ok({"Oppiaine": "Fysiikka"}, None) is True
        assert metasuodatus._oppiaine_ok({"Oppiaine": "Fysiikka"}, "Tieto,Fysi") is True
        assert metasuodatus._oppiaine_ok({"Oppiaine": "Matematiikka"}, "Tieto,Fysi") is False

    def test_aja_kirjoittaa_kaikki_kurssit(self):
        (lapaisseet, yht), mock_aseta = self._aja(self.TUTKIMUS, self.KURSSIT, [])
        assert yht == 3
        assert lapaisseet == 1  # vain Tietoverkot läpäisee taso+oppiaine
        assert mock_aseta.call_count == 3  # kaikki 3 kirjataan
        assert mock_aseta.erat.call_count == 1  # yhdellä tietokantakierroksella
        # Tietoverkot (KID=3) → Odottaa (NULL), muut → Hylätty (False)
        mock_aseta.assert_any_call(1, 3, None, "meta: odottaa LLM-seulontaa")
        mock_aseta.assert_any_call(1, 1, False, mock_aseta.call_args_list[0].args[3])
        mock_aseta.assert_any_call(1, 2, False, mock_aseta.call_args_list[1].args[3])

    def test_aja_ilman_taso_oppiainerajausta_kaikki_odottavat(self):
        tutkimus = {"TID": 1, "Lukuvuosi": "2025-2026", "Tasorajaus": None, "Oppiainerajaus": None}
        (lapaisseet, yht), mock_aseta = self._aja(tutkimus, self.KURSSIT, [])
        assert lapaisseet == yht == 3
        assert mock_aseta.call_count == 3  # kaikki kirjataan Mukana=NULL (Odottaa)
        for call in mock_aseta.call_args_list:
            assert call.args[2] is None

    def test_aja_ohittaa_jo_luokitellut(self):
        jo_luokitellut = [{"KID": 1}, {"KID": 2}]
        (lapaisseet, yht), mock_aseta = self._aja(self.TUTKIMUS, self.KURSSIT, jo_luokitellut)
        assert yht == 1  # vain KID=3 käsitellään
        assert lapaisseet == 1
        mock_aseta.assert_called_once_with(1, 3, None, "meta: odottaa LLM-seulontaa")

    def test_aja_kohde_kaikki_ylikirjoittaa(self):
        jo_luokitellut = [{"KID": 1}, {"KID": 2}]
        (lapaisseet, yht), mock_aseta = self._aja(self.TUTKIMUS, self.KURSSIT, jo_luokitellut, kohde="kaikki")
        assert yht == 3  # kaikki 3 käsitellään olemassaolosta huolimatta
        assert mock_aseta.call_count == 3

    def test_aja_kohde_hylatyt_vain_metahylatyt(self):
        jo_luokitellut = [
            {"KID": 1, "Mukana": 0, "Luokitteluperuste": "meta: oppiaine ei täsmää"},  # meta-hylätty
            {"KID": 2, "Mukana": None, "Luokitteluperuste": "meta: odottaa LLM-seulontaa"},  # meta-läpäissyt
            {"KID": 3, "Mukana": 0, "Luokitteluperuste": "LLM: ei liity"},  # LLM-hylätty (ei kohde)
        ]
        (lapaisseet, yht), mock_aseta = self._aja(self.TUTKIMUS, self.KURSSIT, jo_luokitellut, kohde="hylatyt")
        assert yht == 1  # vain KID=1 (meta-hylätty) käsitellään uudelleen
        assert mock_aseta.call_args_list[0].args[1] == 1

    def test_aja_kohde_hyvaksytyt_vain_metalapaiseet(self):
        jo_luokitellut = [
            {"KID": 1, "Mukana": 0, "Luokitteluperuste": "meta: oppiaine ei täsmää"},
            {"KID": 2, "Mukana": None, "Luokitteluperuste": "meta: odottaa LLM-seulontaa"},
            {"KID": 3, "Mukana": 1, "Luokitteluperuste": "LLM: relevantti"},  # hyväksytty LLM (ei kohde)
        ]
        (lapaisseet, yht), mock_aseta = self._aja(self.TUTKIMUS, self.KURSSIT, jo_luokitellut, kohde="hyvaksytyt")
        assert yht == 1  # vain KID=2 (meta-läpäissyt) käsitellään uudelleen
        assert mock_aseta.call_args_list[0].args[1] == 2

    def test_kiistanalainen_ei_ole_metalapaissyt(self):
        """Kiistanalaisella Mukana on NULL kuten LLM:ää odottavalla, mutta sen uudelleen-
        suodatus poistaisi mallien päätökset."""
        kiista = {"KID": 1, "Mukana": None, "Luokitteluperuste": "LLM: relevantti"}
        assert not metasuodatus._kuuluu_kohteeseen(kiista, "hyvaksytyt")

    def test_aja_vaatii_lukuvuoden_ja_korkeakoulut(self):
        with pytest.raises(ValueError):
            self._aja({"TID": 1, "Lukuvuosi": None}, self.KURSSIT, [], korkeakoulut=(1,))
        with pytest.raises(ValueError):
            self._aja(self.TUTKIMUS, self.KURSSIT, [], korkeakoulut=())


# --- llmluokittelu ---

class TestLlmluokittelu:
    LLM_VASTAUS = '[{"id": 1, "mukana": true, "perustelu": "Relevantti"}, {"id": 2, "mukana": false, "perustelu": "Ei sovellu"}]'

    def test_erittele_json_puhdas(self):
        tulos = llmluokittelu._erittele_json(self.LLM_VASTAUS)
        assert len(tulos) == 2
        assert tulos[0]["mukana"] is True

    def test_erittele_json_ylimaaraisella_tekstilla(self):
        vastaus = f"Tässä on arviointini:\n```json\n{self.LLM_VASTAUS}\n```"
        tulos = llmluokittelu._erittele_json(vastaus)
        assert len(tulos) == 2

    def test_aja_kirjoittaa_luokitukset(self):
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opintopisteet": 5, "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
            {"KID": 2, "KurssiNimi": "B", "Koodi": "X2", "Taso": "perus",
             "Oppiaine": "FY", "Opintopisteet": 3, "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi kyberturvallisuusrelevanssi."}
        # Ensin ehdokkaat, sitten tyhjä → simuloi tietokannan tyhjenemistä passien välissä
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet",
                   side_effect=[kandidaatit, []]) as mock_hae, \
             patch("llm.kutsu.kysy", return_value=self.LLM_VASTAUS), \
             _aseta_riveittain("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset") as mock_aseta, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            mukana, hylätty, luokittelematta = llmluokittelu.aja(tutkimus)
        assert mukana == 1
        assert hylätty == 1
        assert luokittelematta == 0
        assert mock_aseta.call_count == 2
        assert mock_aseta.erat.call_count == 1  # erän päätökset yhdellä kierroksella
        # Kandidaatit haetaan tiivisteellä, jotta vanhentunut kehote ajetaan uudelleen
        tiiv = mock_hae.call_args.args[1]
        assert tiiv and len(tiiv) == 64
        # Tulokset tallennetaan samalla tiivisteellä
        for c in mock_aseta.call_args_list:
            assert c.kwargs["tiiviste"] == tiiv

    def test_aja_hakee_kuvaukset_era_kerrallaan(self):
        """Kuvaustekstit haetaan erä kerrallaan, ei koko ehdokasjoukolle kerralla:
        tuotannossa joukko oli 7 696 riviä / 51 MB OpsKuvausta ja nouto jumitti
        LLM-näytön ennen ensimmäistäkään LLM-kutsua."""
        kandidaatit = [{"KID": i, "KurssiNimi": f"K{i}", "OpsKuvaus": None} for i in range(1, 6)]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        vastaus = json.dumps([{"id": i, "mukana": False, "perustelu": "p"} for i in range(1, 6)])
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]) as mock_taydet, \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet",
                   side_effect=[kandidaatit, []]), \
             patch("luokittelu.llmluokittelu.erakoko", return_value=2), \
             patch("llm.kutsu.kysy", return_value=vastaus), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus)
        # 5 kurssia / eräkoko 2 → 3 erää, jokainen hakee vain omat rivinsä
        assert mock_taydet.call_count == 3
        assert all(len(c.args[0]) <= 2 for c in mock_taydet.call_args_list)

    def test_aja_kertoo_tilanteen_ennen_ensimmaista_llm_kutsua(self):
        """Näyttö päivittyy heti erien muodostuttua — ei vasta ensimmäisen LLM-erän
        valmistuttua, jolloin ajo näyttäisi jumittuneelta kymmeniä sekunteja."""
        kandidaatit = [{"KID": i, "KurssiNimi": f"K{i}", "OpsKuvaus": None} for i in range(1, 5)]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        kutsut = []

        def kysy(*a, **k):
            kutsut.append("llm")
            return json.dumps([])

        def cb(n, yht, erä, erat, mukana, hylätty, jaljella, tilasto):
            kutsut.append(("cb", n, yht, erä, erat, jaljella))
            return False

        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet",
                   side_effect=[kandidaatit, []]), \
             patch("luokittelu.llmluokittelu.erakoko", return_value=2), \
             patch("llm.kutsu.kysy", side_effect=kysy), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus, cb)
        # ensimmäinen tapahtuma on näytön päivitys, ei LLM-kutsu
        assert kutsut[0] == ("cb", 0, 4, 0, 2, 4)

    def test_aja_tyhja_kehote_hyvaksyy_meta_ilman_llm(self):
        """Tyhjä valintakehote → kaikki meta-läpäisseet mukaan ilman LLM-kutsuja."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "OpsKuvaus": None},
            {"KID": 2, "KurssiNimi": "B", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "   "}  # tyhjä/whitespace
        kutsut = []
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", return_value=kandidaatit), \
             patch("llm.kutsu.kysy") as mock_kysy, \
             _aseta_riveittain("luokittelu.llmluokittelu.mallit.aseta_luokitukset") as mock_aseta, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            mukana, hylätty, luokittelematta = llmluokittelu.aja(tutkimus, lambda *a: kutsut.append(a))
        assert (mukana, hylätty, luokittelematta) == (2, 0, 0)
        assert mock_kysy.call_count == 0                  # ei LLM-kutsuja
        assert mock_aseta.call_count == 2
        assert all(c.args[2] is True for c in mock_aseta.call_args_list)  # kaikki mukaan
        assert len(kutsut[0]) == 8                       # sama rajapinta kuin LLM-ajossa (CLIUI)

    def test_aja_viallinen_era_ei_kaada_ajoa(self):
        """Katkennut/viallinen LLM-JSON ohitetaan: kurssi jää luokittelematta, ajo ei kaadu."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", return_value=kandidaatit), \
             patch("llm.kutsu.kysy", return_value="ei kelvollista jsonia"), \
             _aseta_riveittain("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset") as mock_aseta, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            mukana, hylätty, luokittelematta = llmluokittelu.aja(tutkimus)
        assert (mukana, hylätty) == (0, 0)
        assert luokittelematta == 1  # ainoa kurssi jäi ilman päätöstä
        assert mock_aseta.call_count == 0

    def test_aja_tiiviste_muuttuu_kehotteesta(self):
        from llm import tiiviste
        t1 = llmluokittelu.tiiviste.luokittelu("kehote A", "system")
        t2 = llmluokittelu.tiiviste.luokittelu("kehote B", "system")
        assert t1 != t2 == tiiviste.luokittelu("kehote B", "system")

    def test_aja_edistyminen_saa_juoksevat_mukana_ja_hylatty(self):
        """Edistymis-callback saa kumulatiiviset mukaan/hylätty-määrät, jotta
        operaattori näkee ajon aikana jakautuman (esim. kaikki samaan koriin)."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
            {"KID": 2, "KurssiNimi": "B", "Koodi": "X2", "Taso": "perus",
             "Oppiaine": "FY", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        kutsut = []
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet",
                   side_effect=[kandidaatit, []]), \
             patch("llm.kutsu.kysy", return_value=self.LLM_VASTAUS), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: kutsut.append(a))
        # (käsitelty, yhteensä, valmiit, erät, mukana, hylätty, epäonnistunut)
        viimeinen = kutsut[-1]
        assert viimeinen[4] == 1   # mukaan (id 1)
        assert viimeinen[5] == 1   # hylätty (id 2)
        assert viimeinen[6] == 0   # epäonnistunut (kaikki saivat päätöksen)

    def test_aja_edistyminen_laskee_epaonnistuneet_kurssit(self):
        """Viallisen erän kurssit raportoidaan callbackissa epäonnistuneina,
        jotta operaattorin ei tarvitse laskea käsitelty − mukaan − hylätty."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        kutsut = []
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", return_value=kandidaatit), \
             patch("llm.kutsu.kysy", return_value="ei kelvollista jsonia"), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: kutsut.append(a))
        viimeinen = kutsut[-1]
        assert (viimeinen[4], viimeinen[5], viimeinen[6]) == (0, 0, 1)  # mukaan, hylätty, epäonnistunut

    def test_aja_tilasto_erottaa_menetetyn_eran(self):
        """Kokonaan katkennut LLM-JSON kirjataan tilastoon menetettynä eränä,
        ei yksittäisinä ilman-vastausta-kursseina (ohjaa oikeaan korjaukseen)."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        kutsut = []
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", return_value=kandidaatit), \
             patch("llm.kutsu.kysy", return_value="ei kelvollista jsonia"), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: kutsut.append(a))
        tilasto = kutsut[-1][7]
        assert tilasto == {"menetetyt_erat": 1, "menetetyt_kurssit": 1, "ilman_vastausta": 0}

    def test_aja_tilasto_laskee_ilman_vastausta_kurssit(self):
        """Kelvollinen erä, josta LLM jätti kurssin pois → ilman_vastausta, ei
        menetetty erä. (Vastaus kattaa vain id 1:n; id 2 jää ilman päätöstä.)"""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
            {"KID": 2, "KurssiNimi": "B", "Koodi": "X2", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        vain_id1 = '[{"id": 1, "mukana": true, "perustelu": "ok"}]'
        kutsut = []
        # koko=2 → yksi erä; toinen passi saa tyhjän hausta → silmukka päättyy
        with patch("luokittelu.llmluokittelu.erakoko", return_value=2), \
             patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", side_effect=[kandidaatit, []]), \
             patch("llm.kutsu.kysy", return_value=vain_id1), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: kutsut.append(a))
        tilasto = kutsut[-1][7]
        assert tilasto == {"menetetyt_erat": 0, "menetetyt_kurssit": 0, "ilman_vastausta": 1}

    def test_aja_siivoaa_mallin_idt(self):
        """Merkkijono-id normalisoidaan, hallusinoitu id (ei erässä) hylätään."""
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        vastaus = '[{"id": "1", "mukana": true, "perustelu": "ok"}, {"id": 999, "mukana": true}]'
        kutsut = []
        with patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", side_effect=[kandidaatit, []]), \
             patch("llm.kutsu.kysy", return_value=vastaus), \
             _aseta_riveittain("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset") as mock_aseta, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            mukana, _, _ = llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: kutsut.append(a))
        assert mukana == 1
        assert [c.args[1] for c in mock_aseta.call_args_list] == [1]
        assert kutsut[-1][7]["ilman_vastausta"] == 0

    def test_aja_keskeytys_lopettaa_ja_sailyttaa_tehdyt(self, monkeypatch):
        """Callbackin truthy-paluu keskeyttää ajon: loppuja eriä ei enää
        käsitellä, mutta ensimmäisen erän luokitukset on jo tallennettu."""
        monkeypatch.setenv("LLM_RINNAKKAISUUS", "1")   # deterministinen: yksi erä kerrallaan
        kandidaatit = [
            {"KID": i, "KurssiNimi": "A", "Koodi": f"X{i}", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None}
            for i in (1, 2, 3)
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        yksi = '[{"id": 1, "mukana": true, "perustelu": "ok"}]'
        with patch("luokittelu.llmluokittelu.erakoko", return_value=1), \
             patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", return_value=kandidaatit), \
             patch("llm.kutsu.kysy", return_value=yksi), \
             _aseta_riveittain("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset") as mock_aseta, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            # Callback pyytää heti keskeytystä (palauttaa True ensimmäisellä kutsulla)
            mukana, hylätty, _ = llmluokittelu.aja(tutkimus, edistyminen_cb=lambda *a: True)
        assert mock_aseta.call_count == 1   # vain ensimmäinen erä ehti tallentua

    def test_rinnakkaisuus_oletus_ja_ymparisto(self, monkeypatch):
        monkeypatch.delenv("LLM_RINNAKKAISUUS", raising=False)
        assert llmluokittelu.rinnakkaisuus() == 5            # oletus
        monkeypatch.setenv("LLM_RINNAKKAISUUS", "9")
        assert llmluokittelu.rinnakkaisuus() == 9            # ympäristö ohittaa
        monkeypatch.setenv("LLM_RINNAKKAISUUS", "0")
        assert llmluokittelu.rinnakkaisuus() == 1            # vähintään 1

    def test_aja_kayttaa_konfiguroitua_rinnakkaisuutta(self, monkeypatch):
        """Eräajo käynnistetään säikein, joiden määrä tulee LLM_RINNAKKAISUUS-asetuksesta."""
        monkeypatch.setenv("LLM_RINNAKKAISUUS", "7")
        kandidaatit = [
            {"KID": 1, "KurssiNimi": "A", "Koodi": "X1", "Taso": "aine",
             "Oppiaine": "IT", "Opetusvuosi": "2025-2026", "OpsKuvaus": None},
        ]
        tutkimus = {"TID": 1, "Luokittelukehote": "Arvioi."}
        nahdyt = {}
        oikea = llmluokittelu.ThreadPoolExecutor

        def vakooja(*a, max_workers=None, **k):
            nahdyt["max_workers"] = max_workers
            return oikea(*a, max_workers=max_workers, **k)

        with patch("luokittelu.llmluokittelu.ThreadPoolExecutor", side_effect=vakooja), \
             patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla",
                   side_effect=lambda kidit: [k for k in kandidaatit if k["KID"] in kidit]), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", side_effect=[kandidaatit, []]), \
             patch("llm.kutsu.kysy", return_value=self.LLM_VASTAUS), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset"), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            llmluokittelu.aja(tutkimus)
        assert nahdyt["max_workers"] == 7

    def test_paatokseton_vastaus_ei_ole_hylkays(self):
        """Väärin kirjoitettu avain tai merkkijono ei saa tallentua päätökseksi."""
        kurssit = [{"KID": i, "KurssiNimi": "A", "OpsKuvaus": None} for i in (1, 2, 3)]
        vastaus = '[{"id": 1, "mukina": true}, {"id": 2, "mukana": "false"}, {"id": 3, "mukana": false}]'
        with patch("luokittelu.llmluokittelu.mallit.vaadi_asetelmat", return_value=[{"TMID": 1, "Malli": "a"}]), \
             patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla", return_value=kurssit), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet",
                   side_effect=[kurssit, kurssit[:2], kurssit[:2]]), \
             patch("llm.kutsu.kysy", side_effect=[vastaus, vastaus]), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset") as tallenna, \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            tulos = llmluokittelu.aja({"TID": 1, "Luokittelukehote": "Arvioi."})
        assert tallenna.call_args_list[0].args[2] == [(3, False, "")]
        assert tulos == (0, 1, 2)   # kaksi jää luokittelematta

    def _aja_kahdella(self, **kw):
        asetelmat = [{"TMID": 1, "Malli": "a", "Nimi": "a"}, {"TMID": 2, "Malli": "b", "Nimi": "b"}]
        kandidaatit = [{"KID": i, "KurssiNimi": "A", "OpsKuvaus": None} for i in (1, 2)]
        haut, tallennukset, vaihdot = [], [], []

        def hae(tid, tiiv, tmid):
            haut.append(tmid)
            return kandidaatit if haut.count(tmid) == 1 else []

        with patch("luokittelu.llmluokittelu.mallit.vaadi_asetelmat", return_value=asetelmat), \
             patch("luokittelu.llmluokittelu.mallit.hae_kurssit_idlla", return_value=kandidaatit), \
             patch("luokittelu.llmluokittelu.mallit.hae_luokittelemattomat_kevyet", side_effect=hae), \
             patch("llm.kutsu.kysy", return_value=self.LLM_VASTAUS), \
             patch("luokittelu.llmluokittelu.mallit.tallenna_llm_luokitukset",
                   side_effect=lambda tid, a, rivit, tiiviste: tallennukset.append((a["TMID"], len(rivit)))), \
             patch("luokittelu.llmluokittelu._lue_jarjestelmakehote", return_value="system"):
            tulos = llmluokittelu.aja({"TID": 1, "Luokittelukehote": "Arvioi."},
                                      asetelma_cb=lambda a, nro, lkm: vaihdot.append((a["Nimi"], nro, lkm)), **kw)
        return tulos, tallennukset, vaihdot

    def test_aja_kaikilla_asetelmilla(self):
        tulos, tallennukset, vaihdot = self._aja_kahdella()
        assert tallennukset == [(1, 2), (2, 2)]
        assert vaihdot == [("a", 1, 2), ("b", 2, 2)]
        assert tulos == (2, 2, 0)   # päätösten summa: kumpikin 1 mukaan + 1 hylätty

    def test_keskeytys_ei_aloita_seuraavaa_asetelmaa(self):
        _, tallennukset, vaihdot = self._aja_kahdella(edistyminen_cb=lambda *a: True)
        assert [t[0] for t in tallennukset] == [1] and len(vaihdot) == 1

    def test_laske_tyo_summaa_asetelmat(self):
        asetelmat = [{"TMID": 1}, {"TMID": 2}]
        with patch("luokittelu.llmluokittelu.mallit.vaadi_asetelmat", return_value=asetelmat), \
             patch("luokittelu.llmluokittelu.mallit.laske_luokittelutyo",
                   side_effect=lambda tid, tiiv, tmid: {1: (3, 0), 2: (3, 40), None: (7, 0)}[tmid]):
            assert llmluokittelu.laske_tyo({"TID": 1, "Luokittelukehote": "k"}, "t") == (6, 40)
            assert llmluokittelu.laske_tyo({"TID": 1, "Luokittelukehote": " "}, "t") == (7, 0)
