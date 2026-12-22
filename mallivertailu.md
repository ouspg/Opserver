# Mallivertailu — suunnitelma

## Tavoite

Meillä on aineisto, jossa ihminen on tarkistanut kurssien valinnat ja arvioinnit
(HITL-A ja HITL-B). Ajetaan pipelinen LLM-vaiheet uudelleen usealla mallilla ja
verrataan, miten hyvin kukin malli tekee suomenkielisiin opinto-oppaisiin perustuvia
päätöksiä ja valintoja verrattuna ihmisen tarkistamaan oikeaan vastaukseen.
Tulokset menevät julkaisuun (väitöstyö).

Periaate: **kun tutkimuksessa on yksi malli, järjestelmä toimii täsmälleen kuten
nyt.** Kun malleja on useampi, mukaan tulevat kiistojen käsittely, rinnakkaiset
vastaukset ja vertailu. Yhden mallin polku on siis aina yleinen erikoistapaus,
ei erillinen koodipolku.

---

## Nykytila (mihin muutokset osuvat)

| Asia | Nyt | Ongelma monen mallin kanssa |
|---|---|---|
| Malliasetus | `.env`: `LLM_MODEL`, `LLM_REASONING_EFFORT`; `kutsu.hae_malli()` lukee ympäristöä | Yksi malli koko järjestelmälle |
| Luokitus | `Kurssiluokitus` UNIQUE (`TID`,`KID`): sama rivi sisältää LLM-päätöksen ja HITL-ohituksen (`Mukana` ylikirjoitetaan) | Rivi per kurssi, ei per malli |
| Tekoälyn alkuperäinen tila | `AiMukana` = ensimmäisen `HitlKorjaus`-rivin käänteinen (`reitit_luokitukset.py`) | Ei toimi, kun tekoälyn "tila" on jakauma |
| Arviointi | `Vastaukset` UNIQUE (`KysID`,`KID`,`KayttajaNimi`); LLM-rivillä `KayttajaNimi=''`, ihmisellä `Malli IS NULL` | Vain yksi LLM-rivi per (kysymys, kurssi) |
| Peukutus | `Vastaukset.HyvaksyjaNimi` (vain 👍), `Kurssiluokitus.KayttajaNimi` (vain mukana-kursseille) | Ei 👎:tä, ei konetuomaria |
| Raportti | `RaporttiOsio` UNIQUE (`TID`,`OsioAvain`) | Yksi teksti per osio |
| Käytetyt mallit | `hae_kaytetyt_mallit()` laskee jo `Malli`-sarakkeista | Hyvä pohja vertailulle |

---

## 1. Malliasetukset tutkimuskohtaisiksi

**Skeema** (`migraatio_027.sql`):

```sql
CREATE TABLE TutkimusMalli (
  TID int NOT NULL,
  Malli varchar(120) NOT NULL,          -- OpenRouter-id, esim. "openai/gpt-oss-120b"
  Jarjestys int NOT NULL DEFAULT 0,     -- 0 = ensisijainen malli
  Ajatteluponnistus varchar(16) DEFAULT NULL,  -- NULL = mallin oletus
  PRIMARY KEY (TID, Malli),
  FOREIGN KEY (TID) REFERENCES Tutkimus(TID) ON DELETE CASCADE
);
```

- Migraatio täyttää olemassa oleville tutkimuksille yleisimmän jo käytetyn mallin
  (`Kurssiluokitus`/`Vastaukset`.`Malli`). SQL ei näe `.env`:iä, joten jos tutkimuksella ei ole
  vielä LLM-rivejä, CLIUI kysyy mallin ennen ensimmäistä ajoa.
- **Ensisijainen malli** (`Jarjestys = 0`) tekee yhteiset apukutsut, joita ei vertailla:
  listasynonyymit (`raportti/listasynonyymit.py`) ja raportin vertailuosion proosan.
- Yleisiksi (`.env`) jäävät: `LLM_PROVIDER`, `LLM_API_KEY`, tahdistus, rinnakkaisuus ja
  `LLM_MAX_TOKENIT`. Ne ovat ajoasetuksia, eivät koeasetelman muuttujia.
  `.env`:n `LLM_MODEL` jää vain uuden tutkimuksen oletukseksi.
