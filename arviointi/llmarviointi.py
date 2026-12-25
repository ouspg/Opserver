"""LLM-arviointi: lähettää mukaan otetut kurssit LLM:lle kysymysvastauksiin."""
import json
import time
from tietokanta import mallit
from llm import kutsu, tiiviste, kehotteet, kurssimuoto, asetukset, erakutsu
from arviointi.luokat import kanoninen_luokka

_OLETUS_ERAKOKO = 5  # kursseja per LLM-kutsu; .env:n ARVIOINTI_ERAKOKO ohittaa


def erakoko() -> int:
    """Kursseja per LLM-kutsu (.env: ARVIOINTI_ERAKOKO)."""
    return asetukset.lue_int("ARVIOINTI_ERAKOKO", _OLETUS_ERAKOKO)


def _kirjaa(viesti: str) -> None:
    """Lisää aikaleimattu rivi loki.log:iin (eräkohtaiset virheet/varoitukset)."""
    with open("loki.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [arviointi] {viesti}\n")


def _luokittele_virhe(e: Exception) -> str:
    """Eräkohtainen virhe → tilastoluokka (max_tokens / virhe_502 / tyhja / muoto).

    max_tokens tunnistetaan viimeisimmän kutsun finish_reasonista ('length') —
    vastaus tuli, mutta katkesi token-kattoon → JSON jää vajaaksi. Tarkistetaan
    vasta muut luokat suljettua, jolloin finish_reason on tuoreesta pyynnöstä."""
    teksti = str(e)
    if "tyhjän vastauksen" in teksti or "tyhjän choices" in teksti:
        return "tyhja"
    if "502" in teksti or isinstance(e, RuntimeError):
        return "virhe_502"
    if kutsu.hae_viimeisin_kaytto().get("finish_reason") == "length":
        return "max_tokens"
    return "muoto"


def _lue_jarjestelmakehote() -> str:
    return kehotteet.lue("arviointijarjestelma.txt")


def _erittele_json(teksti: str) -> list[dict]:
    """Jäsentää JSON-objektin ja palauttaa tuloslistan siitä."""
    teksti = teksti.strip()
    alku = teksti.find("{")
    if alku != -1:
        loppu = teksti.rfind("}")
        if loppu != -1:
            # strict=False sallii raa'at ohjausmerkit (\n, \t) merkkijonoissa —
            # malli laittaa niitä perusteluihin, ei syytä hylätä muuten kelvollista JSONia.
            data = json.loads(teksti[alku:loppu + 1], strict=False)
            for arvo in data.values():
                if isinstance(arvo, list):
                    return arvo
            raise ValueError(f"Vastaus ei sisällä lista-kenttää: {teksti[:200]}")
    raise ValueError(f"Ei JSON-objektia vastauksessa: {teksti[:200]}")


def _rakenna_kysymysteksti(kysymykset: list[dict]) -> str:
    rivit = ["Vastaa jokaiselle kurssille seuraaviin kysymyksiin:"]
    for i, k in enumerate(kysymykset, 1):
        luokittelu = k.get("Luokittelu") or "vapaa_teksti"
        maarittely = k.get("LuokitteluMaarittely") or {}
        rivit.append(f"{i}. {k['Kysymys']}")
        if luokittelu == "luokittelu":
            luokat = maarittely.get("luokat", [])
            nimet = ", ".join(f'"{l["nimi"]}"' for l in luokat)
            rivit.append(f'   Valitse yksi luokka: {nimet}')
            for l in luokat:
                rivit.append(f'   - {l["nimi"]}: {l["kuvaus"]}')
            rivit.append('   Palauta objekti: {"luokka": "<valittu>", "perustelu": "<selitys>"}')
        elif luokittelu == "asteikko":
            minimi = maarittely.get("minimi", 1)
            maksimi = maarittely.get("maksimi", 5)
            pisteet = maarittely.get("pisteet", [])
            rivit.append(f'   Anna kokonaislukupisteet väliltä {minimi}–{maksimi}:')
            for p in pisteet:
                rivit.append(f'   - {p["arvo"]}/{maksimi}: {p["kuvaus"]}')
            rivit.append(f'   Palauta objekti: {{"pisteet": <{minimi}-{maksimi}>, "perustelu": "<selitys>"}}')
        elif luokittelu == "lista":
            maks = maarittely.get("max_kohdat")
            raja = f" (enintään {maks} kohtaa)" if maks else ""
            rivit.append(f'   Luettele asiat erillisinä kohtina{raja}.')
            rivit.append('   Palauta objekti: {"kohdat": ["<kohta1>", "<kohta2>", …], "perustelu": "<selitys>"}')
    return "\n".join(rivit)


