# Copyright (c) 2026 Cooper81 - MIT License
"""Display control and the MQTT bridge, tested with a fake runner and a fake broker client (no hardware needed)."""
import copy
import json
import time

from fastapi.testclient import TestClient

from dennshub.config import DEFAULTS
from dennshub.display import DisplayController, parse_output_name
from dennshub.main import create_app
from dennshub.mqtt_bridge import MqttBridge

WLR = 'HDMI-A-1 "Waveshare 10.1 (HDMI-A-1)"\n  Modes:\n    1024x600 px, 60.000 Hz (preferred, current)\n'


def cfg(**over):
    c = copy.deepcopy(DEFAULTS)
    c.update(over)
    return c


class Runner:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, cmd):
        self.calls.append(cmd)
        if self.fail:
            raise RuntimeError("compositor not running")
        return WLR


class FakeMqtt:
    def __init__(self, conf):
        self.published, self.subscribed, self.will = [], [], None
        self.started = False

    def will_set(self, topic, payload, qos=0, retain=False): self.will = (topic, payload, retain)
    def reconnect_delay_set(self, **kw): pass
    def connect_async(self, host, port, keepalive=60): self.addr = (host, port)
    def loop_start(self): self.started = True
    def loop_stop(self): self.started = False
    def disconnect(self): pass
    def subscribe(self, topic, qos=0): self.subscribed.append(topic)
    def publish(self, topic, payload, qos=0, retain=False): self.published.append((topic, payload, retain))


class RC:  # paho "reason code"
    def __init__(self, failed): self.is_failure = failed


def test_parse_output_name():
    assert parse_output_name(WLR) == "HDMI-A-1"
    assert parse_output_name("") is None


def test_power_mode_switches_hdmi_output():
    run = Runner()
    d = DisplayController(cfg(mode="real"), runner=run)
    assert d.set(False) is True and d.on is False
    assert ["wlr-randr", "--output", "HDMI-A-1", "--off"] in run.calls
    assert d.set(False) is False  # no change
    d.set(True)
    assert run.calls[-1] == ["wlr-randr", "--output", "HDMI-A-1", "--on"]


def test_blank_mode_and_mock_mode_never_touch_the_output():
    for c in (cfg(mode="real", screen={"off_mode": "blank", "output": ""}), cfg(mode="mock")):
        run = Runner()
        DisplayController(c, runner=run).set(False)
        assert run.calls == []


def test_power_failure_is_not_fatal():
    d = DisplayController(cfg(mode="real"), runner=Runner(fail=True))
    d.set(False)
    assert d.on is False and "fehlgeschlagen" in d.error


def test_listeners_are_told_about_changes():
    seen = []
    d = DisplayController(cfg(mode="mock"))
    d.subscribe(seen.append)
    d.set(False); d.set(False); d.set(True)
    assert seen == [False, True]


def make_bridge(on_command):
    return MqttBridge({"host": "192.168.1.20", "port": 1883, "base_topic": "dennshub", "discovery_prefix": "homeassistant"},
                      "0.5.0", on_command, client_factory=FakeMqtt)


def test_discovery_state_and_availability_on_connect():
    b = make_bridge(lambda on: None)
    b.start()
    assert b.client.will == ("dennshub/status", "offline", True) and b.client.addr == ("192.168.1.20", 1883)
    b.client.on_connect(b.client, None, {}, RC(False), None)
    topics = {t: (p, r) for t, p, r in b.client.published}
    assert b.client.subscribed == ["dennshub/display/set", "dennshub/apps/stop"]
    stop_conf = json.loads(topics["homeassistant/button/dennshub_stop_apps/config"][0])
    assert stop_conf["command_topic"] == "dennshub/apps/stop" and stop_conf["payload_press"] == "PRESS"
    conf = json.loads(topics["homeassistant/switch/dennshub_display/config"][0])
    assert conf["command_topic"] == "dennshub/display/set" and conf["unique_id"] == "dennshub_display"
    assert conf["device"]["identifiers"] == ["dennshub"] and topics["homeassistant/switch/dennshub_display/config"][1] is True
    assert topics["dennshub/status"][0] == "online" and topics["dennshub/display/state"][0] == "ON"


