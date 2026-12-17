# Copyright (c) 2026 Cooper81 - MIT License
"""dennshub-setup.txt on the SD card: parsing, Wi-Fi file, validation, and that no password ever lands in the log."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "setup-from-boot.sh"
TEMPLATE = ROOT / "scripts" / "dennshub-setup.template.txt"
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


def run(tmp_path, text, newline="\n"):
    setup, log, nm = tmp_path / "dennshub-setup.txt", tmp_path / "dennshub-setup.log", tmp_path / "nm"
    setup.write_bytes(text.replace("\n", newline).encode("utf-8"))
    env = {**os.environ, "DENNSHUB_SETUP": str(setup), "DENNSHUB_SETUP_LOG": str(log), "DENNSHUB_NM_DIR": str(nm),
           "DENNSHUB_SETUP_TEMPLATE": str(TEMPLATE), "DENNSHUB_DRYRUN": "1"}
    subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True)
    return setup, (log.read_text(encoding="utf-8") if log.exists() else ""), nm


GOOD = "USER=denn\nPASSWORD=geheim1234\nSSH=yes\nWIFI_SSID=Mein WLAN\nWIFI_PASSWORD=wlanpass99\nWIFI_COUNTRY=de\n"


def test_template_is_a_noop(tmp_path):
    setup, log, nm = run(tmp_path, TEMPLATE.read_text(encoding="utf-8"))
    assert log == "" and not nm.exists()


def test_user_ssh_and_wifi_are_set_up_and_the_file_is_emptied(tmp_path):
    setup, log, nm = run(tmp_path, GOOD)
    assert "Benutzer denn einrichten" in log and "SSH einschalten" in log and "WLAN Mein WLAN eingerichtet" in log
    assert "Fertig" in log
    assert setup.read_text(encoding="utf-8") == TEMPLATE.read_text(encoding="utf-8")  # credentials removed
    conn = (nm / "dennshub-wifi.nmconnection").read_text(encoding="utf-8")
    assert "ssid=Mein WLAN" in conn and "psk=wlanpass99" in conn and "key-mgmt=wpa-psk" in conn


def test_passwords_never_appear_in_the_log(tmp_path):
    _, log, _ = run(tmp_path, GOOD)
    assert "geheim1234" not in log and "wlanpass99" not in log


def test_windows_line_endings_and_odd_spacing_are_fine(tmp_path):
    setup, log, nm = run(tmp_path, "  user =  denn \nPassword= geheim1234\nssh=YES\n", newline="\r\n")
    assert "Benutzer denn einrichten" in log and "SSH einschalten" in log and "Fertig" in log


@pytest.mark.parametrize("text,msg", [
    ("USER=Denn\nPASSWORD=geheim1234\n", "USER"),            # capital letter
    ("USER=de nn\nPASSWORD=geheim1234\n", "USER"),
    ("USER=denn\nPASSWORD=kurz\n", "PASSWORD"),
    ("USER=denn\nPASSWORD=geheim1234\nSSH=yes\nSSH_KEY=kein schluessel\n", "SSH_KEY"),
    ("WIFI_SSID=x\nWIFI_PASSWORD=kurz\n", "WIFI_PASSWORD"),
    ("WIFI_SSID=x\nWIFI_COUNTRY=Deutschland\n", "WIFI_COUNTRY"),
])
def test_mistakes_are_reported_and_the_file_is_kept_for_correction(tmp_path, text, msg):
    setup, log, _ = run(tmp_path, text)
    assert "FEHLER" in log and msg in log
    assert setup.read_text(encoding="utf-8") == text  # not emptied: the user can fix it
    assert "nicht geleert" in log


def test_open_wifi_without_password_and_valid_ssh_key(tmp_path):
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabc user@pc"
    setup, log, nm = run(tmp_path, f"USER=denn\nPASSWORD=geheim1234\nSSH=yes\nSSH_KEY={key}\nWIFI_SSID=Offen\n")
    assert "SSH-Schluessel eintragen" in log and "Fertig" in log
    assert "wifi-security" not in (nm / "dennshub-wifi.nmconnection").read_text(encoding="utf-8")


def test_the_script_can_never_block_the_boot():
    # a blocking "systemctl start" here deadlocked the first boot (ssh waits for the network, the network waits for us)
    script = SCRIPT.read_text(encoding="utf-8")
    assert "enable --now" not in script and "--no-block start ssh" in script
    unit = (ROOT / "packaging" / "systemd" / "dennshub-setup.service").read_text(encoding="utf-8")
    assert "TimeoutStartSec=" in unit and "Type=oneshot" in unit


def test_ssh_stays_off_unless_asked(tmp_path):
    _, log, _ = run(tmp_path, "USER=denn\nPASSWORD=geheim1234\nSSH=no\n")
    assert "SSH einschalten" not in log and "SSH bleibt aus" in log
