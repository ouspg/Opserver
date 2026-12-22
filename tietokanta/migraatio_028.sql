-- Migraatio 028: LLM-luokitukset malliasetelmittain (mallivertailu.md, vaihe 2).
--
-- LlmLuokitus = yhden asetelman raakapäätös kurssista. Kurssiluokitus on yhä
-- lopullisen päätöksen rivi; LlmMukanaLkm/LlmLkm = montako asetelmaa otti
-- mukaan / vastasi. Asetelmien erimielisyys → Kurssiluokitus.Mukana = NULL.
-- Malli = rivin todellinen malli: vanhoilla riveillä se voi poiketa asetelmasta.
CREATE TABLE IF NOT EXISTS LlmLuokitus (
    TID               INT NOT NULL,
    KID               INT NOT NULL,
    TMID              INT NOT NULL,
    Mukana            TINYINT(1) NOT NULL,
    Luokitteluperuste TEXT,
    Malli             VARCHAR(120) DEFAULT NULL,
    Kehotetiiviste    VARCHAR(64) DEFAULT NULL,
    Aikaleima         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (TID, KID, TMID),
    KEY KID (KID),
    KEY TMID (TMID),
    CONSTRAINT LlmLuokitus_ibfk_1 FOREIGN KEY (TID) REFERENCES Tutkimus (TID) ON DELETE CASCADE,
    CONSTRAINT LlmLuokitus_ibfk_2 FOREIGN KEY (KID) REFERENCES Kurssi (KID) ON DELETE CASCADE,
    CONSTRAINT LlmLuokitus_ibfk_3 FOREIGN KEY (TMID) REFERENCES TutkimusMalli (TMID) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE Kurssiluokitus
    ADD COLUMN LlmMukanaLkm INT DEFAULT NULL,
    ADD COLUMN LlmLkm INT DEFAULT NULL;

-- Nykyiset LLM-päätökset: asetelma saman mallin mukaan, muuten ensisijainen.
-- Tekoälyn alkuperäinen tila = ensimmäisen HITL-korjauksen vastakohta.
-- Pois jäävät meta-suodatuksen päätökset ('meta:…', myös ihmisen suoraan
-- ratkaisemat LLM:ää odottaneet) ja kehotteettoman luokittelun rivit (Malli '').
INSERT IGNORE INTO LlmLuokitus (TID, KID, TMID, Mukana, Luokitteluperuste, Malli, Kehotetiiviste)
SELECT r.TID, r.KID, r.TMID, r.Mukana, r.Luokitteluperuste, r.Malli, r.Kehotetiiviste
FROM (
    SELECT kl.TID, kl.KID, kl.Luokitteluperuste, kl.Malli, kl.Kehotetiiviste,
           COALESCE(1 - eka.UusiTila, kl.Mukana) AS Mukana,
           (SELECT tm.TMID FROM TutkimusMalli tm WHERE tm.TID = kl.TID
            ORDER BY tm.Malli <=> kl.Malli DESC, tm.Jarjestys, tm.TMID LIMIT 1) AS TMID
    FROM Kurssiluokitus kl
    LEFT JOIN (SELECT TID, KID, MIN(HID) AS HID FROM HitlKorjaus GROUP BY TID, KID) h
           ON h.TID = kl.TID AND h.KID = kl.KID
    LEFT JOIN HitlKorjaus eka ON eka.HID = h.HID
    WHERE COALESCE(LEFT(kl.Luokitteluperuste, 5), '') <> 'meta:'
      AND (kl.Malli IS NULL OR kl.Malli <> '')
) r
WHERE r.Mukana IS NOT NULL AND r.TMID IS NOT NULL;

UPDATE Kurssiluokitus kl
JOIN LlmLuokitus l ON l.TID = kl.TID AND l.KID = kl.KID
SET kl.LlmMukanaLkm = l.Mukana, kl.LlmLkm = 1
WHERE kl.LlmLkm IS NULL;
