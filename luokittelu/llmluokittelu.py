"""LLM-luokittelu: lähettää meta-suodatuksen läpäisseet kurssit LLM:lle."""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from tietokanta import mallit
from llm import tiiviste, kehotteet, kurssimuoto, asetukset, erakutsu

_OLETUS_ERAKOKO = 20  # kursseja per LLM-kutsu; .env:n LUOKITTELU_ERAKOKO ohittaa
_OLETUS_RINNAKKAISUUS = 5  # rinnakkaisia LLM-kutsuja; .env:n LLM_RINNAKKAISUUS ohittaa


def erakoko() -> int:
    """Kursseja per LLM-kutsu (.env: LUOKITTELU_ERAKOKO)."""
    return asetukset.lue_int("LUOKITTELU_ERAKOKO", _OLETUS_ERAKOKO)


def rinnakkaisuus() -> int:
    """Rinnakkaisten LLM-kutsujen määrä (.env: LLM_RINNAKKAISUUS). Vähintään 1."""
    return max(1, asetukset.lue_int("LLM_RINNAKKAISUUS", _OLETUS_RINNAKKAISUUS))


def _lue_jarjestelmakehote() -> str:
    return kehotteet.lue("luokittelujarjestelma.txt")


def _erittele_json(teksti: str) -> list[dict]:
    """Erottaa JSON-taulukon LLM:n vastauksesta; sietokykyinen ylimääräisille merkeille."""
    teksti = teksti.strip()
    alku = teksti.find("[")
    loppu = teksti.rfind("]")
    if alku == -1 or loppu == -1:
        raise ValueError(f"Ei JSON-taulukkoa vastauksessa: {teksti[:200]}")
    return json.loads(teksti[alku : loppu + 1])


_UUSINTAOHJE = "\n\nPalauta PELKKÄ JSON-taulukko."


def _luokittele_erä(erä: list[dict], luokittelukehote: str, jarjestelma: str,
                   asetelma: dict) -> list[dict]:
    """Lähettää yhden erän LLM:lle ja palauttaa jäsennetyn vastauksen."""
    vakaa_prefix = f"{luokittelukehote}\n\nArvioi seuraavat kurssit:\n"
    viesti = erakutsu.rakenna_viesti(erä, vakaa_prefix)
    return erakutsu.kysy_json(viesti, jarjestelma, vakaa_prefix, _erittele_json, _UUSINTAOHJE,
                              asetelma=asetelma, vaihe="luokittelu")[0]


def laske_tiiviste(tutkimus: dict) -> str:
    """Nykyisen luokittelukehotteen tiiviste (kehote + järjestelmäkehote)."""
    return tiiviste.luokittelu(tutkimus["Luokittelukehote"], _lue_jarjestelmakehote())


def ajettavat_asetelmat(tutkimus: dict, vertailu: bool = False) -> list[dict | None]:
    """Asetelmat, joilla luokittelu ajetaan. [None] = tyhjä valintakehote: meta-luokittelu
    hyväksyy kaikki meta-läpäisseet ilman LLM:ää. vertailu: vain vertailuun tarkoitetut."""
    if not (tutkimus["Luokittelukehote"] or "").strip():
        if vertailu:
            raise EnvironmentError("Tutkimuksella ei ole valintakehotetta — malleilla ei ole mitä verrata.")
        return [None]
    return mallit.vaadi_asetelmat(tutkimus["TID"], vertailu)


def laske_tyo(tutkimus: dict, tiiviste: str, vertailu: bool = False) -> tuple[int, int]:
    """(uudet, uudelleen) ajettavat luokittelut kaikkien asetelmien summana."""
    maarat = [mallit.laske_luokittelutyo(tutkimus["TID"], tiiviste, a and a["TMID"])
              for a in ajettavat_asetelmat(tutkimus, vertailu)]
    return sum(u for u, _ in maarat), sum(v for _, v in maarat)


