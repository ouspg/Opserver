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

**Vertailun yksikkö on malliasetelma, ei malli-id.** Asetelma tarkoittaa yhdistelmää
malli + ajatteluponnistus + lämpötila. Järjestelmä ei päätä, mitä vertaillaan: sama malli voi
olla tutkimuksessa useana asetelmana, jolloin verrataan esimerkiksi ajatteluponnistuksen tai
lämpötilan vaikutusta. Jatkossa tässä dokumentissa "malli" tarkoittaa asetelmaa
(`TutkimusMalli`-riviä, `TMID`), ellei puhuta erikseen malli-id:stä.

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
CREATE TABLE TutkimusMalli (                  -- yksi rivi = yksi malliasetelma
  TMID int NOT NULL AUTO_INCREMENT PRIMARY KEY,
  TID int NOT NULL,
  Malli varchar(120) NOT NULL,                -- OpenRouter-id, esim. "openai/gpt-oss-120b"
  Ajatteluponnistus varchar(16) DEFAULT NULL, -- NULL = mallin oletus (ei lähetetä)
  Lampotila decimal(3,2) DEFAULT NULL,        -- NULL = tarjoajan oletus (ei lähetetä)
  Nimi varchar(200) NOT NULL,                 -- "malli · ponnistus · T0.7" (vain poikkeavat)
  Jarjestys int NOT NULL DEFAULT 0,           -- 0 = ensisijainen
  UNIQUE KEY (TID, Nimi),                     -- NULL-sarakkeet eivät kelpaa UNIQUE-avaimeen
  FOREIGN KEY (TID) REFERENCES Tutkimus(TID) ON DELETE CASCADE
);
-- vaiheessa 8: ALTER TABLE Tutkimus ADD COLUMN RaporttiKaikilla tinyint(1) NOT NULL DEFAULT 0
```

- Mallikohtaisia asetuksia ovat malli-id, ajatteluponnistus ja lämpötila. **Eräkoko on yhteinen**
  kaikille asetelmille vertailukelpoisuuden vuoksi, ja se kirjataan.
- Asetelman asetukset ovat lukittuja sen jälkeen, kun asetelmalla on tuloksia. Muuttaminen tarkoittaa
  uutta asetelmaa, sillä muuten saman `TMID`:n alle sekoittuisi eri asetuksilla tuotettuja vastauksia.
  Vanhan asetelman voi poistaa, jolloin sen tulokset poistuvat (CASCADE). CLIUI kysyy vahvistuksen.
- Kaikki mallikohtaiset tulostaulut viittaavat `TMID`:hen (FK, ON DELETE CASCADE). Malli-id:tä ei
  käytetä avaimena, koska sama malli voi esiintyä useassa asetelmassa.
- Migraatio 027 (toteutettu, PR #151) antaa jokaiselle olemassa olevalle tutkimukselle tuotannon
  nykyiset asetukset: `google/gemini-3.1-flash-lite`, ponnistus `low`, lämpötila NULL. Ajot jatkuvat
  siis samoin. Arvot on kirjoitettu migraatioon, koska SQL ei näe `.env`:iä. Yleisintä datan mallia ei
  käytetä, koska se voisi vaihtaa uudelleenajojen mallin. Tulosrivien todellinen malli on niiden
  omassa `Malli`-sarakkeessa. Vaiheen 2 `LlmLuokitus`-täytön pitää liittää vanhat rivit asetelmaan
  rivin `Malli`-arvon mukaan, ja tarvittaessa sitä varten luodaan oma historia-asetelma.
- **Ensisijainen malli** (`Jarjestys = 0`) tekee yhteiset apukutsut, joita ei vertailla:
  listasynonyymit (`raportti/listasynonyymit.py`) ja raportin vertailuosion proosan.
- Yleisiksi (`.env`) jäävät: `LLM_PROVIDER`, `LLM_API_KEY`, tahdistus, rinnakkaisuus ja
  `LLM_MAX_TOKENIT`. Ne ovat ajoasetuksia, eivät koeasetelman muuttujia.
  `LLM_MAX_TOKENIT` on alkuraja: jos vastaus katkeaa siihen, `kutsu.py` nostaa mallin rajan
  nelinkertaiseksi (enintään 65 536 tai mallin oma katto) ja uusii pyynnön.
  `.env`:n `LLM_MODEL` jää vain uuden tutkimuksen oletukseksi.
- `llm/kutsu.py`: `kysy(..., asetelma: dict)` on pakollinen parametri (malli, ponnistus, lämpötila),
  eikä malli enää tule ympäristöstä. `reasoning` ja `temperature` lähetetään vain, kun ne on asetettu.
  Backoff- ja tahdistustila pidetään malli-id-kohtaisena (`dict[malli]`), koska rajat ovat mallikohtaisia
  eivätkä asetelmakohtaisia, jotta hidas ilmaismalli ei jarruta muita. (Vaihe 1: yhteinen tila
  säilyy, koska asetelmat ajetaan peräkkäin. Tila muutetaan mallikohtaiseksi vasta, jos asetelmia ajetaan rinnakkain.)
- Apukutsut, joita ei vertailla (listasynonyymit), käyttävät ensisijaista asetelmaa.
- `mallitiedot.tarkista_malli()` tarkistaa kaikki tutkimuksen mallit ennen ajoa.
- **CLIUI** (`tutkimusnaytto.py` / `asetuksetnaytto.py`): tutkimuslomakkeessa on asetelmalista.
  Asetelma lisätään valitsemalla malli OpenRouterin `/models`-listasta (`hae_mallit()` on jo olemassa
  ja tuo myös hinnat ja tiedon siitä, tukeeko malli `reasoning`/`temperature`-parametreja), minkä
  jälkeen valitaan ponnistus ja lämpötila. Asetelmia voi poistaa ja järjestää.
- **WebUI** (tiedot-sivu): näyttää tutkimuksen mallit.

**Kutsukirjanpito** tehdään heti tässä vaiheessa, koska jokainen myöhempi ajo tarvitsee sitä julkaisuun:

```sql
CREATE TABLE LlmKutsu (
  LKID int AUTO_INCREMENT PRIMARY KEY,
  TID int NOT NULL, TMID int DEFAULT NULL,   -- NULL = tuomari tai muu asetelmaton kutsu
  Malli varchar(120) NOT NULL,
  Vaihe enum('luokittelu','arviointi','raportti','tuomari','apu') NOT NULL,
  Tarjoaja varchar(120),              -- OpenRouterin vastauksen "provider" (kvantisointi vaihtelee!)
  TokenitSisaan int, TokenitUlos int, TokenitAjattelu int,
  Kustannus decimal(12,6),            -- usage.cost (pyyntöön usage:{include:true})
  KestoMs int, Onnistui tinyint(1) NOT NULL,
  Aikaleima datetime DEFAULT CURRENT_TIMESTAMP,
  KEY (TID, TMID, Vaihe)
);
```

`kutsu.py` palauttaa jo `usage`-tiedot (`hae_viimeisin_kaytto`). Kirjanpito tehdään yhdellä
INSERTillä per kutsu kutsujan pääsäikeessä, eikä tietokantaa käytetä säikeistä.

---

## 2. Usea malli ja vertailutila

- Kun mallien määrä on yksi, mikään WebUI- tai CLIUI-näkymä ei muutu, eikä kiistoja synny.
- Kun malleja on enemmän kuin yksi, vertailutila on päällä: kiistat, rinnakkaiset vastaukset,
  Mallivertailu-välilehti ja raportin vertailuosio tulevat käyttöön.
- **Vain vertailu** (`TutkimusMalli.VainVertailu`, migraatio 032): kun HITL on jo tehty, uudet mallit
  lisätään tutkimukseen tyypillä "vain vertailu" ja ajetaan CLIUI:n valinnalla "Aja mallivertailu
  (ei muutoksia tuloksiin)" (luokittelu ja arviointi erikseen). Päätökset ja vastaukset tallentuvat
  tauluihin `LlmLuokitus` ja `Vastaukset`, mutta tutkimuksen tulokset, kiistat, raportti ja WebUI eivät
  muutu (`tulosrivi_sql`). Tavallinen ajo ei aja vertailumalleja, eikä niiden määrä kytke yllä kuvattua
  usean mallin tilaa päälle. Tutkimuksen oman mallin voi lisätä myös vertailuun: alkuperäinen tulos säilyy.
- Uuden asetelman voi lisätä valmiiseen tutkimukseen. Ajot ovat idempotentteja ja
  asetelmakohtaisia, joten uudelleenajo ajaa vain uuden asetelman puuttuvat rivit.
- Toistoja (saman asetelman ajaminen useaan kertaan hajonnan mittaamiseksi) ei toteuteta ensimmäiseen
  versioon. Koska asetelma on vertailun yksikkö, toiston voi myöhemmin tehdä lisäämällä saman
  asetelman uudelleen (silloin `Nimi`-uniikkiuteen lisätään toistonumero).

---

## 3. LLM-vaiheet per malli

### Luokittelu

Uusi taulu sisältää mallien raakapäätökset. `Kurssiluokitus` jää **lopullisen päätöksen**
riviksi, jotta suppilo, listaukset, sivutus ja raportti toimivat ennallaan:

```sql
CREATE TABLE LlmLuokitus (
  TID int NOT NULL, KID int NOT NULL, TMID int NOT NULL,
  Mukana tinyint(1) NOT NULL, Luokitteluperuste text,
  Malli varchar(120),                         -- rivin todellinen malli (vanhat rivit)
  Kehotetiiviste varchar(64), Aikaleima datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (TID, KID, TMID), KEY (KID), KEY (TMID),
  FOREIGN KEY (TMID) REFERENCES TutkimusMalli(TMID) ON DELETE CASCADE
);
ALTER TABLE Kurssiluokitus
  ADD COLUMN LlmMukanaLkm int DEFAULT NULL,   -- montako mallia otti mukaan
  ADD COLUMN LlmLkm int DEFAULT NULL;         -- montako mallia vastasi
