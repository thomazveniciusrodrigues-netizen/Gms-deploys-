"""
quest.py — GMS SYSTEM (stealth edition)
Auto Quest lento e quieto pra não tomar ban/deslog.
"""

import asyncio
import base64
import hashlib
import json
import random
import struct
import time
import uuid
from datetime import datetime
from typing import Optional

import aiohttp

API_BASE = "https://discord.com/api/v10"

# UA realista de Discord desktop Electron recente
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "discord/1.0.9156 Chrome/128.0.6613.186 "
    "Electron/32.2.2 Safari/537.36"
)

SUPPORTED_TASKS = [
    "WATCH_VIDEO",
    "WATCH_VIDEO_ON_MOBILE",
    "PLAY_ACTIVITY",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
]

# Intervalos bem mais lentos + jitter pra não parecer robô
HEARTBEAT_BASE = 45          # base 45s
HEARTBEAT_JITTER = 25        # ±25s → entre 20~70s
VIDEO_SPEED_BASE = 18        # segundos de vídeo por tick
VIDEO_JITTER = 8
ENROLL_DELAY = (8, 18)       # delay após enroll
CLAIM_DELAY = (12, 25)
BETWEEN_QUESTS = (90, 180)   # tempo morto entre quests no auto


def _headers(token: str) -> dict:
    return {
        "Authorization": token,
        "User-Agent": UA,
        "Content-Type": "application/json",
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "X-Discord-Locale": "pt-BR",
        "X-Discord-Timezone": "America/Sao_Paulo",
        "X-Super-Properties": _super_properties(),
        "Origin": "https://discord.com",
        "Referer": "https://discord.com/channels/@me",
        "Sec-Ch-Ua": '"Not;A=Brand";v="24", "Chromium";v="128"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }


def _super_properties() -> str:
    props = {
        "os": "Windows",
        "browser": "Discord Client",
        "device": "",
        "system_locale": "pt-BR",
        "browser_user_agent": UA,
        "browser_version": "32.2.2",
        "os_version": "10.0.19045",
        "referrer": "",
        "referring_domain": "",
        "referrer_current": "",
        "referring_domain_current": "",
        "release_channel": "stable",
        "client_build_number": 326021,
        "client_event_source": None,
        "design_id": 0,
    }
    return base64.b64encode(json.dumps(props, separators=(",", ":")).encode()).decode()


def _generate_fingerprint(user_id: str) -> str:
    """Fingerprint mais realista, com timestamps e hashes variáveis."""
    guid = str(uuid.uuid4())
    now = int(time.time())
    machine_hash = hashlib.sha256((guid + user_id + str(now)).encode()).digest()
    header_hash = hashlib.sha256(("pe_header_" + user_id + guid[:8]).encode()).digest()
    section_hash = hashlib.sha256(("pe_section_" + user_id).encode()).digest()
    cert_hash = hashlib.sha256(("pe_cert_" + user_id + str(now // 100)).encode()).digest()

    buf = bytearray(146)
    buf[0] = 1
    buf[1] = 1
    struct.pack_into("<Q", buf, 2, random.randint(65000000, 68000000))
    struct.pack_into("<I", buf, 10, now - random.randint(100000, 500000))
    struct.pack_into("<I", buf, 14, 0x02500000)
    buf[18:50] = header_hash
    buf[50:82] = machine_hash
    buf[82:114] = section_hash
    buf[114:146] = cert_hash

    key = hashlib.sha256((user_id + "https://discord.com/careers").encode()).digest()
    for i in range(1, len(buf)):
        buf[i] ^= key[(i - 1) & 31]

    return base64.b64encode(bytes(buf)).decode()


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

    task_cfg = _task_config(q)
    tasks = task_cfg.get("tasks") or {}
    return any(t in tasks for t in SUPPORTED_TASKS)


def _get_task_info(q: dict) -> tuple[str, dict, Optional[str], Optional[str]]:
    cfg = q.get("config") or {}
    task_cfg = _task_config(q)
    tasks = task_cfg.get("tasks") or {}

    task_name = None
    for t in SUPPORTED_TASKS:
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
        exes = apps[0].get("executables") or []
        for exe in exes:
            if exe.get("os") == "win32":
                exe_path = exe.get("name", "").strip()
                if exe_path:
                    break

    return task_name, task_data, str(app_id) if app_id else None, exe_path


def _quest_label(q: dict) -> str:
    cfg = q.get("config") or {}
    msgs = cfg.get("messages") or {}
    return (
        msgs.get("quest_name")
        or msgs.get("questName")
        or msgs.get("game_title")
        or msgs.get("task_incomplete")
        or cfg.get("task_name")
        or (cfg.get("application") or {}).get("name")
        or str(q.get("id", "quest"))
    )


def _quest_type(q: dict) -> str:
    task_name, _, _, _ = _get_task_info(q)
    if "VIDEO" in task_name or "WATCH" in task_name:
        return "WATCH_VIDEO"
    if "STREAM" in task_name:
        return "STREAM"
    if "ACTIVITY" in task_name:
        return "PLAY_ACTIVITY"
    return "PLAY_ON_DESKTOP"


async def list_quests(token: str) -> list[dict]:
    async with aiohttp.ClientSession(headers=_headers(token)) as s:
        async with s.get(f"{API_BASE}/quests/@me") as r:
            if r.status == 401:
                raise RuntimeError("Token inválido ou banido")
            if r.status == 200:
                data = await r.json(content_type=None)
                if isinstance(data, dict):
                    all_quests = (data.get("quests") or []) + (data.get("excluded_quests") or [])
                elif isinstance(data, list):
                    all_quests = data
                else:
                    all_quests = []
                available = [q for q in all_quests if _is_available(q)]
                if available:
                    return available

        async with s.get(f"{API_BASE}/users/@me/quests") as r2:
            if r2.status == 200:
                data2 = await r2.json(content_type=None)
                if isinstance(data2, dict):
                    data2 = data2.get("quests") or []
                if isinstance(data2, list):
                    return [q for q in data2 if _is_available(q)]
    return []


class QuestSession:
    def __init__(self, token: str, quest: dict):
        self.token = token
        self.quest = quest
        self.qid = quest.get("id") or quest.get("quest_id")
        self.label = _quest_label(quest)
        self.qtype = _quest_type(quest)

        task_name, task_data, app_id, exe_path = _get_task_info(quest)
        self.task_name = task_name
        self.app_id = app_id
        self.exe_path = exe_path or f"C:\\Program Files\\{app_id or 'game'}\\game.exe"

        target = task_data.get("target")
        self.duration = int(target) if target else 45

        us = quest.get("userStatus") or quest.get("user_status") or {}
        prog = (us.get("progress") or {}).get(task_name) or {}
        self.done_s = int(prog.get("value") or 0)

        self._fingerprint: Optional[str] = None
        self._user_id: Optional[str] = None

        self.status = "aguardando"
        self.progress = min(1.0, self.done_s / max(1, self.duration))
        self.active = False
        self.error: Optional[str] = None

        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self.active = True
        self._task = asyncio.create_task(self._run(), name=f"quest-{self.qid}")

    def stop(self):
        self._stop.set()
        self.active = False
        if "concluído" not in self.status:
            self.status = "parado"

    async def _run(self):
        try:
            async with aiohttp.ClientSession(headers=_headers(self.token)) as http:
                self.status = "buscando usuário..."
                await self._fetch_user_id(http)
                await asyncio.sleep(random.uniform(3, 7))

                self.status = "fazendo enroll..."
                await self._enroll(http)
                await asyncio.sleep(random.uniform(*ENROLL_DELAY))

                self.status = "iniciando progresso..."
                if self.qtype == "WATCH_VIDEO":
                    await self._do_video(http)
                else:
                    await self._do_heartbeat(http)

                await asyncio.sleep(random.uniform(*CLAIM_DELAY))
                self.status = "reivindicando recompensa..."
                await self._claim(http)

                self.status = "concluído ✅"
                self.progress = 1.0
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.error = str(e)
            self.status = f"erro: {e}"
        finally:
            self.active = False

    async def _fetch_user_id(self, http):
        async with http.get(f"{API_BASE}/users/@me") as r:
            if r.status == 200:
                me = await r.json(content_type=None)
                self._user_id = str(me.get("id", ""))
                self._fingerprint = _generate_fingerprint(self._user_id)

    async def _enroll(self, http):
        self.status = "aceitando quest..."
        for attempt in range(5):
            async with http.post(
                f"{API_BASE}/quests/{self.qid}/enroll",
                json={"location": 11},
            ) as r:
                if r.status == 429:
                    d = await r.json(content_type=None)
                    wait = float(d.get("retry_after", 5)) + random.uniform(1, 3)
                    await asyncio.sleep(wait)
                    continue
                if r.status in (200, 204, 400):  # 400 = já enrolled
                    return
                if r.status in (401, 403):
                    body = await r.text()
                    raise RuntimeError(f"Enroll bloqueado ({r.status}): {body[:150]}")
                await asyncio.sleep(random.uniform(2, 5))
        raise RuntimeError("Enroll falhou após várias tentativas")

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

            payload = {"terminal": terminal}
            if stream_key:
                payload["stream_key"] = stream_key
            if self.app_id:
                payload["application_id"] = self.app_id
            if self.exe_path:
                payload["executable_path"] = self.exe_path
            if self._fingerprint:
                payload["executable_fingerprint"] = self._fingerprint

            success = False
            for attempt in range(4):
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/heartbeat",
                    json=payload,
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        wait = float(d.get("retry_after", 8)) + random.uniform(2, 6)
                        await asyncio.sleep(wait)
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(f"Heartbeat bloqueado ({r.status}): {body[:180]}")
                    if r.status not in (200, 204):
                        body = await r.text()
                        if attempt < 3:
                            await asyncio.sleep(random.uniform(5, 12))
                            continue
                        raise RuntimeError(f"Heartbeat erro {r.status}: {body[:180]}")

                    try:
                        body = await r.json(content_type=None)
                        val = (body.get("progress") or {}).get(self.task_name, {}).get("value")
                        if val is not None:
                            elapsed = int(val)
                        else:
                            elapsed += HEARTBEAT_BASE
                    except Exception:
                        elapsed += HEARTBEAT_BASE
                    success = True
                    break

            if not success:
                raise RuntimeError("Heartbeat falhou após retries")

            self.progress = min(1.0, elapsed / total)
            self.status = f"rodando {int(self.progress*100)}% ({elapsed}s/{total}s)"

            if not terminal:
                wait = HEARTBEAT_BASE + random.uniform(-HEARTBEAT_JITTER, HEARTBEAT_JITTER)
                wait = max(18, wait)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=wait)
                except asyncio.TimeoutError:
                    pass

    async def _do_video(self, http):
        elapsed = float(self.done_s)
        total = float(self.duration)

        while elapsed < total and not self._stop.is_set():
            wait = VIDEO_SPEED_BASE + random.uniform(-VIDEO_JITTER, VIDEO_JITTER)
            wait = max(10, wait)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=wait)
                break
            except asyncio.TimeoutError:
                pass

            elapsed = min(total, elapsed + wait + random.uniform(-2, 3))

            for attempt in range(3):
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(elapsed)},
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        await asyncio.sleep(float(d.get("retry_after", 5)) + random.uniform(1, 4))
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(f"Video progress bloqueado: {body[:150]}")
                    break

            self.progress = min(1.0, elapsed / total)
            self.status = f"vídeo {int(self.progress*100)}% ({int(elapsed)}s/{int(total)}s)"

        if not self._stop.is_set():
            try:
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(total)},
                ) as r:
                    pass
            except Exception:
                pass
