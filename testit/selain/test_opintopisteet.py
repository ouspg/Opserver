"""Opintopisteiden vaihteluväli ("3–5"): järjestys listoissa oikeaa MySQL:ää
vasten. Ajetaan ./testit/selaintesti.sh:lla."""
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