- `llm/kutsu.py`: `kysy(..., malli: str)` on pakollinen parametri, eikä malli enää tule
  ympäristöstä. Myös `reasoning` tulee parametrina. Backoff- ja tahdistustila pidetään
  mallikohtaisena (`dict[malli]`), jotta hidas ilmaismalli ei jarruta muita.
- `mallitiedot.tarkista_malli()` tarkistaa kaikki tutkimuksen mallit ennen ajoa.
- **CLIUI** (`tutkimusnaytto.py` / `asetuksetnaytto.py`): tutkimuslomakkeessa on mallilista.
  Mallit lisätään OpenRouterin `/models`-listasta valitsemalla (`hae_mallit()` on jo olemassa
  ja tuo myös hinnat), ja niitä voi poistaa ja järjestää.
- **WebUI** (tiedot-sivu): näyttää tutkimuksen mallit.

**Kutsukirjanpito** tehdään heti tässä vaiheessa, koska jokainen myöhempi ajo tarvitsee sitä julkaisuun:

```sql
CREATE TABLE LlmKutsu (
  LKID int AUTO_INCREMENT PRIMARY KEY,
  TID int NOT NULL, Malli varchar(120) NOT NULL,
  Vaihe enum('luokittelu','arviointi','raportti','tuomari','apu') NOT NULL,
  Tarjoaja varchar(120),              -- OpenRouterin vastauksen "provider" (kvantisointi vaihtelee!)
  TokenitSisaan int, TokenitUlos int, TokenitAjattelu int,
  Kustannus decimal(12,6),            -- usage.cost (pyyntöön usage:{include:true})
  KestoMs int, Onnistui tinyint(1) NOT NULL,
  Aikaleima datetime DEFAULT CURRENT_TIMESTAMP,
  KEY (TID, Malli, Vaihe)
);
```

`kutsu.py` palauttaa jo `usage`-tiedot (`hae_viimeisin_kaytto`). Kirjanpito tehdään yhdellä
INSERTillä per kutsu kutsujan pääsäikeessä, eikä tietokantaa käytetä säikeistä.

---

## 2. Usea malli ja vertailutila

- Kun mallien määrä on yksi, mikään WebUI- tai CLIUI-näkymä ei muutu, eikä kiistoja synny.
- Kun malleja on enemmän kuin yksi, vertailutila on päällä: kiistat, rinnakkaiset vastaukset,
  Mallivertailu-välilehti ja raportin vertailuosio tulevat käyttöön.
- Uuden mallin voi lisätä valmiiseen tutkimukseen. Ajot ovat idempotentteja ja
  mallikohtaisia, joten uudelleenajo ajaa vain uuden mallin puuttuvat rivit.

---

## 3. LLM-vaiheet per malli

### Luokittelu

Uusi taulu sisältää mallien raakapäätökset. `Kurssiluokitus` jää **lopullisen päätöksen**
riviksi, jotta suppilo, listaukset, sivutus ja raportti toimivat ennallaan:

```sql
CREATE TABLE LlmLuokitus (
  TID int NOT NULL, KID int NOT NULL, Malli varchar(120) NOT NULL,
  Mukana tinyint(1) NOT NULL, Luokitteluperuste text,
  Kehotetiiviste varchar(64), Aikaleima datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (TID, KID, Malli), KEY (KID)
);
ALTER TABLE Kurssiluokitus
  ADD COLUMN LlmMukanaLkm tinyint DEFAULT NULL,   -- montako mallia otti mukaan
  ADD COLUMN LlmLkm tinyint DEFAULT NULL;         -- montako mallia vastasi
```

- `llmluokittelu.aja()` ajaa ensin malli kerrallaan, rinnakkain vasta jos tarve osoittautuu
  todelliseksi. Ehdokkaat ovat mallin kursseja, joilta puuttuu `LlmLuokitus`-rivi nykyisellä
  tiivisteellä (`hae_luokittelemattomat_kevyet(tid, tiiviste, malli)`).
- Mallien ajon jälkeen koostetaan yhdellä SQL:llä `Kurssiluokitus.LlmMukanaLkm/LlmLkm`.
  Ihmisen päättämiin kursseihin `Mukana`-arvoa ei kosketa. Muille asetetaan
  `Mukana` = enemmistö (tasapelissä mukaan, ks. avoimet päätökset).
