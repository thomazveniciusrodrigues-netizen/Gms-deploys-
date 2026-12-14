"""
quest.py — Discoby
Auto Quest com presence real do jogo no Gateway (estilo Ghovy).
Enquanto a quest roda, o perfil mostra "Jogando <jogo>" com application_id certo.
"""

from __future__ import annotations

import asyncio
import base64
import json
import random
import time
import uuid
from datetime import datetime
from typing import Optional, Callable, Awaitable

import aiohttp

API_BASE = "https://discord.com/api/v10"
WS_URL = "wss://gateway.discord.gg/?v=10&encoding=json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "discord/1.0.9212 Chrome/128.0.6613.186 "
    "Electron/32.2.2 Safari/537.36"
)
CLIENT_BUILD = 413580
CLIENT_VERSION = "1.0.9212"

SUPPORTED_TASKS = [
    "WATCH_VIDEO",
    "WATCH_VIDEO_ON_MOBILE",
    "PLAY_ACTIVITY",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
    "STREAM",
    "PLAY_ON_XBOX",
    "PLAY_ON_PLAYSTATION",
    "PLAY_ON_MOBILE",
]
TASK_PRIORITY = [
    "WATCH_VIDEO",
    "WATCH_VIDEO_ON_MOBILE",
    "PLAY_ACTIVITY",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
    "STREAM",
    "PLAY_ON_MOBILE",
    "PLAY_ON_XBOX",
    "PLAY_ON_PLAYSTATION",
]

HEARTBEAT_BASE = 30.0
HEARTBEAT_JITTER = 10.0
VIDEO_SPEED_BASE = 8.0
VIDEO_SPEED_JITTER = 2.5
ENROLL_DELAY_MIN = 3.5
ENROLL_DELAY_MAX = 9.0


def _super_properties() -> str:
    props = {
        "os": "Windows",
        "browser": "Discord Client",
        "device": "",
        "system_locale": "pt-BR",
        "browser_user_agent": UA,
        "browser_version": CLIENT_VERSION,
        "os_version": "10.0.19045",
        "referrer": "",
        "referring_domain": "",
        "referrer_current": "",
        "referring_domain_current": "",
        "release_channel": "stable",
        "client_build_number": CLIENT_BUILD,
        "client_event_source": None,
        "has_client_mods": False,
        "client_launch_id": str(uuid.uuid4()),
        "client_heartbeat_session_id": str(uuid.uuid4()),
        "launch_signature": str(uuid.uuid4()),
        "client_app_state": "focused",
    }
    return base64.b64encode(json.dumps(props, separators=(",", ":")).encode()).decode()


def _headers(token: str) -> dict:
    return {
        "Authorization": token,
        "User-Agent": UA,
        "Content-Type": "application/json",
        "X-Discord-Locale": "pt-BR",
        "X-Discord-Timezone": "America/Sao_Paulo",
        "X-Super-Properties": _super_properties(),
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://discord.com",
        "Referer": "https://discord.com/channels/@me",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }


def _task_config(q: dict) -> dict:
    cfg = q.get("config") or {}
    return (
        cfg.get("task_config_v2")
        or cfg.get("taskConfigV2")
        or cfg.get("task_config")
        or cfg.get("taskConfig")
        or {}
    )


def _is_available(q: dict) -> bool:
    us = q.get("userStatus") or q.get("user_status") or {}
    cfg = q.get("config") or {}
    if us.get("completed_at") or us.get("completedAt"):
        return False
    expires = cfg.get("expires_at") or cfg.get("expiresAt")
    if expires:
        try:
            dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            if dt.timestamp() <= time.time():
                return False
        except Exception:
            pass
    tasks = _task_config(q).get("tasks") or {}
    if any(t in tasks for t in SUPPORTED_TASKS):
        return True
    # quests com config sem tasks listadas ainda podem ser válidas
    cfg = q.get("config") or {}
    if cfg.get("application") or cfg.get("messages"):
        return True
    return False


def _get_task_info(q: dict) -> tuple:
    cfg = q.get("config") or {}
    tasks = _task_config(q).get("tasks") or {}
    task_name = None
    for t in TASK_PRIORITY:
        if tasks.get(t) is not None:
            task_name = t
            break
    if not task_name:
        return "PLAY_ON_DESKTOP", {}, None, None
    task_data = tasks[task_name] or {}
    apps = task_data.get("applications") or []
    app_id = (
        (cfg.get("application") or {}).get("id")
        or (apps[0].get("id") if apps else None)
    )
    exe_path = None
    if apps:
        for exe in (apps[0].get("executables") or []):
            if exe.get("os") == "win32":
                name = (exe.get("name") or "").strip()
                if name:
                    exe_path = name
                    break
    return task_name, task_data, str(app_id) if app_id else None, exe_path


def _quest_label(q: dict) -> str:
    cfg = q.get("config") or {}
    msgs = cfg.get("messages") or {}
    return (
        msgs.get("quest_name")
        or msgs.get("questName")
        or msgs.get("game_title")
        or (cfg.get("application") or {}).get("name")
        or str(q.get("id", "quest"))
    )


