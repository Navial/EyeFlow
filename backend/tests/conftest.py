import pytest

from flowmon.config import read_config
from flowmon.simulator import load_sim_config
from helpers import ROOT


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