- **Backfill** (migraatio): nykyiset LLM-päätökset kopioidaan tauluun `LlmLuokitus`
  alkuperäisellä tekoälytilalla, eli ensimmäisen `HitlKorjaus`-rivin käänteisellä, jos sellainen on.
  Meta-hylkäyksiä (`meta:`-peruste) ei kopioida, koska ne eivät ole LLM-päätöksiä eivätkä kuulu vertailuun.
- `AiMukana` lasketaan jatkossa taulusta `LlmLuokitus` (enemmistö plus jakauma) eikä enää
  HITL-historiasta päättelemällä.
- Testiajojen tauluihin (`Kurssiluokitus_testi`, `Vastaukset_testi`) ei kosketa. Niissä on jo
  `Malli`-sarake, ja ne ovat eräkoon viritystä eivätkä vertailua.

### Arviointi

`Vastaukset`-tauluun tulee useita LLM-rivejä per (kysymys, kurssi):

```sql
ALTER TABLE Vastaukset
  ADD COLUMN MalliAvain varchar(120) AS (COALESCE(Malli, '')) STORED,
  DROP INDEX uniikki_kys_kid_kayttaja,
  ADD UNIQUE KEY uniikki_kys_kid_kayttaja_malli (KysID, KID, KayttajaNimi, MalliAvain);
```

Generoitu sarake tarvitaan, koska NULL-arvoinen `Malli` (ihmisen rivi) ei osallistuisi
uniikkiuteen ja ihmisen upsert rikkoutuisi. `Malli IS NULL` = ihmisen rivi -sääntö säilyy.

- `llmarviointi.aja()`: työ selvitetään per malli (`_selvita_tyo` ja `hae_vastaus_tiivisteet`
  saavat mallin) ja malleja ajetaan kuten luokittelussa.
- `_arvioimattomat_ehto`, `hae_vastaukset` ja tilannenäkymät laskevat valmiuden per malli.
- `raportti/kysymystilastot.py` ja muut nykyiset tilastot käyttävät **lopullista vastausta**:
  ihmisen rivi, muuten ensisijaisen mallin rivi. Nykyinen raportti ei siis muutu.

### Raportti

```sql
ALTER TABLE RaporttiOsio ADD COLUMN Malli varchar(120) NOT NULL DEFAULT '',
  DROP INDEX uniikki_tid_osio, ADD UNIQUE KEY uniikki_tid_osio_malli (TID, OsioAvain, Malli);
```

`llmraportti.aja()` generoi osiot jokaisella mallilla samasta lähdeaineistosta.
Lähdeaineisto on lopullinen HITL-korjattu tila, joten mallien proosaa voi verrata
keskenään. Vanhat rivit saavat migraatiossa ensisijaisen mallin nimen.

---

## 4. Luokittelu: kiistanalaiset kurssit (HITL-A)

**Kiistanalainen** tarkoittaa, että `0 < LlmMukanaLkm < LlmLkm` eikä kurssilla ole ihmisen päätöstä
(`HitlKorjaus`-riviä). Tieto lasketaan SQL-lausekkeena (`kiistanalainen_sql()` tiedostoon
`_yhteiset.py`), jota kaikki listaus- ja laskentakyselyt käyttävät.

**WebUI** (`luokitukset.js`, `kurssit.js`):
- Kiistanalainen kurssi näkyy **sekä Mukana- että Hylätty-listassa**. Listaehdon
  `tila=mukana` muoto on `Mukana = 1 OR kiistanalainen`, ja sama koskee hylättyjä.
  Paikannus ja määrät (`luokitusNakyma`, `hae_tutkimuksen_tilamaarat`) jakavat saman lausekkeen.
- Rivi on omalla värillään (CSS-muuttuja) ja siinä on merkki **"LLM 3/7"** (mukaan ottaneet / kaikki).
- Merkin klikkaus avaa katselumodaalin (`naytaKatselumodaali` + ankkuri `data-lomake`).
  Modaalissa näkyy taulukko: malli, mukaan/pois, perustelu. Läsnäolo toimii ilmaiseksi samoilla palikoilla.
- Päätös tehdään olemassa olevalla HITL-korjauksella (`/hitl`, `tallenna_hitl_korjaus`).
  Jos ihminen on samaa mieltä kuin enemmistö, sama kutsu tallentaa `uusi_tila = nykyinen`,
  jolloin historiaan tulee päätösrivi ja kiista poistuu. Kirjoitus on idempotentti kuten nyt.
