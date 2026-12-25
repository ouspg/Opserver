"""Ohut LLM-kääre — palveluntarjoaja .env:n LLM_PROVIDER/LLM_API_KEY:llä, malli
tutkimuksen malliasetelmasta (TutkimusMalli: malli + ajatteluponnistus + lämpötila).

Käyttää OpenAI-yhteensopivaa chat completions -rajapintaa, joten mikä tahansa
sellaista tarjoava palvelu (OpenRouter, OpenAI, paikallinen palvelin) käy.
"""
import os
import threading
import time
import requests
from dotenv import load_dotenv
from llm import asetukset, mallitiedot
from tietokanta import malliasetelmat

load_dotenv()

_MAX_TOKENIT = 4096
# Itsesäätyvä raja: vastaus katkesi max_tokensiin → raja nousee ja pyyntö uusitaan. Katto
# (tai mallin oma, jos pienempi) rajaa jumiin jääneen mallin loputtoman vastauksen hinnan.
_TOKENIRAJAN_KERROIN = 4
_MAX_TOKENIT_KATTO = 65536
_tokenirajat: dict[str, int] = {}  # malli → nostettu raja; prosessin ajan
_AIKAKATKAISU_S = 120
_AIKAKATKAISU_RAJATON_S = 600  # pitkä vastaus ilman max_tokens-rajaa

# Suojaa globaalin tahdistus-/backoff-tilan, kun useat säikeet (rinnakkainen
# eräajo) kutsuvat kysy():tä samanaikaisesti. Vain pienet tilapäivitykset ja
# tahdistus-uni pidetään lukon sisällä; itse HTTP-pyyntö tehdään lukon
# ulkopuolella, jotta kutsut etenevät rinnakkain.
_lukko = threading.Lock()

# TCP slow start -tyylinen pyyntövälin säätö: jokainen onnistunut pyyntö
# puolittaa viiveen, 429 tuplaa sen ja pyyntö yritetään uudelleen.
_ALKUVIIVE_S = 1.0
_MAKSIMIVIIVE_S = 64.0
_MAX_YRITYKSET = 8
_viive_s = 0.0

# Ennakoiva tahdistus: vähimmäisväli peräkkäisten pyyntöjen välillä. Toisin kuin
# yllä oleva reaktiivinen backoff (joka käynnistyy vasta 429:n jälkeen), tämä
# pitää pyyntötahdin valmiiksi rajojen alapuolella eikä tuhlaa vrk-kiintiötä
# 429-törmäyksiin. ":free"-mallit noudattavat OpenRouterin 20 pyyntöä/min -rajaa
# (= 3.0 s/pyyntö); 3.5 s antaa turvamarginaalin (~17/min). Maksulliset mallit
# saavat lyhyemmän välin, koska niiden rajat ovat korkeammat.
_TAHDISTUS_FREE_S = 3.5
_TAHDISTUS_MAKSU_S = 0.5
_edellinen_pyynto = 0.0

# Viimeisimmän onnistuneen pyynnön token-käyttö + finish_reason. Mittauksia
# (esim. eräkoon viritys) varten; pipelinen logiikka ei riipu tästä.
_viimeisin_kaytto: dict = {}


def hae_oletusmalli() -> str:
    """.env:n LLM_MODEL: uuden tutkimuksen oletusmalli (ei käytetä kutsuissa)."""
    return os.environ.get("LLM_MODEL", "")


def _kasvata_viivetta() -> None:
    """429: tuplaa pyyntövälin (vähintään alkuviive, enintään katto)."""
    global _viive_s
    with _lukko:
        _viive_s = min(max(_viive_s * 2, _ALKUVIIVE_S), _MAKSIMIVIIVE_S)


def hae_viimeisin_kaytto() -> dict:
    """Palauttaa viimeisimmän onnistuneen pyynnön usage-tiedot ja finish_reasonin."""
    return dict(_viimeisin_kaytto)


def _tokeniraja(malli: str) -> int:
    return max(asetukset.lue_int("LLM_MAX_TOKENIT", _MAX_TOKENIT), _tokenirajat.get(malli, 0))


def _nosta_tokenirajaa(malli: str, kaytetty: int) -> bool:
    """Nostaa mallin rajaa katkenneen vastauksen jälkeen. False = katto on jo vastassa."""
    try:
        tiedot = mallitiedot.hae_malli_tiedot(malli) or {}
    except Exception:  # mallilista ei saatavilla → vain yleinen katto
        tiedot = {}
    mallin_katto = (tiedot.get("top_provider") or {}).get("max_completion_tokens")
    uusi = min(kaytetty * _TOKENIRAJAN_KERROIN, mallin_katto or _MAX_TOKENIT_KATTO, _MAX_TOKENIT_KATTO)
    if uusi <= kaytetty:
        return False
    with _lukko:
        _tokenirajat[malli] = max(uusi, _tokenirajat.get(malli, 0))
    return True