def _quest_type(q: dict) -> str:
    task_name, _, _, _ = _get_task_info(q)
    tn = (task_name or "").upper()
    if "VIDEO" in tn or "WATCH" in tn:
        return "WATCH_VIDEO"
    if "STREAM" in tn:
        return "STREAM"
    if "ACTIVITY" in tn or "MINI" in tn:
        return "PLAY_ACTIVITY"
    # features flag às vezes marca activity
    cfg = q.get("config") or {}
    feats = cfg.get("features") or []
    if any("activity" in str(f).lower() for f in feats):
        return "PLAY_ACTIVITY"
    return "PLAY_ON_DESKTOP"


def _group_label(qtype: str) -> str:
    if qtype == "WATCH_VIDEO":
        return "VÍDEO"
    if qtype == "PLAY_ACTIVITY":
        return "ATIVIDADE"
    if qtype == "STREAM":
        return "STREAM"
    return "JOGO"


async def list_quests(token: str) -> list:
    async with aiohttp.ClientSession(headers=_headers(token)) as s:
        async with s.get(f"{API_BASE}/quests/@me") as r:
            if r.status == 401:
                raise RuntimeError("Token inválido ou sessão encerrada pelo Discord")
            if r.status != 200:
                return []
            data = await r.json(content_type=None)
        if isinstance(data, dict):
            all_q = (data.get("quests") or []) + (data.get("excluded_quests") or [])
        elif isinstance(data, list):
            all_q = data
        else:
            all_q = []
        available = [q for q in all_q if _is_available(q)]

        def _prio(q):
            t = _get_task_info(q)[0]
            try:
                return TASK_PRIORITY.index(t)
            except ValueError:
                return 99

        available.sort(key=_prio)
        return available