- Uusi suodatin: **Kiistanalaiset (N)** tilanapeissa.
- Mobiili: merkki kulkee `mobiiliTiedotSolu`-sarakkeessa.

**Eteneminen estetty:** jos tutkimuksessa on kiistanalaisia kursseja, CLIUI ei suostu
ajamaan arviointia. Se näyttää esimerkiksi "12 kiistanalaista valintaa odottaa HITL-päätöstä —
ratkaise WebUI:ssa". Sama tarkistus on `llmarviointi.aja()`:ssa, joten estoa ei voi ohittaa kutsumalla funktiota suoraan.

---

## 5. Arviointi: rinnakkaiset vastaukset (HITL-B)

**Kiista vastaustasolla** (KID, KysID) syntyy, kun mallien vastaukset poikkeavat toisistaan
kysymystyypin mukaan:
- `luokittelu`: eri `Luokka`
- `asteikko`: eri `Pisteet`
- `lista`: eri joukko kanonisoinnin jälkeen (listasynonyymit)
- `vapaa_teksti`: ks. avoimet päätökset

Kiistanalainen vastaus ilman ihmisen riviä estää etenemisen raporttiin ja tuomariajoon.

**Peukutus** (laajentaa nykyistä `HyvaksyjaNimi`-sarakkeita):

```sql
ALTER TABLE Vastaukset
  ADD COLUMN Peukku tinyint(1) DEFAULT NULL,        -- ihminen: 1 = kelpaa, 0 = ei hyvä
  ADD COLUMN TuomariPeukku tinyint(1) DEFAULT NULL, -- konetuomari (vaihe 6)
  ADD COLUMN TuomariMalli varchar(120) DEFAULT NULL,
  ADD COLUMN TuomariPerustelu text;
-- migraatio: Peukku = 1 WHERE HyvaksyjaNimi IS NOT NULL
-- HyvaksyjaNimi/-Sahkoposti jäävät peukuttajan tiedoiksi
```

Ihmisen ja tuomarin arviot ovat eri sarakkeissa tarkoituksella. Tuomari ei koskaan ylikirjoita
ihmistä, ja ihmisen peukuttamat vastaukset antavat tuomarin kalibrointiaineiston ilmaiseksi (ks. 6).
Lopullinen arvio = `COALESCE(Peukku, TuomariPeukku)`.

**WebUI** (`arvioinnit.js`, `arviointimuokkaus.js`):
- Kysymyssolussa näkyvät mallien vastaukset rinnakkain. Mobiilissa ne ovat allekkain `.avattava`-lohkoina.
  Mallin nimi näkyy lyhyenä tunnisteena ja koko nimi tooltipissä.
- Jokaisessa LLM-vastauksessa on 👍 *tämäkin kelpaisi* ja 👎 *tämä ei hyvä* (`lahetaNapilla`, idempotentti).
- **Valitse oikeaksi**: kopioi LLM-vastauksen ihmisen riviksi (`tallenna_hitl_vastaus`, nykyinen
  `/korjaus`-endpoint) ja peukuttaa sen. Oma korvaava vastaus tehdään nykyisellä korjausmodaalilla
  (`avaaLomakesessio`).
- Kiistanalainen solu on korostettu, ja tarjolla on suodatin **vain kiistanalaiset**.
- Datan määrä kasvaa N-kertaiseksi. Nykyinen `hae_vastaukset(tid)` hakee koko tutkimuksen joka
  sivulla (ks. ponytail-kommentti tiedostossa `reitit_arvioinnit.py`), joten haku **rajataan sivun
  KID-listaan** samassa PR:ssä.

---

## 6. Arvioinnin arviointi (konetuomari, CLIUI)

Uusi CLIUI-toiminto: **Arviointi → Arvioinnin arviointi**.

1. Käyttäjä valitsee tuomarimallin OpenRouterin listasta. Jos tuomari on itse vertailtava malli,
   ohjelma varoittaa *self-preference bias* -riskistä.
2. Kohteina ovat LLM-vastaukset, joiden (KID, KysID)-parilla on ihmisen rivi ja joilta puuttuu
   `TuomariPeukku`. Mukana ovat myös ihmisen jo peukuttamat vastaukset: ne ovat kalibrointiaineisto.
