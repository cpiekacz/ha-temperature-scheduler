"""End-to-end test of the integration on a real Home Assistant instance.

Starts Home Assistant (the version installed in .venv-e2e) with a throwaway
configuration, onboards it, configures the integration through the config and
subentry flows, checks that schedules really change their targets at a block
boundary, exercises the morning shift actions and the WebSocket API, and takes
screenshots of the card in the real Home Assistant frontend.

Usage: .venv-e2e/bin/python scripts/e2e.py [--ui-only] [output directory]

--ui-only reuses the configuration left by the last full run and repeats only the
frontend checks and screenshots (no two-minute wait for a block boundary).
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

REPO = Path(__file__).resolve().parent.parent
CONFIG = Path(os.environ.get("E2E_CONFIG", "/tmp/ts-e2e"))
ARGS = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
UI_ONLY = "--ui-only" in sys.argv[1:]
OUT = Path(ARGS[0]) if ARGS else REPO / "artifacts"
PORT = 8124
BASE = f"http://127.0.0.1:{PORT}"
CLIENT_ID = f"{BASE}/"
TZ = ZoneInfo("Europe/Warsaw")
DOMAIN = "temperature_scheduler"
VERSION = json.loads(
    (REPO / "custom_components" / DOMAIN / "manifest.json").read_text()
)["version"]
USERNAME = "e2e"
PASSWORD = "e2e-password-1"
DASHBOARD = "temperatury-e2e"
WORKDAYS = ("mon", "tue", "wed", "thu", "fri")
WEEKDAYS = (*WORKDAYS, "sat", "sun")

CONFIGURATION = """
homeassistant:
  name: E2E
  latitude: 52.2
  longitude: 21.0
  elevation: 100
  unit_system: metric
  time_zone: Europe/Warsaw
  country: PL
  language: pl
  currency: PLN
http:
  server_host: 127.0.0.1
  server_port: 8124
frontend:
config:
lovelace:
input_boolean:
  heater:
input_number:
  ventilation:
    min: 7
    max: 35
    step: 0.5
    initial: 20
    unit_of_measurement: "°C"
  dhw_store:
    min: 28
    max: 55
    step: 1
    initial: 42
    unit_of_measurement: "°C"
template:
  - sensor:
      - name: room_temperature
        unique_id: e2e_room_temperature
        unit_of_measurement: "°C"
        device_class: temperature
        state: "20.5"
  - number:
      - name: dhw_target
        unique_id: e2e_dhw_target
        min: 28
        max: 55
        step: 1
        unit_of_measurement: "°C"
        state: "{{ states('input_number.dhw_store') | float(42) }}"
        set_value:
          - action: input_number.set_value
            target:
              entity_id: input_number.dhw_store
            data:
              value: "{{ value }}"
climate:
  - platform: generic_thermostat
    name: floor_heating
    unique_id: e2e_floor_heating
    heater: input_boolean.heater
    target_sensor: sensor.room_temperature
    min_temp: 18
    max_temp: 22
    target_temp_step: 0.5
    initial_hvac_mode: heat
    target_temp: 20
logger:
  default: warning
  logs:
    custom_components.temperature_scheduler: debug