def aja(tutkimus: dict, edistyminen_cb=None, asetelma_cb=None, vertailu: bool = False) -> tuple[int, int, int]:
    """Luokittelee meta-suodatuksen läpäisseet kurssit LLM:llä, malliasetelma kerrallaan.

    Palauttaa (mukana, hylätty, luokittelematta) asetelmien päätösten summana.
    asetelma_cb(asetelma, nro, lkm) kutsutaan ennen kunkin asetelman ajoa.
    vertailu=True: ajetaan vain vertailuun tarkoitetut asetelmat. Tutkimuksen päätökset eivät muutu.
    Muut: ks. _aja_asetelma.
    """
    tid = tutkimus["TID"]
    asetelmat = ajettavat_asetelmat(tutkimus, vertailu)
    if asetelmat == [None]:
        # (Meta-hylätyt eivät ole ehdokkaita.)
        tiiv = laske_tiiviste(tutkimus)
        kandidaatit = mallit.hae_luokittelemattomat_kevyet(tid, tiiv)
        perustelu = "Valittu meta-tietojen perusteella (ei valintakehotetta)."
        mallit.aseta_luokitukset(tid, [(k["KID"], True, perustelu) for k in kandidaatit], "", tiiviste=tiiv)
        n = len(kandidaatit)
        if n and edistyminen_cb:
            edistyminen_cb(n, n, 1, 1, n, 0, 0,  # kaikki mukaan
                           {"menetetyt_erat": 0, "menetetyt_kurssit": 0, "ilman_vastausta": 0})
        return n, 0, 0

    summat = [0, 0, 0]
    for nro, asetelma in enumerate(asetelmat, 1):
        if asetelma_cb:
            asetelma_cb(asetelma, nro, len(asetelmat))
        *tulos, keskeytetty = _aja_asetelma(tutkimus, asetelma, edistyminen_cb)
        summat = [a + b for a, b in zip(summat, tulos)]
        if keskeytetty:
            break
    return tuple(summat)