3. **Deterministinen täsmäys ensin**, ilman LLM:ää: `luokittelu`-, `asteikko`- ja `lista`-tyypeissä
   vastauksen yhtäsuuruus ihmisen vastauksen kanssa ratkaisee suoraan (`TuomariMalli = 'täsmäys'`).
   Tuomarikutsuja tarvitaan vain vapaatekstille ja listojen osittaisille osumille.
4. LLM-tuomari saa erän: kysymys, kurssikuvaus, ihmisen oikea vastaus ja arvioitava vastaus
   **ilman mallin nimeä** (sokkoutus). Vastaus on JSON `[{id, kelpaa, perustelu}]`. Kehote on
   tiedostossa `kehotteet/tuomarijarjestelma.txt`. Toteutus käyttää valmiita `erakutsu.kysy_json` ja
   eräkokorakennetta.
5. Ajo on idempotentti: vain `TuomariPeukku IS NULL` -rivit käsitellään. Kehotteen vaihtuessa
   tiivisteen voi tallentaa ja ajaa uudelleen kuten muissakin vaiheissa.
6. Tuomarin luotettavuus raportoidaan: tuomarin ja ihmisen yhtäpitävyys (Cohenin κ) niissä
   vastauksissa, joissa molemmilla on arvio.

---

## 7. WebUI: Mallivertailu-välilehti

Uusi `tutkimus-nav`-nappi **Mallivertailu** näkyy vain, kun malleja on enemmän kuin yksi.
Uusi tiedosto `mallivertailu.js` lisätään tiedostoon `index.html` `?v=1`-versiolla.

Palvelin: `GET /api/tutkimukset/{slug}/mallivertailu`. Kaikki lasketaan SQL-aggregaateilla
(`GROUP BY Malli`), ei rivinoutoina. Yhteinen laskentamoduuli `raportti/mallivertailu.py`
palvelee sekä WebUI:ta että raporttia (DRY).

Sisältö:
- **Luokittelu vs. HITL** per malli: TP/FP/FN/TN, tarkkuus (precision), saanti (recall), F1, Cohenin κ
  ja tarkistettujen kurssien määrä (n).
- **Arviointi vs. HITL** per malli ja kysymys (ja kysymystyyppi): kelpaavien osuus
  (`COALESCE(Peukku, TuomariPeukku)`), ihmisen ja tuomarin arvioiden osuus erikseen sekä peukuttamatta jääneiden määrä.
  Asteikkokysymyksille lisäksi keskimääräinen absoluuttinen virhe (MAE).
- **Mallien keskinäinen yhtäpitävyys**: parittainen matriisi ja Fleissin κ.
- **Kustannus ja nopeus** (`LlmKutsu`): tokenit, € per kurssi, kesto, epäonnistuneet kutsut.
- **Tuomarin kalibrointi**: κ tuomari vs. ihminen.
- Taulukot ovat puhelimessa grideinä (mobiilikäytäntö).

Tilastot (κ, F1, MAE) toteutetaan muutamalla rivillä puhdasta Pythonia. Ei uusia riippuvuuksia.

---

## 8. Raportti

Kun malleja on enemmän kuin yksi:
- Jokainen malli tuottaa omat raporttiosionsa (luku 3). WebUI:n raporttisivulla on mallivalitsin,
  ja oletuksena näytetään ensisijainen malli.
- Uusi osio **`mallivertailu`**: taulukot generoidaan deterministisesti moduulista
  `raportti/mallivertailu.py` (sama data kuin välilehdellä). Ensisijainen malli kirjoittaa
  tulkitsevan proosan, ja menetelmäkuvaus (`_menetelmatiedot`) listaa mallit, ajatteluponnistuksen,
  eräkoon, tarjoajat ja tuomarin.
- Tuoreustiiviste (`raporttitiiviste`) sisältää mallilistan ja tuomariarviot.

---

## Koeasetelma julkaisua varten (huomioitavaa)

- **Jäädytä syöte:** älä aja hakua koeajojen aikana, koska `KurssiKuvaus` päivittyisi kesken
  vertailun. Kehotteet pidetään samoina kaikille malleille (`Kehotetiiviste` sama), ja eräkoko on
  sama ja kirjataan.
