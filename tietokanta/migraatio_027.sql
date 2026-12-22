-- Migraatio 027: tutkimuskohtaiset malliasetelmat ja LLM-kutsujen kirjanpito
-- (mallivertailu.md, vaihe 1).
--
-- TutkimusMalli: yksi rivi = yksi malliasetelma (malli + ajatteluponnistus +
-- lämpötila). NULL-asetus = mallin/tarjoajan oletus (ei lähetetä). Uniikkius
-- Nimi-sarakkeella, koska NULL-sarakkeet eivät osallistu UNIQUE-avaimeen.
-- Jarjestys 0 = ensisijainen asetelma.
--
-- LlmKutsu: jokaisen LLM-kutsun tokenit, kustannus, kesto ja tarjoaja
-- (julkaisun kustannus- ja toistettavuustiedot). TMID NULL = asetelmaton kutsu.
CREATE TABLE IF NOT EXISTS TutkimusMalli (
    TMID              INT NOT NULL AUTO_INCREMENT,
    TID               INT NOT NULL,
    Malli             VARCHAR(120) NOT NULL,
    Ajatteluponnistus VARCHAR(16) DEFAULT NULL,
    Lampotila         DECIMAL(3,2) DEFAULT NULL,
    Nimi              VARCHAR(200) NOT NULL,
    Jarjestys         INT NOT NULL DEFAULT 0,
    PRIMARY KEY (TMID),
    UNIQUE KEY uniikki_tid_nimi (TID, Nimi),
    CONSTRAINT TutkimusMalli_ibfk_1 FOREIGN KEY (TID) REFERENCES Tutkimus (TID) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS LlmKutsu (
    LKID            INT NOT NULL AUTO_INCREMENT,
    TID             INT NOT NULL,
    TMID            INT DEFAULT NULL,
    Malli           VARCHAR(120) NOT NULL,
    Vaihe           VARCHAR(20) NOT NULL,
    Tarjoaja        VARCHAR(120) DEFAULT NULL,
    TokenitSisaan   INT DEFAULT NULL,
    TokenitUlos     INT DEFAULT NULL,
    TokenitAjattelu INT DEFAULT NULL,
    Kustannus       DECIMAL(12,6) DEFAULT NULL,
    KestoMs         INT DEFAULT NULL,
    Onnistui        TINYINT(1) NOT NULL,
    Aikaleima       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (LKID),
    KEY idx_tid_tmid_vaihe (TID, TMID, Vaihe),
    KEY TMID (TMID),
    CONSTRAINT LlmKutsu_ibfk_1 FOREIGN KEY (TID) REFERENCES Tutkimus (TID) ON DELETE CASCADE,
    CONSTRAINT LlmKutsu_ibfk_2 FOREIGN KEY (TMID) REFERENCES TutkimusMalli (TMID) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Jokaiselle olemassa olevalle tutkimukselle ensisijainen asetelma = se, jolla
-- tuotanto on tähän asti ajanut (.env: LLM_MODEL=google/gemini-3.1-flash-lite,
-- LLM_REASONING_EFFORT=low; lämpötilaa ei lähetetty → NULL). SQL ei näe .env:iä,
-- joten arvot on kirjattu tähän. Näin uudelleenajot jatkavat samalla mallilla;
-- yksittäisten tulosrivien todellinen malli on yhä niiden omassa Malli-sarakkeessa.
-- Nimi = muodosta_nimi(malli, 'low') (tietokanta/malliasetelmat.py).
-- Idempotentti: ei koske tutkimuksiin, joilla on jo asetelma.
INSERT INTO TutkimusMalli (TID, Malli, Ajatteluponnistus, Nimi, Jarjestys)
SELECT t.TID, 'google/gemini-3.1-flash-lite', 'low', 'google/gemini-3.1-flash-lite · low', 0
FROM Tutkimus t
WHERE NOT EXISTS (SELECT 1 FROM TutkimusMalli tm WHERE tm.TID = t.TID);
