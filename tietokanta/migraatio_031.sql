-- Migraatio 031: KurssiKuvaus.RyhmaId = Sisun kurssin groupId kuvaus-JSONista (#143).
--
-- Sisun muodolliset esitiedot viittaavat kursseihin groupId:llä, mutta Kurssi.LahdeId
-- on toteutuksen id. Ilman indeksiä yhden LLM-erän nimien haku jäsentää jokaisen
-- kuvauksen (32 000 kurssia: ~6 s / erä), indeksillä haku vie muutaman millisekunnin.
-- Laskettu sarake: täyttyy itsestään, ei erillistä tallennusta. JSON_VALID, koska
-- kuvaus voi olla pelkkää tekstiä. Yksi ALTER → uudelleenajo on duplikaattina ohitettava.
ALTER TABLE KurssiKuvaus
    ADD COLUMN RyhmaId VARCHAR(100) GENERATED ALWAYS AS
        (IF(JSON_VALID(OpsKuvaus), JSON_UNQUOTE(JSON_EXTRACT(OpsKuvaus, _utf8mb4'$.groupId')), NULL)) VIRTUAL,
    ADD KEY idx_ryhma (RyhmaId);
