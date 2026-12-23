"""Abstrakti kantaluokka opinto-opaslukijoille (Peppi, Sisu)."""
import os
import time
from abc import ABC, abstractmethod

import requests


def laajuusvali(pienin, suurin) -> str | None:
    """Laajuus tekstinä: "3–5", tai yksi luku jos rajat ovat samat tai toinen puuttuu."""
    rajat = dict.fromkeys(r for r in (pienin, suurin) if r is not None)
    return "–".join(map(str, rajat)) or None


class OpsLukija(ABC):
    def __init__(self, korkeakoulu: dict):
        self.korkeakoulu = korkeakoulu
        self.viive = float(os.getenv("CRAWL_DELAY_SECONDS", 2))

    def _hae_json(self, url: str, viive: bool = True):
        """Kohtelias HTTP GET: odottaa viiveen (oletuksena) ja palauttaa JSON-vastauksen."""
        if viive:
            time.sleep(self.viive)
        vastaus = requests.get(url, timeout=30)
        vastaus.raise_for_status()
        return vastaus.json()

    @abstractmethod
    def hae_kurssit(self, kausi: str) -> tuple[int, int]:
        """Hakee kaikki kurssit opinto-oppaasta ja tallentaa tietokantaan.

        Palauttaa (tallennettu, ohitettu) -tuplen.
        """
