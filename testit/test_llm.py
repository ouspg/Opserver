"""Testit llm-kääreelle."""
import os
from unittest.mock import patch, MagicMock
import pytest
from llm import kutsu


_ENV = {
    "LLM_PROVIDER": "https://openrouter.ai/api/v1",
    "LLM_API_KEY": "testiavain",
    "LLM_MODEL": "testimalli",
}


def _kysy(*args, asetelma=None, **kwargs):
    """kysy() ympäristön LLM_MODEL-mallin asetelmalla (testit vaihtavat mallia envillä)."""
    return kutsu.kysy(*args, asetelma=asetelma or {"Malli": os.environ["LLM_MODEL"]}, **kwargs)


class TestKysy:
    @pytest.fixture(autouse=True)
    def uni(self):
        """Nollaa viive- ja tahdistustila ja korvaa time.sleep mockilla joka testissä."""
        kutsu._viive_s = kutsu._ALKUVIIVE_S
        kutsu._edellinen_pyynto = 0.0
        kutsu._tokenirajat.clear()
        with patch("llm.kutsu.time.sleep") as mock_uni:
            yield mock_uni

    def _mock_vastaus(self, teksti):
        vastaus = MagicMock()
        vastaus.status_code = 200
        vastaus.json.return_value = {"choices": [{"message": {"content": teksti}}]}
        return vastaus

    def _mock_429(self):
        vastaus = MagicMock()
        vastaus.status_code = 429
        return vastaus

    def test_kysy_lahettaa_openai_muotoisen_pyynnon(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("vastausteksti")) as mock_post:
            tulos = _kysy("kysymys", jarjestelma="ohje")
        assert tulos == "vastausteksti"
        args, kwargs = mock_post.call_args
        assert args[0] == "https://openrouter.ai/api/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer testiavain"
        assert kwargs["json"]["model"] == "testimalli"
        assert kwargs["json"]["messages"] == [
            {"role": "system", "content": "ohje"},
            {"role": "user", "content": "kysymys"},
        ]

    def test_rajaton_jattaa_max_tokens_pois_ja_pidentaa_aikakatkaisua(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys")
            _kysy("kysymys", rajaton=True)
        oletus, rajaton = mock_post.call_args_list
        assert "max_tokens" in oletus.kwargs["json"]
        assert "max_tokens" not in rajaton.kwargs["json"]
        assert rajaton.kwargs["timeout"] > oletus.kwargs["timeout"]

    def _aja_katkeavilla(self, vastaukset, mallin_katto=None, kutsuja=1, **kw):
        """vastaukset: (teksti, finish_reason) → (kysy-tulokset, lähetetyt max_tokens-arvot)."""
        mockit = []
        for teksti, syy in vastaukset:
            v = self._mock_vastaus(teksti)
            v.json.return_value["choices"][0]["finish_reason"] = syy
            v.json.return_value["usage"] = {"completion_tokens": 7, "cost": 0.01}
            mockit.append(v)
        with patch.dict(os.environ, {**_ENV, "LLM_MAX_TOKENIT": "4096"}), \
             patch("llm.kutsu.mallitiedot.hae_malli_tiedot",
                   return_value={"top_provider": {"max_completion_tokens": mallin_katto}}), \
             patch("llm.kutsu.requests.post", side_effect=mockit) as mock_post:
            tulokset = [_kysy("kysymys", **kw) for _ in range(kutsuja)]
        return tulokset, [k.kwargs["json"].get("max_tokens") for k in mock_post.call_args_list]

    def test_katkennut_vastaus_nostaa_tokenirajaa_ja_raja_muistetaan(self):
        """Ajatteleva malli voi katketa myös ilman sisältöä (None)."""
        tulokset, rajat = self._aja_katkeavilla(
            [("[{", "length"), (None, "length"), ("ok", "stop"), ("ok2", "stop")], kutsuja=2)
        assert tulokset == ["ok", "ok2"]
        assert rajat == [4096, 16384, 65536, 65536]
        assert kutsu.hae_viimeisin_kaytto()["max_tokens"] == 65536

    def test_tokeniraja_ei_ylita_mallin_kattoa(self):
        tulokset, rajat = self._aja_katkeavilla([("a", "length"), ("b", "length")], mallin_katto=8192)
        assert tulokset == ["b"]   # katto vastassa → katkennut vastaus kutsujalle kuten ennen
        assert rajat == [4096, 8192]

    def test_rajaton_ei_yrita_uudelleen_katkenneena(self):
        assert self._aja_katkeavilla([("a", "length")], rajaton=True) == (["a"], [None])

    def test_katkennut_kutsu_kirjataan_kustannuksineen(self):
        with patch("llm.kutsu.malliasetelmat.kirjaa_llm_kutsu") as kirjaa:
            self._aja_katkeavilla([("a", "length"), ("ok", "stop")],
                                  asetelma={"Malli": "m", "TID": 1, "TMID": 2})
        assert [k.args[4] for k in kirjaa.call_args_list] == [False, True]
        assert [k.kwargs["kaytto"]["cost"] for k in kirjaa.call_args_list] == [0.01, 0.01]

    def test_kysy_kayttaa_oletusjarjestelmakehotetta(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys")
        jarjestelma = mock_post.call_args.kwargs["json"]["messages"][0]
        assert jarjestelma["role"] == "system"
        assert jarjestelma["content"]  # ei tyhjä

    def test_vakaa_prefix_merkitsee_valimuistin(self):
        prefix = "Kehote ja kysymykset\n\nArvioi seuraavat kurssit:\n"
        viesti = prefix + '[{"id": 1}]'
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy(viesti, jarjestelma="ohje", vakaa_prefix=prefix)
        viestit = mock_post.call_args.kwargs["json"]["messages"]
        # Järjestelmäkehote kakutettuna
        assert viestit[0]["content"][0]["cache_control"] == {"type": "ephemeral"}
        assert viestit[0]["content"][0]["text"] == "ohje"
        # Käyttäjäviesti jaettu: vakaa etuliite (kakku) + muuttuva loppu (ei kakkua)
        user = viestit[1]["content"]
        assert user[0]["text"] == prefix
        assert user[0]["cache_control"] == {"type": "ephemeral"}
        assert user[1]["text"] == '[{"id": 1}]'
        assert "cache_control" not in user[1]

    def test_ilman_vakaa_prefix_kayttaa_merkkijonosisaltoa(self):
        # Taaksepäin yhteensopiva: ei välimuistimerkintöjä, sisältö pelkkä merkkijono
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys", jarjestelma="ohje")
        viestit = mock_post.call_args.kwargs["json"]["messages"]
        assert viestit[0]["content"] == "ohje"
        assert viestit[1]["content"] == "kysymys"

    def test_kysy_vaatii_konfiguraation(self):
        tyhja = {avain: "" for avain in _ENV}
        with patch.dict(os.environ, tyhja), pytest.raises(EnvironmentError):
            _kysy("kysymys")

    # --- slow start -viivesäätö ---

    def test_onnistuminen_puolittaa_viiveen(self, uni):
        kutsu._viive_s = 4.0
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            _kysy("kysymys")
        uni.assert_called_once_with(4.0)
        assert kutsu._viive_s == 2.0

    def test_429_tuplaa_viiveen_ja_yrittaa_uudelleen(self, uni):
        kutsu._viive_s = 1.0
        vastaukset = [self._mock_429(), self._mock_429(), self._mock_vastaus("ok")]
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", side_effect=vastaukset) as mock_post:
            tulos = _kysy("kysymys")
        assert tulos == "ok"
        assert mock_post.call_count == 3
        # viive: 1.0 -> 2.0 -> 4.0 (kaksi 429:ää), onnistuminen puolittaa -> 2.0
        assert [k.args[0] for k in uni.call_args_list] == [1.0, 2.0, 4.0]
        assert kutsu._viive_s == 2.0

    def test_429_kasvattaa_viiveen_nollasta_alkuviiveeseen(self, uni):
        kutsu._viive_s = 0.0
        vastaukset = [self._mock_429(), self._mock_vastaus("ok")]
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", side_effect=vastaukset):
            _kysy("kysymys")
        assert kutsu._viive_s == kutsu._ALKUVIIVE_S / 2

    def test_viive_ei_ylita_maksimia(self, uni):
        kutsu._viive_s = kutsu._MAKSIMIVIIVE_S
        vastaukset = [self._mock_429(), self._mock_vastaus("ok")]
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", side_effect=vastaukset):
            _kysy("kysymys")
        assert kutsu._viive_s == kutsu._MAKSIMIVIIVE_S / 2

    def test_liian_monta_429_nostaa_virheen(self, uni):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_429()) as mock_post:
            with pytest.raises(RuntimeError):
                _kysy("kysymys")
        assert mock_post.call_count == kutsu._MAX_YRITYKSET

    def test_kysy_rinnakkaisilla_saikeilla_ei_lukkiudu(self, uni):
        """Rinnakkaiset kutsut jakavat tahdistus-/backoff-tilan säieturvallisesti
        (lukko): kaikki palaavat eikä synny lukkiumaa."""
        import threading
        tulokset, virheet = [], []

        def aja():
            try:
                tulokset.append(_kysy("kysymys"))
            except Exception as e:  # pragma: no cover
                virheet.append(e)

        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            saikeet = [threading.Thread(target=aja) for _ in range(8)]
            for s in saikeet:
                s.start()
            for s in saikeet:
                s.join(timeout=5)
        assert not any(s.is_alive() for s in saikeet)   # ei lukkiumaa
        assert not virheet
        assert tulokset == ["ok"] * 8

    # --- ennakoiva tahdistus (per kutsu, ennen retry-silmukkaa) ---

    def test_free_malli_tahdistaa_hitaasti(self, uni):
        """:free-malli odottaa free-välin verran ennen pyyntöä (OpenRouter 20/min)."""
        kutsu._viive_s = 0.0  # eristä reaktiivinen backoff pois
        kutsu._edellinen_pyynto = 100.0
        env = {**_ENV, "LLM_MODEL": "openai/gpt-oss-120b:free"}
        with patch.dict(os.environ, env), \
             patch("llm.kutsu.time.monotonic", return_value=101.0), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            _kysy("kysymys")
        # kulunut 1.0 s, free-väli 3.5 s → nukutaan loppuosa 2.5 s
        uni.assert_called_once_with(kutsu._TAHDISTUS_FREE_S - 1.0)

    def test_maksullinen_malli_tahdistaa_nopeammin(self, uni):
        """Ei-free-malli käyttää lyhyempää väliä → vähän suurempi nopeus."""
        kutsu._viive_s = 0.0
        kutsu._edellinen_pyynto = 100.0
        env = {**_ENV, "LLM_MODEL": "openai/gpt-4o"}
        with patch.dict(os.environ, env), \
             patch("llm.kutsu.time.monotonic", return_value=100.0), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            _kysy("kysymys")
        uni.assert_called_once_with(kutsu._TAHDISTUS_MAKSU_S)

    def test_tahdistus_ohitetaan_jos_aikaa_kulunut(self, uni):
        """Jos edellisestä pyynnöstä on jo kulunut väliä enemmän, ei nukuta."""
        kutsu._viive_s = 0.0
        kutsu._edellinen_pyynto = 100.0
        env = {**_ENV, "LLM_MODEL": "openai/gpt-oss-120b:free"}
        with patch.dict(os.environ, env), \
             patch("llm.kutsu.time.monotonic", return_value=200.0), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            _kysy("kysymys")
        uni.assert_not_called()

    def test_free_vali_on_suurempi_kuin_maksullinen(self):
        """Free-tahdistus on aina hitaampi kuin maksullisen."""
        assert kutsu._TAHDISTUS_FREE_S > kutsu._TAHDISTUS_MAKSU_S
        # free-väli pysyy OpenRouterin 20 pyyntöä/min (= 3.0 s) rajan turvallisella puolella
        assert kutsu._TAHDISTUS_FREE_S >= 3.0

    def test_on_free_malli_tunnistaa_suffiksin(self):
        assert kutsu._on_free_malli("openai/gpt-oss-120b:free") is True
        assert kutsu._on_free_malli("openai/gpt-4o") is False
        assert kutsu._on_free_malli("") is False

    # --- token-käytön talteenotto (testieriä varten) ---

    def test_kysy_tallentaa_viimeisimman_kayton(self):
        vastaus = MagicMock()
        vastaus.status_code = 200
        vastaus.json.return_value = {
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        }
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=vastaus):
            _kysy("kysymys")
        kaytto = kutsu.hae_viimeisin_kaytto()
        assert kaytto["prompt_tokens"] == 100
        assert kaytto["completion_tokens"] == 50
        assert kaytto["finish_reason"] == "stop"

    def test_viimeisin_kaytto_puuttuva_usage_ei_kaada(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")):
            _kysy("kysymys")
        kaytto = kutsu.hae_viimeisin_kaytto()
        assert kaytto["finish_reason"] is None
        assert "completion_tokens" not in kaytto

    # --- asetelma: ponnistus, lämpötila, kirjanpito ---

    def test_ajattelutaso_lahetetaan_asetelmasta(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys", asetelma={"Malli": "m", "Ajatteluponnistus": "low"})
        assert mock_post.call_args.kwargs["json"]["reasoning"] == {"effort": "low"}
        assert mock_post.call_args.kwargs["json"]["model"] == "m"

    def test_oletusasetukset_jatetaan_lahettamatta(self):
        """NULL-ponnistus/-lämpötila = mallin oletus; .env:n vanha LLM_REASONING_EFFORT ei vaikuta."""
        with patch.dict(os.environ, {**_ENV, "LLM_REASONING_EFFORT": "low"}), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys", asetelma={"Malli": "m", "Ajatteluponnistus": None, "Lampotila": None})
        assert "reasoning" not in mock_post.call_args.kwargs["json"]
        assert "temperature" not in mock_post.call_args.kwargs["json"]

    def test_lampotila_lahetetaan_myos_nollana(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys", asetelma={"Malli": "m", "Lampotila": 0.0})
        assert mock_post.call_args.kwargs["json"]["temperature"] == 0.0

    def test_asetelman_asetukset_vain_niita_tukevalle_tarjoajalle(self):
        """Muuten tarjoaja voisi ohittaa asetuksen hiljaa ja vertailu kirjaisi väärän asetelman."""
        for lisa, vaaditaan in (({}, False), ({"Ajatteluponnistus": "low"}, True), ({"Lampotila": 0.0}, True)):
            with patch.dict(os.environ, _ENV), \
                 patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
                _kysy("kysymys", asetelma={"Malli": "m", **lisa})
            assert (mock_post.call_args.kwargs["json"].get("provider") == {"require_parameters": True}) is vaaditaan

    def test_openrouter_pyytaa_kustannustiedot(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys")
        assert mock_post.call_args.kwargs["json"]["usage"] == {"include": True}

    def test_muu_tarjoaja_ei_saa_openrouter_parametria(self):
        with patch.dict(os.environ, {**_ENV, "LLM_PROVIDER": "https://api.openai.com/v1"}), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")) as mock_post:
            _kysy("kysymys")
        assert "usage" not in mock_post.call_args.kwargs["json"]

    def test_tyhja_malli_nostaa_virheen(self):
        with patch.dict(os.environ, _ENV), pytest.raises(EnvironmentError):
            _kysy("kysymys", asetelma={"Malli": ""})

    def test_kutsu_kirjataan_tutkimuksen_asetelmalle(self):
        vastaus = self._mock_vastaus("ok")
        vastaus.json.return_value["usage"] = {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.01}
        vastaus.json.return_value["provider"] = "Groq"
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=vastaus), \
             patch("llm.kutsu.malliasetelmat.kirjaa_llm_kutsu") as kirjaa:
            _kysy("kysymys", asetelma={"TID": 3, "TMID": 7, "Malli": "m"}, vaihe="luokittelu")
        kirjaa.assert_called_once()
        a, k = kirjaa.call_args
        assert a[:5] == (3, 7, "m", "luokittelu", True)
        assert k["kaytto"]["cost"] == 0.01 and k["tarjoaja"] == "Groq"

    def test_epaonnistunut_kutsu_kirjataan_ja_virhe_nousee(self):
        virheellinen = MagicMock(status_code=500)
        virheellinen.raise_for_status.side_effect = RuntimeError("500")
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=virheellinen), \
             patch("llm.kutsu.malliasetelmat.kirjaa_llm_kutsu") as kirjaa, \
             pytest.raises(RuntimeError):
            _kysy("kysymys", asetelma={"TID": 3, "TMID": 7, "Malli": "m"}, vaihe="arviointi")
        assert kirjaa.call_args.args[4] is False

    def test_ilman_tutkimusta_ei_kirjata(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")), \
             patch("llm.kutsu.malliasetelmat.kirjaa_llm_kutsu") as kirjaa:
            _kysy("kysymys")
        kirjaa.assert_not_called()

    def test_kirjauksen_virhe_ei_kaada_kutsua(self):
        with patch.dict(os.environ, _ENV), \
             patch("llm.kutsu.requests.post", return_value=self._mock_vastaus("ok")), \
             patch("llm.kutsu.malliasetelmat.kirjaa_llm_kutsu", side_effect=OSError("kanta alhaalla")):
            assert _kysy("kysymys", asetelma={"TID": 1, "TMID": 1, "Malli": "m"}) == "ok"