def pura_vastaus(kysymys: dict, raw) -> tuple:
    """Purkaa LLM:n raakavastauksen → (vastaus, pisteet, luokka, lista) kysymystyypin mukaan."""
    luokittelu = kysymys.get("Luokittelu") or "vapaa_teksti"
    pisteet = luokka = lista = None
    # Malli palauttaa rakenteisen vastauksen joskus sisäkkäisenä objektina, joskus
    # JSON-merkkijonona ("{\"luokka\": ...}"). Jälkimmäinen putosi ennen str()-haaraan,
    # jolloin koko JSON tallentui Vastaus-kenttään ja luokka/pisteet/lista jäivät
    # tyhjiksi (tuotannossa 1218/1644 vastausta). Vapaa teksti jätetään rauhaan.
    if luokittelu != "vapaa_teksti" and isinstance(raw, str) and raw.lstrip().startswith("{"):
        try:
            # raw_decode: lukee ensimmäisen objektin ja jättää perässä olevan
            # roskan huomiotta (tuotannossa '},' → json.loads: "Extra data").
            raw = json.JSONDecoder(strict=False).raw_decode(raw.lstrip())[0]
        except json.JSONDecodeError:
            pass  # katkennut/viallinen → säilyy tekstinä, kuten ennenkin
    if luokittelu == "luokittelu" and isinstance(raw, dict):
        vastaus = raw.get("perustelu", "")
        luokka = kanoninen_luokka(kysymys, raw.get("luokka", ""))
    elif luokittelu == "asteikko" and isinstance(raw, dict):
        vastaus = raw.get("perustelu", "")
        pisteet = float(raw["pisteet"]) if raw.get("pisteet") is not None else None
    elif luokittelu == "lista" and isinstance(raw, dict):
        vastaus = raw.get("perustelu", "")
        kohdat = raw.get("kohdat", [])
        lista = [str(x) for x in kohdat] if isinstance(kohdat, list) else []
    else:
        vastaus = str(raw) if raw else ""
    return vastaus, pisteet, luokka, lista


def pura_tulokset(tulokset: list[dict], kysymykset: list[dict]):
    """Siivotut erätulokset → (kid, kysymys, vastaus, pisteet, luokka, lista) per pari.
    Puuttuva vastaus (malli palautti liian lyhyen listan) → tyhjä vastaus."""
    for tulos in tulokset:
        vastaukset_lista = tulos.get("vastaukset", [])
        for i, k in enumerate(kysymykset):
            raw = vastaukset_lista[i] if i < len(vastaukset_lista) else ""
            yield (tulos["id"], k, *pura_vastaus(k, raw))


def _tallenna_tulokset(tid: int, tulokset: list[dict], kysymykset: list[dict], asetelma: dict,
                       kys_tiiviste: dict | None = None) -> None:
    rivit = [(k["KysID"], kid, vastaus, asetelma["Malli"], pisteet, luokka, lista,
              (kys_tiiviste or {}).get(k["KysID"]), asetelma["TMID"])
             for kid, k, vastaus, pisteet, luokka, lista in pura_tulokset(tulokset, kysymykset)]
    if rivit:
        mallit.aseta_vastaukset(tid, rivit)  # yksi kierros per erä


