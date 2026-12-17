# Copyright (c) 2026 Cooper81 - MIT License
"""MQTT bridge for Home Assistant: announces the hub through MQTT discovery and exposes the display as a switch."""
from __future__ import annotations

import json
import logging
import socket
from typing import Callable

log = logging.getLogger("dennshub.mqtt")


def _default_factory(conf: dict):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"dennshub-{socket.gethostname()}")
    if conf.get("username"):
        client.username_pw_set(conf["username"], conf.get("password", ""))
    return client


class MqttBridge:
    def __init__(self, conf: dict, version: str, on_command: Callable[[bool], None], client_factory=None,
                 on_stop_apps: Callable[[], None] | None = None):
        self.conf = conf
        self.version = version
        self.on_command = on_command
        self.on_stop_apps = on_stop_apps
        self.base = str(conf.get("base_topic", "dennshub")).strip("/")
        self.prefix = str(conf.get("discovery_prefix", "homeassistant")).strip("/")
        self.connected = False
        self.error = ""
        self._display_on = True
        self.client = (client_factory or _default_factory)(conf)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_connect_fail = self._on_connect_fail

    # topics
    @property
    def status_topic(self) -> str: return f"{self.base}/status"
    @property
    def state_topic(self) -> str: return f"{self.base}/display/state"
    @property
    def command_topic(self) -> str: return f"{self.base}/display/set"

    @property
    def stop_apps_topic(self) -> str: return f"{self.base}/apps/stop"

    def _device(self) -> dict:
        return {"identifiers": ["dennshub"], "name": self.conf.get("device_name", "Denn's Hub"),
                "manufacturer": "Cooper81", "model": "Raspberry Pi + Touch-Display", "sw_version": self.version}

    def discovery(self) -> tuple[str, dict]:
        topic = f"{self.prefix}/switch/dennshub_display/config"
        payload = {
            "name": "Display", "unique_id": "dennshub_display", "object_id": "dennshub_display",
            "command_topic": self.command_topic, "state_topic": self.state_topic,
            "payload_on": "ON", "payload_off": "OFF", "state_on": "ON", "state_off": "OFF",
            "availability_topic": self.status_topic, "icon": "mdi:monitor", "device": self._device(),
        }
        return topic, payload

    def discovery_stop_apps(self) -> tuple[str, dict]:
        """A button that closes a running app (e.g. IPTV) so the dashboard is visible again."""
        return f"{self.prefix}/button/dennshub_stop_apps/config", {
            "name": "Apps beenden", "unique_id": "dennshub_stop_apps", "object_id": "dennshub_stop_apps",
            "command_topic": self.stop_apps_topic, "payload_press": "PRESS", "availability_topic": self.status_topic,
            "icon": "mdi:close-circle-outline", "device": self._device(),
        }

    def start(self) -> None:
        self.client.will_set(self.status_topic, "offline", qos=1, retain=True)
        self.client.reconnect_delay_set(min_delay=2, max_delay=60)
        self.client.connect_async(self.conf["host"], int(self.conf.get("port", 1883)), keepalive=60)
        self.client.loop_start()

    def stop(self) -> None:
        try:
            if self.connected:
                self.client.publish(self.status_topic, "offline", qos=1, retain=True)
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:
            log.debug("mqtt stop failed", exc_info=True)

    def publish_display(self, on: bool) -> None:
        self._display_on = on
        if self.connected:
            self.client.publish(self.state_topic, "ON" if on else "OFF", qos=1, retain=True)

    # callbacks (paho thread)
    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        failed = getattr(reason_code, "is_failure", reason_code not in (0, None))
        if failed:
            self.connected = False
            self.error = f"Broker lehnt ab: {reason_code}"
            log.error("MQTT: %s", self.error)
            return
        self.connected, self.error = True, ""
        log.info("MQTT verbunden mit %s", self.conf["host"])
        client.subscribe(self.command_topic, qos=1)
        client.subscribe(self.stop_apps_topic, qos=1)
        topic, payload = self.discovery()
        client.publish(topic, json.dumps(payload), qos=1, retain=True)
        topic, payload = self.discovery_stop_apps()
        client.publish(topic, json.dumps(payload), qos=1, retain=True)
        client.publish(self.status_topic, "online", qos=1, retain=True)
        client.publish(self.state_topic, "ON" if self._display_on else "OFF", qos=1, retain=True)

    def _on_connect_fail(self, client, userdata) -> None:
        self.connected = False
        msg = f"Broker {self.conf['host']}:{self.conf.get('port', 1883)} nicht erreichbar (Adresse/Port prüfen)"
        if msg != self.error:
            log.error("MQTT: %s", msg)
        self.error = msg

    def _on_disconnect(self, client, userdata, *args) -> None:
        self.connected = False
        if not self.error:
            self.error = "Verbindung zum Broker getrennt (verbinde neu)"

    def _on_message(self, client, userdata, msg) -> None:
        text = bytes(msg.payload).decode("utf-8", "ignore").strip().upper()
        if getattr(msg, "topic", self.command_topic) == self.stop_apps_topic:
            if text == "PRESS" and self.on_stop_apps:
                self.on_stop_apps()
            return
        if text in ("ON", "OFF"):
            self.on_command(text == "ON")
        else:
            log.warning("MQTT: ignoriere Befehl %r", text[:20])