```

- `llmluokittelu.aja()` ajaa ensin malli kerrallaan, rinnakkain vasta jos tarve osoittautuu
  todelliseksi. Ehdokkaat ovat mallin kursseja, joilta puuttuu `LlmLuokitus`-rivi nykyisellä
  tiivisteellä (`hae_luokittelemattomat_kevyet(tid, tiiviste, tmid)`).
- Vertailussa ehdokkaita ovat myös ihmisen ratkaisemat kurssit, koska juuri niihin malleja verrataan.
  Yhden mallin tutkimuksessa niitä ei ajeta uudelleen (kuten ennenkin).
- Jokaisen erän jälkeen koostetaan samassa transaktiossa `Kurssiluokitus.LlmMukanaLkm/LlmLkm`
  (`tietokanta/llmluokitukset.py`), joten keskeytynyt ajo ei jätä tauluja eri tahtiin. Ihmisen päättämiin kursseihin `Mukana`-arvoa ei kosketa. Muille asetetaan yksimielinen päätös,
  tai **`Mukana = NULL`, jos asetelmat ovat eri mieltä** (kiista odottaa ihmistä, ks. luku 4).
- **Hyväksyntä (peukku) on vertailussa ihmisen päätös** siinä missä korjauskin: toinen malli ei tee
  hyväksytystä kurssista kiistaa eikä nollaa hyväksyntää.
- **Ihmisen päätökset säilyvät kaikissa uudelleenajoissa.** Meta-suodatuksen uusinta ("Kaikki") ohittaa
  ihmisen korjaamat ja hyväksymät kurssit, eikä uusi LLM-päätös nollaa hyväksyntää yhdenkään
  tutkimuksen kohdalla. Muiden kurssien LLM-päätökset meta-suodatus poistaa kaikilta asetelmilta.
- **Backfill** (migraatio): nykyiset LLM-päätökset kopioidaan tauluun `LlmLuokitus`
  alkuperäisellä tekoälytilalla, eli ensimmäisen `HitlKorjaus`-rivin käänteisellä, jos sellainen on.
  Meta-hylkäyksiä (`meta:`-peruste) ei kopioida, koska ne eivät ole LLM-päätöksiä eivätkä kuulu vertailuun.
  Rivi liitetään saman mallin asetelmaan, muuten ensisijaiseen, ja todellinen malli jää sarakkeeseen
  `LlmLuokitus.Malli`. Erillistä historia-asetelmaa ei luoda, koska se kytkisi vertailutilan päälle.
  Yhden mallin tutkimuksessa vanhat rivit kelpaavat sellaisinaan. Vertailussa toisella mallilla tai
  tuntemattomalla kehotteella tehdyt ajetaan uudelleen.
- `AiMukana` lasketaan jatkossa taulusta `LlmLuokitus` (yksimielinen päätös tai kiista plus jakauma)
  eikä enää HITL-historiasta päättelemällä.
- Testiajojen tauluihin (`Kurssiluokitus_testi`, `Vastaukset_testi`) ei kosketa. Niissä on jo
  `Malli`-sarake, ja ne ovat eräkoon viritystä eivätkä vertailua.

### Arviointi

`Vastaukset`-tauluun tulee useita LLM-rivejä per (kysymys, kurssi):

```sql
ALTER TABLE Vastaukset
  ADD COLUMN TMID int DEFAULT NULL,             -- NULL = ihmisen rivi
  ADD FOREIGN KEY (TMID) REFERENCES TutkimusMalli(TMID) ON DELETE CASCADE,
  DROP INDEX uniikki_kys_kid_kayttaja,
  ADD UNIQUE KEY uniikki_kys_kid_kayttaja_tmid (KysID, KID, KayttajaNimi, (COALESCE(TMID, 0)));