_UUSINTAOHJE = "\n\nPalauta PELKKÄ JSON-objekti muodossa {\"tulokset\": [...]}."


def _vakaa_prefix(arviointikehote: str, kysymykset: list[dict]) -> str:
    return f"{arviointikehote}\n\n{_rakenna_kysymysteksti(kysymykset)}\n\nArvioi seuraavat kurssit:\n"


def _arvioi_erä(erä: list[dict], arviointikehote: str, kysymykset: list[dict], jarjestelma: str,
               asetelma: dict) -> list[dict]:
    vakaa_prefix = _vakaa_prefix(arviointikehote, kysymykset)
    viesti = erakutsu.rakenna_viesti(erä, vakaa_prefix)
    return erakutsu.kysy_json(viesti, jarjestelma, vakaa_prefix, _erittele_json, _UUSINTAOHJE,
                              json_muoto=True, asetelma=asetelma, vaihe="arviointi")[0]


def _tarvitsee_ajon(tila: dict | None, nyky_tiiviste: str) -> bool:
    """True jos (kurssi, kysymys) -vastaus puuttuu, on tyhjä tai tehty vanhalla kehotteella.

    Ihmisen korjaamaa vastausta ei ajeta uudelleen edes kehotteen muuttuessa —
    muuten LLM ylikirjoittaisi HITL-työn (ja HITL-rivillä ei ole tiivistettä,
    joten se näyttäisi aina vanhentuneelta). Vertailussa tila on vain asetelman omista
    vastauksista, joten mallit vastaavat myös ihmisen korjaamiin.
    """
    if tila is None or not tila["vastattu"]:
        return True
    if tila.get("hitl"):
        return False
    return tila["tiiviste"] != nyky_tiiviste


def _selvita_tyot(tutkimus: dict, vertailu: bool = False) -> list[dict]:
    """Selvittää malliasetelmittain (ensisijainen ensin), mitkä kysymykset kullekin
    mukana-kurssille tarvitsevat (uudelleen)arvioinnin. [] = ei kysymyksiä.

    Vain muuttunut tai puuttuva (kurssi, kysymys) -pari otetaan työn alle —
    samalla kehotteella jo arvioituja ei kysytä LLM:ltä uudelleen.
    vertailu=True: vain vertailuun tarkoitetut asetelmat, myös ihmisen korjaamiin pareihin.
    """
    tid = tutkimus["TID"]
    arviointikehote = tutkimus["Arviointikehote"]
    kysymykset = mallit.hae_kysymykset(tid)
    if not kysymykset:
        return []

    asetelmat = mallit.vaadi_asetelmat(tid, vertailu)
    jarjestelma = _lue_jarjestelmakehote()
    kys_tiiviste = tiiviste.kysymystiivisteet(arviointikehote, jarjestelma, kysymykset)
    # Ilman kuvauksia: työmäärä lasketaan KID:istä; kuvaukset haetaan erä kerrallaan.
    kurssit = mallit.hae_valitut_kurssit(tid, kuvaukset=False)
    kurssi_kartta = {k["KID"]: k for k in kurssit}

    tyot = []
    for asetelma in asetelmat:
        olemassa = mallit.hae_vastaus_tiivisteet(tid, asetelma if vertailu or len(asetelmat) > 1 else None)
        tyo: dict[int, list[dict]] = {}
        for kid in kurssi_kartta:
            tarvitsee = [
                k for k in kysymykset
                if _tarvitsee_ajon(olemassa.get((kid, k["KysID"])), kys_tiiviste[k["KysID"]])
            ]
            if tarvitsee:
                tyo[kid] = tarvitsee
        tyot.append({"asetelma": asetelma, "kysymykset": kysymykset, "jarjestelma": jarjestelma,
                     "kys_tiiviste": kys_tiiviste, "arviointikehote": arviointikehote,
                     "kurssi_kartta": kurssi_kartta, "olemassa": olemassa, "tyo": tyo})
    return tyot