class QuestPresence:
    """Mantém Gateway com activity do jogo da quest — perfil mostra jogando de verdade."""

    def __init__(self, token: str, name: str, app_id: Optional[str]):
        self.token = token
        self.name = name or "Discord"
        self.app_id = app_id
        self._stop = asyncio.Event()
        self._task: Optional[asyncio.Task] = None

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="quest-presence")

    def stop(self):
        self._stop.set()
        if self._task:
            self._task.cancel()

    async def _run(self):
        while not self._stop.is_set():
            try:
                await self._session()
            except asyncio.CancelledError:
                return
            except Exception:
                await asyncio.sleep(4)
            if self._stop.is_set():
                return
            await asyncio.sleep(2)

    async def _session(self):
        activity: dict = {
            "name": self.name,
            "type": 0,
            "timestamps": {"start": int(time.time() * 1000)},
        }
        if self.app_id:
            activity["application_id"] = self.app_id
        identify = {
            "op": 2,
            "d": {
                "token": self.token,
                "properties": {
                    "os": "Windows",
                    "browser": "Discord Client",
                    "device": "",
                    "browser_user_agent": UA,
                    "browser_version": CLIENT_VERSION,
                    "os_version": "10.0.19045",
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
                async for msg in ws:
                    if self._stop.is_set():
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


class QuestSession:
    def __init__(self, token: str, quest: dict, on_progress: Optional[Callable] = None):
        self.token = token
        self.quest = quest
        self.qid = quest.get("id") or quest.get("quest_id")
        self.label = _quest_label(quest)
        self.qtype = _quest_type(quest)
        task_name, task_data, app_id, exe_path = _get_task_info(quest)
        self.task_name = task_name
        self.app_id = app_id
        self.exe_path = exe_path
        target = task_data.get("target")
        self.duration = int(target) if target else 30
        us = quest.get("userStatus") or quest.get("user_status") or {}
        prog = (us.get("progress") or {}).get(task_name) or {}
        self.done_s = int(prog.get("value") or 0)
        self.status = "aguardando"
        self.progress = min(1.0, self.done_s / max(1, self.duration))
        self.active = False
        self.error: Optional[str] = None
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self._presence: Optional[QuestPresence] = None
        self.on_progress = on_progress  # async (session) -> None

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self.active = True
        self._task = asyncio.create_task(self._run(), name=f"quest-{self.qid}")

    def stop(self):
        self._stop.set()
        self.active = False
        if self._presence:
            self._presence.stop()
        if "concluído" not in (self.status or ""):
            self.status = "parado"

    async def _notify(self):
        if not self.on_progress:
            return
        try:
            r = self.on_progress(self)
            if asyncio.iscoroutine(r):
                await r
        except Exception:
            pass

    async def _sleep_or_stop(self, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=max(0.1, seconds))
            return True
        except asyncio.TimeoutError:
            return False

    async def _run(self):
        # Presence do jogo ANTES do enroll — perfil já mostra jogando
        self._presence = QuestPresence(self.token, self.label, self.app_id)
        self._presence.start()
        try:
            await asyncio.sleep(random.uniform(1.5, 3.0))
            async with aiohttp.ClientSession(headers=_headers(self.token)) as http:
                if await self._sleep_or_stop(random.uniform(0.8, 2.0)):
                    return
                self.status = "aceitando missão..."
                await self._notify()
                await self._enroll(http)

                delay = random.uniform(ENROLL_DELAY_MIN, ENROLL_DELAY_MAX)
                self.status = f"preparando {delay:.0f}s..."
                await self._notify()
                if await self._sleep_or_stop(delay):
                    return

                self.status = "executando..."
                await self._notify()
                if self.qtype == "WATCH_VIDEO":
                    await self._do_video(http)
                else:
                    await self._do_heartbeat(http)

                if self._stop.is_set():
                    return
                if await self._sleep_or_stop(random.uniform(1.5, 4.0)):
                    return
                self.status = "reivindicando..."
                await self._notify()
                await self._claim(http)
                self.status = "concluído"
                self.progress = 1.0
                await self._notify()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.error = str(e)
            self.status = f"erro: {e}"
            await self._notify()
        finally:
            if self._presence:
                self._presence.stop()
            self.active = False

    async def _enroll(self, http):
        for _ in range(6):
            async with http.post(
                f"{API_BASE}/quests/{self.qid}/enroll",
                json={"location": 11},
            ) as r:
                if r.status == 429:
                    d = await r.json(content_type=None)
                    wait = float(d.get("retry_after", 2)) + random.uniform(0.8, 2.0)
                    if await self._sleep_or_stop(wait):
                        return
                    continue
                if r.status == 401:
                    body = await r.text()
                    raise RuntimeError(
                        f"Sessão invalidada no enroll (401). {body[:120]}"
                    )
                return

    async def _claim(self, http):
        try:
            async with http.post(
                f"{API_BASE}/quests/{self.qid}/claim-reward",
                json={"location": 4, "platform": "desktop"},
            ) as r:
                pass
        except Exception:
            pass

    async def _do_heartbeat(self, http):
        elapsed = self.done_s
        total = self.duration
        stream_key = f"call:{self.app_id or '0'}:1" if self.qtype == "PLAY_ACTIVITY" else None
        while elapsed < total and not self._stop.is_set():
            terminal = (elapsed + HEARTBEAT_BASE) >= total
            payload: dict = {"terminal": terminal}
            if stream_key:
                payload["stream_key"] = stream_key
            if self.app_id:
                payload["application_id"] = self.app_id
            if self.exe_path:
                payload["executable_path"] = self.exe_path
            ok = False
            for _ in range(5):
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/heartbeat",
                    json=payload,
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        wait = float(d.get("retry_after", 2)) + random.uniform(1.0, 2.5)
                        if await self._sleep_or_stop(wait):
                            return
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(f"Heartbeat bloqueado ({r.status}). {body[:140]}")
                    if r.status not in (200, 204):
                        body = await r.text()
                        raise RuntimeError(f"Heartbeat HTTP {r.status}: {body[:140]}")
                    try:
                        body = await r.json(content_type=None)
                        val = (
                            (body.get("progress") or {})
                            .get(self.task_name, {})
                            .get("value")
                        )
                        elapsed = int(val) if val is not None else elapsed + int(HEARTBEAT_BASE)
                    except Exception:
                        elapsed += int(HEARTBEAT_BASE)
                    ok = True
                    break
            if not ok:
                raise RuntimeError("Heartbeat falhou após retries")
            self.progress = min(1.0, elapsed / total)
            self.status = f"executando {int(self.progress * 100)}%"
            await self._notify()
            if not terminal:
                interval = max(22.0, HEARTBEAT_BASE + random.uniform(-HEARTBEAT_JITTER, HEARTBEAT_JITTER))
                interval += random.uniform(0, 3.0)
                if await self._sleep_or_stop(interval):
                    return

    async def _do_video(self, http):
        elapsed = float(self.done_s)
        total = float(self.duration)
        while elapsed < total and not self._stop.is_set():
            step = max(5.5, VIDEO_SPEED_BASE + random.uniform(-VIDEO_SPEED_JITTER, VIDEO_SPEED_JITTER))
            if await self._sleep_or_stop(step):
                break
            elapsed = min(total, elapsed + step + random.uniform(-0.8, 1.2))
            for _ in range(5):
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(elapsed)},
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        wait = float(d.get("retry_after", 2)) + random.uniform(0.8, 2.0)
                        if await self._sleep_or_stop(wait):
                            return
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(f"Video-progress bloqueado ({r.status}). {body[:140]}")
                    break
            self.progress = min(1.0, elapsed / total)
            self.status = f"vídeo {int(self.progress * 100)}%"
            await self._notify()
            if await self._sleep_or_stop(random.uniform(0.6, 1.8)):
                return
        if not self._stop.is_set():
            try:
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(total)},
                ) as r:
                    pass
            except Exception:
                pass