"""

SCHEDULES = [
    ("Harmonogram CWU", "harmonogram_cwu", "number.dhw_target", 40.0, 45.0, True),
    (
        "Harmonogram podłogówki",
        "harmonogram_podlogowki",
        "climate.floor_heating",
        19.0,
        21.5,
        True,
    ),
    (
        "Harmonogram rekuperacji",
        "harmonogram_rekuperacji",
        "input_number.ventilation",
        20.0,
        22.0,
        False,
    ),
]


def week(
    workday: list[tuple[str, float]], weekend: list[tuple[str, float]]
) -> dict[str, list[dict[str, Any]]]:
    """Weekly program with one plan for Monday-Friday and another for the weekend."""
    return {
        day: [
            {"start": start, "temperature": temperature}
            for start, temperature in (workday if day in WORKDAYS else weekend)
        ]
        for day in WEEKDAYS
    }


# Realistic programs for the screenshots, set after the boundary checks.
SCREENSHOT_PROGRAMS = {
    "switch.harmonogram_cwu": week(
        [("00:00", 38), ("05:00", 46), ("08:30", 42), ("18:30", 46), ("23:30", 38)],
        [("00:00", 38), ("07:00", 46), ("10:30", 42), ("18:30", 46), ("23:30", 38)],
    ),
    "switch.harmonogram_podlogowki": week(
        [("00:00", 19), ("06:00", 21.5), ("22:00", 19)],
        [("00:00", 19), ("08:00", 21.5), ("22:30", 19)],
    ),
}

DASHBOARD_CONFIG = {
    "views": [
        {
            "title": "E2E",
            "path": "e2e",
            "panel": True,
            "cards": [
                {
                    "type": "vertical-stack",
                    "cards": [
                        {
                            "type": "custom:temperature-scheduler-card",
                            "entity": "switch.harmonogram_cwu",
                            "icon": "mdi:water-thermometer",
                        },
                        {
                            "type": "custom:temperature-scheduler-card",
                            "entity": "switch.harmonogram_podlogowki",
                            "icon": "mdi:heating-coil",
                        },
                    ],
                }
            ],
        }
    ]
}

RESULTS: list[str] = []


def check(condition: bool, message: str) -> None:
    RESULTS.append(f"{'ok  ' if condition else 'FAIL'} {message}")
    print(RESULTS[-1], flush=True)
    if not condition:
        raise AssertionError(message)


class Api:
    """Small REST and WebSocket client."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session
        self.tokens: dict[str, Any] = {}
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self._id = 0
        self.events: dict[int, list[dict[str, Any]]] = {}

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    async def post(self, path: str, data: dict[str, Any] | None = None) -> Any:
        async with self.session.post(
            f"{BASE}{path}", json=data or {}, headers=self.headers
        ) as response:
            text = await response.text()
            if response.status >= 400:
                raise RuntimeError(f"POST {path}: {response.status} {text}")
            return json.loads(text) if text else None

    async def get(self, path: str) -> Any:
        async with self.session.get(f"{BASE}{path}", headers=self.headers) as response:
            response.raise_for_status()
            return await response.json()

    async def state(self, entity_id: str) -> dict[str, Any]:
        return await self.get(f"/api/states/{entity_id}")

    async def onboard(self) -> None:
        async with self.session.post(
            f"{BASE}/api/onboarding/users",
            json={
                "client_id": CLIENT_ID,
                "name": "E2E",
                "username": USERNAME,
                "password": PASSWORD,
                "language": "pl",
            },
        ) as response:
            response.raise_for_status()
            await self._token((await response.json())["auth_code"])
        await self.post("/api/onboarding/core_config")
        await self.post("/api/onboarding/analytics")
        await self.post(
            "/api/onboarding/integration",
            {"client_id": CLIENT_ID, "redirect_uri": f"{BASE}/?auth_callback=1"},
        )

    async def login(self) -> None:
        """Log in as the user created by the full run."""
        async with self.session.post(
            f"{BASE}/auth/login_flow",
            json={
                "client_id": CLIENT_ID,
                "handler": ["homeassistant", None],
                "redirect_uri": f"{BASE}/?auth_callback=1",
            },
        ) as response:
            response.raise_for_status()
            flow_id = (await response.json())["flow_id"]
        async with self.session.post(
            f"{BASE}/auth/login_flow/{flow_id}",
            json={"client_id": CLIENT_ID, "username": USERNAME, "password": PASSWORD},
        ) as response:
            response.raise_for_status()
            await self._token((await response.json())["result"])

    async def _token(self, code: str) -> None:
        async with self.session.post(
            f"{BASE}/auth/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": CLIENT_ID,
            },
        ) as response:
            response.raise_for_status()
            self.tokens = await response.json()

    async def connect(self) -> None:
        self.ws = await self.session.ws_connect(f"{BASE}/api/websocket")
        await self.ws.receive_json()
        await self.ws.send_json(
            {"type": "auth", "access_token": self.tokens["access_token"]}
        )
        assert (await self.ws.receive_json())["type"] == "auth_ok"

    async def command(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.ws is not None
        self._id += 1
        message_id = self._id
        await self.ws.send_json({"id": message_id, **payload})
        while True:
            message = await self.ws.receive_json()
            if message.get("type") == "event":
                self.events.setdefault(message["id"], []).append(message["event"])
                continue
            if message.get("id") == message_id:
                return message

    async def next_event(self, message_id: int, timeout: float = 10) -> dict[str, Any]:
        assert self.ws is not None
        if self.events.get(message_id):
            return self.events[message_id].pop(0)
        async with asyncio.timeout(timeout):
            while True:
                message = await self.ws.receive_json()
                if message.get("type") == "event" and message["id"] == message_id:
                    return message["event"]


def prepare_config() -> None:
    shutil.rmtree(CONFIG, ignore_errors=True)
    (CONFIG / "custom_components").mkdir(parents=True)
    (CONFIG / "custom_components" / DOMAIN).symlink_to(
        REPO / "custom_components" / DOMAIN
    )
    (CONFIG / "configuration.yaml").write_text(CONFIGURATION)


async def wait_for_http(session: aiohttp.ClientSession) -> None:
    for _ in range(360):
        try:
            async with session.get(f"{BASE}/manifest.json") as response:
                if response.status == 200:
                    return
        except aiohttp.ClientError:
            pass
        await asyncio.sleep(0.5)
    raise RuntimeError("Home Assistant did not start")


async def target_value(api: Api, entity_id: str) -> float:
    state = await api.state(entity_id)
    if entity_id.startswith("climate."):
        return float(state["attributes"]["temperature"])
    return float(state["state"])


class Cdp:
    """Minimal Chrome DevTools Protocol client."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self._id = 0
        self.console: list[str] = []

    async def send(self, method: str, **params: Any) -> dict[str, Any]:
        self._id += 1
        message_id = self._id
        await self.ws.send_json({"id": message_id, "method": method, "params": params})
        while True:
            message = await self.ws.receive_json()
            self._collect(message)
            if message.get("id") == message_id:
                return message.get("result", {})

    def _collect(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params", {})
        if method == "Runtime.exceptionThrown":
            self.console.append(json.dumps(params["exceptionDetails"])[:2000])
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            self.console.append(
                " ".join(
                    str(arg.get("value", arg.get("description", "")))
                    for arg in params.get("args", [])
                )[:2000]
            )
        elif method == "Log.entryAdded" and params["entry"].get("level") == "error":
            entry = params["entry"]
            self.console.append(
                f"{entry.get('source')}: {entry.get('text')} {entry.get('url', '')}"[
                    :2000
                ]
            )

    async def evaluate(self, expression: str) -> Any:
        result = await self.send(
            "Runtime.evaluate",
            expression=expression,
            awaitPromise=True,
            returnByValue=True,
        )
        return result.get("result", {}).get("value")

    async def screenshot(self, path: Path) -> None:
        data = await self.send("Page.captureScreenshot", format="png")
        path.write_bytes(base64.b64decode(data["data"]))
        print(f"screenshot {path}", flush=True)


DEEP_FIND = """
function deepFind(root, selector) {
  const found = root.querySelector(selector);
  if (found) return found;
  for (const element of root.querySelectorAll('*')) {
    if (element.shadowRoot) {
      const inner = deepFind(element.shadowRoot, selector);
      if (inner) return inner;
    }
  }
  return null;
}
"""


CARD_READY = (
    DEEP_FIND
    + """
(() => {
  const card = deepFind(document, 'temperature-scheduler-card');
  return Boolean(card && card.shadowRoot && card.shadowRoot.querySelector('.bar'));
})()
"""
)


async def wait_for_card(cdp: Cdp, name: str) -> None:
    """Wait until the frontend has rendered the card (the first load can be slow)."""
    for _ in range(90):
        if await cdp.evaluate(CARD_READY):
            await asyncio.sleep(2)  # fonts and icons
            check(True, name)
            return
        await asyncio.sleep(1)
    await cdp.screenshot(OUT / "e2e-failed.png")
    where = await cdp.evaluate("`${location.href} | ${document.title}`")
    check(False, f"{name} ({where}); console: {cdp.console[:5]}")


async def close_dialog(cdp: Cdp, tag: str) -> None:
    await cdp.evaluate(
        DEEP_FIND
        + f"deepFind(document, '{tag}').shadowRoot.querySelector('dialog').close(); true"
    )


async def screenshots(api: Api) -> list[str]:
    port = 9333
    profile = tempfile.mkdtemp(prefix="ts-e2e-chrome-")
    chrome = subprocess.Popen(
        [
            "google-chrome",
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--window-size=1000,750",
            "--force-device-scale-factor=2",
            "--lang=pl-PL",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        async with aiohttp.ClientSession() as session:
            targets: list[dict[str, Any]] = []
            for _ in range(100):
                try:
                    async with session.get(f"http://127.0.0.1:{port}/json") as response:
                        targets = await response.json()
                        if any(target["type"] == "page" for target in targets):
                            break
                except aiohttp.ClientError:
                    pass
                await asyncio.sleep(0.2)
            page = next(target for target in targets if target["type"] == "page")
            async with session.ws_connect(
                page["webSocketDebuggerUrl"], max_msg_size=0
            ) as ws:
                cdp = Cdp(ws)
                await cdp.send("Page.enable")
                await cdp.send("Runtime.enable")
                await cdp.send("Log.enable")
                await cdp.send("Page.navigate", url=f"{BASE}/manifest.json")
                await asyncio.sleep(1)
                tokens = {
                    **api.tokens,
                    "hassUrl": BASE,
                    "clientId": CLIENT_ID,
                    "expires": int(datetime.now().timestamp() * 1000) + 1_700_000,
                }
                await cdp.evaluate(
                    f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
                    " localStorage.setItem('selectedLanguage', JSON.stringify('pl')); true"
                )
                await cdp.send("Page.navigate", url=f"{BASE}/{DASHBOARD}/e2e")
                await wait_for_card(cdp, "card rendered in the real frontend")
                await cdp.screenshot(OUT / "e2e-dashboard.png")
                opened = await cdp.evaluate(
                    DEEP_FIND
                    + "const card = deepFind(document, 'temperature-scheduler-card'); card ? (card._openEditor(), true) : false"
                )
                check(bool(opened), "the editor opens from the card")
                await asyncio.sleep(2)
                await cdp.screenshot(OUT / "e2e-editor.png")
                await close_dialog(cdp, "temperature-scheduler-editor-dialog")
                await cdp.evaluate(
                    DEEP_FIND
                    + "deepFind(document, 'temperature-scheduler-card')._openShift(); true"
                )
                await asyncio.sleep(2)
                await cdp.screenshot(OUT / "e2e-morning-shift.png")
                await close_dialog(cdp, "temperature-scheduler-morning-shift-dialog")
                # The same dashboard with the dark default theme.
                await cdp.evaluate(
                    "localStorage.setItem('selectedTheme', JSON.stringify({theme: 'default', dark: true})); true"
                )
                await cdp.send("Page.reload")
                await asyncio.sleep(1)
                await wait_for_card(cdp, "card rendered with the dark theme")
                await cdp.screenshot(OUT / "e2e-dashboard-dark.png")
                return cdp.console
    finally:
        chrome.terminate()
        shutil.rmtree(profile, ignore_errors=True)


async def wait_for_entity(api: Api, entity_id: str) -> None:
    for _ in range(120):
        try:
            if (await api.state(entity_id))["state"] not in ("unavailable", "unknown"):
                return
        except aiohttp.ClientResponseError:
            pass
        await asyncio.sleep(0.5)
    raise RuntimeError(f"{entity_id} did not become available")


async def backend_checks(api: Api, session: aiohttp.ClientSession) -> None:
    """Config flows, entities, block boundaries, switch, morning shift and the API."""
    version = (await api.get("/api/config"))["version"]
    check(version.startswith("2026.11"), f"Home Assistant {version} is running")

    # Hub entry through the config flow.
    flow = await api.post("/api/config/config_entries/flow", {"handler": DOMAIN})
    check(
        flow["type"] == "form"
        and flow["step_id"] == "user"
        and [field["name"] for field in flow["data_schema"]] == ["morning_end"],
        "config flow asks only for the end of the morning",
    )
    result = await api.post(
        f"/api/config/config_entries/flow/{flow['flow_id']}",
        {"morning_end": "12:00:00"},
    )
    check(
        result["type"] == "create_entry",
        f"hub entry created: {result['title']}",
    )
    entry_id = result["result"]["entry_id"]

    # Schedules through the subentry flow.
    for name, object_id, target, *_ in SCHEDULES:
        flow = await api.post(
            "/api/config/config_entries/subentries/flow",
            {"handler": [entry_id, "schedule"]},
        )
        result = await api.post(
            f"/api/config/config_entries/subentries/flow/{flow['flow_id']}",
            {
                "name": name,
                "object_id": object_id,
                "target_entity_id": target,
                "follow_morning_shift": object_id != "harmonogram_rekuperacji",
            },
        )
        check(
            result["type"] == "create_entry",
            f"schedule added: {name} -> {target}",
        )
    await asyncio.sleep(3)
    for entity_id in (
        "switch.harmonogram_cwu",
        "sensor.harmonogram_cwu",
        "sensor.harmonogram_cwu_next_change",
        "switch.harmonogram_podlogowki",
        "switch.harmonogram_rekuperacji",
    ):
        state = await api.state(entity_id)
        check(
            state["state"] not in ("unavailable",),
            f"{entity_id} = {state['state']}",
        )
    states = await api.get("/api/states")
    ours = sorted(
        state["entity_id"]
        for state in states
        if state["entity_id"].split(".")[1].startswith(("harmonogram", "wake_up"))
    )
    check(len(ours) == 9, f"three entities per schedule and no others: {ours}")

    # Programs with a boundary shortly from now.
    now = datetime.now(TZ)
    boundary = (now + timedelta(minutes=2)).replace(second=0, microsecond=0)
    if boundary.date() != now.date() or (boundary.hour == 0 and boundary.minute == 0):
        raise RuntimeError(
            "Run the end-to-end test outside the last minutes of the day"
        )
    for _, object_id, _target, before, after, _ in SCHEDULES:
        program = {
            day: [
                {"start": "00:00", "temperature": before},
                {"start": boundary.strftime("%H:%M"), "temperature": after},
            ]
            for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
        }
        await api.post(
            f"/api/services/{DOMAIN}/set_schedule",
            {"entity_id": f"switch.{object_id}", "program": program},
        )
    await asyncio.sleep(3)
    for _, _object_id, target, before, *_ in SCHEDULES:
        value = await target_value(api, target)
        check(
            value == before,
            f"{target} set to {before} right after the program changed (now {value})",
        )
    next_change = await api.state("sensor.harmonogram_cwu_next_change")
    check(
        datetime.fromisoformat(next_change["state"]) == boundary,
        f"next change at {boundary.isoformat()} ({next_change['state']})",
    )

    response = await api.post(
        f"/api/services/{DOMAIN}/get_schedule?return_response",
        {"entity_id": "switch.harmonogram_cwu"},
    )
    program = response["service_response"]["switch.harmonogram_cwu"]["program"]
    check(
        program["mon"][1]["start"] == boundary.strftime("%H:%M"),
        "get_schedule returns the program",
    )

    subscription = await api.command(
        {"type": f"{DOMAIN}/subscribe", "entity_id": "switch.harmonogram_cwu"}
    )
    check(subscription["success"], "WebSocket subscription accepted")
    snapshot = await api.next_event(subscription["id"])
    check(
        snapshot["target"]["min"] == 28 and snapshot["target"]["max"] == 55,
        "snapshot carries the target range",
    )
    check(len(snapshot["upcoming"]) == 7, "snapshot has the next 7 days")

    print(f"waiting for the block boundary at {boundary:%H:%M} ...", flush=True)
    await asyncio.sleep(max(0.0, (boundary - datetime.now(TZ)).total_seconds()) + 8)
    for _, _, target, _, after, _ in SCHEDULES:
        value = await target_value(api, target)
        check(
            value == after,
            f"{target} changed to {after} at the boundary (now {value})",
        )
    # Home Assistant closes a WebSocket that did not answer its pings during
    # the wait, so open a new one and subscribe again.
    await api.connect()
    subscription = await api.command(
        {"type": f"{DOMAIN}/subscribe", "entity_id": "switch.harmonogram_cwu"}
    )
    event = await api.next_event(subscription["id"])
    check(
        event["current"]["temperature"] == 45.0,
        "subscription sends the new current block",
    )

    # Turning a schedule off leaves the target alone; on applies the block again.
    await api.post(
        "/api/services/switch/turn_off",
        {"entity_id": "switch.harmonogram_rekuperacji"},
    )
    await api.post(
        "/api/services/input_number/set_value",
        {"entity_id": "input_number.ventilation", "value": 18},
    )
    await api.post(
        "/api/services/switch/turn_on",
        {"entity_id": "switch.harmonogram_rekuperacji"},
    )
    await asyncio.sleep(2)
    check(
        await target_value(api, "input_number.ventilation") == 22.0,
        "switching on restores the current block",
    )

    # One-time morning shift.
    tomorrow = (datetime.now(TZ) + timedelta(days=1)).date().isoformat()
    await api.post(
        f"/api/services/{DOMAIN}/set_morning_shift",
        {"minutes": -120, "date": tomorrow},
    )
    await asyncio.sleep(1)
    response = await api.post(
        f"/api/services/{DOMAIN}/get_schedule?return_response",
        {"entity_id": "switch.harmonogram_cwu"},
    )
    shifts = response["service_response"]["switch.harmonogram_cwu"]["morning_shifts"]
    check(shifts == {tomorrow: -120}, f"morning shift -2 h for {tomorrow}: {shifts}")
    state = await api.state("switch.harmonogram_cwu")
    check(
        state["attributes"]["morning_shift"] == 0,
        "switch attribute morning_shift is 0 today",
    )
    preview = await api.command(
        {"type": f"{DOMAIN}/morning_shift/preview", "date": tomorrow, "minutes": -120}
    )
    check(
        preview["success"] and len(preview["result"]["schedules"]) == 3,
        "morning shift preview lists the schedules",
    )

    # The card is served and registered as an extra module.
    async with session.get(
        f"{BASE}/{DOMAIN}/frontend/{VERSION}/temperature-scheduler-card.js"
    ) as response:
        body = await response.text()
        check(
            response.status == 200 and "customElements.define" in body,
            "card JavaScript is served",
        )
    async with session.get(f"{BASE}/") as response:
        index = await response.text()
        check(
            "temperature-scheduler-card.js" in index,
            "card is loaded on every dashboard (extra module)",
        )

    created = await api.command(
        {
            "type": "lovelace/dashboards/create",
            "url_path": DASHBOARD,
            "title": "Harmonogramy",
            "icon": "mdi:calendar-clock",
            "mode": "storage",
            "show_in_sidebar": True,
            "require_admin": False,
        }
    )
    check(created["success"], "dashboard created")


async def ui_checks(api: Api) -> None:
    """Realistic programs, a dashboard with the cards, screenshots and console."""
    for entity_id, program in SCREENSHOT_PROGRAMS.items():
        await api.post(
            f"/api/services/{DOMAIN}/set_schedule",
            {"entity_id": entity_id, "program": program},
        )
    today = datetime.now(TZ).date()
    for days, minutes in ((1, -120), (4, 120)):
        await api.post(
            f"/api/services/{DOMAIN}/set_morning_shift",
            {"minutes": minutes, "date": (today + timedelta(days=days)).isoformat()},
        )
    saved = await api.command(
        {
            "type": "lovelace/config/save",
            "url_path": DASHBOARD,
            "config": DASHBOARD_CONFIG,
        }
    )
    check(saved["success"], "dashboard configuration saved")
    errors = await screenshots(api)
    for error in errors:
        print(f"console: {error[:300]}", flush=True)
    ours = [error for error in errors if "temperature" in error]
    check(not ours, f"no errors from the card in the browser console {ours[:3]}")


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if not UI_ONLY:
        prepare_config()
    elif not (CONFIG / ".storage" / "core.config_entries").exists():
        raise SystemExit("Run the full end-to-end test (without --ui-only) first")
    log = open(CONFIG / "hass.log", "w")  # noqa: SIM115
    hass = subprocess.Popen(
        [str(Path(sys.executable).parent / "hass"), "-c", str(CONFIG), "--skip-pip"],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        async with aiohttp.ClientSession() as session:
            await wait_for_http(session)
            api = Api(session)
            if UI_ONLY:
                await api.login()
            else:
                await api.onboard()
            await api.connect()
            # Home Assistant 2026.11 treats the http: settings above as a trial that
            # reverts (and restarts) after five minutes unless they are confirmed.
            await api.command({"type": "http/config/promote"})
            if not UI_ONLY:
                await backend_checks(api, session)
            await wait_for_entity(api, "switch.harmonogram_cwu")
            await ui_checks(api)
    finally:
        hass.terminate()
        try:
            hass.wait(timeout=60)
        except subprocess.TimeoutExpired:
            hass.kill()
        log.close()
    text = (CONFIG / "hass.log").read_text()
    problems = [
        line
        for line in text.splitlines()
        if "temperature_scheduler" in line and ("ERROR" in line or "Traceback" in line)
    ]
    check(
        not problems,
        f"no errors from the integration in the Home Assistant log {problems[:3]}",
    )
    print(
        f"\nE2E: {sum(line.startswith('ok') for line in RESULTS)} checks passed",
        flush=True,
    )


if __name__ == "__main__":
    asyncio.run(main())
