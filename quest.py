"""
quest.py — GMS SYSTEM
Auto Quest: lista e completa quests Discord via API de usuário.

Endpoints:
  GET  /quests/@me                 — lista quests
  POST /quests/{id}/enroll         — aceita a quest
  POST /quests/{id}/heartbeat      — progresso (PLAY_ON_DESKTOP / PLAY_ACTIVITY / STREAM_ON_DESKTOP)
  POST /quests/{id}/video-progress — progresso (WATCH_VIDEO / WATCH_VIDEO_ON_MOBILE)
  POST /quests/{id}/claim-reward   — reivindica recompensa

NOTA: User-Agent DEVE incluir Electron para heartbeats funcionarem.
      Sem Electron no UA → 401 Unauthorized nos heartbeats.

Importado por bot.py:
    from quest import QuestSession, list_quests, _quest_label, _quest_type
"""

import asyncio
import base64
import json
import random
import uuid
from typing import Optional

import aiohttp

API_BASE = "https://discord.com/api/v10"

# CRÍTICO: User-Agent deve incluir Electron para heartbeats de quest.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "discord/1.0.9208 Chrome/128.0.6613.186 "
    "Electron/32.2.1 Safari/537.36"
)

# Tasks que o bot consegue completar via API REST
SUPPORTED_TASKS = [
    "WATCH_VIDEO",
    "WATCH_VIDEO_ON_MOBILE",
    "PLAY_ACTIVITY",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
]

# Prioridade: vídeo primeiro (menos monitorado), depois activity, depois desktop/stream
TASK_PRIORITY = [
    "WATCH_VIDEO",
    "WATCH_VIDEO_ON_MOBILE",
    "PLAY_ACTIVITY",
    "PLAY_ON_DESKTOP",
    "STREAM_ON_DESKTOP",
]

UNSUPPORTED_TASKS = [
    "PLAY_ON_XBOX",
    "PLAY_ON_PLAYSTATION",
    "PLAY_ON_MOBILE",
]

# Intervalos mais humanos (com jitter aplicado em runtime)
HEARTBEAT_BASE     = 28          # base ~28s em vez de 20s fixo
HEARTBEAT_JITTER   = 7.5         # ±7.5s
VIDEO_SPEED_BASE   = 9.0         # segundos de vídeo por tick
VIDEO_SPEED_JITTER = 2.2
ENROLL_DELAY_MIN   = 2.8         # pausa após enroll antes do primeiro progresso
ENROLL_DELAY_MAX   = 7.5


def _headers(token: str) -> dict:
    return {
        "Authorization": token,
        "User-Agent": UA,
        "Content-Type": "application/json",
        "X-Discord-Locale": "pt-BR",
        "X-Super-Properties": _super_properties(),
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://discord.com",
        "Referer": "https://discord.com/channels/@me",
    }


def _super_properties() -> str:
    """
    X-Super-Properties mais completo.
    Inclui campos que o anti-spam do Discord passou a observar.
    Build number e versão do cliente devem ser atualizados periodicamente.
    """
    props = {
        "os": "Windows",
        "browser": "Discord Client",
        "device": "",
        "system_locale": "pt-BR",
        "browser_user_agent": UA,
        "browser_version": "1.0.9208",
        "os_version": "10.0.19045",
        "referrer": "",
        "referring_domain": "",
        "referrer_current": "",
        "referring_domain_current": "",
        "release_channel": "stable",
        "client_build_number": 412580,
        "client_event_source": None,
        "has_client_mods": False,
        "client_launch_id": str(uuid.uuid4()),
        "client_heartbeat_session_id": str(uuid.uuid4()),
    }
    return base64.b64encode(
        json.dumps(props, separators=(",", ":")).encode()
    ).decode()


# ── filtro de quests ──────────────────────────────────────────────────────────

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
    import time
    us  = q.get("userStatus") or q.get("user_status") or {}
    cfg = q.get("config") or {}

    if us.get("completed_at") or us.get("completedAt"):
        return False

    expires = cfg.get("expires_at") or cfg.get("expiresAt")
    if expires:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            if dt.timestamp() <= time.time():
                return False
        except Exception:
            pass

    task_cfg = _task_config(q)
    tasks    = task_cfg.get("tasks") or {}
    return any(t in tasks for t in SUPPORTED_TASKS)