def _kysymystiivisteet(tutkimus: dict) -> dict:
    """Kysymyskohtaiset kehotetiivisteet {KysID: tiiviste} ILMAN kurssien/vastausten
    hakua — kevyt versio _selvita_tyot:stä siirrettävien testajojen tunnistukseen.
    (Täysi _selvita_tyot vetäisi kaikki mukana-kurssit ja vastaustiivisteet turhaan.)"""
    kysymykset = mallit.hae_kysymykset(tutkimus["TID"])
    if not kysymykset:
        return {}
    return tiiviste.kysymystiivisteet(
        tutkimus["Arviointikehote"], _lue_jarjestelmakehote(), kysymykset)


def laske_tyomaara(tyot: list[dict]) -> tuple[int, int, int]:
    """(uudet, täydennettävät, muuttuneet) — montako mukana-kurssia arvioidaan
    (_selvita_tyot-tuloksesta; vertailussa asetelmien summa):
    - uudet: ei aiempia vastauksia lainkaan
    - täydennettävät: osa vastauksista on, puuttuvat kysymykset vain täytetään
      (kehote/kysymys EI muuttunut) — esim. malli palautti erässä vajaat tulokset
    - muuttuneet: jokin jo vastattu kysymys on vanhentunut (kehote/kysymys muuttui)"""
    uudet = taydennettavat = muuttuneet = 0
    for tieto, kid, tarvittavat in ((t, kid, k) for t in tyot for kid, k in t["tyo"].items()):
        olemassa, kys_tiiviste = tieto["olemassa"], tieto["kys_tiiviste"]
        oli_vastauksia = any(
            (s := olemassa.get((kid, k["KysID"]))) and s["vastattu"]
            for k in tieto["kysymykset"]
        )
        if not oli_vastauksia:
            uudet += 1
        elif any(
            (s := olemassa.get((kid, k["KysID"]))) and s["vastattu"]
            and s["tiiviste"] != kys_tiiviste[k["KysID"]]
            for k in tarvittavat
        ):
            muuttuneet += 1
        else:
            taydennettavat += 1
    return uudet, taydennettavat, muuttuneet


def rakenna_erat(tieto: dict, koko: int) -> list[tuple[list[dict], list[dict]]]:
    """Ryhmittelee työn alla olevat kurssit tarvittavien kysymysten mukaan ja jakaa
    `koko`-kokoisiin eriin, jotta yhdessä erässä kysytään vain sama kysymysjoukko.
    Palauttaa listan (osa_kysymykset, erän_kurssit) -pareja."""
    kysymykset = tieto["kysymykset"]
    kurssi_kartta = tieto["kurssi_kartta"]
    ryhmat: dict[tuple, list[dict]] = {}
    for kid, kys_lista in tieto["tyo"].items():
        avain = tuple(sorted(k["KysID"] for k in kys_lista))
        ryhmat.setdefault(avain, []).append(kurssi_kartta[kid])

    erat: list[tuple[list[dict], list[dict]]] = []
    for avain, ryhman_kurssit in ryhmat.items():
        osa_kysymykset = [k for k in kysymykset if k["KysID"] in avain]
        for i in range(0, len(ryhman_kurssit), koko):
            erat.append((osa_kysymykset, ryhman_kurssit[i:i + koko]))
    return erat


def kiistaesto(tid: int) -> str | None:
    """Miksi arviointia ei voi ajaa: malliasetelmien erimielisyydet odottavat ihmistä. None = voi ajaa."""
    n = mallit.laske_kiistanalaiset(tid)
    if not n:
        return None
    return f"{n} kiistanalaista valintaa odottaa HITL-päätöstä — ratkaise WebUI:ssa."


