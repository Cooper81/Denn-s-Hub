# Copyright (c) 2026 Cooper81 - MIT License
"""First boot of a flashed image: every Pi gets its own token, an existing one is never overwritten."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "firstboot.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("bash") and (shutil.which("python3") or shutil.which("python"))),
                                reason="needs bash and python3")


def run(tmp_path, config_text, marker=True):
    conf, boot, mark = tmp_path / "config.yaml", tmp_path / "boot", tmp_path / "firstboot"
    boot.mkdir()
    conf.write_text(config_text, encoding="utf-8")
    if marker:
        mark.write_text("")
    env = {**os.environ, "DENNSHUB_CONF": str(conf), "DENNSHUB_MARK": str(mark), "DENNSHUB_BOOT": str(boot)}
    if not shutil.which("python3"):  # the script calls python3
        shim = tmp_path / "bin"
        shim.mkdir()
        (shim / "python3").write_text(f'#!/bin/sh\nexec "{shutil.which("python")}" "$@"\n')
        (shim / "python3").chmod(0o755)
        env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
    subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True)
    return conf, boot, mark


def test_token_is_created_once_and_written_next_to_the_config(tmp_path):
    conf, boot, mark = run(tmp_path, 'auth:\n  token: ""           # set by install.sh\nmode: real\n')
    token = re.search(r'^  token: "([0-9a-f]{48})"', conf.read_text(), re.M).group(1)
    assert (boot / "dennshub-token.txt").read_text(encoding="utf-8").count(token) == 1
    assert not mark.exists()  # runs only once
    assert "mode: real" in conf.read_text()


def test_existing_token_is_kept(tmp_path):
    conf, boot, _ = run(tmp_path, 'auth:\n  token: "meinvorhandenes"\n')
    assert 'token: "meinvorhandenes"' in conf.read_text()


def test_without_marker_nothing_happens(tmp_path):
    conf, boot, _ = run(tmp_path, 'auth:\n  token: ""\n', marker=False)
    assert 'token: ""' in conf.read_text() and not (boot / "dennshub-token.txt").exists()