def _aja_asetelma(tutkimus: dict, asetelma: dict, edistyminen_cb) -> tuple[int, int, int, bool]:
    """Yhden asetelman ajo → (mukana, hylätty, luokittelematta, keskeytetty).

    Idempotentti. Ajaa passeja
    kunnes kaikki ehdokkaat on luokiteltu tai passi ei enää edisty — silloin
    loput jäävät luokittelematta (esim. erä katkeaa token-kattoon joka kerta →
    pienennä LUOKITTELU_ERAKOKO). Yksittäisen erän epäonnistuminen (katkennut/
    viallinen LLM-JSON) ei kaada ajoa: sen kurssit tulevat seuraavalla passilla.

    edistyminen_cb saa 8. argumenttina tilasto-dictin nykyisen passin
    epäonnistumisten erittelystä (menetetyt_erat, menetetyt_kurssit,
    ilman_vastausta). Jos callback palauttaa truthy-arvon, ajo keskeytyy siististi
    seuraavan valmiin erän kohdalla — jo tallennetut luokitukset säilyvät.
    """
    tid = tutkimus["TID"]
    luokittelukehote = tutkimus["Luokittelukehote"]
    jarjestelma = _lue_jarjestelmakehote()
    tiiv = tiiviste.luokittelu(luokittelukehote, jarjestelma)

    # Tiiviste mukana → ajaa myös vanhentuneen kehotteen tulokset uudelleen,
    # mutta ei jo täsmäävän kehotteen tuloksia (säästää LLM-kuluja).
    tmid = asetelma["TMID"]
    kandidaatit = mallit.hae_luokittelemattomat_kevyet(tid, tiiv, tmid)
    if not kandidaatit:
        return 0, 0, 0, False

    koko = erakoko()
    yhteensa = len(kandidaatit)
    mukana = 0
    hylätty = 0

    # Passi = yksi kierros yli kaikkien vielä-luokittelemattomien. Toistetaan
    # kunnes ei jää ehdokkaita tai passi ei tuottanut yhtään uutta päätöstä.
    # ponytail: kattona "ei edistystä"; systemaattisesti katkeavaa erää tämä ei
    # pelasta (sama koko → sama katkeaminen) — sen ratkaisu on pienempi eräkoko.
    keskeytetty = False
    while True:
        erat = [kandidaatit[i : i + koko] for i in range(0, len(kandidaatit), koko)]
        passin_paatokset = 0
        valmiit = 0
        # Epäonnistumisten erittely tälle passille: kokonaan menetetyt erät
        # (LLM-JSON katkesi/viallinen → koko erä ilman tulosta) vs. yksittäiset
        # kurssit, jotka LLM jätti pois muuten kelvollisesta vastauksesta.
        menetetyt_erat = 0
        menetetyt_kurssit = 0
        ilman_vastausta = 0

        # Kerro tilanne HETI kun erät on muodostettu. Muuten näyttö jäisi edelliseen
        # tekstiin ("Haetaan luokiteltavat kurssit tietokannasta...") siihen asti kun
        # ENSIMMÄINEN LLM-erä valmistuu — kymmeniä sekunteja, jonka ajan ajo näyttää
        # jumittuneelta vaikka se etenee. Paluuarvoa ei tutkita: ctrl-s luetaan
        # seuraavalla kutsulla erän valmistuttua.
        if edistyminen_cb:
            edistyminen_cb(mukana + hylätty, yhteensa, 0, len(erat), mukana, hylätty,
                           yhteensa - mukana - hylätty,
                           {"menetetyt_erat": 0, "menetetyt_kurssit": 0, "ilman_vastausta": 0})

        # LLM-kutsut ajetaan rinnakkain (säikeissä), mutta tietokantakirjoitukset
        # tehdään pääsäikeessä erien valmistuessa — yhteyttä ei jaeta säikeiden
        # kesken. kutsu.py tahdistaa ja backoffaa säieturvallisesti yli kutsujen.
        with ThreadPoolExecutor(max_workers=rinnakkaisuus()) as suoritin:
            tulevat = {
                suoritin.submit(_luokittele_erä, erä, luokittelukehote, jarjestelma, asetelma): erä
                for erä in erat
            }
            for tuleva in as_completed(tulevat):
                erä = tulevat[tuleva]
                try:
                    tulokset = tuleva.result()
                except Exception:
                    tulokset = []  # viallinen erä; kurssit jäävät seuraavalle passille
                    menetetyt_erat += 1
                    menetetyt_kurssit += len(erä)
                tulokset = kurssimuoto.siivoa_tulokset(tulokset, {k["KID"] for k in erä})
                # Puuttuva tai väärin kirjoitettu avain (nähty: "mukina") ei ole hylkäys vaan
                # vastaamatta jättö → kurssi tulee uudelleen seuraavalla passilla.
                rivit = [(t["id"], t["mukana"], t.get("perustelu", "")) for t in tulokset
                         if isinstance(t.get("mukana"), bool)]
                mallit.tallenna_llm_luokitukset(tid, asetelma, rivit, tiiviste=tiiv)
                saadut = {kid for kid, _, _ in rivit}
                mukaan_nyt = sum(1 for _, m, _ in rivit if m)
                mukana += mukaan_nyt
                hylätty += len(rivit) - mukaan_nyt
                passin_paatokset += len(rivit)
                # Muuten kelvollinen erä, josta LLM jätti kursseja pois (ei menetetty erä).
                if tulokset:
                    ilman_vastausta += sum(1 for k in erä if k["KID"] not in saadut)
                valmiit += 1
                if edistyminen_cb:
                    # jäljellä = vielä ilman päätöstä olevat (kutistuu passeittain); ei virheitä
                    tilasto = {"menetetyt_erat": menetetyt_erat,
                               "menetetyt_kurssit": menetetyt_kurssit,
                               "ilman_vastausta": ilman_vastausta}
                    if edistyminen_cb(mukana + hylätty, yhteensa, valmiit, len(erat),
                                      mukana, hylätty, yhteensa - mukana - hylätty, tilasto):
                        keskeytetty = True
                if keskeytetty:
                    for t in tulevat:
                        t.cancel()  # aloittamattomat perutaan; käynnissä olevat valmistuvat, tulos hylätään
                    break

        if keskeytetty:
            break  # jo tallennetut säilyvät; loput luokitellaan seuraavalla ajolla
        if passin_paatokset == 0:
            break  # ei edistystä → loput epäonnistuvat pysyvästi (kandidaatit jää jäljelle)
        kandidaatit = mallit.hae_luokittelemattomat_kevyet(tid, tiiv, tmid)
        if not kandidaatit:
            break

    return mukana, hylätty, len(kandidaatit), keskeytetty
