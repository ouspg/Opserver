"""Opintopisteiden vaihteluväli ("3–5"): järjestys listoissa ja migraatio 030 oikeaa
MySQL:ää vasten. Ajetaan ./testit/selaintesti.sh:lla."""
import json

from testit.selain.conftest import JUURI, _aja_migraatio
from testit.selain.siemen import SLUG

API = f"/api/tutkimukset/{SLUG}/luokitukset"


def _alaraja(op):
    return float(op.split("–")[0])


def test_op_jarjestys_on_numeerinen_vaihteluvalillakin(kayttaja):
    """Palvelimen (SQL) ja selaimen (JS) op-järjestys: alarajan mukaan, 10 viimeisenä."""
    s = kayttaja("/kurssit")
    s.wait_for_function("!kurssit_kesken && kaikki_kurssit.length > 0")
    for suunta in ("nouseva", "laskeva"):
        s.click(f"#s-kurssit th[data-jarjesta=op] .jarjesta-nappi[data-suunta={suunta}]")
        selain = s.evaluate("kurssit_jarjestyksessa.map((k) => k.Opintopisteet)")
        kurssit = []
        while sivu := s.evaluate(f"haeJson('{API}?tila=hylätty&jarjesta=op&suunta={suunta}"
                                 f"&koko=100&sivu={len(kurssit) // 100}')"):
            kurssit += sivu
            if len(sivu) < 100:
                break
        palvelin = [k["Opintopisteet"] for k in kurssit]
        assert len({k["KID"] for k in kurssit}) == len(kurssit) > 100   # vakaa sivutus: ei toistoja
        for lista in (selain, palvelin):
            assert {"3–5", "10"} <= set(lista)
            arvot = [_alaraja(op) for op in lista]
            assert arvot == sorted(arvot, reverse=suunta == "laskeva")


def test_migraatio_030_korjaa_sisu_rivit_tallennetusta_jsonista(kantakursori):
    from tiedonhaku.sisulukija import SisuLukija
    k = kantakursori
    rivit = {  # LahdeId: (Opintopisteet ennen, OpsKuvaus, jälkeen)
        "vali": ("3", {"credits": {"min": 3, "max": 5}}, "3–5"),
        "desimaali": ("2.5", {"credits": {"min": 2.5, "max": 5}}, "2.5–5"),
        "tyhja-op": (None, {"credits": {"min": 0, "max": 5}}, "0–5"),
        "valmis": ("3–5", {"credits": {"min": 3, "max": 5}}, "3–5"),
        "sama": ("5", {"credits": {"min": 5, "max": 5.0}}, "5"),
        "max-null": ("5", {"credits": {"min": 5, "max": None}}, "5"),
        "max-puuttuu": ("5", {"credits": {"min": 5}}, "5"),
        "credits-null": (None, {"credits": None}, None),
        "peppi": ("5.0", {"credits": 5.0, "minCredits": 3, "maxCredits": 5}, "5.0"),
        "rikki": ("3", '{"credits": {"min": 3, "max"', "3"),
        "teksti": ("3", "Pelkkää tekstiä", "3"),
        "null": ("3", None, "3"),
    }
    try:
        for avain, (op, kuvaus, _) in rivit.items():
            k.execute("INSERT INTO Kurssi (KKID, LahdeId, KurssiNimi, Opintopisteet, Opetusvuosi) "
                      "VALUES (1, %s, 'x', %s, '1999-2000')", (avain, op))
            k.execute("INSERT INTO KurssiKuvaus (KID, OpsKuvaus) VALUES (%s, %s)",
                      (k.lastrowid, json.dumps(kuvaus) if isinstance(kuvaus, dict) else kuvaus))
        sql = (JUURI / "tietokanta/migraatio_030.sql").read_text()
        for _ in range(2):   # idempotentti
            _aja_migraatio(k, sql)
            k.execute("SELECT LahdeId, Opintopisteet FROM Kurssi WHERE Opetusvuosi = '1999-2000'")
            assert dict(k.fetchall()) == {a: jalkeen for a, (_, _, jalkeen) in rivit.items()}
        # Sama muoto kuin uudessa haussa
        lukija = SisuLukija({"KKID": 1, "OpsOsoite": "https://example.invalid"})
        for avain in ("vali", "desimaali", "tyhja-op", "sama", "max-null", "max-puuttuu"):
            assert lukija._jasenna_kurssi(rivit[avain][1], {})["opintopisteet"] == rivit[avain][2]
    finally:
        k.execute("DELETE FROM Kurssi WHERE Opetusvuosi = '1999-2000'")