def _on_free_malli(malli: str) -> bool:
    """Tunnistaa OpenRouterin ilmaismallit ":free"-suffiksista."""
    return malli.strip().endswith(":free")


def _tahdistusvali(malli: str) -> float:
    """Vähimmäisväli pyyntöjen välillä mallin hintaluokan mukaan (.env ohittaa oletuksen)."""
    if _on_free_malli(malli):
        return asetukset.lue_float("LLM_TAHDISTUS_FREE_S", _TAHDISTUS_FREE_S)
    return asetukset.lue_float("LLM_TAHDISTUS_MAKSU_S", _TAHDISTUS_MAKSU_S)


def _tahdista(malli: str) -> None:
    """Nukkuu tarvittaessa niin, että edellisestä pyynnöstä on kulunut
    vähintään mallin tahdistusväli. Päivittää lähetyshetken globaaliin tilaan.

    Lukko pidetään unen ajan, jolloin rinnakkaisetkin säikeet läpäisevät portin
    yksitellen vähintään tahdistusvälin päässä toisistaan → kokonaispyyntötahti
    pysyy rajan alapuolella riippumatta rinnakkaisuusasteesta."""
    global _edellinen_pyynto
    vali = _tahdistusvali(malli)
    with _lukko:
        kulunut = time.monotonic() - _edellinen_pyynto
        if kulunut < vali:
            time.sleep(vali - kulunut)
        _edellinen_pyynto = time.monotonic()


def _tekstilohko(teksti: str, kakku: bool = False) -> dict:
    lohko = {"type": "text", "text": teksti}
    if kakku:
        lohko["cache_control"] = {"type": "ephemeral"}
    return lohko


def _rakenna_viestit(viesti: str, jarjestelma: str, vakaa_prefix: str | None) -> list[dict]:
    """Rakentaa chat-viestit. Jos vakaa_prefix annetaan, järjestelmäkehote ja viestin
    vakaa alkuosa merkitään välimuistiin (cache_control) — palveluntarjoaja joka ei
    tue välimuistia jättää merkinnän huomiotta (OpenRouter normalisoi)."""
    jarj = jarjestelma or "Olet tarkka ja analyyttinen apuri."
    if not vakaa_prefix:
        return [
            {"role": "system", "content": jarj},
            {"role": "user", "content": viesti},
        ]
    system = {"role": "system", "content": [_tekstilohko(jarj, kakku=True)]}
    if viesti.startswith(vakaa_prefix):
        loppu = viesti[len(vakaa_prefix):]
        user_sisalto = [_tekstilohko(vakaa_prefix, kakku=True)]
        if loppu:
            user_sisalto.append(_tekstilohko(loppu))
    else:
        user_sisalto = [_tekstilohko(viesti)]
    return [system, {"role": "user", "content": user_sisalto}]


def kysy(viesti: str, jarjestelma: str = "", json_muoto: bool = False,
         vakaa_prefix: str | None = None, rajaton: bool = False, *,
         asetelma: dict, vaihe: str = "apu") -> str:
    """Lähettää viestin LLM:lle ja palauttaa vastauksen tekstinä.

    asetelma: TutkimusMalli-rivi (Malli, Ajatteluponnistus, Lampotila; TID+TMID
    kirjanpitoon). NULL-asetus = mallin/tarjoajan oletus, ei lähetetä. Jos
    asetelmassa on TID, kutsu kirjataan LlmKutsu-tauluun vaiheella `vaihe`.

    json_muoto=True lisää response_format: json_object pyyntöön, jolloin
    malli pakotetaan API-tasolla palauttamaan kelvollinen JSON-objekti.

    vakaa_prefix: viestin muuttumaton alkuosa (esim. järjestelmä + kehote +
    kysymykset), joka merkitään kehotevälimuistiin. Kun useat erät jakavat saman
    etuliitteen, sitä ei laskuteta/prosessoida uudelleen tukevilla malleilla.

    rajaton=True jättää max_tokens-rajan pois (mallin oma yläraja) ja pidentää
    aikakatkaisua — harvoille kutsuille, joiden vastaus voi olla pitkä.
    """
    perus_url = os.environ.get("LLM_PROVIDER")
    api_avain = os.environ.get("LLM_API_KEY")
    malli = asetelma.get("Malli") or ""
    if not (perus_url and api_avain):
        raise EnvironmentError("LLM_PROVIDER tai LLM_API_KEY puuttuu .env-tiedostosta")
    if not malli:
        raise EnvironmentError("Malliasetelmasta puuttuu malli")
    tiedot: dict = {"alku": time.monotonic()}
    try:
        sisalto = _laheta(perus_url, api_avain, malli, viesti, jarjestelma, json_muoto,
                          vakaa_prefix, rajaton, asetelma, vaihe, tiedot)
    except Exception:
        _kirjaa(asetelma, vaihe, False, tiedot)
        raise
    _kirjaa(asetelma, vaihe, True, tiedot)
    return sisalto