def test_commands_on_off_and_garbage():
    got = []
    b = make_bridge(got.append)
    msg = lambda p: type("M", (), {"payload": p})()
    for payload in (b"OFF", b" on ", b"toggle", b""):
        b._on_message(None, None, msg(payload))
    assert got == [False, True]


def test_stop_apps_button():
    stopped = []
    b = MqttBridge({"host": "192.168.1.20"}, "0.7.0", lambda on: None, client_factory=FakeMqtt, on_stop_apps=lambda: stopped.append(1))
    msg = lambda topic, p: type("M", (), {"topic": topic, "payload": p})()
    b._on_message(None, None, msg("dennshub/apps/stop", b"PRESS"))
    b._on_message(None, None, msg("dennshub/apps/stop", b"nonsense"))
    b._on_message(None, None, msg("dennshub/display/set", b"OFF"))  # must not trigger the stop button
    assert stopped == [1]


def test_state_is_published_only_when_connected():
    b = make_bridge(lambda on: None)
    b.publish_display(False)
    assert b.client.published == []
    b.client.on_connect(b.client, None, {}, RC(False), None)
    assert ("dennshub/display/state", "OFF", True) in b.client.published  # remembered state on connect
    b.publish_display(True)
    assert b.client.published[-1] == ("dennshub/display/state", "ON", True)


def test_unreachable_broker_is_reported():
    b = make_bridge(lambda on: None)
    b.client.on_connect_fail(b.client, None)
    assert b.connected is False and "192.168.1.20:1883 nicht erreichbar" in b.error


def test_broker_refusal_is_reported():
    b = make_bridge(lambda on: None)
    b.client.on_connect(b.client, None, {}, RC(True), None)
    assert b.connected is False and "Broker lehnt ab" in b.error


def test_display_api_requires_token_from_network_and_updates_mqtt():
    c = cfg(mode="real")
    c["auth"] = {"token": "secret"}
    c["mqtt"] = {**c["mqtt"], "enabled": True, "host": "192.168.1.20"}
    fakes = []
    factory = lambda conf: fakes.append(FakeMqtt(conf)) or fakes[-1]
    with TestClient(create_app(c, mqtt_factory=factory, display_runner=Runner())) as net:
        b = net.app  # keep the app alive
        assert net.post("/api/display", json={"on": False}).status_code == 403
        r = net.post("/api/display", json={"on": False}, headers={"Authorization": "Bearer secret"})
        assert r.status_code == 200 and net.get("/api/display").json()["on"] is False
        assert net.get("/api/health").json()["display"]["on"] is False
        assert fakes[0].started and fakes[0].addr == ("192.168.1.20", 1883)
        fakes[0].on_connect(fakes[0], None, {}, RC(False), None)
        assert ("dennshub/display/state", "OFF", True) in fakes[0].published
    with TestClient(create_app(c, display_runner=Runner()), client=("127.0.0.1", 5000)) as local:
        assert local.post("/api/display", json={"on": True}).status_code == 200  # the display itself needs no token


def test_mqtt_command_switches_display_through_the_app():
    c = cfg(mode="real")
    c["mqtt"] = {**c["mqtt"], "enabled": True, "host": "192.168.1.20"}
    fakes = []
    factory = lambda conf: fakes.append(FakeMqtt(conf)) or fakes[-1]
    run = Runner()
    with TestClient(create_app(c, mqtt_factory=factory, display_runner=run)) as client:
        fake = fakes[0]
        fake.on_connect(fake, None, {}, RC(False), None)
        fake.on_message(None, None, type("M", (), {"payload": b"OFF"})())  # as if Home Assistant sent OFF
        end = time.time() + 3
        while time.time() < end and client.get("/api/display").json()["on"]:
            time.sleep(0.05)
        assert client.get("/api/display").json()["on"] is False
        assert ["wlr-randr", "--output", "HDMI-A-1", "--off"] in run.calls
        assert any(t == "dennshub/display/state" and p == "OFF" for t, p, _ in fake.published)


def test_enabled_without_host_is_reported_not_crashing():
    c = cfg(mode="real")
    c["mqtt"] = {**c["mqtt"], "enabled": True, "host": ""}
    with TestClient(create_app(c)) as client:
        h = client.get("/api/health").json()
        assert h["ok"] is True and "mqtt.host" in h["mqtt"]["error"]
