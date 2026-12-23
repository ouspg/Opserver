-- Migraatio 030: Sisun vaihteleva laajuus Opintopisteisiin ("3" → "3–5", #142).
--
-- Haku tallensi vain credits.min:n, mutta koko KORI-JSON on KurssiKuvaus.OpsKuvaus:ssa.
-- Sama muoto kuin tiedonhaku/sisulukija.py. Vain data, idempotentti: koskee vain rivejä,
-- joiden vaihteluväli puuttuu. IF(JSON_VALID): JSON_EXTRACT kaatuisi rikkinäiseen
-- JSONiin. Peppi-rivit rajautuvat pois (niiden credits on luku, ei min/max-olio).
SET NAMES utf8mb4;

UPDATE Kurssi k
JOIN (SELECT KID, JSON_EXTRACT(IF(JSON_VALID(OpsKuvaus), OpsKuvaus, NULL), '$.credits.min') AS Pienin,
             JSON_EXTRACT(IF(JSON_VALID(OpsKuvaus), OpsKuvaus, NULL), '$.credits.max') AS Suurin
      FROM KurssiKuvaus) laajuus ON laajuus.KID = k.KID
SET k.Opintopisteet = CONCAT(Pienin, '–', Suurin)
WHERE Pienin <> Suurin
  AND JSON_TYPE(Pienin) <> 'NULL' AND JSON_TYPE(Suurin) <> 'NULL'
  AND NOT (k.Opintopisteet <=> CONCAT(Pienin, '–', Suurin));