- **Alkuperäinen malli:** sen nykyiset vastaukset kelpaavat malliksi #1 vain, jos ne on tuotettu
  nykyisellä kehotetiivisteellä. Muuten myös se ajetaan uudelleen.
- **Ankkurointiharha:** nykyinen HITL tehtiin mallin #1 vastaukset nähden, mikä voi suosia sitä.
  Tämä kirjataan validiteettiuhaksi. Lieventää voi esimerkiksi niin, että uudet HITL-päätökset
  tehdään näkemättä mallien nimiä.
- **Oikean vastauksen kattavuus:** ihmisen tarkistamia ovat vain korjatut tai hyväksytyt kurssit.
  Hylätyiksi luokiteltuja tarkistamattomia kursseja on paljon, mutta pakollinen HITL tuo
  oikean vastauksen juuri sinne, missä mallit ovat eri mieltä. Yksimielisesti hylätyt jäävät yhteiseksi
  sokeaksi pisteeksi. Ehdotus: HITL:lle satunnaisotos yksimielisistä hylkäyksistä, jotta saanti
  voidaan estimoida harhattomasti.
- **Toistettavuus:** `kutsu.py` ei aseta lämpötilaa. Joko asetetaan `temperature = 0`, tai
  käytetty arvo kirjataan. OpenRouterin tarjoaja ja kvantisointi vaihtelevat, ja ne kirjataan (`LlmKutsu.Tarjoaja`).

---

## Toteutusjärjestys (PR per vaihe, jokainen haaraa mainista)

Jokainen skeemaa muuttava PR päivittää `alustus.sql`:n (tai squashin), `tavoiteskeema.sql`:n ja
`migraatio_siemen.sql`:n ja ajaa `migraatiotesti.sh`:n. WebUI-PR:t saavat selaintestit
(`testit/selain/`, siemeneen 3 mallia ja kiistoja) ja mobiilitestin.

1. **Tutkimuskohtaiset mallit + LlmKutsu**: `TutkimusMalli`, `kysy(malli=…)`, CLIUI-mallivalinta, backfill.
   Yhden mallin tutkimus toimii täsmälleen ennallaan, ja olemassa olevat testit menevät läpi.
2. **Luokittelu per malli**: `LlmLuokitus`, koostus, `AiMukana`, eteneminen estetty.
3. **WebUI: kiistanalaiset kurssit** (LLM k/N, modaali, suodatin, molemmat listat).
4. **Arviointi per malli**: `Vastaukset`-avain, vastaustason kiistat, sivukohtainen haku.
5. **WebUI: rinnakkaiset vastaukset + peukut + valitse oikeaksi.**
6. **Arvioinnin arviointi** (CLIUI, täsmäys + tuomari + kalibrointi).
7. **Mallivertailu**: `raportti/mallivertailu.py`, API, välilehti. Tuotantokokoinen suorituskykymittaus.
8. **Raportti**: osiot per malli ja vertailuosio.

Vaiheet 1–3 tuottavat jo julkaisukelpoisen luokitteluvertailun. Arviointivertailu tulee vaiheista 4–7.

---

## Avoimet päätökset

1. **Vapaa teksti ja kiista:** vapaatekstivastaukset eroavat käytännössä aina. Vaihtoehdot:
   (a) ei pakollista HITL:ää, vertailu vain tuomarin kautta (suositus), (b) aina pakollinen, (c) tuomari
   arvioi ensin mallien keskinäisen samanmielisyyden.
2. **Asteikko:** onko ±1 piste kiista vai ei? Suositus: tarkka yhtäsuuruus kiistaan, MAE vertailuun.
3. **Väliaikainen `Mukana` kiistassa:** enemmistö, ja tasapelissä mukaan (suositus, ettei kurssi katoa
   näkyvistä). Vaihtoehto on NULL eli odottaa.
4. **Mallikohtaiset asetukset:** riittääkö ajatteluponnistus, vai tarvitaanko mallikohtainen lämpötila tai eräkoko?
5. **Toistot:** ajetaanko jokainen malli useaan kertaan mallin sisäisen hajonnan mittaamiseksi?
   Tämä vaatisi `Ajo`-ulottuvuuden. Ei ensimmäiseen versioon.
6. **Raportti per malli:** generoidaanko kaikki osiot jokaisella mallilla, vai vain arviointeja tiivistävät
   osiot (kustannus)?
