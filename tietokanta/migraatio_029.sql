-- Migraatio 029: arviointivastaukset malliasetelmittain (mallivertailu.md, vaihe 4).
--
-- TMID = vastauksen antanut asetelma, ihmisen rivillä NULL (Malli IS NULL säilyy
-- ihmisen rivin tunnisteena). COALESCE uniikkiavaimessa: NULL-arvot eivät muuten
-- törmäisi toisiinsa ja ihmisen oman korjauksen päivitys loisi uuden rivin.
ALTER TABLE Vastaukset
    ADD COLUMN TMID INT DEFAULT NULL AFTER TID,
    DROP INDEX uniikki_kys_kid_kayttaja,
    ADD UNIQUE KEY uniikki_kys_kid_kayttaja_tmid (KysID, KID, KayttajaNimi, (COALESCE(TMID, 0))),
    ADD KEY TMID (TMID),
    ADD CONSTRAINT Vastaukset_ibfk_4 FOREIGN KEY (TMID) REFERENCES TutkimusMalli (TMID) ON DELETE CASCADE;

-- Nykyiset LLM-vastaukset: asetelma saman mallin mukaan, muuten ensisijainen (kuten 028).
UPDATE Vastaukset v
SET v.TMID = (SELECT tm.TMID FROM TutkimusMalli tm WHERE tm.TID = v.TID
              ORDER BY tm.Malli <=> v.Malli DESC, tm.Jarjestys, tm.TMID LIMIT 1)
WHERE v.Malli IS NOT NULL AND v.TMID IS NULL;
