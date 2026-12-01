"""Las pruebas nunca leen ni escriben el config.json real del usuario (ajustes, claves, ducking…)."""

import pytest


@pytest.fixture(autouse=True)
def _config_aislado(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LEONRADIO_CONFIG", str(tmp_path_factory.mktemp("config") / "config.json"))   # carpeta aparte de la de cada prueba