def _kirjaa(asetelma: dict, vaihe: str, onnistui: bool, tiedot: dict) -> None:
    """LlmKutsu-rivi tutkimuksen kutsuille. Kirjanpidon virhe ei kaada LLM-ajoa:
    menetetty tilastorivi on pienempi haitta kuin keskeytynyt eräajo."""
    if not asetelma.get("TID"):
        return
    try:
        malliasetelmat.kirjaa_llm_kutsu(
            asetelma["TID"], asetelma.get("TMID"), asetelma["Malli"], vaihe, onnistui,
            int((time.monotonic() - tiedot["alku"]) * 1000),
            kaytto=tiedot.get("kaytto"), tarjoaja=tiedot.get("tarjoaja"))
    except Exception as e:  # ponytail: vain varoitus; kirjanpito on toissijaista
        print(f"VAROITUS: LLM-kutsun kirjaus epäonnistui: {e}")


def _laheta(perus_url: str, api_avain: str, malli: str, viesti: str, jarjestelma: str,
            json_muoto: bool, vakaa_prefix: str | None, rajaton: bool, asetelma: dict,
            vaihe: str, tiedot: dict) -> str:
    """Pyyntö uusintayrityksineen; täyttää tiedot-dictiin usage/provider-tiedot."""
    global _viive_s, _viimeisin_kaytto
    _tahdista(malli)
    for _ in range(_MAX_YRITYKSET):
        with _lukko:
            viive = _viive_s
        if viive:
            time.sleep(viive)
        runko = {
            "model": malli,
            "messages": _rakenna_viestit(viesti, jarjestelma, vakaa_prefix),
        }
        raja = None if rajaton else _tokeniraja(malli)
        if raja:
            runko["max_tokens"] = raja
        # Ajatteluponnistus ja lämpötila ovat asetelman koeasetelmamuuttujia;
        # NULL = mallin oma oletus (OpenRouterin yhtenäinen reasoning-parametri).
        if asetelma.get("Ajatteluponnistus"):
            runko["reasoning"] = {"effort": asetelma["Ajatteluponnistus"]}
        if asetelma.get("Lampotila") is not None:
            runko["temperature"] = asetelma["Lampotila"]
        if "openrouter" in perus_url:
            runko["usage"] = {"include": True}  # usage.cost kustannuskirjanpitoon
        if json_muoto:
            runko["response_format"] = {"type": "json_object"}
        if runko.keys() & {"response_format", "reasoning", "temperature"}:
            # Reititä vain tarjoajille jotka oikeasti tukevat näitä — muuten OpenRouter voi
            # valita tarjoajan joka ohittaa ne hiljaa: response_format → roskaa/tyhjää (ks. lokin
            # "OpenInference"-502:t), ponnistus/lämpötila → asetelma ei ole se, mikä kirjataan.
            runko["provider"] = {"require_parameters": True}
        vastaus = requests.post(
            f"{perus_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_avain}"},
            json=runko,
            timeout=_AIKAKATKAISU_RAJATON_S if rajaton or raja > _MAX_TOKENIT else _AIKAKATKAISU_S,
        )
        if vastaus.status_code == 429:
            _kasvata_viivetta()
            continue
        vastaus.raise_for_status()
        with _lukko:
            _viive_s = _viive_s / 2
        data = vastaus.json()
        if "error" in data:
            virhe = data["error"]
            koodi = virhe.get("code", 0)
            viesti_teksti = virhe.get("message", str(virhe))
            if koodi == 429:
                _kasvata_viivetta()
                continue
            raise RuntimeError(f"OpenRouter-virhe ({koodi}): {viesti_teksti}")
        valinnat = data.get("choices") or []
        if not valinnat:
            raise ValueError("LLM palautti tyhjän choices-listan")
        sisalto = valinnat[0]["message"]["content"]
        kaytto = dict(data.get("usage") or {})
        tiedot["kaytto"] = dict(kaytto)
        tiedot["tarjoaja"] = data.get("provider")
        finish = kaytto["finish_reason"] = valinnat[0].get("finish_reason")
        kaytto["max_tokens"] = raja
        with _lukko:
            _viimeisin_kaytto = kaytto
        if finish == "length" and raja and _nosta_tokenirajaa(malli, raja):
            _kirjaa(asetelma, vaihe, False, tiedot)  # katkennutkin kutsu maksoi
            tiedot.clear()
            tiedot["alku"] = time.monotonic()
            continue
        if sisalto is None:
            raise ValueError(f"LLM palautti tyhjän vastauksen (finish_reason: {finish})")
        return sisalto
    raise RuntimeError(f"LLM-pyyntö epäonnistui: {_MAX_YRITYKSET} yritystä (429-vastauksia)")
