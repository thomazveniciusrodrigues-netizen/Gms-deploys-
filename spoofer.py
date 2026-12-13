"""
spoofer.py — Playtime / Activity via Gateway Discord.
Simula presença de jogos em rotação para farm de horas/títulos no perfil.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Optional

import aiohttp

WS_URL = "wss://gateway.discord.gg/?v=10&encoding=json"

# App IDs públicos de jogos conhecidos no Discord (ícone/atividade)
GAME_CATALOG = [
    ("Grand Theft Auto V", "271212785586110464"),
    ("Counter-Strike 2", "1158887223904501780"),
    ("VALORANT", "700136079562833950"),
    ("League of Legends", "401518684349890560"),
    ("Fortnite", "432980957394370560"),
    ("Minecraft", "356198029852344322"),
    ("Roblox", "1005469186783440896"),
    ("FiveM", "1103472572386508901"),
    ("Apex Legends", "636568421750112287"),
    ("Overwatch 2", "356875221842181121"),
    ("Rocket League", "389276292272455700"),
    ("Call of Duty", "516027397691670528"),
    ("Destiny 2", "356875220408335360"),
    ("Warframe", "299700144102834176"),
    ("ELDEN RING", "950299052297306183"),
    ("Red Dead Redemption 2", "356875219030638592"),
    ("The Witcher 3", "356875218234540032"),
    ("Cyberpunk 2077", "356875217304059904"),
    ("Genshin Impact", "765181653733671003"),
    ("OSRS", "456326401475444747"),
    ("World of Warcraft", "356875216457728000"),
    ("Dota 2", "356875215586918400"),
    ("PUBG", "356875214707163136"),
    ("Rainbow Six Siege", "356875213819314176"),
    ("Dead by Daylight", "356875212931465216"),
]


class PlaytimeSpoofer:
    """
    Conecta no Gateway e rotaciona atividades 'Playing <jogo>'.
    total_hours / titles definem a meta; o progresso é estimado pelo tempo
    e quantidade de títulos distintos já usados na sessão.
    """

    def __init__(self, token: str, total_hours: int = 2000, titles: int = 100):
        self.token = token
        self.total_hours = max(1, int(total_hours))
        self.total = max(1, int(titles))  # meta de jogos distintos
        self.forged = 0
        self.logged_hours = 0.0
        self.progress = 0.0
        self.status = "parado"
        self.active = False
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self._started_at = 0.0
        self._seen: set[str] = set()

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self.active = True
        self.status = "iniciando…"
        self._started_at = time.time()
        self._task = asyncio.create_task(self._run(), name="playtime-spoofer")

    def stop(self):
        self._stop.set()
        self.active = False
        self.status = "parado"

    async def _run(self):
        try:
            # ciclo: cada jogo fica N segundos no presence, depois troca
            # quanto maior a meta de horas, mais lento o ciclo (parece humano)
            hold = max(45.0, min(180.0, 30.0 + self.total_hours / 200.0))
            catalog = list(GAME_CATALOG)
            random.shuffle(catalog)
            idx = 0

            while not self._stop.is_set():
                if idx >= len(catalog):
                    random.shuffle(catalog)
                    idx = 0
                name, app_id = catalog[idx]
                idx += 1
                self._seen.add(app_id)
                self.forged = min(self.total, len(self._seen))
                elapsed_h = (time.time() - self._started_at) / 3600.0
                # escala visual: horas "registradas" sobem em direção à meta
                # (não é hora real wall-clock da meta — seria inviável)
                self.logged_hours = min(
                    float(self.total_hours),
                    elapsed_h * max(8.0, self.total_hours / 40.0),
                )
                self.progress = min(
                    1.0,
                    0.5 * (self.forged / self.total)
                    + 0.5 * (self.logged_hours / self.total_hours),
                )
                self.status = f"jogando {name} · {self.forged}/{self.total} jogos"

                try:
                    await asyncio.wait_for(
                        self._session_playing(name, app_id, hold),
                        timeout=hold + 30,
                    )
                except asyncio.TimeoutError:
                    pass
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.status = f"reconectando ({e})"
                    await asyncio.sleep(5)

                if self.forged >= self.total and self.logged_hours >= self.total_hours:
                    self.status = "meta atingida"
                    break

                # pausa entre jogos
                try:
                    await asyncio.wait_for(
                        self._stop.wait(),
                        timeout=random.uniform(2.0, 6.0),
                    )
                    break
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            pass
        finally:
            self.active = False
            if "meta" not in self.status:
                self.status = "parado"

    async def _session_playing(self, name: str, app_id: str, hold: float):
        activity = {
            "name": name,
            "type": 0,
            "application_id": app_id,
            "timestamps": {"start": int(time.time() * 1000)},
        }
        identify = {
            "op": 2,
            "d": {
                "token": self.token,
                "properties": {
                    "os": "Windows",
                    "browser": "Discord Client",
                    "device": "",
                },
                "compress": False,
                "presence": {
                    "activities": [activity],
                    "status": "online",
                    "since": 0,
                    "afk": False,
                },
            },
        }
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(WS_URL, heartbeat=30.0) as ws:
                hb_task = None
                end = time.time() + hold
                async for msg in ws:
                    if self._stop.is_set() or time.time() >= end:
                        break
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
                        continue
                    data = json.loads(msg.data)
                    op = data.get("op")
                    if op == 10:
                        interval = data["d"]["heartbeat_interval"] / 1000.0
                        await ws.send_str(json.dumps(identify))
                        hb_task = asyncio.create_task(self._heartbeat(ws, interval))
                    elif op == 9:
                        break
                    elif op == 7:
                        break
                if hb_task:
                    hb_task.cancel()

    async def _heartbeat(self, ws, interval: float):
        try:
            while not ws.closed and not self._stop.is_set():
                await ws.send_str(json.dumps({"op": 1, "d": None}))
                await asyncio.sleep(interval * 0.9)
        except Exception:
            pass


class ActivitySpoofer:
    """Alterna status de atividade (Playing) a cada interval_s segundos."""

    def __init__(self, token: str, interval_s: int = 61):
        self.token = token
        self.interval_s = max(30, int(interval_s))
        self.count = 0
        self.status = "parado"
        self.active = False
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self.active = True
        self.status = "iniciando…"
        self._task = asyncio.create_task(self._run(), name="activity-spoofer")

    def stop(self):
        self._stop.set()
        self.active = False
        self.status = "parado"

    async def _run(self):
        catalog = list(GAME_CATALOG)
        random.shuffle(catalog)
        idx = 0
        try:
            while not self._stop.is_set():
                if idx >= len(catalog):
                    random.shuffle(catalog)
                    idx = 0
                name, app_id = catalog[idx]
                idx += 1
                self.status = f"atividade: {name}"
                try:
                    await asyncio.wait_for(
                        self._one(name, app_id, self.interval_s),
                        timeout=self.interval_s + 20,
                    )
                    self.count += 1
                except asyncio.TimeoutError:
                    self.count += 1
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.status = f"erro: {e}"
                    await asyncio.sleep(4)
        except asyncio.CancelledError:
            pass
        finally:
            self.active = False
            self.status = "parado"

    async def _one(self, name: str, app_id: str, hold: float):
        activity = {
            "name": name,
            "type": 0,
            "application_id": app_id,
            "timestamps": {"start": int(time.time() * 1000)},
        }
        identify = {
            "op": 2,
            "d": {
                "token": self.token,
                "properties": {
                    "os": "Windows",
                    "browser": "Discord Client",
                    "device": "",
                },
                "compress": False,
                "presence": {
                    "activities": [activity],
                    "status": "online",
                    "since": 0,
                    "afk": False,
                },
            },
        }
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(WS_URL, heartbeat=30.0) as ws:
                hb = None
                end = time.time() + hold
                async for msg in ws:
                    if self._stop.is_set() or time.time() >= end:
                        break
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
                        continue
                    data = json.loads(msg.data)
                    op = data.get("op")
                    if op == 10:
                        interval = data["d"]["heartbeat_interval"] / 1000.0
                        await ws.send_str(json.dumps(identify))
                        hb = asyncio.create_task(self._hb(ws, interval))
                    elif op in (7, 9):
                        break
                if hb:
                    hb.cancel()

    async def _hb(self, ws, interval: float):
        try:
            while not ws.closed and not self._stop.is_set():
                await ws.send_str(json.dumps({"op": 1, "d": None}))
                await asyncio.sleep(interval * 0.9)
        except Exception:
            pass
