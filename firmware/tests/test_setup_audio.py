# Copyright (c) 2026 Cooper81 - MIT License
"""Sound to the monitor: finds the HDMI card of the connected port (kernel ids like vc4hdmi0, as on the Pi 4)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "setup-audio.sh"
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")

# /proc/asound/cards of a Raspberry Pi 4 with Trixie (copied from a real Pi)
CARDS = """ 0 [Headphones     ]: bcm2835_headpho - bcm2835 Headphones
                      bcm2835 Headphones
 1 [vc4hdmi0       ]: vc4-hdmi - vc4-hdmi-0
                      vc4-hdmi-0
 2 [vc4hdmi1       ]: vc4-hdmi - vc4-hdmi-1
                      vc4-hdmi-1
"""


def run(tmp_path, connected, cards=CARDS, existing=None):
    drm = tmp_path / "drm"
    for name, status in (("card1-HDMI-A-1", "disconnected"), ("card1-HDMI-A-2", "disconnected")):
        (drm / name).mkdir(parents=True)
        (drm / name / "status").write_text(connected.get(name, status) + "\n")
    cards_file, conf = tmp_path / "cards", tmp_path / "asound.conf"
    cards_file.write_text(cards)
    if existing is not None:
        conf.write_text(existing)
    env = {**os.environ, "DENNSHUB_DRM": str(drm), "DENNSHUB_CARDS": str(cards_file), "DENNSHUB_ASOUND": str(conf)}
    out = subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True, text=True).stdout
    return conf, out


def test_port_1_uses_the_first_hdmi_card(tmp_path):
    conf, out = run(tmp_path, {"card1-HDMI-A-1": "connected"})
    assert conf.read_text() == "defaults.pcm.card 1\ndefaults.ctl.card 1\n" and "Karte 1" in out


def test_port_2_uses_the_second_hdmi_card(tmp_path):
    conf, _ = run(tmp_path, {"card1-HDMI-A-2": "connected"})
    assert conf.read_text() == "defaults.pcm.card 2\ndefaults.ctl.card 2\n"


def test_older_card_names_with_dashes_work_too(tmp_path):
    cards = CARDS.replace("vc4hdmi0       ", "vc4-hdmi-0     ").replace("vc4hdmi1       ", "vc4-hdmi-1     ")
    conf, _ = run(tmp_path, {"card1-HDMI-A-1": "connected"}, cards=cards)
    assert "card 1" in conf.read_text()


def test_nothing_connected_changes_nothing(tmp_path):
    conf, out = run(tmp_path, {})
    assert not conf.exists() and "kein HDMI-Monitor" in out


def test_an_existing_file_is_never_overwritten(tmp_path):
    conf, out = run(tmp_path, {"card1-HDMI-A-1": "connected"}, existing="defaults.pcm.card 2\n")
    assert conf.read_text() == "defaults.pcm.card 2\n" and "existiert bereits" in out


def test_missing_hdmi_card_changes_nothing(tmp_path):
    conf, _ = run(tmp_path, {"card1-HDMI-A-1": "connected"}, cards=CARDS.split(" 1 [")[0])
    assert not conf.exists()
