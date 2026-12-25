-- Migraatio 032: vain vertailuun tarkoitettu malliasetelma (mallivertailu.md, "ei muutoksia" -ajo).
--
-- VainVertailu = 1: asetelman päätökset ja vastaukset tallentuvat (LlmLuokitus, Vastaukset),
-- mutta ne eivät vaikuta tutkimuksen tuloksiin eivätkä tee kiistoja.
ALTER TABLE TutkimusMalli ADD COLUMN VainVertailu TINYINT(1) NOT NULL DEFAULT 0;