def aja(tutkimus: dict, edistyminen_cb=None, max_erat: int | None = None,
        tyot: list[dict] | None = None, keskeyta_cb=None, vertailu: bool = False) -> int:
    """Arvioi mukaan otetut kurssit LLM:llä, malliasetelma kerrallaan. Palauttaa arvioitujen
    kurssien määrän (vertailussa asetelmien summa).

    Idempotentti ja kehotetietoinen: kysyy LLM:ltä vain ne (kurssi, kysymys) -parit,
    joiden vastaus puuttuu tai joiden kehote/kysymys on muuttunut.

    max_erat: jos annettu, ajetaan korkeintaan tämän verran eräpyyntöjä (esim. 1 =
    yksi LLM-pyyntö, kätevä testaukseen). Loput jäävät seuraavalle ajolle.
    tyot: esilaskettu _selvita_tyot-tulos — annettuna vältetään uudelleenhaku.
    keskeyta_cb: jos annettu ja palauttaa True erien välissä, ajo lopetetaan
    siististi (loput jäävät seuraavalle ajolle).
    edistyminen_cb(käsitelty, yhteensa, erä_nro, erien_maara, tilasto): tilasto on
    elävä dict {onnistuneet, max_tokens, virhe_502, tyhja, muoto, malli = erän asetelman nimi}.
    vertailu=True: ajetaan vain vertailuun tarkoitetut asetelmat. Tutkimuksen vastaukset eivät muutu.
    ValueError, jos kurssivalinnoissa on ratkaisemattomia kiistoja (kiistaesto).
    """
    if esto := kiistaesto(tutkimus["TID"]):
        raise ValueError(esto)
    if tyot is None:
        tyot = _selvita_tyot(tutkimus, vertailu)
    koko = erakoko()
    erat = [(tieto, *era) for tieto in tyot for era in rakenna_erat(tieto, koko)][:max_erat]
    yhteensa = sum(len(erä) for *_, erä in erat)
    arvioidut: set = set()
    käsitelty = 0
    tilasto = {"onnistuneet": 0, "max_tokens": 0, "virhe_502": 0, "tyhja": 0, "muoto": 0}

    for erä_nro, (tieto, osa_kysymykset, erä) in enumerate(erat, 1):
        asetelma = tieto["asetelma"]
        tilasto["malli"] = asetelma.get("Nimi")
        if keskeyta_cb and keskeyta_cb():
            break
        if edistyminen_cb:
            edistyminen_cb(käsitelty, yhteensa, erä_nro, len(erat), tilasto)
        odotetut = {k["KID"] for k in erä}
        try:
            raaka = _arvioi_erä(erä, tieto["arviointikehote"], osa_kysymykset, tieto["jarjestelma"], asetelma)
            tulokset = kurssimuoto.siivoa_tulokset(raaka, odotetut)
            _tallenna_tulokset(tutkimus["TID"], tulokset, osa_kysymykset, asetelma, tieto["kys_tiiviste"])
            puuttuvat = odotetut - {t["id"] for t in tulokset}
            if puuttuvat:
                _kirjaa(f"erä {erä_nro}/{len(erat)}: malli palautti {len(tulokset)}/{len(odotetut)} "
                        f"kurssia; puuttuvat {sorted(puuttuvat)} jäävät seuraavalle ajolle")
        except Exception as e:
            # Viallinen erä ohitetaan; sen kurssit jäävät seuraavalle ajolle (idempotenssi).
            kategoria = _luokittele_virhe(e)
            tilasto[kategoria] += len(erä)
            _kirjaa(f"erä {erä_nro}/{len(erat)} epäonnistui ({type(e).__name__}: {e}); "
                    f"kurssit {sorted(odotetut)} jäävät seuraavalle ajolle [{kategoria}]")
            tulokset = []
        for t in tulokset:
            arvioidut.add((asetelma["TMID"], t["id"]))
        tilasto["onnistuneet"] = len(arvioidut)
        käsitelty += len(erä)
        if edistyminen_cb:
            edistyminen_cb(käsitelty, yhteensa, erä_nro, len(erat), tilasto)

    return len(arvioidut)