def _get_task_info(q: dict) -> tuple[str, dict, Optional[str], Optional[str]]:
    """
    Retorna (taskName, taskData, applicationId, exePath).
    Escolhe a task pela ordem de prioridade (vídeo primeiro).
    """
    cfg      = q.get("config") or {}
    task_cfg = _task_config(q)
    tasks    = task_cfg.get("tasks") or {}

    task_name = None
    for t in TASK_PRIORITY:
        if tasks.get(t) is not None:
            task_name = t
            break
    if not task_name:
        return "PLAY_ON_DESKTOP", {}, None, None

    task_data = tasks[task_name] or {}
    apps      = task_data.get("applications") or []
    app_id    = (
        (cfg.get("application") or {}).get("id")
        or (apps[0].get("id") if apps else None)
    )

    exe_path = None
    if apps:
        exes = apps[0].get("executables") or []
        for exe in exes:
            if exe.get("os") == "win32":
                name = (exe.get("name") or "").strip()
                if name:
                    exe_path = name
                    break

    return task_name, task_data, str(app_id) if app_id else None, exe_path


def _quest_label(q: dict) -> str:
    cfg  = q.get("config") or {}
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


# ── API ───────────────────────────────────────────────────────────────────────

async def list_quests(token: str) -> list[dict]:
    async with aiohttp.ClientSession(headers=_headers(token)) as s:
        async with s.get(f"{API_BASE}/quests/@me") as r:
            if r.status == 401:
                raise RuntimeError("Token inválido ou sessão encerrada pelo Discord")
            if r.status == 200:
                data = await r.json(content_type=None)
                if isinstance(data, dict):
                    quests = data.get("quests") or []
                    excluded = data.get("excluded_quests") or []
                    all_quests = quests + excluded
                elif isinstance(data, list):
                    all_quests = data
                else:
                    all_quests = []

                available = [q for q in all_quests if _is_available(q)]
                if available:
                    # ordena: vídeo primeiro
                    def _prio(q):
                        t = _get_task_info(q)[0]
                        try:
                            return TASK_PRIORITY.index(t)
                        except ValueError:
                            return 99
                    available.sort(key=_prio)
                    return available

        async with s.get(f"{API_BASE}/users/@me/quests") as r2:
            if r2.status == 200:
                data2 = await r2.json(content_type=None)
                if isinstance(data2, dict):
                    data2 = data2.get("quests") or []
                if isinstance(data2, list):
                    avail = [q for q in data2 if _is_available(q)]
                    return avail

    return []


# ── QuestSession ──────────────────────────────────────────────────────────────