-- backfill: LLM-riveille TMID = saman mallin asetelma, muuten ensisijainen (migraatio 029)
```

Avaimessa on lauseke, koska NULL-arvoinen `TMID` (ihmisen rivi) ei osallistuisi
uniikkiuteen ja ihmisen upsert rikkoutuisi. `Malli`-sarake jää LLM-riville tiedoksi, joten
`Malli IS NULL` = ihmisen rivi -sääntö säilyy.

- `llmarviointi.aja()`: työ selvitetään per asetelma (`_selvita_tyot`) ja asetelmat ajetaan
  peräkkäin. Vertailussa mallit vastaavat myös ihmisen korjaamiin kysymyksiin, koska juuri niihin
  malleja verrataan. Yhden mallin tutkimuksessa ihmisen korjaamia ei ajeta (kuten ennenkin).
- Vertailussa kurssi on arvioitu, kun jokainen asetelma on vastannut jokaiseen kysymykseen
  (`_arvioimattomat_ehto`).
- **Hyväksytty vastaus säilyy:** ennen kuin LLM-rivi korvataan (uudelleenajo, testiajon siirto) tai
  poistetaan (asetelman poisto), hyväksytty vastaus kopioidaan ihmisen riviksi
  (`vastaukset.sailyta_hyvaksytyt`). Siinä on `HyvaksyjaNimi`, joten sitä ei lasketa korjaukseksi.
- Asetelman poisto poistaa sen muut arviointivastaukset (CLIUI kysyy vahvistuksen).
- `raportti/kysymystilastot.py` ja muut nykyiset tilastot käyttävät **lopullista vastausta**:
  ihmisen rivi, muuten ensisijaisen mallin rivi. Nykyinen raportti ei siis muutu.

### Raportti

```sql
ALTER TABLE RaporttiOsio ADD COLUMN TMID int NOT NULL,   -- backfill: ensisijainen asetelma
  ADD FOREIGN KEY (TMID) REFERENCES TutkimusMalli(TMID) ON DELETE CASCADE,
  DROP INDEX uniikki_tid_osio, ADD UNIQUE KEY uniikki_tid_osio_tmid (TID, OsioAvain, TMID);
