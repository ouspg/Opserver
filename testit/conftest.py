"""Yhteiset fixturet."""
from contextlib import ExitStack
from unittest.mock import MagicMock, patch
import pytest

_YHTEYDEN_AVAAJAT = ("_yhteiset", "kurssit", "tutkimukset", "luokitukset", "vastaukset", "listayhdistys",
                     "raportti", "testimallit", "malliasetelmat", "llmluokitukset")


@pytest.fixture
def mock_yhteys():
    """Mockattu tietokantayhteys: (yht, kursori). Patchataan jokaiseen moduuliin, joka
    avaa yhteyden itse (mallit on jaettu aihepiireittäin, ks. tietokanta/mallit.py)."""
    yht = MagicMock()
    kursori = MagicMock()
    yht.__enter__ = MagicMock(return_value=yht)
    yht.__exit__ = MagicMock(return_value=False)
    yht.cursor.return_value.__enter__ = MagicMock(return_value=kursori)
    yht.cursor.return_value.__exit__ = MagicMock(return_value=False)
    with ExitStack() as pino:
        for moduuli in _YHTEYDEN_AVAAJAT:
            pino.enter_context(patch(f"tietokanta.{moduuli}.yhteys", return_value=yht))
        yield yht, kursori


@pytest.fixture
def oletusasetelma():
    """Tutkimuksen ensisijainen malliasetelma ilman kantaa (LLM-vaiheiden testit)."""
    asetelmat = [{"TMID": 1, "Malli": "m", "Nimi": "m"}]
    # julkisivu (mallit.hae_asetelmat) on oma nimisidontansa → patchataan molemmat
    with patch("tietokanta.malliasetelmat.hae_asetelmat", return_value=asetelmat) as hae, \
         patch("tietokanta.mallit.hae_asetelmat", return_value=asetelmat):
        yield hae