class QuestSession:
    """
    Executa UMA quest específica.

    Estado público:
        status   : str
        progress : float (0.0–1.0)
        active   : bool
        label    : str
    """

    def __init__(self, token: str, quest: dict):
        self.token = token
        self.quest = quest
        self.qid   = quest.get("id") or quest.get("quest_id")
        self.label = _quest_label(quest)
        self.qtype = _quest_type(quest)

        task_name, task_data, app_id, exe_path = _get_task_info(quest)
        self.task_name = task_name
        self.app_id    = app_id
        self.exe_path  = exe_path   # pode ser None — não inventamos path genérico

        target = task_data.get("target")
        self.duration = int(target) if target else 30

        us   = quest.get("userStatus") or quest.get("user_status") or {}
        prog = (us.get("progress") or {}).get(task_name) or {}
        self.done_s = int(prog.get("value") or 0)

        self._user_id: Optional[str] = None

        self.status   = "aguardando"
        self.progress = min(1.0, self.done_s / max(1, self.duration))
        self.active   = False
        self.error: Optional[str] = None

        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()

    def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self.active = True
        self._task  = asyncio.create_task(self._run(), name=f"quest-{self.qid}")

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

                self.status = "aceitando quest..."
                await self._enroll(http)

                # pausa humana depois do enroll
                delay = random.uniform(ENROLL_DELAY_MIN, ENROLL_DELAY_MAX)
                self.status = f"aguardando {delay:.1f}s..."
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                    return
                except asyncio.TimeoutError:
                    pass

                self.status = "iniciando progresso..."
                if self.qtype == "WATCH_VIDEO":
                    await self._do_video(http)
                else:
                    await self._do_heartbeat(http)

                self.status = "reivindicando recompensa..."
                await self._claim(http)
                self.status   = "concluído ✅"
                self.progress = 1.0
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.error  = str(e)
            self.status = f"erro: {e}"
        finally:
            self.active = False

    async def _fetch_user_id(self, http):
        async with http.get(f"{API_BASE}/users/@me") as r:
            if r.status == 401:
                raise RuntimeError("Sessão invalidada pelo Discord (401)")
            if r.status == 200:
                me = await r.json(content_type=None)
                self._user_id = str(me.get("id", ""))

    async def _enroll(self, http):
        while True:
            async with http.post(
                f"{API_BASE}/quests/{self.qid}/enroll",
                json={"location": 11},
            ) as r:
                if r.status == 429:
                    d = await r.json(content_type=None)
                    wait = float(d.get("retry_after", 2)) + random.uniform(0.4, 1.2)
                    await asyncio.sleep(wait)
                    continue
                if r.status == 401:
                    body = await r.text()
                    raise RuntimeError(f"Enroll recusado (401): {body[:180]}")
                # 200 / 204 / 400 (já enrolled) → ok
                break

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
        total   = self.duration

        # PLAY_ACTIVITY usa stream_key no formato call:{app_id}:1
        # PLAY_ON_DESKTOP e STREAM_ON_DESKTOP NÃO usam stream_key
        if self.qtype == "PLAY_ACTIVITY":
            stream_key = f"call:{self.app_id or '0'}:1"
        else:
            stream_key = None

        while elapsed < total and not self._stop.is_set():
            terminal = (elapsed + HEARTBEAT_BASE) >= total

            payload: dict = {"terminal": terminal}
            if stream_key:
                payload["stream_key"] = stream_key
            if self.app_id:
                payload["application_id"] = self.app_id
            # só manda executable_path se veio da quest de verdade
            if self.exe_path:
                payload["executable_path"] = self.exe_path
            # NÃO manda executable_fingerprint — valor inventado é detecção

            while True:
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/heartbeat",
                    json=payload,
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        wait = float(d.get("retry_after", 2)) + random.uniform(0.5, 1.4)
                        await asyncio.sleep(wait)
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(
                            f"Heartbeat recusado (HTTP {r.status}): {body[:200]}"
                        )
                    if r.status not in (200, 204):
                        body = await r.text()
                        raise RuntimeError(
                            f"Heartbeat erro HTTP {r.status}: {body[:200]}"
                        )
                    try:
                        body = await r.json(content_type=None)
                        val  = (
                            (body.get("progress") or {})
                            .get(self.task_name, {})
                            .get("value")
                        )
                        if val is not None:
                            elapsed = int(val)
                        else:
                            elapsed += HEARTBEAT_BASE
                    except Exception:
                        elapsed += HEARTBEAT_BASE
                    break

            self.progress = min(1.0, elapsed / total)
            self.status   = f"rodando {int(self.progress*100)}% ({elapsed}s/{total}s)"

            if not terminal:
                # jitter humano
                interval = HEARTBEAT_BASE + random.uniform(-HEARTBEAT_JITTER, HEARTBEAT_JITTER)
                interval = max(18.0, interval)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass

    async def _do_video(self, http):
        elapsed = float(self.done_s)
        total   = float(self.duration)

        while elapsed < total and not self._stop.is_set():
            step = VIDEO_SPEED_BASE + random.uniform(-VIDEO_SPEED_JITTER, VIDEO_SPEED_JITTER)
            step = max(6.0, step)

            try:
                await asyncio.wait_for(self._stop.wait(), timeout=step)
                break
            except asyncio.TimeoutError:
                pass

            elapsed = min(total, elapsed + step + random.uniform(-0.6, 0.9))

            while True:
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(elapsed)},
                ) as r:
                    if r.status == 429:
                        d = await r.json(content_type=None)
                        wait = float(d.get("retry_after", 2)) + random.uniform(0.4, 1.1)
                        await asyncio.sleep(wait)
                        continue
                    if r.status in (401, 403):
                        body = await r.text()
                        raise RuntimeError(
                            f"Video-progress recusado (HTTP {r.status}): {body[:200]}"
                        )
                    break

            self.progress = min(1.0, elapsed / total)
            self.status   = f"vídeo {int(self.progress*100)}% ({int(elapsed)}s/{int(total)}s)"

        # timestamp final
        if not self._stop.is_set():
            try:
                async with http.post(
                    f"{API_BASE}/quests/{self.qid}/video-progress",
                    json={"timestamp": int(total)},
                ) as r:
                    pass
            except Exception:
                pass