```

`Tutkimus.RaporttiKaikilla` (asetus tutkimuslomakkeessa) ratkaisee, millä asetelmilla
`llmraportti.aja()` generoi osiot:
- 0 (oletus): vain ensisijaisella asetelmalla.
- 1: jokaisella asetelmalla samasta lähdeaineistosta. Lähdeaineisto on lopullinen HITL-korjattu tila,
  joten asetelmien proosaa voi verrata keskenään.

---

## 4. Luokittelu: kiistanalaiset kurssit (HITL-A)

**Kiistanalainen** tarkoittaa, että `0 < LlmMukanaLkm < LlmLkm` eikä kurssilla ole ihmisen päätöstä
(`HitlKorjaus`-riviä). Silloin `Kurssiluokitus.Mukana = NULL`. Tieto lasketaan SQL-lausekkeena
(`kiistanalainen_sql()` tiedostoon `_yhteiset.py`), jota kaikki listaus- ja laskentakyselyt käyttävät.

`Mukana IS NULL` tarkoittaa nyt suppilossa "odottaa LLM:ää" (`luokitus_suppilo_sql`, `OdottaaLLM`).
Suppiloon lisätään erillinen `Kiistanalainen`-sarake, ja `OdottaaLLM` rajataan muotoon
`Mukana IS NULL AND NOT kiistanalainen`. Muuten kiistat näkyisivät LLM-ajoa odottavina.
Tutkimuksen tilanne (CLIUI) ja raportin suppilo näyttävät kiistat omana rivinään.

**WebUI** (`luokitukset.js`, `kurssit.js`):
- Kiistanalainen kurssi näkyy **sekä Mukana- että Hylätty-listassa**. Listaehdon
  `tila=mukana` muoto on `Mukana = 1 OR kiistanalainen`, ja sama koskee hylättyjä.
  Paikannus ja määrät (`luokitusNakyma`, `hae_tutkimuksen_tilamaarat`) jakavat saman lausekkeen.
- Rivi on omalla värillään (`.kiista`) ja siinä on merkki **"LLM 3/7"** (mukaan ottaneet / kaikki).
  Merkki korvaa LLM-pylpyrän kaikilla riveillä, joilla on usean mallin päätös, myös ratkaistuilla.
- Merkin klikkaus avaa katselumodaalin (`naytaKatselumodaali` + ankkuri `data-lomake`).
  Modaalissa näkyy taulukko: malli, mukaan/pois, perustelu. Läsnäolo toimii ilmaiseksi samoilla palikoilla.
- Päätös tehdään olemassa olevalla HITL-korjauksella (`/hitl`, `tallenna_hitl_korjaus`).
  Kiistanalaisella rivillä on yksi nappi **Ratkaise**. Lomake näyttää mallien päätökset, ja päätös
  (mukaan tai pois) valitaan jaetussa kentässä, joten samaa kiistaa ratkovat näkevät saman valinnan.
  Päätös tallentuu historiaan, ja kiista poistuu. Kirjoitus on idempotentti kuten nyt.
- Uusi suodatin: **Kiistanalaiset (N)** tilanapeissa (`/kurssit-kiistanalaiset`). Nappi näkyy vain,
  kun näkymässä on kiistoja, joten yhden mallin tutkimus näyttää samalta kuin ennen.
- Mobiili: merkki ja Ratkaise-nappi ovat Perustelu-sarakkeessa kuten muutkin pylpyrät ja napit.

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
- `vapaa_teksti`: **ei koskaan kiistaa** eikä pakollista HITL:ää. Vapaat tekstit eroavat käytännössä
  aina. Asetelmien vapaatekstivastaukset arvioi konetuomari (luku 6) ihmisen oikeaa vastausta vasten
  niissä tapauksissa, joissa ihminen on antanut sellaisen.

Asteikossa mikä tahansa ero on kiista. Vertailussa raportoidaan lisäksi keskimääräinen
absoluuttinen virhe (MAE).

Kiistanalainen vastaus ilman ihmisen riviä estää etenemisen raporttiin ja tuomariajoon.
Raportin esto (`llmraportti.kiistaesto`, vaihe 4) tarkistetaan vasta lista-arvojen yhdistämisen
jälkeen, jotta kirjoitusasuerot eivät ole kiistoja. LLM-rivin hyväksyntä ei ratkaise kiistaa: se kertoo
vain, että näytetty vastaus kelpaa. Uudelleenajossa säilytetty hyväksyntä on ihmisen rivi ja ratkaisee sen. Vastaamatta jättänyt asetelma ei tee kiistaa.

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

1. Käyttäjä valitsee tuomarimallin OpenRouterin listasta sekä sen ponnistuksen ja lämpötilan.
   Tuomari saa olla myös vertailtava asetelma (sama malli-id). Silloin ohjelma varoittaa
   *self-preference bias* -riskistä, ja raportti mainitsee asian.
   `TuomariMalli` tallentaa koko asetelman kuvauksen.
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
(`GROUP BY TMID`), ei rivinoutoina. Yhteinen laskentamoduuli `raportti/mallivertailu.py`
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
- Jos `RaporttiKaikilla = 1`, jokainen asetelma tuottaa omat raporttiosionsa (luku 3).
  WebUI:n raporttisivulla on silloin asetelmavalitsin, ja oletuksena näytetään ensisijainen asetelma.
- Uusi osio **`mallivertailu`**: taulukot generoidaan deterministisesti moduulista
  `raportti/mallivertailu.py` (sama data kuin välilehdellä). Ensisijainen malli kirjoittaa
  tulkitsevan proosan, ja menetelmäkuvaus (`_menetelmatiedot`) listaa mallit, ajatteluponnistuksen,
  eräkoon, tarjoajat ja tuomarin.
- HITL-mittarit (`_HITL_SUUNTA_SQL`): ihmisen ratkaisema kiista ei ole LLM:n päätöksen kumoaminen.
  Vaiheen 2 jälkeen se lasketaan vielä kumoamiseksi, joten vertailututkimuksen raportin
  korjausosuuksiin ei voi luottaa ennen tätä vaihetta. `hae_kaytetyt_mallit` näyttää vain
  lopullisen rivin mallin.
- Tuoreustiiviste (`raporttitiiviste`) sisältää mallilistan ja tuomariarviot.

---

## Koeasetelma julkaisua varten (huomioitavaa)

- **Jäädytä syöte:** älä aja hakua koeajojen aikana, koska `KurssiKuvaus` päivittyisi kesken
  vertailun. Kehotteet pidetään samoina kaikille malleille (`Kehotetiiviste` sama), ja eräkoko on
  sama ja kirjataan.
- **Vertailu "ei muutoksia" -ajona (päätetty 25.12.2026, korvaa alla olevan järjestyksen ESR-tutkimuksessa):**
  kaikki vertailtavat mallit, myös alkuperäinen, lisätään tyypillä "vain vertailu". "Aja kaikki LLM-ajot
  uudelleen" -toimintoa ei käytetä, koska se merkitsee myös tutkimuksen omat tulokset uudelleen ajettaviksi.
- **Pohjatotuus (päätetty 25.12.2026):** HITL:n jälkeinen lopputila kaikille LLM:n luokittelemille kursseille.
  Ihmiset ovat sisällyttäneet mallin virheellisesti hylkäämät kurssit, joten myös hylkäys on pohjatotuutta.
- **Kaikki ajot uudelleen (päätetty 23.12.2026):** myös alkuperäinen malli ajetaan uudelleen, koska
  kurssiteksti on muuttunut (#141–#143) vaikka kehotetiiviste ei. Järjestys: lisää ensin kaikki
  asetelmat, valitse sitten CLIUI:n Luokittele-valikosta "Aja kaikki LLM-ajot uudelleen", aja luokittelu,
  ratkaise kiistat ja aja arviointi. Vertailussa mallit ajetaan myös ihmisen ratkaisemiin.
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
2. **Luokittelu per malli** (toteutettu, migraatio 028): `LlmLuokitus`, koostus, `AiMukana`, eteneminen estetty.
3. **WebUI: kiistanalaiset kurssit** (toteutettu; LLM k/N, modaali, suodatin, molemmat listat).
4. **Arviointi per malli** (toteutettu, migraatio 029): `Vastaukset`-avain, vastaustason kiistat, sivukohtainen haku.
   WebUI näyttää vaiheeseen 5 asti vain ensisijaisen mallin vastauksen eikä merkitse kiistoja.
5. **WebUI: rinnakkaiset vastaukset + peukut + valitse oikeaksi.**
6. **Arvioinnin arviointi** (CLIUI, täsmäys + tuomari + kalibrointi).
7. **Mallivertailu**: `raportti/mallivertailu.py`, API, välilehti. Tuotantokokoinen suorituskykymittaus.
8. **Raportti**: osiot per malli ja vertailuosio.

Vaiheet 1–3 tuottavat jo julkaisukelpoisen luokitteluvertailun. Arviointivertailu tulee vaiheista 4–7.

---

## Tehdyt päätökset (2026-12-22)

1. **Vertailun yksikkö on malliasetelma** (malli + ajatteluponnistus + lämpötila). Järjestelmä ei
   rajoita, mitä vertaillaan: sama malli voi olla mukana eri asetuksilla. Eräkoko on yhteinen kaikille.
2. **Vapaa teksti:** ei kiistaa eikä pakollista HITL:ää. Vertailu tehdään konetuomarin kautta.
3. **Asteikko:** mikä tahansa pisteero on kiista. Lisäksi raportoidaan MAE.
4. **Kiistanalaisen kurssin väliaikainen tila:** `Mukana = NULL` (odottaa ihmistä). Kurssi näkyy silti
   sekä Mukana- että Hylätty-listassa, ja suppilossa kiistat ovat oma rivinsä.
5. **Toistot:** eivät kuulu ensimmäiseen versioon.
6. **Raportin LLM-osiot:** asetus tutkimuksessa (`RaporttiKaikilla`): vain ensisijaisella asetelmalla
   tai kaikilla.
7. **Tuomari** saa olla vertailtava asetelma. CLIUI varoittaa, ja raportti mainitsee asian.
