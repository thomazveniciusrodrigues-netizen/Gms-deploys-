import asyncio
import base64
import io
import json
import os
import random
import re
import sys
import textwrap
from typing import Optional

import aiohttp
import discord
from discord import app_commands

from quest import QuestSession, list_quests, _quest_label, _quest_type
from spoofer import PlaytimeSpoofer, ActivitySpoofer

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BOT_TOKEN = os.environ.get("DISCORD_TOKEN")
if not BOT_TOKEN:
    sys.exit("Variável de ambiente DISCORD_TOKEN não definida.")

DATA_DIR    = os.environ.get("DATA_DIR", "data")
BANNER_URL  = os.environ.get("BANNER_URL")
BANNER_PATH = os.path.join(DATA_DIR, "banner.png")
# ID do cargo VIP que será dado a quem comprar Premium
VIP_ROLE_ID = int(os.environ.get("VIP_ROLE_ID", "0"))
# ID do canal onde abrir ticket de Premium
PREMIUM_CHANNEL_ID = int(os.environ.get("PREMIUM_CHANNEL_ID", "0"))
os.makedirs(DATA_DIR, exist_ok=True)

TUTORIALS_DIR = os.path.join(DATA_DIR, "tutorials")
TUTORIALS_CFG = os.path.join(DATA_DIR, "tutorials.json")
FEATURES_FILE = os.path.join(DATA_DIR, "features.json")
os.makedirs(TUTORIALS_DIR, exist_ok=True)


def _load_tutorials() -> dict:
    try:
        with open(TUTORIALS_CFG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_tutorials(data: dict):
    try:
        with open(TUTORIALS_CFG, "w") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


DEFAULT_FEATURES = {
    "cloner_servidor": {"enabled": True, "reason": "", "until": None},
    "cloner_emojis":   {"enabled": True, "reason": "", "until": None},
    "cloner_stickers": {"enabled": True, "reason": "", "until": None},
    "hypesquad":       {"enabled": True, "reason": "", "until": None},
    "auto_quest":      {"enabled": True, "reason": "", "until": None},
    "playtime":        {"enabled": True, "reason": "", "until": None},
    "activity":        {"enabled": True, "reason": "", "until": None},
    "status_perfil":   {"enabled": True, "reason": "", "until": None},
    "servidores":      {"enabled": True, "reason": "", "until": None},
    "premium":         {"enabled": True, "reason": "", "until": None},
    "clonar_perfil":   {"enabled": True, "reason": "", "until": None},
    "privar_conta":    {"enabled": True, "reason": "", "until": None},
    "platform_spoof":  {"enabled": True, "reason": "", "until": None},
    "atividades_rec":  {"enabled": True, "reason": "", "until": None},
    "farm_insignia":   {"enabled": True, "reason": "", "until": None},
}

FEATURE_KEY_MAP = {
    "cloner": "cloner_servidor",
    "emojis": "cloner_emojis",
    "stickers": "cloner_stickers",
    "hype": "hypesquad",
    "quest": "auto_quest",
    "playtime": "playtime",
    "activity": "activity",
    "insignias": "farm_insignia",
    "msg_clone": "servidores",
    "status_pres": "status_perfil",
    "status_conta": "status_perfil",
    "alt_status": "status_perfil",
    "servers": "servidores",
    "premium": "premium",
    "clone_perfil": "clonar_perfil",
    "privar": "privar_conta",
    "platform": "platform_spoof",
    "recentes": "atividades_rec",
}


def _load_features() -> dict:
    try:
        with open(FEATURES_FILE) as f:
            data = json.load(f)
            for k, v in DEFAULT_FEATURES.items():
                data.setdefault(k, dict(v))
            return data
    except (OSError, ValueError):
        return {k: dict(v) for k, v in DEFAULT_FEATURES.items()}


def _save_features(data: dict):
    try:
        with open(FEATURES_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


def is_feature_enabled(key: str, member=None) -> tuple:
    """Membros comuns respeitam bloqueio; admin/manage_guild passa."""
    if member is not None:
        try:
            perms = getattr(member, "guild_permissions", None)
            if perms and (perms.administrator or perms.manage_guild):
                return True, ""
        except Exception:
            pass
    data = _load_features()
    feat = data.get(key, {"enabled": True})
    if not feat.get("enabled", True):
        reason = feat.get("reason") or "Em manutenção"
        until = feat.get("until")
        until_note = (feat.get("until_note") or "").strip()
        extra = ""
        if until:
            extra = f"\nVolta em: <t:{until}:R>"
        elif until_note:
            extra = f"\nRetorno: {until_note}"
        return False, f"{reason}{extra}"
    return True, ""


PRESENCE_PRESETS = {
    # application_id = app oficial do jogo no Discord (ícone vem do app)
    # image = asset key do app; se vazio, o cliente usa o ícone padrão do application_id
    "gta5": {
        "type": "playing",
        "name": "Grand Theft Auto V",
        "details": "Los Santos",
        "state": "Online",
        "application_id": "271212785586110464",
        "image": "",
        "duration": 0,
    },
    "fivem": {
        "type": "playing",
        "name": "FiveM",
        "details": "Roleplay",
        "state": "Jogando",
        "application_id": "1103472572386508901",
        "image": "",
        "duration": 0,
    },
    "cs2": {
        "type": "playing",
        "name": "Counter-Strike 2",
        "details": "Competitive",
        "state": "Em partida",
        "application_id": "1158887223904501780",
        "image": "",
        "duration": 0,
    },
    "valorant": {
        "type": "playing",
        "name": "VALORANT",
        "details": "Unrated",
        "state": "Em partida",
        "application_id": "700136079562833950",
        "image": "",
        "duration": 0,
    },
    "roblox": {
        "type": "playing",
        "name": "Roblox",
        "details": "Playing",
        "state": "Online",
        "application_id": "1005469186783440896",
        "image": "",
        "duration": 0,
    },
    "minecraft": {
        "type": "playing",
        "name": "Minecraft",
        "details": "Survival",
        "state": "Construindo",
        "application_id": "356198029852344322",
        "image": "",
        "duration": 0,
    },
    "league": {
        "type": "playing",
        "name": "League of Legends",
        "details": "Ranked Solo",
        "state": "Em partida",
        "application_id": "401518684349890560",
        "image": "",
        "duration": 0,
    },
    "fortnite": {
        "type": "playing",
        "name": "Fortnite",
        "details": "Battle Royale",
        "state": "Em partida",
        "application_id": "432980957394370560",
        "image": "",
        "duration": 0,
    },
    "spotify": {
        "type": "listening",
        "name": "Spotify",
        "details": "Música",
        "state": "Discoby Tools",
        "application_id": "",
        "image": "spotify:ab67616d0000b273",
        "duration": 0,
    },
}


# Emoji padrão dos botões (pode trocar com /config_emoji)
# https://cdn.discordapp.com/emojis/1579025296303063135.webp?size=96&animated=true
DEFAULT_BTN_EMOJI = "<a:gms:1579025296303063135>"
VIP_EMOJI = "<a:vip:1515408630223081483>"
HYPE_EMOJI = {
    1: "<:bravery:947493488432386078>",
    2: "<:brilliance:947493511027105852>",
    3: "<:balance:947493460011798598>",
}
SWORD_EMOJIS = [
    "<a:s1:1513955481805394070>",
    "<a:s2:1513955483793359029>",
    "<a:s3:1513955486016475266>",
    "<a:s4:1513955488671469790>",
    "<a:s5:1513955493201318039>",
    "<a:s6:1513955496841711737>",
    "<a:s7:1513955499484123216>",
    "<a:s8:1513955505830236240>",
    "<a:s9:1513955479141875952>",
    "<a:s10:1513954601777496154>",
]
CONTROLLER_EMOJIS = [
    "<a:c1:1513956408909889618>",
    "<a:c2:1513956406624256091>",
    "<a:c3:1513956403847630948>",
    "<a:c4:1513956399825158164>",
    "<a:c5:1513956390639505528>",
    "<a:c6:1513954604428169216>",
]
# horas / jogos por nível de espada
SWORD_TIERS = [
    (100, 10), (250, 25), (500, 50), (1000, 75), (2000, 100),
    (3000, 150), (5000, 200), (7500, 250), (10000, 300), (15000, 400),
]
CONTROLLER_TIERS = [
    (200, 15), (500, 40), (1000, 80), (2500, 120), (5000, 200), (10000, 350),
]
MSG_CLONE_FREE = 40
MSG_CLONE_PREMIUM = 500

EMOJI_FILE = os.path.join(DATA_DIR, "button_emoji.json")


def _load_btn_emoji() -> str:
    try:
        with open(EMOJI_FILE) as f:
            data = json.load(f)
            e = (data.get("emoji") or "").strip()
            if e:
                return e
    except (OSError, ValueError):
        pass
    return DEFAULT_BTN_EMOJI


def _save_btn_emoji(emoji: str):
    global DEFAULT_BTN_EMOJI
    try:
        with open(EMOJI_FILE, "w") as f:
            json.dump({"emoji": emoji}, f)
        DEFAULT_BTN_EMOJI = emoji
    except OSError:
        pass


def btn_emoji() -> str:
    """Emoji atual dos botões do painel."""
    return _load_btn_emoji()


BOT_STATUS_FILE = os.path.join(DATA_DIR, "bot_status.json")


def _load_bot_status() -> dict:
    try:
        with open(BOT_STATUS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"status": "online", "type": "playing", "text": "Discoby Tools"}


def _save_bot_status(data: dict):
    try:
        with open(BOT_STATUS_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


async def apply_bot_status(bot_instance=None):
    """Aplica status/atividade salvos no bot (online/dnd/etc + playing/watching…)."""
    b = bot_instance or bot
    cfg = _load_bot_status()
    status_map = {
        "online": discord.Status.online,
        "idle": discord.Status.idle,
        "dnd": discord.Status.dnd,
        "invisible": discord.Status.invisible,
    }
    type_map = {
        "playing": discord.ActivityType.playing,
        "watching": discord.ActivityType.watching,
        "listening": discord.ActivityType.listening,
        "competing": discord.ActivityType.competing,
        "streaming": discord.ActivityType.streaming,
    }
    st = status_map.get(cfg.get("status", "online"), discord.Status.online)
    at = type_map.get(cfg.get("type", "playing"), discord.ActivityType.playing)
    txt = (cfg.get("text") or "Discoby Tools")[:128]
    act = discord.Activity(type=at, name=txt)
    if at == discord.ActivityType.streaming:
        act = discord.Streaming(name=txt, url=cfg.get("url") or "https://twitch.tv/discord")
    await b.change_presence(status=st, activity=act)



BTN_EMOJI_MAP_FILE = os.path.join(DATA_DIR, "button_emojis.json")


def _load_btn_map() -> dict:
    try:
        with open(BTN_EMOJI_MAP_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_btn_map(data: dict):
    try:
        with open(BTN_EMOJI_MAP_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


def emoji_for(key: str) -> str:
    """Emoji específico do botão ou o global."""
    data = _load_btn_map()
    return (data.get(key) or data.get("global") or _load_btn_emoji())



def apply_panel_emoji(view: "discord.ui.View"):
    """Aplica o emoji atual (btn_emoji) em todos os botões do View.
    Chamado no __init__ de cada painel — assim /config_emoji + reabrir o painel
    (ou /reset_painel) já mostra o emoji novo, sem reiniciar o host.
    Botões com emoji fixo intencional (casas HypeSquad, Tutorial, plataformas) ficam de fora.
    """
    raw = btn_emoji()
    if not raw:
        return
    skip_labels = {
        "Tutorial Token", "PC", "Mobile", "Voltar",  # Voltar can still take panel emoji
        "Bravery", "Brilliance", "Balance",
    }
    # Voltar SHOULD take the panel emoji — remove it from skip
    skip_labels.discard("Voltar")
    for item in view.children:
        if not isinstance(item, discord.ui.Button):
            continue
        if item.label in skip_labels:
            continue
        # preserve intentional unicode-only house buttons
        if item.label in ("Bravery", "Brilliance", "Balance"):
            continue
        try:
            item.emoji = raw
        except Exception:
            pass




def parse_emoji_input(raw: str) -> Optional[str]:
    """
    Aceita:
      - <:nome:id> ou <a:nome:id>
      - só o id numérico
      - URL cdn.discordapp.com/emojis/ID.webp?...
    Retorna a string de emoji pronta pra botão, ou None.
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    # já no formato discord
    m = re.match(r"<a?:\w+:\d+>", raw)
    if m:
        return m.group(0)
    # URL do CDN
    m = re.search(r"emojis/(\d+)\.(?:webp|png|gif)", raw)
    if m:
        eid = m.group(1)
        animated = "animated=true" in raw.lower() or raw.lower().endswith(".gif")
        return f"<a:gms:{eid}>" if animated else f"<:gms:{eid}>"
    # só id
    if raw.isdigit():
        return f"<a:gms:{raw}>"
    return None

API = "https://discord.com/api/v10"
CDN = "https://cdn.discordapp.com"
UA  = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FALLBACK_TYPE = {5: 0, 15: 0, 13: 2}

# Paleta
C_PURPLE  = 0x7C3AED   # roxo principal
C_GOLD    = 0xF59E0B   # dourado Premium
C_GREEN   = 0x10B981   # sucesso
C_RED     = 0xEF4444   # erro/perigo
C_DARK    = 0x1E1E2E   # fundo escuro

HOUSES = {
    1: ("Bravery",    0x9C84EF, 1 << 6),
    2: ("Brilliance", 0xF47B67, 1 << 7),
    3: ("Balance",    0x45DDC0, 1 << 8),
}

sessions    = {}   # {user_id: dict}
running     = set()
quests      = {}   # {user_id: QuestSession}
quest_lists = {}   # {user_id: list[dict]}
playtime    = {}   # {user_id: PlaytimeSpoofer}
activity    = {}   # {user_id: ActivitySpoofer}
auto_quest  = {}   # {user_id: asyncio.Task}  — modo automático Premium
rich_pres   = {}   # {user_id: asyncio.Task}  — rich presence loop
rich_cfg    = {}   # {user_id: dict}  — config da rich presence atual
quest_pres  = {}   # {user_id: asyncio.Task}  — presence "Discoby auto Quest"


# ══════════════════════════════════════════════════════════════════════════════
# Persistência
# ══════════════════════════════════════════════════════════════════════════════

TOKENS_FILE = os.path.join(DATA_DIR, "tokens.json")


def _load_tokens() -> dict:
    try:
        with open(TOKENS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_tokens(data: dict):
    try:
        with open(TOKENS_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


MAX_ACCOUNTS_FREE    = 1
MAX_ACCOUNTS_PREMIUM = 5


def _user_entry(data: dict, user_id: int) -> dict:
    """Retorna (criando se necessário) a entrada multi-conta do usuário."""
    key = str(user_id)
    if key not in data or "accounts" not in data[key]:
        # migra formato antigo  {token, name}  →  novo
        old = data.get(key)
        if old and "token" in old:
            data[key] = {"accounts": [{"token": old["token"], "name": old["name"], "discord_id": ""}], "active": 0}
        else:
            data[key] = {"accounts": [], "active": 0}
    return data[key]


def save_account(user_id: int, token: str, name: str, discord_id: str = "", index: int | None = None):
    """Adiciona ou atualiza uma conta. index=None → adiciona ao final."""
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    acc = {"token": token, "name": name, "discord_id": discord_id}
    if index is None:
        entry["accounts"].append(acc)
    else:
        entry["accounts"][index] = acc
    _save_tokens(data)


def save_token(user_id: int, token: str, name: str):
    """Compat — salva/substitui conta ativa."""
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    idx = entry.get("active", 0)
    if not entry["accounts"]:
        entry["accounts"].append({"token": token, "name": name, "discord_id": ""})
        idx = 0
    else:
        idx = min(idx, len(entry["accounts"]) - 1)
        entry["accounts"][idx] = {"token": token, "name": name, "discord_id": ""}
    entry["active"] = idx
    _save_tokens(data)


def load_token(user_id: int) -> Optional[dict]:
    """Retorna a conta ativa ou None."""
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    accounts = entry.get("accounts", [])
    if not accounts:
        return None
    idx = min(entry.get("active", 0), len(accounts) - 1)
    return accounts[idx]


def load_all_accounts(user_id: int) -> list[dict]:
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    return entry.get("accounts", [])


def get_active_index(user_id: int) -> int:
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    accounts = entry.get("accounts", [])
    return min(entry.get("active", 0), max(0, len(accounts) - 1))


def set_active_index(user_id: int, index: int):
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    entry["active"] = index
    _save_tokens(data)


def delete_account(user_id: int, index: int):
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    accounts = entry.get("accounts", [])
    if 0 <= index < len(accounts):
        accounts.pop(index)
    if accounts:
        entry["active"] = min(entry.get("active", 0), len(accounts) - 1)
    else:
        entry["active"] = 0
    _save_tokens(data)


def delete_token(user_id: int):
    """Compat — remove conta ativa."""
    data = _load_tokens()
    entry = _user_entry(data, user_id)
    accounts = entry.get("accounts", [])
    idx = min(entry.get("active", 0), max(0, len(accounts) - 1))
    if accounts:
        accounts.pop(idx)
    entry["active"] = min(idx, max(0, len(accounts) - 1))
    _save_tokens(data)


def is_premium(member: discord.Member) -> bool:
    if not VIP_ROLE_ID:
        return False
    return any(r.id == VIP_ROLE_ID for r in member.roles)


# ══════════════════════════════════════════════════════════════════════════════
# API wrapper
# ══════════════════════════════════════════════════════════════════════════════

class RateLimited(RuntimeError):
    pass


def _clean_token(raw: str) -> str:
    """Limpa token colado (aspas, Bearer, quebras, zero-width)."""
    t = (raw or "").strip()
    for ch in ("﻿", "​", "‌", "‍", " "):
        t = t.replace(ch, "")
    t = "".join(t.split())  # remove all whitespace including newlines
    if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"'):
        t = t[1:-1].strip()
    low = t.lower()
    if low.startswith("bearer"):
        t = t[6:].lstrip(" :")
    if low.startswith("bot "):
        t = t[4:].lstrip()
    return t.strip()


class Api:
    def __init__(self, token):
        token = _clean_token(token)
        self.token = token
        headers = {
            "Authorization": token,
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
            "Content-Type": "application/json",
            "Origin": "https://discord.com",
            "Referer": "https://discord.com/channels/@me",
            "X-Discord-Locale": "pt-BR",
        }
        self.s = aiohttp.ClientSession(
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=60),
        )

    async def __aenter__(self): return self
    async def __aexit__(self, *_): await self.s.close()

    async def call(self, method, path, **kw):
        max_wait = kw.pop("max_wait", 60)
        while True:
            async with self.s.request(method, API + path, **kw) as r:
                if r.status == 429:
                    d = await r.json(content_type=None)
                    wait = float(d.get("retry_after", 1)) + 0.3
                    if wait > max_wait:
                        raise RateLimited(f"rate-limit ({int(wait)}s)")
                    await asyncio.sleep(wait)
                    continue
                await asyncio.sleep(0.35)
                if r.status == 204:
                    return None
                data = await r.json(content_type=None)
                if r.status >= 400:
                    if isinstance(data, dict):
                        msg = data.get("message") or data.get("error") or str(data)[:200]
                        errs = data.get("errors")
                        if errs:
                            msg = f"{msg} | {errs}"
                    else:
                        msg = str(data)[:200]
                    raise RuntimeError(f"{r.status} {msg}")
                return data

    async def data_uri(self, url):
        async with self.s.get(url) as r:
            if r.status != 200:
                return None
            raw  = await r.read()
            mime = r.headers.get("Content-Type", "image/png")
        return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


# ══════════════════════════════════════════════════════════════════════════════
# Clone logic (inalterado)
# ══════════════════════════════════════════════════════════════════════════════

def map_overwrites(ch, role_map, src_id, dst_id):
    out = []
    for o in ch.get("permission_overwrites", []):
        if o["type"] != 0:
            continue
        new_id = dst_id if o["id"] == src_id else role_map.get(o["id"])
        if new_id:
            out.append({"id": new_id, "type": 0, "allow": o["allow"], "deny": o["deny"]})
    return out


def channel_payload(ch, ctype, parent_id, overwrites):
    p = {
        "name": ch["name"], "type": ctype,
        "permission_overwrites": overwrites,
        "position": ch.get("position", 0),
    }
    if parent_id: p["parent_id"] = parent_id
    if ctype in (0, 5, 15):
        p["topic"] = ch.get("topic")
        p["nsfw"]  = ch.get("nsfw", False)
        p["rate_limit_per_user"] = ch.get("rate_limit_per_user", 0)
    elif ctype in (2, 13):
        p["bitrate"] = min(ch.get("bitrate") or 64000, 96000)
        if ctype == 2: p["user_limit"] = ch.get("user_limit", 0)
    return p


async def wipe(api, dst_id, errors):
    for ch in await api.call("GET", f"/guilds/{dst_id}/channels"):
        try: await api.call("DELETE", f"/channels/{ch['id']}")
        except RuntimeError as e: errors.append(f"apagar canal {ch['name']}: {e}")
    for r in await api.call("GET", f"/guilds/{dst_id}/roles"):
        if r["id"] == dst_id or r.get("managed"): continue
        try: await api.call("DELETE", f"/guilds/{dst_id}/roles/{r['id']}")
        except RuntimeError as e: errors.append(f"apagar cargo {r['name']}: {e}")


async def clone_roles(api, src_id, dst_id, errors):
    roles    = await api.call("GET", f"/guilds/{src_id}/roles")
    role_map = {}
    for r in roles:
        if r["id"] == src_id:
            try: await api.call("PATCH", f"/guilds/{dst_id}/roles/{dst_id}", json={"permissions": r["permissions"]})
            except RuntimeError as e: errors.append(f"permissões @everyone: {e}")
    ordered = [r for r in sorted(roles, key=lambda r: r["position"]) if r["id"] != src_id and not r.get("managed")]
    for r in ordered:
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/roles",
                                 json={"name": r["name"], "permissions": r["permissions"],
                                       "color": r["color"], "hoist": r["hoist"], "mentionable": r["mentionable"]})
            role_map[r["id"]] = new["id"]
        except RuntimeError as e: errors.append(f"criar cargo {r['name']}: {e}")
    if role_map:
        positions = [{"id": role_map[r["id"]], "position": i + 1}
                     for i, r in enumerate(x for x in ordered if x["id"] in role_map)]
        try: await api.call("PATCH", f"/guilds/{dst_id}/roles", json=positions)
        except RuntimeError as e: errors.append(f"ordem cargos: {e}")
    return role_map


async def clone_channels(api, src_id, dst_id, role_map, errors):
    chans  = sorted(await api.call("GET", f"/guilds/{src_id}/channels"), key=lambda c: c.get("position", 0))
    ch_map = {}
    for ch in chans:
        if ch["type"] != 4: continue
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/channels",
                                 json={"name": ch["name"], "type": 4, "position": ch.get("position", 0),
                                       "permission_overwrites": map_overwrites(ch, role_map, src_id, dst_id)})
            ch_map[ch["id"]] = new["id"]
        except RuntimeError as e: errors.append(f"criar categoria {ch['name']}: {e}")
    for ch in chans:
        if ch["type"] == 4: continue
        parent = ch_map.get(ch.get("parent_id"))
        ow     = map_overwrites(ch, role_map, src_id, dst_id)
        ctype  = ch["type"]
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/channels", json=channel_payload(ch, ctype, parent, ow))
        except RuntimeError as e:
            if ctype not in FALLBACK_TYPE:
                errors.append(f"criar canal {ch['name']}: {e}"); continue
            try:
                new = await api.call("POST", f"/guilds/{dst_id}/channels",
                                     json=channel_payload(ch, FALLBACK_TYPE[ctype], parent, ow))
                errors.append(f"canal {ch['name']} criado como tipo {FALLBACK_TYPE[ctype]}")
            except RuntimeError as e2:
                errors.append(f"criar canal {ch['name']}: {e2}"); continue
        ch_map[ch["id"]] = new["id"]
    return ch_map


async def clone_settings(api, src_id, dst_id, ch_map, errors):
    g = await api.call("GET", f"/guilds/{src_id}")
    payload = {
        "name": g["name"],
        "verification_level": g["verification_level"],
        "default_message_notifications": g["default_message_notifications"],
        "explicit_content_filter": g["explicit_content_filter"],
        "afk_timeout": g["afk_timeout"],
        "afk_channel_id": ch_map.get(g.get("afk_channel_id")),
        "system_channel_id": ch_map.get(g.get("system_channel_id")),
    }
    if g.get("icon"):
        icon = await api.data_uri(f"{CDN}/icons/{src_id}/{g['icon']}.png?size=1024")
        if icon: payload["icon"] = icon
    try: await api.call("PATCH", f"/guilds/{dst_id}", json=payload)
    except RuntimeError as e: errors.append(f"configurações: {e}")


async def clone_emojis(api, src_id, dst_id, errors, progress, existing=frozenset()):
    emojis = await api.call("GET", f"/guilds/{src_id}/emojis")
    total  = len(emojis)
    done = failures = 0
    for i, e in enumerate(emojis, 1):
        if e["name"] in existing: continue
        if i % 5 == 1: await progress(f"Clonando emojis... {i}/{total}")
        ext = "gif" if e.get("animated") else "png"
        try: img = await api.data_uri(f"{CDN}/emojis/{e['id']}.{ext}")
        except Exception: img = None
        if not img: continue
        try:
            await api.call("POST", f"/guilds/{dst_id}/emojis",
                           json={"name": e["name"], "image": img}, max_wait=10)
            done += 1
        except RateLimited as ex:
            errors.append(f"emojis: parei em {done}/{total}, {ex}"); return done
        except RuntimeError as ex:
            errors.append(f"emoji {e['name']}: {ex}")
            failures += 1
            if failures >= 3:
                errors.append(f"emojis: parei em {done}/{total} após 3 falhas"); return done
    return done


async def run_clone(token, src_id, dst_id, progress):
    errors = []
    async with Api(token) as api:
        await progress("Limpando o destino...")
        await wipe(api, dst_id, errors)
        await progress("Clonando cargos...")
        role_map = await clone_roles(api, src_id, dst_id, errors)
        await progress("Clonando canais...")
        ch_map = await clone_channels(api, src_id, dst_id, role_map, errors)
        await progress("Aplicando configurações...")
        await clone_settings(api, src_id, dst_id, ch_map, errors)
        await clone_emojis(api, src_id, dst_id, errors, progress)
    return len(role_map), len(ch_map), errors


async def run_emojis(token, src_id, dst_id, progress):
    """Apaga todos os emojis do destino antes de clonar os da origem."""
    errors = []
    async with Api(token) as api:
        # wipe emojis do destino
        await progress("Apagando emojis do destino...")
        current = await api.call("GET", f"/guilds/{dst_id}/emojis")
        for em in current:
            try:
                await api.call("DELETE", f"/guilds/{dst_id}/emojis/{em['id']}")
            except RuntimeError as e:
                errors.append(f"apagar emoji {em['name']}: {e}")
        done = await clone_emojis(api, src_id, dst_id, errors, progress)
    return done, errors


# ══════════════════════════════════════════════════════════════════════════════
# Visual helpers
# ══════════════════════════════════════════════════════════════════════════════

def read_banner():
    try:
        with open(BANNER_PATH, "rb") as f: return f.read()
    except OSError: return None


# ── Cartão PNG (sem embed) — sem linha lateral, cantos arredondados ─────────

BOT_AVATAR_BYTES = None   # preenchido no on_ready, usado pelo card renderer

_CARD_BG     = (43, 45, 49)      # #2b2d31 — igual ao fundo do Discord escuro
_CARD_TEXT   = (235, 235, 240)
_CARD_MUTED  = (148, 155, 164)
_CARD_RADIUS = 28
_CARD_W      = 920

_FONT_CACHE = {}


def _font(size: int, bold: bool = False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    names = (
        ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"] if bold
        else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    )
    roots = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation"]
    font = None
    for root in roots:
        for name in names:
            path = os.path.join(root, name)
            if os.path.exists(path):
                try:
                    font = ImageFont.truetype(path, size)
                    break
                except Exception:
                    pass
        if font:
            break
    if font is None:
        try:
            font = ImageFont.load_default(size=size)
        except Exception:
            font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _strip_markup(text: str) -> str:
    """Remove markdown (** __ ` etc) e emojis custom do Discord pro desenho em PNG."""
    text = re.sub(r"<a?:\w+:\d+>", "", text)          # emoji custom <:nome:id>
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)       # **bold**
    text = re.sub(r"__(.+?)__", r"\1", text)           # __bold__
    text = re.sub(r"`([^`]+)`", r"\1", text)           # `code`
    text = re.sub(r"\*(.+?)\*", r"\1", text)           # *italic*
    return text


def _round_mask(size, radius):
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([(0, 0), (size[0] - 1, size[1] - 1)], radius=radius, fill=255)
    return mask


def _circle_mask(size):
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([(0, 0), (size[0] - 1, size[1] - 1)], fill=255)
    return mask


def render_panel_png(title: str, description: str, footer: str = "Discoby Tools") -> bytes:
    """Desenha o painel como imagem PNG: fundo escuro, cantos arredondados,
    sem nenhuma linha lateral (não é um discord.Embed). Banner no topo
    (se configurado) + thumbnail do bot no canto, igual ao layout de referência."""
    pad       = 36
    width     = _CARD_W
    banner_h  = 0
    banner_im = None

    banner_data = read_banner()
    if banner_data:
        try:
            banner_im = Image.open(io.BytesIO(banner_data)).convert("RGBA")
            ratio     = width / banner_im.width
            banner_h  = int(banner_im.height * ratio)
            banner_im = banner_im.resize((width, banner_h), Image.LANCZOS)
        except Exception:
            banner_im = None

    title_font = _font(34, bold=True)
    body_font  = _font(23)
    foot_font  = _font(17)

    clean_title = _strip_markup(title or "")
    clean_desc  = _strip_markup(description or "")

    # quebra o texto em linhas respeitando a largura útil
    usable_w   = width - pad * 2
    tmp_img    = Image.new("RGB", (10, 10))
    tmp_draw   = ImageDraw.Draw(tmp_img)

    def wrap_text(text, font, max_w):
        lines = []
        for raw_line in text.split("\n"):
            if raw_line.strip() == "":
                lines.append("")
                continue
            words, cur = raw_line.split(" "), ""
            for w in words:
                test = (cur + " " + w).strip()
                if tmp_draw.textlength(test, font=font) <= max_w:
                    cur = test
                else:
                    if cur:
                        lines.append(cur)
                    cur = w
            if cur:
                lines.append(cur)
        return lines

    body_lines = wrap_text(clean_desc, body_font, usable_w - 150)  # reserva espaço do thumbnail
    line_h     = body_font.size + 10

    content_h = pad + 54 + 16 + len(body_lines) * line_h + pad + 28
    height    = banner_h + content_h

    card = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bg   = Image.new("RGBA", (width, height), _CARD_BG + (255,))
    mask = _round_mask((width, height), _CARD_RADIUS)
    card.paste(bg, (0, 0), mask)

    if banner_im is not None:
        # máscara com cantos arredondados só em cima (desenha um retângulo
        # arredondado 2x mais alto — a parte de baixo fica reta, cortada pela
        # altura real do banner)
        top_mask = Image.new("L", (width, banner_h), 0)
        ImageDraw.Draw(top_mask).rounded_rectangle(
            [(0, 0), (width - 1, banner_h * 2 - 1)], radius=_CARD_RADIUS, fill=255)
        card.paste(banner_im, (0, 0), top_mask)

    draw = ImageDraw.Draw(card)

    y = banner_h + pad
    draw.text((pad, y), clean_title, font=title_font, fill=_CARD_TEXT)
    y += 54

    # thumbnail do bot no canto superior direito do corpo de texto
    thumb_size = 96
    if BOT_AVATAR_BYTES:
        try:
            av = Image.open(io.BytesIO(BOT_AVATAR_BYTES)).convert("RGBA")
            av = av.resize((thumb_size, thumb_size), Image.LANCZOS)
            cmask = _circle_mask((thumb_size, thumb_size))
            card.paste(av, (width - pad - thumb_size, banner_h + pad), cmask)
        except Exception:
            pass

    y += 16
    for line in body_lines:
        draw.text((pad, y), line, font=body_font, fill=_CARD_MUTED)
        y += line_h

    # footer
    draw.line([(pad, height - 44), (width - pad, height - 44)], fill=(60, 63, 68), width=1)
    draw.text((pad, height - 32), footer, font=foot_font, fill=_CARD_MUTED)

    buf = io.BytesIO()
    card.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def with_banner(embed):
    """Compat: não gera mais PNG. Retorna lista vazia — use embed= diretamente."""
    return []


def _avatar_url():
    return bot.user.display_avatar.url if bot.user else None


def _embed(title: str, desc: str, color: int = None) -> discord.Embed:
    e = discord.Embed(title=title, description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


# ══════════════════════════════════════════════════════════════════════════════
# Contas + áreas (Perfil / Servidores / Mensagens / Atividades / Premium)
# ══════════════════════════════════════════════════════════════════════════════

def account_embed(uid: int) -> discord.Embed:
    accounts = load_all_accounts(uid)
    active = get_active_index(uid)
    if accounts:
        lines = []
        for i, a in enumerate(accounts):
            marker = "▶" if i == active else "•"
            lines.append(f"{marker} **{a['name']}**")
        desc = (
            "Escolha uma conta para abrir as ferramentas.\n\n"
            + "\n".join(lines)
            + "\n\nCom **1 conta**, ao selecionar já abre o painel.\n"
            "Com várias, selecione e confirme."
        )
    else:
        desc = (
            "Nenhuma conta conectada.\n\n"
            "**Como obter o token:**\n"
            "1. `discord.com` no navegador\n"
            "2. `F12` → Network\n"
            "3. Copie o header `Authorization`\n"
            "4. Cole em **Adicionar Conta**"
        )
    e = discord.Embed(title="Contas", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


async def _open_areas(interaction: discord.Interaction, *, edit: bool = True):
    """Abre o menu de áreas da conta ativa."""
    uid = interaction.user.id
    saved = load_token(uid)
    if not saved:
        emb = account_embed(uid)
        prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        await send_panel(interaction, emb.title or "Contas", emb.description or "", AccountView(uid, prem), edit=edit)
        return
    s = sessions.setdefault(uid, {})
    s.update({"token": saved["token"], "uid": uid, "name": saved["name"]})
    await send_areas_panel(interaction, edit=edit)



def areas_embed(interaction: discord.Interaction) -> discord.Embed:
    s = sessions.get(interaction.user.id) or load_token(interaction.user.id) or {}
    name = s.get("name") or "?"
    e = discord.Embed(
        title="O que você quer fazer?",
        description=(
            f"Conta ativa: **@{name}**\n\n"
            "Escolha uma área abaixo. Depois selecione a ferramenta.\n\n"
            f"{btn_emoji()} **Perfil**\nPersonalize presença, status e aparência.\n\n"
            f"{btn_emoji()} **Servidores**\nCloner, emojis e figurinhas.\n\n"
            f"{btn_emoji()} **Mensagens**\nGifts e mensagens entre canais.\n\n"
            f"{btn_emoji()} **Atividades**\nAuto Quest e missões.\n\n"
            f"💎 **Premium**\nAssinatura e benefícios."
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    url = bot_avatar_url()
    if url:
        e.set_thumbnail(url=url)
    return e


AREA_SECTIONS = [
    ("perfil", "Perfil", "Personalize sua presença, status e aparência."),
    ("servidores", "Servidores", "Organize canais e acompanhe servidores."),
    ("mensagens", "Mensagens", "Gerencie conversas, grupos e conexões."),
    ("atividades", "Atividades", "Acompanhe missões e sessões de voz."),
    ("premium", "Premium", "Compre o premium do bot."),
]


AREA_TOOLS = {
    # uma ferramenta = um lugar só
    "perfil": [
        ("status_conta", "Status da Conta", "Altere o status de presença da conta."),
        ("alt_status", "Alternar Status", "Faça rotação de status personalizados."),
        ("insignias", "Farm Insignia", "Farme as insígnias da conta."),
        ("platform", "Platform Spoofer", "Altere a plataforma exibida."),
        ("hype", "HypeSquad", "Escolha ou remova uma casa."),
        ("privar", "Privar Conta", "Privacidade: DM, perfil público/privado."),
        ("clone_perfil", "Clonar Perfil", "Copia bio, pronomes, nick, avatar e banner."),
    ],
    "servidores": [
        ("cloner", "Cloner de Servidor", "Clone canais, cargos e visual."),
        ("emojis", "Cloner de Emojis", "Transfira emojis entre servidores."),
        ("stickers", "Cloner de Figurinhas", "VIP — clona stickers entre servidores."),
        ("servers", "Gerenciar Servidores", "Liste, saia e organize servidores."),
    ],
    "mensagens": [
        ("msg_clone", "Clonar Mensagens", "Copia texto e fotos entre canais."),
    ],
    "atividades": [
        ("quest", "Auto Quest", "Missões: vídeo, jogo e minigame."),
    ],
    "premium": [
        ("premium", "Premium", "Assinatura e benefícios."),
    ],
}


def build_areas_v2(interaction: discord.Interaction):
    """Painel de áreas limpo: título + seções + botão Abrir."""
    s = sessions.get(interaction.user.id) or load_token(interaction.user.id) or {}
    name = s.get("name") or "?"
    em = btn_emoji()

    layout = discord.ui.LayoutView(timeout=1800)
    children = []

    header = (
        f"# O que você quer fazer?\n"
        f"Escolha uma área abaixo. Depois, selecione a ferramenta que deseja usar.\n"
        f"-# Conta ativa · @{name}"
    )
    block = _v2_section_with_thumb(header)
    children.append(block if block is not None else discord.ui.TextDisplay(header))

    for key, title, desc in AREA_SECTIONS:
        children.append(discord.ui.TextDisplay(f"**{title}**\n{desc}"))
        row = discord.ui.ActionRow()
        btn = discord.ui.Button(
            label="Abrir",
            style=discord.ButtonStyle.success,
        )

        async def _cb(inter: discord.Interaction, area=key):
            tools = AREA_TOOLS.get(area) or []
            title_s = "Premium" if area == "premium" else area.capitalize()
            view = AreaToolsView(inter, area)
            desc_s = (
                "Escolha uma ferramenta no menu.\n\n"
                f"**{len(tools)} ferramentas nesta área**\n"
                + " · ".join(t[1] for t in tools)
            )
            if _has_components_v2():
                try:
                    lay = make_panel_v2(title_s, desc_s, view)
                    await inter.response.edit_message(content=None, embed=None, view=lay)
                    return
                except Exception:
                    pass
            await send_panel(inter, title_s, desc_s, view, edit=True)

        btn.callback = _cb
        row.add_item(btn)
        children.append(row)

    row_b = discord.ui.ActionRow()
    back = discord.ui.Button(
        label="Trocar conta",
        style=discord.ButtonStyle.secondary,
        emoji=em or None,
    )

    async def _back(inter: discord.Interaction):
        uid = inter.user.id
        prem = is_premium(inter.user) if isinstance(inter.user, discord.Member) else False
        emb = account_embed(uid)
        await send_panel(
            inter, emb.title or "Contas", emb.description or "",
            AccountView(uid, prem), edit=True,
        )

    back.callback = _back
    row_b.add_item(back)
    children.append(row_b)

    layout.add_item(discord.ui.Container(*children))
    return layout


async def send_areas_panel(interaction: discord.Interaction, *, edit: bool = True, followup: bool = False):
    """Menu de áreas em Layout V2."""
    emb = areas_embed(interaction)
    view = AreasView(interaction)
    kw = panel_kwargs(
        emb.title or "O que você quer fazer?",
        emb.description or "",
        view,
    )
    try:
        if edit:
            if interaction.response.is_done():
                await interaction.edit_original_response(**{k: v for k, v in kw.items() if k != "embeds"})
            else:
                await interaction.response.edit_message(**{k: v for k, v in kw.items() if k != "embeds"})
            return
        send_kw = {k: v for k, v in kw.items() if k != "embeds"}
        if followup or interaction.response.is_done():
            await interaction.followup.send(**send_kw, ephemeral=True)
        else:
            await interaction.response.send_message(**send_kw, ephemeral=True)
    except Exception as ex:
        print(f"[send_areas_panel] {ex}", flush=True)
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(embed=emb, view=view, ephemeral=True)
            else:
                await interaction.followup.send(embed=emb, view=view, ephemeral=True)
        except Exception:
            pass



class AreasView(discord.ui.View):
    """Menu de áreas: select organizado + trocar conta."""

    def __init__(self, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._uid = interaction.user.id
        opts = []
        for key, title, desc in AREA_SECTIONS:
            opts.append(
                discord.SelectOption(
                    label=title,
                    value=key,
                    description=desc[:100],
                    emoji=emoji_for(f"area_{key}") or None,
                )
            )
        sel = discord.ui.Select(
            placeholder="Escolha uma área…",
            options=opts,
            row=0,
        )

        async def _pick(inter: discord.Interaction, s=sel):
            await self._open_area(inter, s.values[0])

        sel.callback = _pick
        self.add_item(sel)

        em = emoji_for("voltar") or btn_emoji()
        back = discord.ui.Button(
            label="Trocar conta",
            style=discord.ButtonStyle.secondary,
            row=1,
            emoji=em or None,
        )

        async def _back(inter: discord.Interaction):
            uid = inter.user.id
            prem = is_premium(inter.user) if isinstance(inter.user, discord.Member) else False
            emb = account_embed(uid)
            await send_panel(
                inter, emb.title or "Contas", emb.description or "",
                AccountView(uid, prem), edit=True,
            )

        back.callback = _back
        self.add_item(back)

    async def _open_area(self, interaction: discord.Interaction, area: str):
        tools = AREA_TOOLS.get(area) or []
        title_s = "Premium" if area == "premium" else area.capitalize()
        lines = [f"• **{lab}** — {desc}" for _, lab, desc in tools]
        desc = "Selecione a ferramenta no menu.\n\n" + "\n".join(lines)
        view = AreaToolsView(interaction, area)
        await send_panel(interaction, title_s, desc, view, edit=True)


class AreaToolsView(discord.ui.View):
    def __init__(self, interaction: discord.Interaction, area: str):
        super().__init__(timeout=1800)
        self._area = area
        tools = AREA_TOOLS.get(area) or []
        # filtra desativados (admin ainda vê)
        opts = []
        for key, label, desc in tools:
            fkey = FEATURE_KEY_MAP.get(key)
            ok = True
            if fkey:
                ok, _ = is_feature_enabled(fkey, interaction.user)
            if not ok and not (
                isinstance(interaction.user, discord.Member)
                and interaction.user.guild_permissions.administrator
            ):
                continue
            opts.append(discord.SelectOption(label=label[:100], value=key, description=desc[:100]))
        if not opts:
            opts = [discord.SelectOption(label="Nenhuma ferramenta disponível", value="_none")]
        sel = discord.ui.Select(placeholder="Escolha uma ferramenta", options=opts[:25], row=0)

        async def _pick(inter: discord.Interaction, s=sel):
            val = s.values[0]
            if val == "_none":
                return await inter.response.send_message("Nada disponível.", ephemeral=True)
            await open_subpanel(inter, val)

        sel.callback = _pick
        self.add_item(sel)

        btn = discord.ui.Button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)

        async def _back(inter: discord.Interaction):
            emb = areas_embed(inter)
            await send_panel(inter, emb.title or "Áreas", emb.description or "", AreasView(inter), edit=True)

        btn.callback = _back
        self.add_item(btn)
        apply_panel_emoji(self)


class AccountView(discord.ui.View):
    def __init__(self, uid: int, prem: bool = False):
        super().__init__(timeout=300)
        self._uid = uid
        self._prem = prem
        accounts = load_all_accounts(uid)
        active = get_active_index(uid)
        max_acc = MAX_ACCOUNTS_PREMIUM if prem else MAX_ACCOUNTS_FREE

        if accounts:
            opts = [
                discord.SelectOption(
                    label=a["name"][:100],
                    value=str(i),
                    description="Conta ativa" if i == active else "Toque para abrir",
                    default=(i == active and len(accounts) > 1),
                )
                for i, a in enumerate(accounts)
            ]
            sel = discord.ui.Select(placeholder="Selecione uma conta", options=opts, row=0)

            async def _switch(interaction: discord.Interaction, s=sel):
                idx = int(s.values[0])
                set_active_index(interaction.user.id, idx)
                saved = load_token(interaction.user.id)
                if saved:
                    sessions.setdefault(interaction.user.id, {}).update(
                        {"token": saved["token"], "uid": interaction.user.id, "name": saved["name"]}
                    )
                # 1 conta ou seleção → abre áreas na hora
                await _open_areas(interaction, edit=True)

            sel.callback = _switch
            self.add_item(sel)

        can_add = len(accounts) < max_acc
        btn_add = discord.ui.Button(
            label="Adicionar Conta" if can_add else f"Limite ({max_acc})",
            style=discord.ButtonStyle.secondary,
            disabled=not can_add,
            row=1,
            emoji=btn_emoji(),
        )

        async def _add(interaction: discord.Interaction):
            await interaction.response.send_modal(AddAccountModal(prem))

        btn_add.callback = _add
        self.add_item(btn_add)

        btn_rem = discord.ui.Button(
            label="Remover Conta",
            style=discord.ButtonStyle.secondary,
            disabled=not accounts,
            row=1,
            emoji=btn_emoji(),
        )

        async def _rem(interaction: discord.Interaction):
            iuid = interaction.user.id
            accs = load_all_accounts(iuid)
            if not accs:
                return await interaction.response.send_message("Nenhuma conta.", ephemeral=True)
            if len(accs) == 1:
                delete_account(iuid, 0)
                sessions.pop(iuid, None)
                prem2 = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
                emb = account_embed(iuid)
                await send_panel(
                    interaction, emb.title or "Contas", emb.description or "",
                    AccountView(iuid, prem2), edit=True,
                )
                return
            # várias → select
            opts = [discord.SelectOption(label=a["name"][:100], value=str(i)) for i, a in enumerate(accs)]
            v = discord.ui.View(timeout=120)
            sel = discord.ui.Select(placeholder="Qual conta remover?", options=opts)

            async def _do(inter: discord.Interaction, ss=sel):
                delete_account(inter.user.id, int(ss.values[0]))
                if not load_all_accounts(inter.user.id):
                    sessions.pop(inter.user.id, None)
                prem2 = is_premium(inter.user) if isinstance(inter.user, discord.Member) else False
                emb = account_embed(inter.user.id)
                await send_panel(
                    inter, emb.title or "Contas", emb.description or "",
                    AccountView(inter.user.id, prem2), edit=True,
                )

            sel.callback = _do
            v.add_item(sel)
            await interaction.response.send_message("Escolha a conta para remover:", view=v, ephemeral=True)

        btn_rem.callback = _rem
        self.add_item(btn_rem)
        apply_panel_emoji(self)


class AddAccountModal(discord.ui.Modal, title="Adicionar conta"):
    token_in = discord.ui.TextInput(
        label="Token do usuário",
        style=discord.TextStyle.paragraph,
        max_length=400,
        placeholder="Cole só o token (sem Bearer, sem aspas)",
    )

    def __init__(self, prem: bool):
        super().__init__()
        self._prem = prem

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        token = _clean_token(str(self.token_in))
        if not token:
            return await interaction.followup.send("Token vazio.", ephemeral=True)
        if len(token) < 50:
            return await interaction.followup.send(
                f"Token muito curto ({len(token)} chars). Cole o token completo.",
                ephemeral=True,
            )
        uid = interaction.user.id
        max_acc = MAX_ACCOUNTS_PREMIUM if self._prem else MAX_ACCOUNTS_FREE
        if len(load_all_accounts(uid)) >= max_acc:
            return await interaction.followup.send(f"Limite de {max_acc} contas.", ephemeral=True)
        try:
            async with Api(token) as api:
                me = await api.call("GET", "/users/@me")
            if not isinstance(me, dict) or not me.get("id"):
                return await interaction.followup.send(
                    f"Resposta inesperada do Discord: `{str(me)[:120]}`",
                    ephemeral=True,
                )
            name = me.get("username") or me.get("global_name") or "conta"
            did = str(me.get("id") or "")
        except Exception as e:
            err = str(e)
            tip = ""
            if "401" in err:
                tip = (
                    "\n\n**401** = Discord rejeitou o token.\n"
                    "• Gere de novo (troca senha invalida o antigo)\n"
                    "• Cole **sem** `Bearer` e **sem** aspas\n"
                    "• Tem que ser token de **usuário**, não de bot"
                )
            elif "403" in err:
                tip = "\n\n**403** = conta com restrição ou IP bloqueado."
            elif "429" in err:
                tip = "\n\n**429** = rate limit — espera 1 min e tenta de novo."
            return await interaction.followup.send(
                f"Falha no login: `{err}`{tip}",
                ephemeral=True,
            )
        save_account(uid, token, name, did)
        sessions[uid] = {"token": token, "uid": uid, "name": name}
        # atualiza painel na hora — sem fechar
        emb = account_embed(uid)
        try:
            await interaction.edit_original_response(
                **{k: v for k, v in panel_kwargs(emb.title or "Contas", emb.description or "", AccountView(uid, self._prem)).items() if k != "embeds"}
            )
        except Exception:
            await interaction.followup.send(f"Conta **{name}** adicionada. Abra Ferramentas de novo se o painel não atualizou.", ephemeral=True)
        else:
            await interaction.followup.send(f"Conta **{name}** adicionada.", ephemeral=True)


# HubView legado → redireciona para AreasView
def hub_embed(interaction: discord.Interaction) -> discord.Embed:
    return areas_embed(interaction)


class HubView(AreasView):
    """Compat: HubView agora é o menu de áreas."""
    pass


async def open_subpanel(interaction: discord.Interaction, kind: str):
    uid = interaction.user.id
    s   = sessions.get(uid)
    if not s:
        return await interaction.response.send_message(
            "❌ Sessão expirada. Clique em Ferramentas de novo.", ephemeral=True)
    fkey = FEATURE_KEY_MAP.get(kind)
    if fkey:
        ok, msg = is_feature_enabled(fkey, interaction.user)
        if not ok:
            return await interaction.response.send_message(
                f"🚧 Esta função está fora do ar.\n{msg}", ephemeral=True)
    await interaction.response.defer(ephemeral=True)

    # NÃO chama list_quests ao abrir — isso já matou token em várias contas.
    # O usuário carrega a lista com o botão Recarregar dentro do painel.
    if kind == "quest":
        quest_lists.setdefault(uid, [])

    try:
        embed, view = await build_subpanel(kind, s, interaction)
    except RuntimeError as e:
        return await interaction.followup.send(embed=error_embed(f"❌ Erro: {e}"), ephemeral=True)
    title, desc = _embed_title_desc(embed)
    await send_panel(interaction, title, desc, view, ephemeral=True, followup=True)


async def build_subpanel(kind: str, s: dict, interaction: discord.Interaction):
    if kind == "cloner":
        e = clone_panel_embed(s)
        return e, PanelView()
    if kind == "emojis":
        e = await emoji_panel_embed_async(s)
        return e, EmojiView()
    if kind == "stickers":
        prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        if not prem:
            e = discord.Embed(
                title=f"{VIP_EMOJI} Cloner de Figurinhas",
                description="Exclusivo **Premium**. Assine em Premium.",
                color=0x2b2d31,
            )
            return e, PremiumView()
        e = sticker_clone_embed(s)
        return e, StickerCloneView(s, interaction)
    if kind == "hype":
        async with Api(s["token"]) as api:
            me = await api.call("GET", "/users/@me")
        e = hype_panel_embed(me)
        return e, HypeView()
    if kind == "quest":
        ql = quest_lists.get(s.get("uid"), [])
        e = quest_list_embed(s, ql)
        return e, QuestView(s, ql, interaction)
    if kind in ("playtime", "activity", "insignias"):
        e = insignias_hub_embed(s)
        return e, InsigniasHubView(s)
    if kind == "msg_clone":
        e = msg_clone_embed(s, interaction)
        return e, MsgCloneView(s, interaction)
    if kind == "premium":
        e = premium_embed(interaction)
        return e, PremiumView()
    if kind == "status_pres":
        e = status_pres_embed(s)
        return e, StatusPresView(s, interaction)
    if kind == "status_conta":
        e = status_conta_embed(s)
        return e, StatusContaView(s)
    if kind == "alt_status":
        e = status_pres_embed(s)
        return e, StatusPresView(s, interaction)
    if kind == "servers":
        prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        e = servers_embed(s)
        return e, ServersView(s, prem, interaction)
    if kind == "clone_perfil":
        e = clone_perfil_embed(s)
        return e, ClonePerfilView(s)
    if kind == "privar":
        e = privar_embed(s)
        return e, PrivarView(s)
    if kind == "platform":
        e = platform_embed(s)
        return e, PlatformView(s)
    if kind == "recentes":
        e = recentes_embed(s)
        return e, RecentesView(s)
    raise RuntimeError(f"painel desconhecido: {kind}")


# ══════════════════════════════════════════════════════════════════════════════
# Sub-painéis: embeds
# ══════════════════════════════════════════════════════════════════════════════

def clone_panel_embed(s: dict) -> discord.Embed:
    src = f"{s['src_name']}  (`{s['src']}`)" if s.get("src") else "Não definido"
    dst = f"{s['dst_name']}  (`{s['dst']}`)" if s.get("dst") else "Não definido"
    desc = (
        f"**Conta:** {s.get('name','?')}\n\n"
        f"**Origem:** {src}\n"
        f"**Destino:** {dst}\n\n"
        "O servidor de destino será completamente apagado antes da clonagem.\n"
        "Apenas canais, cargos e configurações visuais são copiados."
    )
    e = discord.Embed(title="Cloner de Servidor", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


def emoji_panel_embed(s: dict, dst_emojis: list | None = None) -> discord.Embed:
    src = f"{s['src_name']}  (`{s['src']}`)" if s.get("src") else "Não definido"
    dst = f"{s['dst_name']}  (`{s['dst']}`)" if s.get("dst") else "Não definido"
    extra = ""
    if dst_emojis is not None:
        if dst_emojis:
            preview = "  ".join(f"`:{em['name']}:`" for em in dst_emojis[:20])
            suffix  = f"  *(+{len(dst_emojis)-20} mais)*" if len(dst_emojis) > 20 else ""
            extra   = f"\n\n**Emojis no destino ({len(dst_emojis)}):** {preview}{suffix}"
        else:
            extra = "\n\n**Emojis no destino:** Nenhum emoji encontrado."
    desc = (
        f"**Conta:** {s.get('name','?')}\n\n"
        f"**Origem:** {src}\n"
        f"**Destino:** {dst}\n\n"
        f"Os emojis existentes no servidor de destino serão **apagados** antes da clonagem.{extra}"
    )
    e = discord.Embed(title="Cloner de Emojis", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


async def emoji_panel_embed_async(s: dict) -> discord.Embed:
    """Versão assíncrona: busca emojis do destino pelo token."""
    dst_emojis = None
    if s.get("token") and s.get("dst"):
        try:
            async with Api(s["token"]) as api:
                dst_emojis = await api.call("GET", f"/guilds/{s['dst']}/emojis")
        except Exception:
            dst_emojis = []
    return emoji_panel_embed(s, dst_emojis)


def hype_panel_embed(me: dict) -> discord.Embed:
    flags = me.get("public_flags", 0)
    hid   = next((h for h, (_, _, bit) in HOUSES.items() if flags & bit), None)
    hname = HOUSES[hid][0] if hid else "Nenhuma"
    color = HOUSES[hid][1] if hid else 0x2b2d31
    desc = (
        f"**Conta:** {me.get('username','?')}\n"
        f"**Casa atual:** {hname}\n\n"
        "Selecione uma casa abaixo para alterar seu perfil HypeSquad,\n"
        "ou remova a casa atual."
    )
    e = discord.Embed(title="HypeSquad", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


def _split_quests(quest_list: list) -> dict:
    """Separa quests em vídeo / minigame / pc."""
    video, activity, desktop = [], [], []
    for q in quest_list:
        qt = _quest_type(q)
        if qt == "WATCH_VIDEO":
            video.append(q)
        elif qt == "PLAY_ACTIVITY":
            activity.append(q)
        else:
            desktop.append(q)
    return {"video": video, "activity": activity, "desktop": desktop}


def quest_list_embed(s: dict, quest_list: list) -> discord.Embed:
    """Layout resumo: resumo + contagens por grupo."""
    uid = s.get("uid")
    q = quests.get(uid)
    name = s.get("name") or "?"
    groups = _split_quests(quest_list)
    n_vid = len(groups["video"])
    n_game = len(groups["desktop"])
    n_act = len(groups["activity"])
    n_all = len(quest_list)

    if q and q.active:
        status = f"**Em execução:** {q.label}\nProgresso: **{int(q.progress*100)}%** — {q.status}"
    elif q and q.error:
        status = f"**Erro:** {q.error[:120]}"
    elif q:
        status = f"**Última:** {q.label} — {q.status}"
    else:
        status = "Acompanhe e execute missões da conta."

    desc = (
        f"**Conta:** @{name}\n"
        f"{status}\n\n"
        f"**Missões disponíveis:** {n_all} · "
        f"**Vídeos:** {n_vid} · **Jogos:** {n_game} · **Atividades:** {n_act}\n\n"
        "Escolha um grupo para executar todas as missões dele, "
        "ou selecione uma missão específica.\n\n"
        "O perfil mostra **Jogando** o jogo da missão enquanto roda "
        "(presence real) — mesmo padrão do Ghovy."
    )
    if not quest_list:
        desc += "\n\nLista vazia — use **Recarregar**."
    e = discord.Embed(title="Auto Quest", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e



def playtime_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp  = playtime.get(uid)
    if sp and sp.active:
        pct    = int(sp.progress * 100)
        status = f"Em execução  —  {sp.status}\nProgresso: **{pct}%**  —  {sp.forged}/{sp.total} jogos  ·  {sp.logged_hours:.0f}h registradas"
        color  = C_GREEN
    elif sp:
        status = f"Parado  —  {sp.status}"
        color  = 0x2b2d31
    else:
        status = "Aguardando início."
        color  = 0x2b2d31

    desc = (
        f"**Conta:** {s.get('name','?')}\n"
        f"**Status:** {status}\n\n"
        "Registra horas de jogo retroativamente via analytics do Discord."
    )
    e = discord.Embed(title="Playtime Spoofer", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


def activity_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp  = activity.get(uid)
    if sp and sp.active:
        status = f"Em execução  —  {sp.status}\nTrocas realizadas: **{sp.count}**"
        color  = C_GREEN
    elif sp:
        status = sp.status
        color  = 0x2b2d31
    else:
        status = "Aguardando início."
        color  = 0x2b2d31

    desc = (
        f"**Conta:** {s.get('name','?')}\n"
        f"**Status:** {status}\n\n"
        "Alterna o status de jogo do perfil a cada aproximadamente 1 minuto."
    )
    e = discord.Embed(title="Activity Spoofer", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


def premium_embed(interaction: discord.Interaction) -> discord.Embed:
    prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
    body = (
        "Você já possui o Premium ativo. Aproveite todas as funções exclusivas."
        if prem else
        "Desbloqueie o acesso completo ao Discoby Tools e automatize tudo sem limites."
    )
    extras = (
        "\n\n**Auto Quest Automático** — detecta e completa quests sozinho\n"
        "**Multi-conta** — até 5 contas salvas simultâneas\n"
        "**Status Agendado** — agenda rotação automática de Rich Presence\n"
        "**Mass Leave Seletivo** — sai de servidores com filtros avançados\n"
        "**Backup de Servidor** — exporta estrutura completa como JSON\n"
        "**Cloner Avançado** — modos seletivos de clonagem\n"
        "**Execução Prioritária** — sem fila\n"
        "**Suporte Direto** — atendimento exclusivo com o desenvolvedor"
    )
    if not prem:
        extras += (
            "\n\n**Como adquirir:** Clique em **Abrir Ticket** abaixo.\n"
            "O desenvolvedor entrará em contato e o cargo será entregue após confirmação."
        )
    desc = body + extras
    e = discord.Embed(title=f"{VIP_EMOJI}  Discoby Tools — Premium", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


# ══════════════════════════════════════════════════════════════════════════════
# Status de Perfil (Rich Presence customizado)
# ══════════════════════════════════════════════════════════════════════════════

_ACT_TYPES = {
    "playing":   (0, "Jogando"),
    "streaming": (1, "Streamando"),
    "listening": (2, "Ouvindo"),
    "watching":  (3, "Assistindo"),
}

WS_URL = "wss://gateway.discord.gg/?v=10&encoding=json"


async def _send_rich_presence(token: str, cfg: dict):
    """Mantém conexão WS com o Gateway e reenvia a presence a cada heartbeat."""
    import aiohttp as _ah
    act_key  = cfg.get("type", "playing")
    act_type, _ = _ACT_TYPES.get(act_key, (0, "Jogando"))
    name     = cfg.get("name", "Discoby Tools")
    details  = cfg.get("details", "")
    state    = cfg.get("state", "")
    img_key  = (cfg.get("image") or "").strip()
    app_id   = (cfg.get("application_id") or "").strip()
    duration = cfg.get("duration", 0)   # segundos; 0 = sem tempo

    start_ts = int(__import__("time").time() * 1000)

    activity: dict = {"name": name, "type": act_type}
    if details:
        activity["details"] = details
    if state:
        activity["state"] = state
    if app_id:
        activity["application_id"] = app_id
    # assets: key do app OU url externa (mp:) — evita interrogação quando app_id existe
    if img_key:
        activity["assets"] = {"large_image": img_key, "large_text": name}
    elif app_id:
        # sem key custom → Discord usa o ícone padrão do application_id
        activity["assets"] = {"large_text": name}
    activity["timestamps"] = {"start": start_ts}
    if duration:
        activity["timestamps"]["end"] = start_ts + int(duration) * 1000

    identify_payload = {
        "op": 2,
        "d": {
            "token": token,
            "properties": {
                "os": "Windows",
                "browser": "Discord Client",
                "device": "",
                "browser_user_agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "discord/1.0.9212 Chrome/128.0.6613.186 "
                    "Electron/32.2.2 Safari/537.36"
                ),
                "browser_version": "1.0.9212",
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

    async with _ah.ClientSession() as session:
        async with session.ws_connect(WS_URL) as ws:
            async for msg in ws:
                if msg.type != _ah.WSMsgType.TEXT:
                    break
                data = __import__("json").loads(msg.data)
                op = data.get("op")
                if op == 10:  # Hello
                    hb_interval = data["d"]["heartbeat_interval"] / 1000
                    await ws.send_str(__import__("json").dumps(identify_payload))
                    asyncio.create_task(_heartbeat(ws, hb_interval))
                elif op == 11:
                    pass
                elif op == 7:
                    break
                elif op == 9:  # Invalid Session
                    break


async def _heartbeat(ws, interval: float):
    seq = None
    while not ws.closed:
        await ws.send_str(__import__("json").dumps({"op": 1, "d": seq}))
        await asyncio.sleep(interval)


async def _rich_presence_loop(uid: int, token: str, cfg: dict):
    """Mantém o rich presence ativo. Reconecta se cair."""
    while uid in rich_pres:
        try:
            await asyncio.wait_for(_send_rich_presence(token, cfg), timeout=600)
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(5)


async def _quest_presence_loop(uid: int, token: str):
    """Enquanto há uma quest ativa, mostra 'Discoby auto Quest' no perfil publicamente."""
    cfg = {
        "type":    "playing",
        "name":    "Discoby auto Quest",
        "details": "Completando quests automaticamente",
        "state":   "Discoby Tools 🛠️",
        "image":   "",
        "duration": 0,
        "start_ts": int(__import__("time").time() * 1000),
    }
    while uid in quest_pres:
        try:
            await asyncio.wait_for(_send_rich_presence(token, cfg), timeout=600)
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(5)


def _start_quest_presence(uid: int, token: str):
    """Inicia a presence de quest se não estiver ativa."""
    if uid not in quest_pres:
        task = asyncio.create_task(
            _quest_presence_loop(uid, token), name=f"qp-{uid}")
        quest_pres[uid] = task


def _stop_quest_presence(uid: int):
    """Para a presence de quest."""
    task = quest_pres.pop(uid, None)
    if task:
        task.cancel()


def status_pres_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    cfg = rich_cfg.get(uid)
    ativo = uid in rich_pres

    if cfg and ativo:
        _, type_name = _ACT_TYPES.get(cfg.get("type", "playing"), (0, "Jogando"))
        dur = cfg.get("duration", 0)
        dur_str = f"{dur // 3600}h {(dur % 3600) // 60}m" if dur else "Sem timer"
        status = (
            f"**ATIVO** — {type_name} **{cfg.get('name','?')}**\n"
            f"Detalhes: {cfg.get('details','—')}  |  Estado: {cfg.get('state','—')}\n"
            f"Timer: {dur_str}"
        )
        color = C_GREEN
    elif cfg:
        status = "Configurado mas parado."
        color  = 0x2b2d31
    else:
        status = "Nenhuma presence configurada."
        color  = 0x2b2d31

    desc = (
        f"**Conta:** {s.get('name','?')}\n"
        f"**Status:** {status}\n\n"
        "Configure o que aparece no seu perfil Discord:\n"
        "tipo (jogando/assistindo/ouvindo/streamando), nome da atividade,\n"
        "imagem/gif, detalhes, estado e duração com timer."
    )
    e = discord.Embed(title="Status de Perfil", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


class StatusPresModal(discord.ui.Modal, title="Status de Perfil"):
    act_type = discord.ui.TextInput(
        label="Tipo (playing/watching/listening/streaming)",
        placeholder="playing",
        default="playing",
        max_length=10,
    )
    act_name = discord.ui.TextInput(
        label="Nome da atividade (ex: GTA V)",
        placeholder="GTA V",
        max_length=128,
    )
    details = discord.ui.TextInput(
        label="Detalhes (linha 2 — opcional)",
        placeholder="Missão principal...",
        required=False,
        max_length=128,
    )
    state = discord.ui.TextInput(
        label="Estado (linha 3 — opcional)",
        placeholder="Online com amigos",
        required=False,
        max_length=128,
    )
    image_key = discord.ui.TextInput(
        label="Imagem / URL gif (opcional)",
        placeholder="mp:external/... ou chave de asset",
        required=False,
        max_length=256,
    )

    def __init__(self, s: dict):
        super().__init__()
        self._s = s

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        uid     = interaction.user.id
        s       = self._s
        act_key = self.act_type.value.strip().lower()
        if act_key not in _ACT_TYPES:
            act_key = "playing"
        cfg = {
            "type":    act_key,
            "name":    self.act_name.value.strip() or "Discoby Tools",
            "details": self.details.value.strip(),
            "state":   self.state.value.strip(),
            "image":   self.image_key.value.strip(),
            "duration": 0,
        }
        rich_cfg[uid] = cfg

        # para o anterior se existir
        if uid in rich_pres:
            rich_pres.pop(uid).cancel()

        task = asyncio.create_task(
            _rich_presence_loop(uid, s["token"], cfg), name=f"rp-{uid}")
        rich_pres[uid] = task

        await interaction.followup.send(
            f"Status configurado e ativado!\n"
            f"**{_ACT_TYPES[act_key][1]}:** {cfg['name']}",
            ephemeral=True)


class StatusPresDurationModal(discord.ui.Modal, title="Definir Timer"):
    horas   = discord.ui.TextInput(label="Horas",   placeholder="0", default="0", max_length=3)
    minutos = discord.ui.TextInput(label="Minutos", placeholder="30", default="30", max_length=3)

    def __init__(self, uid: int):
        super().__init__()
        self._uid = uid

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        uid = self._uid
        try:
            h = int(self.horas.value or 0)
            m = int(self.minutos.value or 0)
        except ValueError:
            return await interaction.followup.send("Valores inválidos.", ephemeral=True)
        dur = h * 3600 + m * 60
        cfg = rich_cfg.get(uid)
        if not cfg:
            return await interaction.followup.send("Configure o status primeiro.", ephemeral=True)
        cfg["duration"] = dur
        # reinicia com novo timer
        s = sessions.get(uid)
        if s and uid in rich_pres:
            rich_pres.pop(uid).cancel()
            task = asyncio.create_task(
                _rich_presence_loop(uid, s["token"], cfg), name=f"rp-{uid}")
            rich_pres[uid] = task
        await interaction.followup.send(
            f"Timer definido: **{h}h {m}min**. Status reiniciado.", ephemeral=True)


class PresencePresetSelect(discord.ui.Select):
    def __init__(self, s: dict):
        options = [
            discord.SelectOption(
                label=v["name"][:100],
                value=k,
                description=(v.get("details") or "")[:50],
            )
            for k, v in PRESENCE_PRESETS.items()
        ]
        super().__init__(placeholder="Jogos prontos (Premium)…", options=options[:25], row=3)
        self._s = s

    async def callback(self, inter: discord.Interaction):
        if not is_premium(inter.user):
            return await inter.response.send_message("👑 Exclusivo para **Premium**.", ephemeral=True)
        key = self.values[0]
        preset = dict(PRESENCE_PRESETS[key])
        uid = inter.user.id
        s = sessions.get(uid) or self._s
        if not s or not s.get("token"):
            return await inter.response.send_message("Sessão expirada.", ephemeral=True)
        rich_cfg[uid] = preset
        if uid in rich_pres:
            rich_pres.pop(uid).cancel()
        task = asyncio.create_task(
            _rich_presence_loop(uid, s["token"], preset), name=f"rp-{uid}")
        rich_pres[uid] = task
        await inter.response.send_message(
            f"✅ Rich Presence iniciado: **{preset['name']}**\n"
            f"{preset.get('details','')} — {preset.get('state','')}",
            ephemeral=True,
        )


class StatusPresView(discord.ui.View):
    def __init__(self, s: dict, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s   = s
        self._prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        if self._prem:
            self.add_item(PresencePresetSelect(s))
        apply_panel_emoji(self)

    async def _reload(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id) or self._s
        e = status_pres_embed(s)
        await send_panel(
            interaction, e.title or "Status de Perfil", e.description or "",
            StatusPresView(s, interaction), ephemeral=True, followup=True,
        )

    @discord.ui.button(label="Configurar Status", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def configurar(self, interaction: discord.Interaction, _btn):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.send_modal(StatusPresModal(s))

    @discord.ui.button(label="Definir Timer", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def timer(self, interaction: discord.Interaction, _btn):
        await interaction.response.send_modal(StatusPresDurationModal(interaction.user.id))

    @discord.ui.button(label="Parar Status", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def parar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        if uid in rich_pres:
            rich_pres.pop(uid).cancel()
        await interaction.response.defer(ephemeral=True)
        await self._reload(interaction)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)


# ══════════════════════════════════════════════════════════════════════════════
# Servidores — organização e gestão
# ══════════════════════════════════════════════════════════════════════════════

def servers_embed(s: dict) -> discord.Embed:
    desc = (
        f"**Conta:** {s.get('name','?')}\n\n"
        "Gerencie os servidores da sua conta Discord.\n\n"
        "**Sair de Todos os Servidores** — sai de tudo de uma vez\n"
        "**Sair de Servidores Selecionados** — escolhe quais sair\n"
        "**Limpar DMs** — fecha todas as conversas diretas\n"
        "**Listar Servidores** — veja todos os servidores da conta\n"
    )
    e = discord.Embed(title="Gerenciar Servidores", description=desc, color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


class ServersView(discord.ui.View):
    def __init__(self, s: dict, prem: bool, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s    = s
        self._prem = prem
        apply_panel_emoji(self)

    @discord.ui.button(label="Listar Servidores", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def listar(self, interaction: discord.Interaction, _btn):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            async with Api(s["token"]) as api:
                guilds = await api.call("GET", "/users/@me/guilds")
        except Exception as e:
            return await interaction.followup.send(f"Erro: {e}", ephemeral=True)
        lines = [f"`{i+1}.` **{g['name']}** (`{g['id']}`)" for i, g in enumerate(guilds[:40])]
        text  = f"**{len(guilds)} servidores:**\n" + "\n".join(lines)
        if len(guilds) > 40:
            text += f"\n*... e mais {len(guilds)-40}*"
        chunks = [text[i:i+1900] for i in range(0, len(text), 1900)]
        for chunk in chunks[:3]:
            await interaction.followup.send(chunk, ephemeral=True)

    @discord.ui.button(label="Sair de Todos", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def sair_todos(self, interaction: discord.Interaction, _btn):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        # confirmação
        view = _ConfirmView(callback=self._do_leave_all, s=s)
        await interaction.response.send_message(
            "**Tem certeza?** Isso vai sair de **TODOS** os servidores da conta.\n"
            "Esta ação não pode ser desfeita.",
            view=view, ephemeral=True)

    async def _do_leave_all(self, interaction: discord.Interaction, s: dict):
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("Saindo de todos os servidores...", ephemeral=True, wait=True)
        try:
            async with Api(s["token"]) as api:
                guilds = await api.call("GET", "/users/@me/guilds")
                done = fails = 0
                for g in guilds:
                    try:
                        await api.call("DELETE", f"/users/@me/guilds/{g['id']}")
                        done += 1
                    except Exception:
                        fails += 1
                    await asyncio.sleep(0.5)
            await msg.edit(content=f"Saiu de **{done}** servidores. Falhas: {fails}.")
        except Exception as e:
            await msg.edit(content=f"Erro: {e}")

    @discord.ui.button(label="Sair Selecionados", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def sair_selecionados(self, interaction: discord.Interaction, _btn):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            async with Api(s["token"]) as api:
                guilds = await api.call("GET", "/users/@me/guilds")
        except Exception as e:
            return await interaction.followup.send(f"Erro ao listar servidores: {e}", ephemeral=True)
        if not guilds:
            return await interaction.followup.send("Nenhum servidor encontrado.", ephemeral=True)
        # select com até 25 servidores
        opts = [
            discord.SelectOption(label=g["name"][:100], value=g["id"],
                                 description=f"ID: {g['id']}")
            for g in guilds[:25]
        ]
        sel = discord.ui.Select(
            placeholder="Selecione os servidores para sair...",
            options=opts,
            min_values=1,
            max_values=min(len(opts), 25),
        )
        async def _leave_selected(inter: discord.Interaction):
            await inter.response.defer(ephemeral=True)
            selected_ids = sel.values
            done = fails = 0
            async with Api(s["token"]) as api:
                for gid in selected_ids:
                    try:
                        await api.call("DELETE", f"/users/@me/guilds/{gid}")
                        done += 1
                    except Exception:
                        fails += 1
                    await asyncio.sleep(0.5)
            await inter.followup.send(
                f"Saiu de **{done}** servidor(es). Falhas: {fails}.", ephemeral=True)
        sel.callback = _leave_selected
        v = discord.ui.View(timeout=120)
        v.add_item(sel)
        await interaction.followup.send(
            f"Selecione os servidores para sair ({len(guilds)} encontrados):",
            view=v, ephemeral=True)

    @discord.ui.button(label="Limpar DMs", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def limpar_dms(self, interaction: discord.Interaction, _btn):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        view = _ConfirmView(callback=self._do_clear_dms, s=s)
        await interaction.response.send_message(
            "**Tem certeza?** Isso vai fechar todas as conversas de DM da conta.",
            view=view, ephemeral=True)

    async def _do_clear_dms(self, interaction: discord.Interaction, s: dict):
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("Fechando DMs...", ephemeral=True, wait=True)
        try:
            async with Api(s["token"]) as api:
                channels = await api.call("GET", "/users/@me/channels")
                dms = [c for c in channels if c.get("type") in (1, 3)]
                done = 0
                for c in dms:
                    try:
                        await api.call("DELETE", f"/channels/{c['id']}")
                        done += 1
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)
            await msg.edit(content=f"Fechou **{done}** DM(s).")
        except Exception as e:
            await msg.edit(content=f"Erro: {e}")

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)




class _ConfirmView(discord.ui.View):
    """View de confirmação genérica (Sim / Cancelar)."""
    def __init__(self, callback, s: dict):
        super().__init__(timeout=60)
        self._cb = callback
        self._s  = s
        apply_panel_emoji(self)
    @discord.ui.button(label="Sim, confirmar", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def sim(self, interaction: discord.Interaction, _btn):
        self.stop()
        await self._cb(interaction, self._s)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def cancelar(self, interaction: discord.Interaction, _btn):
        self.stop()
        await interaction.response.edit_message(content="Cancelado.", view=None)


# ══════════════════════════════════════════════════════════════════════════════
# Modais
# ══════════════════════════════════════════════════════════════════════════════

class IdModal(discord.ui.Modal):
    sid = discord.ui.TextInput(label="ID do servidor", max_length=25)

    def __init__(self, key: str, kind: str = "cloner"):
        super().__init__(title="Servidor de origem" if key == "src" else "Servidor de destino")
        self.key  = key
        self.kind = kind

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.followup.send("Sessão expirada.", ephemeral=True)
        sid = self.sid.value.strip()
        if not sid.isdigit():
            return await interaction.followup.send("ID inválido.", ephemeral=True)
        try:
            async with Api(s["token"]) as api:
                g = await api.call("GET", f"/guilds/{sid}")
        except RuntimeError as e:
            return await interaction.followup.send(f"Não consegui acessar: {e}", ephemeral=True)
        s[self.key]            = sid
        s[self.key + "_name"]  = g["name"]
        if self.kind == "emojis":
            embed = await emoji_panel_embed_async(s)
            view  = EmojiView()
        else:
            embed = clone_panel_embed(s)
            view  = PanelView()
        await edit_panel(interaction, embed.title or "Painel", embed.description or "", view)


# ══════════════════════════════════════════════════════════════════════════════
# Views dos sub-painéis
# ══════════════════════════════════════════════════════════════════════════════

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)
        apply_panel_emoji(self)
    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)

    @discord.ui.button(label="Definir Origem", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def origem(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("src"))

    @discord.ui.button(label="Definir Destino", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def destino(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("dst"))

    @discord.ui.button(label="Clonar Servidor", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def clonar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s or not s.get("token"):
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        if not s.get("src") or not s.get("dst"):
            return await interaction.response.send_message("Defina origem e destino primeiro.", ephemeral=True)
        if s["src"] == s["dst"]:
            return await interaction.response.send_message("Origem e destino são iguais.", ephemeral=True)
        if uid in running:
            return await interaction.response.send_message("Já tem um clone em andamento.", ephemeral=True)

        running.add(uid)
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("🚀 Clonando...", ephemeral=True, wait=True)

        async def progress(text):
            try: await msg.edit(content=text)
            except discord.HTTPException: pass

        try:
            roles, chans, errors = await asyncio.wait_for(
                run_clone(s["token"], s["src"], s["dst"], progress), timeout=1800)
            text = f"✅ Clone concluído: **{roles}** cargos · **{chans}** canais."
            if errors: text += f"\n⚠️ {len(errors)} avisos:\n" + "\n".join(errors[:8])
        except asyncio.TimeoutError:
            text = "⏱️ Timeout após 30 min."
        except Exception as e:
            text = f"❌ Erro: {e}"
        finally:
            running.discard(uid)
            sessions.pop(uid, None)
        await progress(text[:1900])


class EmojiView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)
        apply_panel_emoji(self)
    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)

    @discord.ui.button(label="Definir Origem", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def origem(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("src", "emojis"))

    @discord.ui.button(label="Definir Destino", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def destino(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("dst", "emojis"))

    @discord.ui.button(label="Copiar Emojis", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def copiar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s or not s.get("src") or not s.get("dst"):
            return await interaction.response.send_message("Defina origem e destino primeiro.", ephemeral=True)
        if uid in running:
            return await interaction.response.send_message("Já em andamento.", ephemeral=True)
        running.add(uid)
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("😀 Copiando emojis...", ephemeral=True, wait=True)
        async def progress(text):
            try: await msg.edit(content=text)
            except discord.HTTPException: pass
        try:
            done, errors = await asyncio.wait_for(
                run_emojis(s["token"], s["src"], s["dst"], progress), timeout=1800)
            text = f"✅ **{done}** emojis copiados."
            if errors: text += f"\n⚠️ {len(errors)} avisos:\n" + "\n".join(errors[:8])
        except asyncio.TimeoutError:
            text = "⏱️ Timeout após 30 min."
        except Exception as e:
            text = f"❌ Erro: {e}"
        finally:
            running.discard(uid)
        await progress(text[:1900])


class HypeView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)
        apply_panel_emoji(self)
    async def _apply(self, interaction: discord.Interaction, house):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.defer()
        try:
            async with Api(s["token"]) as api:
                if house:
                    await api.call("POST", "/hypesquad/online", json={"house_id": house})
                else:
                    await api.call("DELETE", "/hypesquad/online")
                me = await api.call("GET", "/users/@me")
        except RuntimeError as e:
            return await interaction.followup.send(embed=error_embed(f"❌ {e}"), ephemeral=True)
        embed = hype_panel_embed(me)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", HypeView())

    @discord.ui.button(label="Bravery",    emoji="<:bravery:947493488432386078>", style=discord.ButtonStyle.secondary,   row=0)
    async def bravery(self, i, _): await self._apply(i, 1)

    @discord.ui.button(label="Brilliance", emoji="<:brilliance:947493511027105852>", style=discord.ButtonStyle.secondary,    row=0)
    async def brilliance(self, i, _): await self._apply(i, 2)

    @discord.ui.button(label="Balance",    emoji="<:balance:947493460011798598>", style=discord.ButtonStyle.secondary,   row=0)
    async def balance(self, i, _): await self._apply(i, 3)

    @discord.ui.button(label="Remover casa", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def remover(self, i, _): await self._apply(i, None)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)


# ── Quest ─────────────────────────────────────────────────────────────────────

_QTYPE_ICON = {
    "WATCH_VIDEO":     "📺",
    "PLAY_ON_DESKTOP": "🎮",
    "STREAM":          "📡",
    "PLAY_ACTIVITY":   "🕹️",
}

_QTYPE_LABEL = {
    "WATCH_VIDEO":          "Assistir Vídeo",
    "WATCH_VIDEO_ON_MOBILE":"Assistir Vídeo",
    "PLAY_ON_DESKTOP":      "Jogar no PC",
    "STREAM":               "Fazer Stream",
    "STREAM_ON_DESKTOP":    "Fazer Stream",
    "PLAY_ACTIVITY":        "Mini Game",
    "PLAY_ON_XBOX":         "Jogar no Xbox",
    "PLAY_ON_PLAYSTATION":  "Jogar no PS",
    "PLAY_ON_MOBILE":       "Jogar no Mobile",
}


class QuestView(discord.ui.View):
    def __init__(self, s: dict, quest_list: list, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s           = s
        self._interaction = interaction
        self._quest_list  = quest_list

        prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        groups = _split_quests(quest_list)

        # Row 0 — executar por grupo (resumo)
        group_opts = [
            discord.SelectOption(label="Todas", value="all", description=f"{len(quest_list)} missões"),
            discord.SelectOption(label="Vídeos", value="video", description=f"{len(groups['video'])} missão(ões)"),
            discord.SelectOption(label="Jogos", value="desktop", description=f"{len(groups['desktop'])} missão(ões)"),
            discord.SelectOption(label="Atividades", value="activity", description=f"{len(groups['activity'])} missão(ões)"),
        ]
        if quest_list:
            gsel = discord.ui.Select(
                placeholder="Executar missões por grupo",
                options=group_opts,
                row=0,
            )
            gsel.callback = self._make_group_run(groups, quest_list)
            self.add_item(gsel)

        # Row 1+ — missões individuais
        if groups["video"]:
            opts = [
                discord.SelectOption(
                    label=_quest_label(q)[:90],
                    value=str(i),
                    description="Assistir vídeo · mais segura",
                )
                for i, q in enumerate(groups["video"][:25])
            ]
            sel = discord.ui.Select(
                placeholder="Escolha uma missão (vídeo)",
                options=opts,
                row=1,
            )
            sel.callback = self._make_select_run(groups["video"], sel)
            self.add_item(sel)

        # Row 1 — Mini Game
        if groups["activity"]:
            opts = [
                discord.SelectOption(
                    label=_quest_label(q)[:90],
                    value=str(i),
                    description="Mini game Discord",
                )
                for i, q in enumerate(groups["activity"][:25])
            ]
            sel = discord.ui.Select(
                placeholder="Escolha uma missão (atividade)",
                options=opts,
                row=2,
            )
            sel.callback = self._make_select_run(groups["activity"], sel)
            self.add_item(sel)

        # Row 2 — Jogo no PC / Stream
        if groups["desktop"]:
            opts = [
                discord.SelectOption(
                    label=_quest_label(q)[:90],
                    value=str(i),
                    description="Jogar no PC ou Stream",
                )
                for i, q in enumerate(groups["desktop"][:25])
            ]
            sel = discord.ui.Select(
                placeholder="Escolha uma missão (jogo)",
                options=opts,
                row=3,
            )
            sel.callback = self._make_select_run(groups["desktop"], sel)
            self.add_item(sel)

        # Row 3 — controles
        btn_stop = discord.ui.Button(
            label="Parar",
            style=discord.ButtonStyle.secondary,
            row=4,
            emoji=btn_emoji(),
        )
        btn_stop.callback = self._stop
        self.add_item(btn_stop)

        btn_reload = discord.ui.Button(
            label="Recarregar",
            style=discord.ButtonStyle.secondary,
            row=4,
            emoji=btn_emoji(),
        )
        btn_reload.callback = self._reload
        self.add_item(btn_reload)

        uid = s.get("uid")
        aq_running = uid in auto_quest
        if prem:
            btn_aq = discord.ui.Button(
                label="Parar Auto" if aq_running else "Auto",
                style=discord.ButtonStyle.secondary,
                row=4,
                emoji=btn_emoji(),
            )
            btn_aq.callback = self._toggle_auto_quest
            self.add_item(btn_aq)

        btn_back = discord.ui.Button(
            label="Voltar",
            style=discord.ButtonStyle.secondary,
            row=4,
            emoji=btn_emoji(),
        )
        btn_back.callback = self._voltar
        self.add_item(btn_back)
        apply_panel_emoji(self)
    async def _voltar(self, interaction: discord.Interaction):
        await send_areas_panel(interaction, edit=True)


    def _make_group_run(self, groups: dict, all_q: list):
        async def callback(interaction: discord.Interaction):
            uid = interaction.user.id
            s = sessions.get(uid)
            if not s:
                return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
            cur = quests.get(uid)
            if cur and cur.active:
                return await interaction.response.send_message(
                    f"Já rodando: **{cur.label}** — pare antes.", ephemeral=True
                )
            key = interaction.data["values"][0] if interaction.data else "all"
            if key == "all":
                batch = list(all_q)
            else:
                batch = list(groups.get(key) or [])
            if not batch:
                return await interaction.response.send_message("Nenhuma missão nesse grupo.", ephemeral=True)
            await interaction.response.defer(ephemeral=True)
            await interaction.followup.send(
                f"Fila: **{len(batch)}** missões. A primeira começa agora; progresso na sua DM.",
                ephemeral=True,
            )
            # roda em background
            asyncio.create_task(self._run_queue(interaction, s, batch), name=f"qqueue-{uid}")
        return callback

    async def _run_queue(self, interaction: discord.Interaction, s: dict, batch: list):
        uid = interaction.user.id
        total = len(batch)
        for i, quest_data in enumerate(batch):
            if uid not in sessions:
                break
            cur = quests.get(uid)
            if cur and cur.active:
                while cur.active:
                    await asyncio.sleep(3)
                    cur = quests.get(uid)
                    if not cur:
                        break
            done_flag = {"n": i}

            async def _dm(sess, _i=i, _t=total):
                try:
                    pct = int(sess.progress * 100)
                    if pct not in (0, 20, 40, 60, 80, 100) and sess.active and not sess.error:
                        return
                    bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
                    await interaction.user.send(
                        embed=discord.Embed(
                            title="Auto Quest",
                            description=(
                                f"**@{s.get('name','?')}** · {_i} de {_t} concluídas · "
                                f"{'Executando' if sess.active else sess.status} · {_i+1}/{_t}\n\n"
                                f"**{sess.label}**\n`{bar}` **{pct}%**"
                            ),
                            color=0x2b2d31,
                        )
                    )
                except Exception:
                    pass

            session = QuestSession(s["token"], quest_data, on_progress=_dm)
            quests[uid] = session
            session.start()
            while session.active:
                await asyncio.sleep(2)
            if session.error and ("401" in session.error or "invalidada" in session.error.lower()):
                try:
                    await interaction.user.send(f"Token invalidado em **{session.label}**. Fila parada.")
                except Exception:
                    pass
                break
            await asyncio.sleep(random.uniform(4.0, 10.0))

    def _make_select_run(self, quest_list: list, sel: discord.ui.Select):
        async def callback(interaction: discord.Interaction):
            uid = interaction.user.id
            s   = sessions.get(uid)
            if not s:
                return await interaction.response.send_message(
                    "Sessão expirada.", ephemeral=True
                )
            cur = quests.get(uid)
            if cur and cur.active:
                return await interaction.response.send_message(
                    f"Já rodando: **{cur.label}** — pare antes.", ephemeral=True
                )
            idx        = int(sel.values[0])
            quest_data = quest_list[idx]
            await interaction.response.defer()

            _dm_state = {"msg": None, "pct": -1}

            async def _dm_progress(sess: "QuestSession"):
                try:
                    pct = int(sess.progress * 100)
                    if sess.active and not sess.error and pct < 100:
                        if pct // 15 == _dm_state["pct"] // 15 and _dm_state["msg"] is not None:
                            return
                    _dm_state["pct"] = pct
                    bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
                    emb = discord.Embed(
                        title="Auto Quest",
                        description=(
                            f"**@{s.get('name','?')}** · "
                            f"{'Executando' if sess.active else sess.status}\n\n"
                            f"**{sess.label}**\n"
                            f"`{bar}` **{pct}%**\n"
                            f"{sess.status}"
                        ),
                        color=0x2b2d31,
                    )
                    emb.set_footer(
                        text="Aguardando conclusão da missão atual…"
                        if sess.active else "Discoby Tools"
                    )
                    if _dm_state["msg"] is None:
                        _dm_state["msg"] = await interaction.user.send(embed=emb)
                    else:
                        try:
                            await _dm_state["msg"].edit(embed=emb)
                        except Exception:
                            _dm_state["msg"] = await interaction.user.send(embed=emb)
                except Exception:
                    pass

            session = QuestSession(s["token"], quest_data, on_progress=_dm_progress)
            quests[uid] = session
            session.start()
            try:
                await interaction.user.send(
                    embed=discord.Embed(
                        title="Auto Quest",
                        description=f"**@{s.get('name','?')}** · 0 de 1 concluídas · **Executando** · 1/1\n\n"
                                    f"**{session.label}** iniciado.\nO perfil deve mostrar o jogo enquanto roda.",
                        color=0x2b2d31,
                    )
                )
            except Exception:
                pass

            # espera curta só pra pegar erro imediato (401 etc)
            for _ in range(16):
                await asyncio.sleep(1)
                if session.error or not session.active:
                    break

            if session.error:
                err = session.error
                # token morto → limpa sessão local
                if "401" in err or "invalidada" in err.lower() or "Token morto" in err:
                    sessions.pop(uid, None)
                    try:
                        delete_token(uid)
                    except Exception:
                        pass
                    return await interaction.followup.send(
                        f"Erro na quest **{session.label}**:\n`{err}`\n\n"
                        f"Token morto. Cole um token novo em Ferramentas (conta limpa, sem restrição recente).",
                        ephemeral=True,
                    )
                return await interaction.followup.send(
                    f"Erro na quest **{session.label}**:\n`{err}`",
                    ephemeral=True,
                )

            ql    = quest_lists.get(uid, [])
            embed = quest_list_embed(s, ql)
            _panel_embed = embed  # embed nativo, sem PNG
            await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql, interaction),
            )

            async def _updater():
                try:
                    while session.active:
                        await asyncio.sleep(20)
                        if not session.active:
                            break
                        try:
                            ql2  = quest_lists.get(uid, [])
                            emb2 = quest_list_embed(s, ql2)
                            await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql2, interaction),
                            )
                        except Exception:
                            break
                    _stop_quest_presence(uid)
                    await asyncio.sleep(1)
                    try:
                        ql3  = quest_lists.get(uid, [])
                        emb3 = quest_list_embed(s, ql3)
                        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql3, interaction),
                        )
                    except Exception:
                        pass
                except asyncio.CancelledError:
                    _stop_quest_presence(uid)

            asyncio.create_task(_updater(), name=f"quest-upd-{uid}")

        return callback

    async def _toggle_auto_quest(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s:
            return await interaction.response.send_message(
                "Sessão expirada.", ephemeral=True
            )
        await interaction.response.defer()
        if uid in auto_quest:
            task = auto_quest.pop(uid, None)
            if task:
                task.cancel()
            q = quests.get(uid)
            if q:
                q.stop()
            _stop_quest_presence(uid)
        else:
            task = asyncio.create_task(
                _auto_quest_loop(uid, s["token"]), name=f"aq-{uid}"
            )
            auto_quest[uid] = task
        ql    = quest_lists.get(uid, [])
        embed = quest_list_embed(s, ql)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql, interaction))

    async def _reload(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s:
            return await interaction.response.send_message(
                "Sessão expirada.", ephemeral=True
            )
        await interaction.response.defer()
        try:
            ql = await list_quests(s["token"])
            quest_lists[uid] = ql
        except Exception as e:
            return await interaction.followup.send(embed=error_embed(f"❌ Erro: {e}"), ephemeral=True)
        embed = quest_list_embed(s, ql)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql, interaction))

    async def _stop(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s:
            return await interaction.response.send_message(
                "Sessão expirada.", ephemeral=True
            )
        await interaction.response.defer()
        q = quests.get(uid)
        if q:
            q.stop()
        _stop_quest_presence(uid)
        ql    = quest_lists.get(uid, [])
        embed = quest_list_embed(s, ql)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", QuestView(s, ql, interaction))




# ── Novas ferramentas (Perfil) ────────────────────────────────────────────────

def status_conta_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Status da Conta",
        description="Defina o status de presença: Online, Ausente, Ocupado ou Invisível.",
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class StatusContaView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    async def _set(self, inter: discord.Interaction, status: str):
        await inter.response.defer(ephemeral=True)
        # presence via gateway identify
        token = (sessions.get(inter.user.id) or self._s)["token"]
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.ws_connect("wss://gateway.discord.gg/?v=10&encoding=json") as ws:
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            break
                        data = json.loads(msg.data)
                        if data.get("op") == 10:
                            await ws.send_str(json.dumps({
                                "op": 2,
                                "d": {
                                    "token": token,
                                    "properties": {"os": "Windows", "browser": "Discord Client", "device": ""},
                                    "presence": {"status": status, "activities": [], "since": 0, "afk": False},
                                },
                            }))
                            await asyncio.sleep(1.2)
                            break
            await inter.followup.send(f"Status: **{status}**", ephemeral=True)
        except Exception as e:
            await inter.followup.send(f"Falha: {e}", ephemeral=True)

    @discord.ui.button(label="Online", style=discord.ButtonStyle.success, row=0)
    async def on(self, i, _): await self._set(i, "online")
    @discord.ui.button(label="Ausente", style=discord.ButtonStyle.secondary, row=0)
    async def idle(self, i, _): await self._set(i, "idle")
    @discord.ui.button(label="Ocupado", style=discord.ButtonStyle.danger, row=0)
    async def dnd(self, i, _): await self._set(i, "dnd")
    @discord.ui.button(label="Invisível", style=discord.ButtonStyle.secondary, row=0)
    async def inv(self, i, _): await self._set(i, "invisible")
    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def back(self, inter, _):
        emb = areas_embed(inter)
        await send_panel(inter, emb.title or "Áreas", emb.description or "", AreasView(inter), edit=True)


def clone_perfil_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Clonar Perfil",
        description="Copia **bio, pronomes, nick global, avatar e banner** de outro usuário (ID).",
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e




class ClonePerfilModal(discord.ui.Modal, title="Clonar perfil"):
    target = discord.ui.TextInput(label="ID do usuário alvo", max_length=30, placeholder="123456789012345678")

    def __init__(self, s: dict):
        super().__init__()
        self._s = s

    async def on_submit(self, inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        tid = str(self.target).strip()
        if not tid.isdigit():
            return await inter.followup.send("ID inválido.", ephemeral=True)
        token = (sessions.get(inter.user.id) or self._s).get("token")
        if not token:
            return await inter.followup.send("Sessão expirada.", ephemeral=True)
        done, errors = [], []
        try:
            async with Api(token) as api:
                user = {}
                try:
                    user = await api.call("GET", f"/users/{tid}") or {}
                except Exception as e:
                    errors.append(f"GET user: {e}")
                prof = {}
                try:
                    prof = await api.call(
                        "GET",
                        f"/users/{tid}/profile?with_mutual_guilds=false&with_mutual_friends_count=false",
                    ) or {}
                except Exception:
                    try:
                        prof = await api.call("GET", f"/users/{tid}/profile") or {}
                    except Exception as e:
                        errors.append(f"GET profile: {e}")
                if not user and isinstance(prof, dict):
                    user = prof.get("user") or {}
                if not user:
                    return await inter.followup.send(
                        "Usuário não encontrado.\n" + "\n".join(errors[:3]),
                        ephemeral=True,
                    )

                # aplica campo a campo — evita 400 por payload inválido
                async def _patch_me(payload: dict, label: str):
                    try:
                        await api.call("PATCH", "/users/@me", json=payload)
                        done.append(label)
                    except Exception as e:
                        errors.append(f"{label}: {e}")

                async def _patch_profile(payload: dict, label: str):
                    try:
                        await api.call("PATCH", "/users/@me/profile", json=payload)
                        done.append(label)
                    except Exception as e:
                        # alguns tokens só aceitam via @me
                        try:
                            await api.call("PATCH", "/users/@me", json=payload)
                            done.append(label)
                        except Exception as e2:
                            errors.append(f"{label}: {e2}")

                gn = user.get("global_name")
                if gn:
                    await _patch_me({"global_name": gn}, "nick")

                up = (prof.get("user_profile") or {}) if isinstance(prof, dict) else {}
                bio = up.get("bio")
                if not bio and isinstance(prof.get("user"), dict):
                    bio = prof["user"].get("bio")
                if bio:
                    await _patch_profile({"bio": str(bio)[:190]}, "bio")

                pronouns = up.get("pronouns")
                if pronouns:
                    await _patch_profile({"pronouns": str(pronouns)[:40]}, "pronomes")

                # foto — tenta sizes menores; Discord pode exigir captcha
                av = user.get("avatar")
                if av:
                    ok_photo = False
                    for size in (128, 64, 256):
                        ext = "gif" if str(av).startswith("a_") else "png"
                        try:
                            uri = await api.data_uri(f"{CDN}/avatars/{tid}/{av}.{ext}?size={size}")
                            if not uri or len(uri) > 4_000_000:
                                continue
                            await api.call("PATCH", "/users/@me", json={"avatar": uri})
                            done.append(f"avatar({size})")
                            ok_photo = True
                            break
                        except Exception as e:
                            err = str(e)
                            if "captcha" in err.lower() or "atualizar seu app" in err.lower():
                                errors.append("avatar: Discord pediu captcha (só no app oficial)")
                                break
                            if size == 256:
                                errors.append(f"avatar: {err[:80]}")
                    if not ok_photo and not any("avatar" in e for e in errors):
                        errors.append("avatar: não aplicado")

                bn = user.get("banner")
                if bn:
                    try:
                        ext = "gif" if str(bn).startswith("a_") else "png"
                        uri = await api.data_uri(f"{CDN}/banners/{tid}/{bn}.{ext}?size=256")
                        if uri and len(uri) < 4_000_000:
                            await api.call("PATCH", "/users/@me", json={"banner": uri})
                            done.append("banner")
                    except Exception as e:
                        err = str(e)
                        if "captcha" in err.lower() or "atualizar" in err.lower():
                            errors.append("banner: captcha (app oficial)")
                        else:
                            errors.append(f"banner: {err[:80]}")

            if done:
                msg = "Clonado: **" + ", ".join(done) + "**"
            else:
                msg = "Nada foi aplicado."
            # Discord exige captcha em nick/avatar em muitas contas
            captcha = any("captcha" in str(e).lower() or "atualizar seu app" in str(e).lower() for e in errors)
            if captcha:
                msg += (
                    "\n\n**Nick/avatar/banner** o Discord pediu **captcha** "
                    "(anti-bot). Bio e pronomes costumam passar; "
                    "foto e nick só no app oficial nessa conta."
                )
            elif errors:
                short = []
                for e in errors[:3]:
                    s = str(e)
                    if len(s) > 80:
                        s = s[:80] + "…"
                    short.append(s)
                msg += "\n`" + "` · `".join(short) + "`"
            await inter.followup.send(msg, ephemeral=True)
        except Exception as e:
            await inter.followup.send(f"Falha: `{e}`", ephemeral=True)


class ClonePerfilView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    @discord.ui.button(label="Clonar de um ID", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def go(self, inter, _):
        await inter.response.send_modal(ClonePerfilModal(sessions.get(inter.user.id) or self._s))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def back(self, inter, _):
        emb = areas_embed(inter)
        await send_panel(inter, emb.title or "Áreas", emb.description or "", AreasView(inter), edit=True)



def privar_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Privar Conta",
        description=(
            "Controle a privacidade da conta.\n\n"
            "**Privar completo** — DM restrita + filtro máximo\n"
            "**Desprivar completo** — libera DM e perfil\n"
            "**DM só amigos** / **Liberar DM**\n"
            "**Filtro ON/OFF** — conteúdo explícito"
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class PrivarView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    async def _patch(self, inter, settings: dict, label: str):
        await inter.response.defer(ephemeral=True)
        token = (sessions.get(inter.user.id) or self._s).get("token")
        if not token:
            return await inter.followup.send("Sessão expirada.", ephemeral=True)
        try:
            async with Api(token) as api:
                await api.call("PATCH", "/users/@me/settings", json=settings)
            await inter.followup.send(f"**{label}** aplicado.", ephemeral=True)
        except Exception as e:
            await inter.followup.send(f"Falha: `{e}`", ephemeral=True)

    @discord.ui.button(label="Privar completo", style=discord.ButtonStyle.secondary, row=0)
    async def priv_full(self, i, _):
        await self._patch(i, {
            "default_guilds_restricted": True,
            "restricted_guilds": [],
            "explicit_content_filter": 2,
            "friend_source_flags": 0,
            "view_nsfw_guilds": False,
        }, "Privar completo")

    @discord.ui.button(label="Desprivar completo", style=discord.ButtonStyle.secondary, row=0)
    async def unpriv_full(self, i, _):
        await self._patch(i, {
            "default_guilds_restricted": False,
            "explicit_content_filter": 0,
            "friend_source_flags": 14,
            "view_nsfw_guilds": True,
            "allow_accessibility_detection": True,
        }, "Desprivar completo")

    @discord.ui.button(label="DM só amigos", style=discord.ButtonStyle.secondary, row=1)
    async def dm_friends(self, i, _):
        await self._patch(i, {"default_guilds_restricted": True}, "DM só amigos")

    @discord.ui.button(label="Liberar DM", style=discord.ButtonStyle.secondary, row=1)
    async def dm_open(self, i, _):
        await self._patch(i, {"default_guilds_restricted": False}, "Liberar DM")

    @discord.ui.button(label="Filtro ON", style=discord.ButtonStyle.secondary, row=2)
    async def fil_on(self, i, _):
        await self._patch(i, {"explicit_content_filter": 2}, "Filtro explícito ON")

    @discord.ui.button(label="Filtro OFF", style=discord.ButtonStyle.secondary, row=2)
    async def fil_off(self, i, _):
        await self._patch(i, {"explicit_content_filter": 0}, "Filtro explícito OFF")

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=3, emoji=DEFAULT_BTN_EMOJI)
    async def back(self, inter, _):
        await send_areas_panel(inter, edit=True)


def platform_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Platform Spoofer",
        description="Exibe a conta como se estivesse no **Desktop**, **Mobile** ou **Web** (presence).",
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class PlatformView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    async def _plat(self, inter, browser: str, os_name: str):
        await inter.response.defer(ephemeral=True)
        token = (sessions.get(inter.user.id) or self._s)["token"]
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.ws_connect("wss://gateway.discord.gg/?v=10&encoding=json") as ws:
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            break
                        data = json.loads(msg.data)
                        if data.get("op") == 10:
                            await ws.send_str(json.dumps({
                                "op": 2,
                                "d": {
                                    "token": token,
                                    "properties": {
                                        "os": os_name,
                                        "browser": browser,
                                        "device": browser,
                                    },
                                    "presence": {"status": "online", "activities": [], "since": 0, "afk": False},
                                },
                            }))
                            await asyncio.sleep(1.5)
                            break
            await inter.followup.send(f"Plataforma: **{browser}** / {os_name}", ephemeral=True)
        except Exception as e:
            await inter.followup.send(f"Falha: {e}", ephemeral=True)

    @discord.ui.button(label="Desktop", style=discord.ButtonStyle.secondary, row=0)
    async def desk(self, i, _): await self._plat(i, "Discord Client", "Windows")
    @discord.ui.button(label="Mobile", style=discord.ButtonStyle.secondary, row=0)
    async def mob(self, i, _): await self._plat(i, "Discord iOS", "iOS")
    @discord.ui.button(label="Web", style=discord.ButtonStyle.secondary, row=0)
    async def web(self, i, _): await self._plat(i, "Chrome", "Windows")
    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def back(self, inter, _):
        emb = areas_embed(inter)
        await send_panel(inter, emb.title or "Áreas", emb.description or "", AreasView(inter), edit=True)



def recentes_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Atividades Recentes",
        description=(
            "Escolha **jogos** ou **música** para exibir no perfil.\n"
            "O Discord mostra como atividade atual / recente.\n\n"
            "Use o menu de jogos ou Spotify abaixo."
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class RecentesView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s

        game_opts = [
            discord.SelectOption(
                label=v["name"][:100],
                value=k,
                description=(v.get("details") or "jogo")[:50],
            )
            for k, v in PRESENCE_PRESETS.items()
            if k != "spotify"
        ][:25]
        if game_opts:
            sel = discord.ui.Select(
                placeholder="Escolher jogo…",
                options=game_opts,
                row=0,
            )

            async def _game(inter: discord.Interaction, ss=sel):
                key = ss.values[0]
                preset = dict(PRESENCE_PRESETS[key])
                uid = inter.user.id
                s = sessions.get(uid) or self._s
                if not s or not s.get("token"):
                    return await inter.response.send_message("Sessão expirada.", ephemeral=True)
                await inter.response.defer(ephemeral=True)
                # para loops antigos
                if uid in rich_pres:
                    try:
                        rich_pres.pop(uid).cancel()
                    except Exception:
                        pass
                rich_cfg[uid] = preset
                task = asyncio.create_task(
                    _rich_presence_loop(uid, s["token"], preset), name=f"rp-{uid}"
                )
                rich_pres[uid] = task
                await inter.followup.send(
                    f"Atividade: **{preset['name']}**\n"
                    f"{preset.get('details','')} — aparece no perfil.",
                    ephemeral=True,
                )

            sel.callback = _game
            self.add_item(sel)

        # Spotify
        sp = discord.ui.Button(label="Spotify (música)", style=discord.ButtonStyle.secondary, row=1)

        async def _spotify(inter: discord.Interaction):
            uid = inter.user.id
            s = sessions.get(uid) or self._s
            if not s:
                return await inter.response.send_message("Sessão expirada.", ephemeral=True)
            await inter.response.defer(ephemeral=True)
            preset = dict(PRESENCE_PRESETS.get("spotify") or {
                "type": "listening",
                "name": "Spotify",
                "details": "Música",
                "state": "Discoby Tools",
                "application_id": "",
                "image": "spotify:ab67616d0000b273",
                "duration": 0,
            })
            if uid in rich_pres:
                try:
                    rich_pres.pop(uid).cancel()
                except Exception:
                    pass
            rich_cfg[uid] = preset
            task = asyncio.create_task(
                _rich_presence_loop(uid, s["token"], preset), name=f"rp-{uid}"
            )
            rich_pres[uid] = task
            await inter.followup.send("Atividade: **Spotify** no perfil.", ephemeral=True)

        sp.callback = _spotify
        self.add_item(sp)

        stop = discord.ui.Button(label="Parar atividade", style=discord.ButtonStyle.secondary, row=1)

        async def _stop(inter: discord.Interaction):
            uid = inter.user.id
            await inter.response.defer(ephemeral=True)
            t = rich_pres.pop(uid, None)
            if t:
                t.cancel()
            rich_cfg.pop(uid, None)
            await inter.followup.send("Atividade parada.", ephemeral=True)

        stop.callback = _stop
        self.add_item(stop)

        back = discord.ui.Button(label="Voltar", style=discord.ButtonStyle.secondary, row=2)

        async def _back(inter: discord.Interaction):
            await send_areas_panel(inter, edit=True)

        back.callback = _back
        self.add_item(back)


def sticker_clone_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title=f"{VIP_EMOJI} Cloner de Figurinhas",
        description="Copia stickers (figurinhas) de um servidor para outro. **Premium**.\nInforme IDs de origem e destino.",
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class StickerCloneModal(discord.ui.Modal, title="Clonar figurinhas"):
    src = discord.ui.TextInput(label="ID servidor origem", max_length=30)
    dst = discord.ui.TextInput(label="ID servidor destino", max_length=30)

    def __init__(self, s: dict):
        super().__init__()
        self._s = s

    async def on_submit(self, inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        gsrc, gdst = str(self.src).strip(), str(self.dst).strip()
        if not gsrc.isdigit() or not gdst.isdigit():
            return await inter.followup.send("IDs inválidos.", ephemeral=True)
        token = self._s["token"]
        ok = fail = 0
        try:
            async with Api(token) as api:
                stickers = await api.call("GET", f"/guilds/{gsrc}/stickers")
                for st in stickers[:50]:
                    try:
                        # download sticker
                        sid = st["id"]
                        fmt = st.get("format_type", 1)
                        # 1 png 2 apng 3 lottie 4 gif
                        ext = {1: "png", 2: "png", 3: "json", 4: "gif"}.get(fmt, "png")
                        url = f"https://media.discordapp.net/stickers/{sid}.{ext}"
                        async with api.s.get(url) as r:
                            if r.status != 200:
                                fail += 1
                                continue
                            raw = await r.read()
                        # Discord sticker create needs multipart — skip lottie
                        if fmt == 3:
                            fail += 1
                            continue
                        form = aiohttp.FormData()
                        form.add_field("name", (st.get("name") or "sticker")[:30])
                        form.add_field("tags", (st.get("tags") or "sticker")[:200])
                        form.add_field("description", (st.get("description") or "")[:100])
                        form.add_field("file", raw, filename=f"sticker.{ext}", content_type=f"image/{ext}")
                        async with api.s.request("POST", f"{API}/guilds/{gdst}/stickers", data=form) as r2:
                            if r2.status in (200, 201):
                                ok += 1
                            else:
                                fail += 1
                        await asyncio.sleep(1.2)
                    except Exception:
                        fail += 1
            await inter.followup.send(f"Figurinhas: **{ok}** ok · **{fail}** falha.", ephemeral=True)
        except Exception as e:
            await inter.followup.send(f"Falha: {e}", ephemeral=True)


class StickerCloneView(discord.ui.View):
    def __init__(self, s: dict, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    @discord.ui.button(label="Clonar figurinhas", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def go(self, inter, _):
        s = sessions.get(inter.user.id) or self._s
        await inter.response.send_modal(StickerCloneModal(s))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def back(self, inter, _):
        emb = areas_embed(inter)
        await send_panel(inter, emb.title or "Áreas", emb.description or "", AreasView(inter), edit=True)



# ── Spoofer Insignias (Espada / Controle) ─────────────────────────────────────

def insignias_hub_embed(s: dict) -> discord.Embed:
    e = discord.Embed(
        title="Spoofer Insignias",
        description=(
            "Escolha o tipo de farm:\n\n"
            f"{SWORD_EMOJIS[0]} **Espada** — horas + jogos (nível da espada)\n"
            f"{CONTROLLER_EMOJIS[0]} **Controle** — horas + jogos (nível do controle)\n\n"
            "Cada imagem = um patamar diferente de horas/jogos."
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


def sword_panel_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp = playtime.get(uid)
    status = "rodando…" if sp and getattr(sp, "active", False) else "parado"
    lines = [
        f"Status: **{status}**",
        "",
        "Escolha o nível da **espada** (horas / jogos):",
    ]
    for i, (h, g) in enumerate(SWORD_TIERS, 1):
        lines.append(f"{SWORD_EMOJIS[i-1]} Nível {i} — **{h}h** / **{g} jogos**")
    e = discord.Embed(title="Insignias — Espada", description="\n".join(lines), color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


def controller_panel_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp = playtime.get(uid)
    status = "rodando…" if sp and getattr(sp, "active", False) else "parado"
    lines = [
        f"Status: **{status}**",
        "",
        "Escolha o nível do **controle** (horas / jogos):",
    ]
    for i, (h, g) in enumerate(CONTROLLER_TIERS, 1):
        lines.append(f"{CONTROLLER_EMOJIS[i-1]} Nível {i} — **{h}h** / **{g} jogos**")
    e = discord.Embed(title="Insignias — Controle", description="\n".join(lines), color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    return e


class InsigniasHubView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)

    @discord.ui.button(label="Espada", style=discord.ButtonStyle.secondary, row=0,
                       emoji="<a:s1:1513955481805394070>")
    async def sword(self, interaction: discord.Interaction, _):
        s = sessions.get(interaction.user.id) or self._s
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.defer()
        emb = sword_panel_embed(s)
        await edit_panel(interaction, emb.title or "Espada", emb.description or "", SwordView(s))

    @discord.ui.button(label="Controle", style=discord.ButtonStyle.secondary, row=0,
                       emoji="<a:c1:1513956408909889618>")
    async def control(self, interaction: discord.Interaction, _):
        s = sessions.get(interaction.user.id) or self._s
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        await interaction.response.defer()
        emb = controller_panel_embed(s)
        await edit_panel(interaction, emb.title or "Controle", emb.description or "", ControllerView(s))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _):
        await send_areas_panel(interaction, edit=True)


class SwordView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        for i, em in enumerate(SWORD_EMOJIS):
            hours, games = SWORD_TIERS[i]
            row = i // 5
            btn = discord.ui.Button(
                style=discord.ButtonStyle.secondary,
                emoji=em,
                label=f"{hours}h",
                row=row,
                custom_id=f"sword:{i}",
            )
            btn.callback = self._make_cb(i, hours, games)
            self.add_item(btn)
        stop = discord.ui.Button(label="Parar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
        stop.callback = self._stop
        self.add_item(stop)
        back = discord.ui.Button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
        back.callback = self._back
        self.add_item(back)

    def _make_cb(self, idx, hours, games):
        async def _cb(interaction: discord.Interaction):
            uid = interaction.user.id
            s = sessions.get(uid) or self._s
            if not s:
                return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
            if (sp := playtime.get(uid)) and getattr(sp, "active", False):
                return await interaction.response.send_message("Já rodando — pare antes.", ephemeral=True)
            await interaction.response.defer()
            sp = PlaytimeSpoofer(s["token"], total_hours=hours, titles=games)
            playtime[uid] = sp
            sp.start()
            emb = sword_panel_embed(s)
            await edit_panel(interaction, emb.title or "Espada", emb.description or "", SwordView(s))
        return _cb

    async def _stop(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if sp := playtime.pop(interaction.user.id, None):
            sp.stop()
        s = sessions.get(interaction.user.id) or self._s
        emb = sword_panel_embed(s)
        await edit_panel(interaction, emb.title or "Espada", emb.description or "", SwordView(s))

    async def _back(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id) or self._s
        emb = insignias_hub_embed(s)
        await send_panel(interaction, emb.title or "Insignias", emb.description or "", InsigniasHubView(s), edit=True)


class ControllerView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        for i, em in enumerate(CONTROLLER_EMOJIS):
            hours, games = CONTROLLER_TIERS[i]
            row = i // 5
            btn = discord.ui.Button(
                style=discord.ButtonStyle.secondary,
                emoji=em,
                label=f"{hours}h",
                row=row,
                custom_id=f"ctrl:{i}",
            )
            btn.callback = self._make_cb(i, hours, games)
            self.add_item(btn)
        stop = discord.ui.Button(label="Parar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
        stop.callback = self._stop
        self.add_item(stop)
        back = discord.ui.Button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
        back.callback = self._back
        self.add_item(back)

    def _make_cb(self, idx, hours, games):
        async def _cb(interaction: discord.Interaction):
            uid = interaction.user.id
            s = sessions.get(uid) or self._s
            if not s:
                return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
            if (sp := playtime.get(uid)) and getattr(sp, "active", False):
                return await interaction.response.send_message("Já rodando — pare antes.", ephemeral=True)
            await interaction.response.defer()
            sp = PlaytimeSpoofer(s["token"], total_hours=hours, titles=games)
            playtime[uid] = sp
            sp.start()
            emb = controller_panel_embed(s)
            await edit_panel(interaction, emb.title or "Controle", emb.description or "", ControllerView(s))
        return _cb

    async def _stop(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if sp := playtime.pop(interaction.user.id, None):
            sp.stop()
        s = sessions.get(interaction.user.id) or self._s
        emb = controller_panel_embed(s)
        await edit_panel(interaction, emb.title or "Controle", emb.description or "", ControllerView(s))

    async def _back(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id) or self._s
        emb = insignias_hub_embed(s)
        await send_panel(interaction, emb.title or "Insignias", emb.description or "", InsigniasHubView(s), edit=True)


# ── Cloner de Gifts / Mensagens entre servidores ──────────────────────────────
# Copia mensagens (incluindo links de gift postados NAQUELE servidor) de um
# canal de origem para um canal de destino. Não é sniper de Nitro da Discord.

def _looks_like_gift_msg(m: dict) -> bool:
    content = (m.get("content") or "").lower()
    if "discord.gift/" in content or "discord.com/gifts/" in content:
        return True
    if "discordapp.com/gifts/" in content:
        return True
    for emb in m.get("embeds") or []:
        blob = " ".join(
            str(emb.get(k) or "") for k in ("title", "description", "url")
        ).lower()
        if "discord.gift" in blob or "/gifts/" in blob or "gift" in blob:
            return True
    return False


def msg_clone_embed(s: dict, interaction: discord.Interaction) -> discord.Embed:
    prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
    limit = MSG_CLONE_PREMIUM if prem else MSG_CLONE_FREE
    badge = f"{VIP_EMOJI} " if prem else ""
    e = discord.Embed(
        title=f"{badge}Clonar Mensagens",
        description=(
            "Pega as mensagens/gifts **postados naquele servidor** e leva pro outro.\n"
            "Não é gift da Discord em si — é o conteúdo do canal de origem.\n\n"
            f"**Limite:** {limit} "
            f"({'Premium' if prem else 'Free · Premium até 500'})\n\n"
            "Informe:\n"
            "• ID do **servidor de origem**\n"
            "• ID do **canal de origem** (onde estão os gifts)\n"
            "• ID do **servidor de destino**\n"
            "• ID do **canal de destino**\n"
            "• Quantidade + filtro (só gifts ou tudo)"
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Discoby Tools")
    return e


class MsgCloneModal(discord.ui.Modal, title="Clonar gifts do servidor"):
    guild_src = discord.ui.TextInput(
        label="ID servidor ORIGEM", placeholder="111111111111111111", max_length=30
    )
    canal_src = discord.ui.TextInput(
        label="ID canal ORIGEM (gifts)", placeholder="222222222222222222", max_length=30
    )
    guild_dst = discord.ui.TextInput(
        label="ID servidor DESTINO", placeholder="333333333333333333", max_length=30
    )
    canal_dst = discord.ui.TextInput(
        label="ID canal DESTINO", placeholder="444444444444444444", max_length=30
    )
    qtd = discord.ui.TextInput(
        label="Quantidade (ex: 40)",
        placeholder="40",
        max_length=6,
        default="G40",
    )

    def __init__(self, s: dict, prem: bool):
        super().__init__()
        self._s = s
        self._prem = prem
        self.qtd.default = str(MSG_CLONE_PREMIUM if prem else MSG_CLONE_FREE)

    async def on_submit(self, inter: discord.Interaction):
        await inter.response.defer(ephemeral=True)
        gsrc = str(self.guild_src).strip()
        csrc = str(self.canal_src).strip()
        gdst = str(self.guild_dst).strip()
        cdst = str(self.canal_dst).strip()
        raw_q = str(self.qtd).strip()
        only_gifts = False  # modo mensagens + fotos
        digits = "".join(ch for ch in raw_q if ch.isdigit())
        try:
            n = int(digits)
        except ValueError:
            return await inter.followup.send("Quantidade inválida.", ephemeral=True)
        limit = MSG_CLONE_PREMIUM if self._prem else MSG_CLONE_FREE
        n = max(1, min(n, limit))
        for label, val in (
            ("servidor origem", gsrc),
            ("canal origem", csrc),
            ("servidor destino", gdst),
            ("canal destino", cdst),
        ):
            if not val.isdigit():
                return await inter.followup.send(f"ID inválido: {label}", ephemeral=True)

        token = self._s["token"]
        copied = 0
        scanned = 0
        errors = []
        try:
            async with Api(token) as api:
                # confere se o token enxerga os servidores (opcional, aviso só)
                try:
                    await api.call("GET", f"/guilds/{gsrc}")
                except Exception:
                    pass
                try:
                    await api.call("GET", f"/guilds/{gdst}")
                except Exception:
                    pass

                # busca mensagens no canal de origem (do servidor origem)
                # pega um pouco a mais se filtro de gift estiver ativo
                want = n
                fetch_cap = min(500, n * 5 if only_gifts else n)
                batch = []
                before = None
                while len(batch) < fetch_cap:
                    path = f"/channels/{csrc}/messages?limit={min(100, fetch_cap - len(batch))}"
                    if before:
                        path += f"&before={before}"
                    msgs = await api.call("GET", path)
                    if not msgs:
                        break
                    batch.extend(msgs)
                    before = msgs[-1]["id"]
                    if len(msgs) < 100:
                        break

                batch.reverse()  # antigo → novo
                selected = []
                for m in batch:
                    scanned += 1
                    if only_gifts and not _looks_like_gift_msg(m):
                        continue
                    selected.append(m)
                    if len(selected) >= want:
                        break

                for m in selected:
                    content = (m.get("content") or "")[:2000]
                    embeds = list(m.get("embeds") or [])
                    # fotos anexadas → embed image
                    for att in (m.get("attachments") or []):
                        url = att.get("url") or att.get("proxy_url")
                        ct = (att.get("content_type") or "")
                        if url and (ct.startswith("image/") or str(att.get("filename","")).lower().endswith(
                            (".png", ".jpg", ".jpeg", ".gif", ".webp")
                        )):
                            embeds.append({"image": {"url": url}})
                    payload = {}
                    if content:
                        payload["content"] = content
                    if embeds:
                        clean_emb = []
                        for emb in embeds[:10]:
                            ce = {
                                k: emb[k]
                                for k in ("title", "description", "url", "color", "timestamp")
                                if k in emb
                            }
                            if emb.get("footer"):
                                ce["footer"] = {"text": (emb["footer"].get("text") or "")[:2048]}
                            if emb.get("author"):
                                ce["author"] = {"name": (emb["author"].get("name") or "")[:256]}
                            if emb.get("fields"):
                                ce["fields"] = emb["fields"][:25]
                            if ce:
                                clean_emb.append(ce)
                        if clean_emb:
                            payload["embeds"] = clean_emb
                    if not payload:
                        continue
                    try:
                        await api.call("POST", f"/channels/{cdst}/messages", json=payload)
                        copied += 1
                        await asyncio.sleep(0.5)
                    except Exception as ex:
                        errors.append(str(ex)[:100])
                        if len(errors) >= 5:
                            break
        except Exception as ex:
            return await inter.followup.send(f"Falha: {ex}", ephemeral=True)

        mode = "só gifts" if only_gifts else "todas"
        extra = f"\nErros: {len(errors)}" if errors else ""
        await inter.followup.send(
            f"Servidor `{gsrc}` → `{gdst}`\n"
            f"Modo: **{mode}** · varridas {scanned} · clonadas **{copied}**/{n}.{extra}",
            ephemeral=True,
        )


class MsgCloneView(discord.ui.View):
    def __init__(self, s: dict, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s = s
        self._prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
        apply_panel_emoji(self)

    @discord.ui.button(
        label="Clonar gifts do servidor",
        style=discord.ButtonStyle.secondary,
        row=0,
        emoji=DEFAULT_BTN_EMOJI,
    )
    async def go(self, interaction: discord.Interaction, _):
        s = sessions.get(interaction.user.id) or self._s
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else self._prem
        await interaction.response.send_modal(MsgCloneModal(s, prem))

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _):
        await send_areas_panel(interaction, edit=True)


class PlaytimeView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)
    async def _reload(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        embed = playtime_embed(s)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", PlaytimeView(s))

    @discord.ui.button(label="Iniciar  —  2.000h / 100 jogos",
                       style=discord.ButtonStyle.secondary, row=0, emoji=btn_emoji())
    async def start_sm(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        if (sp := playtime.get(uid)) and sp.active:
            return await interaction.response.send_message("Já está rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = PlaytimeSpoofer(s["token"], total_hours=2000, titles=100)
        playtime[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Iniciar  —  5.000h / 200 jogos",
                       style=discord.ButtonStyle.secondary, row=0, emoji=btn_emoji())
    async def start_lg(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        if (sp := playtime.get(uid)) and sp.active:
            return await interaction.response.send_message("Já está rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = PlaytimeSpoofer(s["token"], total_hours=5000, titles=200)
        playtime[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Parar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def stop(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        if sp := playtime.pop(interaction.user.id, None):
            sp.stop()
        await self._reload(interaction)

    @discord.ui.button(label="Atualizar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def refresh(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        await self._reload(interaction)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)


# ── Activity ──────────────────────────────────────────────────────────────────

class ActivityView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s
        apply_panel_emoji(self)
    async def _reload(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        embed = activity_embed(s)
        _panel_embed = embed  # embed nativo, sem PNG
        await edit_panel(interaction, _panel_embed.title or "Painel", _panel_embed.description or "", ActivityView(s))

    @discord.ui.button(label="Iniciar  —  troca a cada 1 min",
                       style=discord.ButtonStyle.secondary, row=0, emoji=btn_emoji())
    async def start(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessão expirada.", ephemeral=True)
        if (sp := activity.get(uid)) and sp.active:
            return await interaction.response.send_message("Já está rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = ActivitySpoofer(s["token"], interval_s=61)
        activity[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Parar", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def stop(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        if sp := activity.pop(interaction.user.id, None):
            sp.stop()
        await self._reload(interaction)

    @discord.ui.button(label="Atualizar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def refresh(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        await self._reload(interaction)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)


# ── Premium ───────────────────────────────────────────────────────────────────

class PremiumView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        apply_panel_emoji(self)
    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1, emoji=DEFAULT_BTN_EMOJI)
    async def voltar(self, interaction: discord.Interaction, _btn):
        await send_areas_panel(interaction, edit=True)

    @discord.ui.button(label="Abrir Ticket de Compra", style=discord.ButtonStyle.secondary, row=0, emoji=DEFAULT_BTN_EMOJI)
    async def open_ticket(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer(ephemeral=True)
        # cria thread de ticket no canal configurado
        channel = interaction.guild.get_channel(PREMIUM_CHANNEL_ID) if PREMIUM_CHANNEL_ID else None
        user    = interaction.user

        if channel and isinstance(channel, discord.TextChannel):
            try:
                thread = await channel.create_thread(
                    name=f"premium-{user.name}",
                    type=discord.ChannelType.private_thread,
                    invitable=False,
                )
                await thread.add_user(user)
                await thread.send(
                    f"👋 Olá {user.mention}!\n\n"
                    f"Você abriu um ticket para comprar o **👑 Premium** do Discoby Tools.\n"
                    f"O dono entrará em contato em breve.\n\n"
                    f"**Vantagens do Premium:**\n"
                    f"‣ 🤖 Auto Quest Automático\n"
                    f"‣ 🌀 Cloner Avançado\n"
                    f"‣ ⚡ Execução prioritária\n"
                    f"‣ 🛡️ Suporte exclusivo"
                )
                await interaction.followup.send(
                    f"✅ Ticket criado! Acesse: {thread.mention}", ephemeral=True)
                return
            except Exception:
                pass

        # fallback: DM para o dono (bot owner)
        app   = await bot.application_info()
        owner = app.owner
        try:
            await owner.send(
                f"🎫 **Novo interesse em Premium!**\n"
                f"Usuário: {user} (`{user.id}`)\n"
                f"Servidor: {interaction.guild} (`{interaction.guild_id}`)"
            )
            await interaction.followup.send(
                "✅ Sua solicitação foi enviada! O dono entrará em contato em breve.",
                ephemeral=True,
            )
        except Exception:
            await interaction.followup.send(
                "⚠️ Configure o canal de ticket com `/config_premium` ou entre em contato com o dono.",
                ephemeral=True,
            )


# ══════════════════════════════════════════════════════════════════════════════
# Auto Quest Automático (Premium)
# ══════════════════════════════════════════════════════════════════════════════

async def _auto_quest_loop(uid: int, token: str):
    """
    Roda quests automaticamente em modo seguro.
    Prioriza vídeo > minigame > desktop e deixa pausas longas entre uma e outra.
    """
    while True:
        try:
            ql = await list_quests(token)
            quest_lists[uid] = ql
            groups = _split_quests(ql)
            # ordem segura: vídeo primeiro
            # prioriza vídeo, depois activity, depois desktop (presence real no QuestSession)
            ordered = groups["video"] + groups["activity"] + groups["desktop"]

            for q in ordered:
                us = q.get("user_status") or q.get("userStatus") or {}
                if us.get("completed_at") or us.get("completedAt"):
                    continue
                if _quest_type(q) in ("PLAY_ON_DESKTOP", "STREAM"):
                    continue
                cur = quests.get(uid)
                if cur and cur.active:
                    await asyncio.sleep(15)
                    continue
                s = sessions.get(uid)
                if not s:
                    return
                session = QuestSession(token, q)
                quests[uid] = session
                session.start()
                # sem presence WS durante quest

                while session.active:
                    await asyncio.sleep(8)
                _stop_quest_presence(uid)
                # pausa humana entre quests
                await asyncio.sleep(random.uniform(45, 120))

            # ciclo completo → espera 12–18 min
            await asyncio.sleep(random.uniform(720, 1080))
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(90)


# ══════════════════════════════════════════════════════════════════════════════
# Bot + Comandos
# ══════════════════════════════════════════════════════════════════════════════

class PersistentOpenTools(discord.ui.View):
    """View persistente do botão Ferramentas do painel público (sobrevive a restart)."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Ferramentas",
        style=discord.ButtonStyle.secondary,
        custom_id="ghovy:open_tools",
    )
    async def open_tools(self, inter: discord.Interaction, button: discord.ui.Button):
        await _open_tools_panel(inter)


class GhovyBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        # registra botão persistente ANTES do sync — senão o clique some após restart
        self.add_view(PersistentOpenTools())
        await self.tree.sync()

    async def on_ready(self):
        print(f"Online como {self.user} ({self.user.id})", flush=True)
        try:
            await apply_bot_status(self)
        except Exception as ex:
            print(f"[on_ready] presence: {ex}", flush=True)
            await self.change_presence(activity=discord.Game(name="Discoby Tools"))
        global BOT_AVATAR_BYTES
        if BOT_AVATAR_BYTES is None:
            try:
                BOT_AVATAR_BYTES = await self.user.display_avatar.read()
            except Exception:
                BOT_AVATAR_BYTES = None


bot = GhovyBot()


# ── /ferramentas — comando principal ──────────────────────────────────────────

@bot.tree.command(name="ferramentas", description="Abre o painel de ferramentas Discoby Tools")
@app_commands.guild_only()
async def ferramentas(interaction: discord.Interaction):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    uid  = interaction.user.id
    prem = is_premium(interaction.user) if isinstance(interaction.user, discord.Member) else False
    emb = account_embed(uid)
    await send_panel(
        interaction, emb.title or "Contas", emb.description or "",
        AccountView(uid, prem), ephemeral=True, followup=True,
    )


# ── /painel — publica painel público (admin) ──────────────────────────────────

PANEL_STORE = os.path.join(DATA_DIR, "panel_message.json")
# cor do fundo do embed dark do Discord — barra lateral some no tema escuro
PANEL_EMBED_COLOR = 0x2B2D31

DEFAULT_PANEL_TITLE = "Discoby Tools"
DEFAULT_PANEL_DESC = (
    "Personalize seu perfil, organize servidores, gerencie "
    "mensagens e explore atividades em um só lugar.\n\n"
    "**Como começar**\n"
    "1. Clique em **Ferramentas** para abrir seu painel privado.\n"
    "2. Escolha uma área: Perfil, Servidores, Mensagens ou Atividades.\n"
    "3. Selecione a função desejada no menu da área."
)


def _load_all_panels() -> dict:
    try:
        with open(PANEL_STORE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_all_panels(data: dict):
    try:
        with open(PANEL_STORE, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def _save_panel_ref(
    guild_id: int,
    channel_id: int,
    message_id: int,
    title: str = None,
    description: str = None,
):
    data = _load_all_panels()
    entry = data.get(str(guild_id), {})
    entry["channel_id"] = channel_id
    entry["message_id"] = message_id
    if title is not None:
        entry["title"] = title
    if description is not None:
        entry["description"] = description
    data[str(guild_id)] = entry
    _save_all_panels(data)


def _load_panel_ref(guild_id: int) -> Optional[dict]:
    return _load_all_panels().get(str(guild_id))


def _resolve_panel_text(
    title: str = None,
    description: str = None,
    guild_id: int = None,
) -> tuple[str, str]:
    if guild_id is not None and (title is None or description is None):
        ref = _load_panel_ref(guild_id) or {}
        title = title if title is not None else ref.get("title") or DEFAULT_PANEL_TITLE
        description = (
            description
            if description is not None
            else ref.get("description") or DEFAULT_PANEL_DESC
        )
    return (title or DEFAULT_PANEL_TITLE), (description or DEFAULT_PANEL_DESC)


def _has_components_v2() -> bool:
    return hasattr(discord.ui, "LayoutView") and hasattr(discord.ui, "Container")



def bot_avatar_url() -> str | None:
    """URL do avatar do bot (foto de lado no painel, resumo)."""
    try:
        if bot.user and bot.user.display_avatar:
            return str(bot.user.display_avatar.replace(size=256, static_format="png"))
    except Exception:
        pass
    return None


def _v2_section_with_thumb(text_body: str):
    """TextDisplay + thumbnail do bot à direita (Section V2). Fallback: só TextDisplay."""
    TextDisplay = getattr(discord.ui, "TextDisplay", None)
    Section = getattr(discord.ui, "Section", None)
    Thumbnail = getattr(discord.ui, "Thumbnail", None)
    if not TextDisplay:
        return None
    td = TextDisplay(text_body)
    url = bot_avatar_url()
    if Section and Thumbnail and url:
        try:
            thumb = Thumbnail(media=url)
            # API varia: accessory= no init ou add
            try:
                sec = Section(td, accessory=thumb)
            except TypeError:
                try:
                    sec = Section(accessory=thumb)
                    sec.add_item(td)
                except Exception:
                    sec = Section()
                    if hasattr(sec, "add_item"):
                        sec.add_item(td)
                    if hasattr(sec, "accessory"):
                        sec.accessory = thumb
            return sec
        except Exception:
            return td
    return td


def make_panel_v2(title: str, description: str, view: discord.ui.View) -> "discord.ui.LayoutView":
    """Monta Layout V2 resumo: texto + foto do bot à direita + botões.
    Sem accent_color → sem barra lateral.
    """
    em = btn_emoji()
    full_title = f"{em}  {title}" if em else title
    body = f"# {full_title}\n{description}\n\n-# Discoby Tools"
    layout = discord.ui.LayoutView(timeout=getattr(view, "timeout", 1800))

    children = []
    block = _v2_section_with_thumb(body)
    if block is not None:
        children.append(block)
    else:
        children.append(discord.ui.TextDisplay(body))

    # reorganiza children do view por row e move para ActionRows do layout
    row_map: dict = {}
    for item in list(view.children):
        r = item.row if getattr(item, "row", None) is not None else 0
        row_map.setdefault(r, []).append(item)
        try:
            view.remove_item(item)
        except Exception:
            pass

    for r in sorted(row_map.keys()):
        ar = discord.ui.ActionRow()
        for item in row_map[r]:
            try:
                ar.add_item(item)
            except Exception:
                pass
        if getattr(ar, "children", None):
            children.append(ar)

    layout.add_item(discord.ui.Container(*children))
    return layout


def panel_kwargs(title: str, description: str, view: discord.ui.View) -> dict:
    """V2 Layout quando disponível; senão embed clássico."""
    if _has_components_v2():
        try:
            layout = make_panel_v2(title, description, view)
            # NUNCA mandar embeds junto com V2 (erro 50035)
            return {"content": None, "embed": None, "view": layout}
        except Exception as ex:
            print(f"[panel_kwargs] V2 fail: {ex}", flush=True)
    e = discord.Embed(title=title, description=description or "", color=0x2b2d31)
    e.set_footer(text="Discoby Tools")
    url = bot_avatar_url()
    if url:
        e.set_thumbnail(url=url)
    return {"content": None, "embed": e, "view": view}


async def send_panel(inter: discord.Interaction, title: str, description: str,
                     view: discord.ui.View, *, ephemeral: bool = True,
                     edit: bool = False, followup: bool = False):
    """Envia ou edita painel. V2 puro — nunca mistura embed + Components V2."""
    try:
        kw = panel_kwargs(title, description, view)
    except Exception as ex:
        print(f"[send_panel] panel_kwargs erro: {ex}", flush=True)
        kw = {
            "content": None,
            "embed": discord.Embed(title=title, description=description or "Erro.", color=0x2b2d31),
            "view": view,
        }
    # strip embeds key; force embed=None if using LayoutView
    clean = {k: v for k, v in kw.items() if k != "embeds"}
    v = clean.get("view")
    if v is not None and type(v).__name__ == "LayoutView":
        clean["embed"] = None
        clean["content"] = None
    try:
        if edit:
            if inter.response.is_done():
                await inter.edit_original_response(**clean)
            else:
                await inter.response.edit_message(**clean)
            return
        if followup or inter.response.is_done():
            await inter.followup.send(**clean, ephemeral=ephemeral)
        else:
            await inter.response.send_message(**clean, ephemeral=ephemeral)
    except Exception as ex:
        print(f"[send_panel] send/edit erro: {ex}", flush=True)
        # fallback: tentar só followup texto
        try:
            if not inter.response.is_done():
                await inter.response.send_message(f"Erro ao abrir painel: {ex}", ephemeral=True)
            else:
                await inter.followup.send(f"Erro ao abrir painel: {ex}", ephemeral=True)
        except Exception:
            pass



async def edit_panel(inter: discord.Interaction, title: str, description: str, view: discord.ui.View):
    """Atualiza a mensagem original do interaction com painel V2."""
    kw = panel_kwargs(title, description, view)
    # edit_original_response não aceita embeds=[] igual response
    clean = {k: v for k, v in kw.items() if k not in ("embeds",)}
    # limpa embed antigo
    clean.setdefault("embed", None)
    await inter.edit_original_response(**clean)

def error_embed(msg: str) -> discord.Embed:
    """Erro com linha vermelha — único caso que fica em embed clássico."""
    e = discord.Embed(description=msg, color=0xED4245)
    e.set_footer(text="Discoby Tools")
    return e


def _embed_title_desc(e: discord.Embed) -> tuple[str, str]:
    return (e.title or "Discoby Tools"), (e.description or "")



async def _open_tools_panel(inter: discord.Interaction):
    try:
        if not inter.response.is_done():
            await inter.response.defer(ephemeral=True)
    except Exception:
        pass
    try:
        uid = inter.user.id
        prem = is_premium(inter.user) if isinstance(inter.user, discord.Member) else False
        # sempre tela de contas (adicionar / selecionar / remover)
        accounts = load_all_accounts(uid)
        if accounts:
            saved = load_token(uid)
            if saved:
                sessions[uid] = {
                    "token": saved["token"],
                    "uid": uid,
                    "name": saved["name"],
                }
        emb = account_embed(uid)
        await send_panel(
            inter, emb.title or "Contas", emb.description or "",
            AccountView(uid, prem), ephemeral=True, followup=True,
        )
    except Exception as ex:
        print(f"[_open_tools_panel] {ex}", flush=True)
        try:
            await inter.followup.send(f"Erro: {ex}", ephemeral=True)
        except Exception:
            pass


def _build_public_panel_v2(
    title: str,
    description: str,
) -> tuple["discord.ui.LayoutView", Optional[discord.File]]:
    """
    Components V2 — Container SEM accent_color.
    Sem accent = barra lateral some e o card cola no tema (igual Ghovy).
    """
    em = btn_emoji()
    full_title = f"{em}  {title}" if em else title
    body = f"# {full_title}\n{description}\n\n-# Discoby Tools"

    file = None
    banner_media = None
    if BANNER_URL:
        banner_media = BANNER_URL
    elif os.path.isfile(BANNER_PATH):
        banner_media = "attachment://banner.png"
        file = discord.File(BANNER_PATH, filename="banner.png")

    # monta LayoutView dinamicamente
    layout = discord.ui.LayoutView(timeout=None)

    children = []
    # banner em cima (MediaGallery) se tiver
    if banner_media and hasattr(discord.ui, "MediaGallery"):
        try:
            gallery = discord.ui.MediaGallery()
            gallery.add_item(media=banner_media)
            children.append(gallery)
        except Exception:
            pass

    block = _v2_section_with_thumb(body)
    if block is not None:
        children.append(block)
    else:
        children.append(discord.ui.TextDisplay(body))

    # botão Ferramentas
    row = discord.ui.ActionRow()
    btn = discord.ui.Button(
        label="Ferramentas",
        style=discord.ButtonStyle.secondary,
        custom_id="ghovy:open_tools",
        emoji=em or None,
    )
    btn.callback = _open_tools_panel
    row.add_item(btn)
    children.append(row)

    # Container SEM accent_colour / accent_color → sem barra
    container = discord.ui.Container(*children)
    layout.add_item(container)
    return layout, file


def _build_public_panel_legacy(
    title: str,
    description: str,
) -> tuple[discord.Embed, discord.ui.View, Optional[discord.File]]:
    """Fallback embed clássico se a lib não tiver V2."""
    em = btn_emoji()
    full_title = f"{em}  {title}" if em else title
    embed = discord.Embed(
        title=full_title,
        description=description,
        color=PANEL_EMBED_COLOR,
    )
    embed.set_footer(text="Discoby Tools")
    if bot.user and bot.user.display_avatar:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
    file = None
    if BANNER_URL:
        embed.set_image(url=BANNER_URL)
    elif os.path.isfile(BANNER_PATH):
        embed.set_image(url="attachment://banner.png")
        file = discord.File(BANNER_PATH, filename="banner.png")

    view = discord.ui.View(timeout=None)
    btn = discord.ui.Button(
        label="Ferramentas",
        style=discord.ButtonStyle.secondary,
        custom_id="ghovy:open_tools",
        emoji=em or None,
    )
    btn.callback = _open_tools_panel
    view.add_item(btn)
    return embed, view, file


class PainelModal(discord.ui.Modal, title="Publicar painel"):
    titulo = discord.ui.TextInput(
        label="Título",
        placeholder="Discoby Tools",
        default=DEFAULT_PANEL_TITLE,
        max_length=100,
        required=True,
    )
    descricao = discord.ui.TextInput(
        label="Descrição",
        style=discord.TextStyle.paragraph,
        placeholder="Texto do painel…",
        default=DEFAULT_PANEL_DESC,
        max_length=2000,
        required=True,
    )

    def __init__(self, edit_existing: bool = False):
        super().__init__()
        self.edit_existing = edit_existing

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        title = str(self.titulo).strip() or DEFAULT_PANEL_TITLE
        desc = str(self.descricao).strip() or DEFAULT_PANEL_DESC
        use_v2 = _has_components_v2()

        async def _publish_new(channel):
            if use_v2:
                layout, file = _build_public_panel_v2(title, desc)
                kwargs = {"view": layout}
                if file:
                    kwargs["file"] = file
                return await channel.send(**kwargs)
            embed, view, file = _build_public_panel_legacy(title, desc)
            kwargs = {"embed": embed, "view": view}
            if file:
                kwargs["file"] = file
            return await channel.send(**kwargs)

        async def _edit_existing(msg):
            if use_v2:
                layout, file = _build_public_panel_v2(title, desc)
                # ao editar pra V2: limpa content/embeds
                kwargs = {
                    "content": None,
                    "embeds": [],
                    "view": layout,
                    "attachments": [file] if file else [],
                }
                return await msg.edit(**kwargs)
            embed, view, file = _build_public_panel_legacy(title, desc)
            kwargs = {
                "embed": embed,
                "view": view,
                "attachments": [file] if file else [],
            }
            return await msg.edit(**kwargs)

        if self.edit_existing:
            ref = _load_panel_ref(interaction.guild_id)
            if not ref:
                return await interaction.followup.send(
                    "Nenhum painel salvo. Usa `/painel` primeiro.", ephemeral=True
                )
            channel = interaction.guild.get_channel(ref["channel_id"])
            if channel is None:
                try:
                    channel = await bot.fetch_channel(ref["channel_id"])
                except Exception:
                    return await interaction.followup.send(
                        "Canal do painel sumiu. Publica de novo com `/painel`.",
                        ephemeral=True,
                    )
            try:
                msg = await channel.fetch_message(ref["message_id"])
            except Exception:
                return await interaction.followup.send(
                    "Mensagem do painel sumiu. Publica de novo com `/painel`.",
                    ephemeral=True,
                )
            try:
                await _edit_existing(msg)
            except Exception as e:
                return await interaction.followup.send(
                    f"Não deu pra editar: {e}", ephemeral=True
                )
            _save_panel_ref(
                interaction.guild_id,
                ref["channel_id"],
                ref["message_id"],
                title=title,
                description=desc,
            )
            mode = "Components V2 (sem barra)" if use_v2 else "embed clássico"
            return await interaction.followup.send(
                f"Painel atualizado em {channel.mention} · {mode}", ephemeral=True
            )

        try:
            msg = await _publish_new(interaction.channel)
        except Exception as e:
            return await interaction.followup.send(
                f"Falha ao publicar: {e}", ephemeral=True
            )
        _save_panel_ref(
            interaction.guild_id,
            interaction.channel_id,
            msg.id,
            title=title,
            description=desc,
        )
        tip = ""
        if not BANNER_URL and not os.path.isfile(BANNER_PATH):
            tip = "\n\nFalta o banner. `/banner` + imagem, depois `/reset_painel`."
        mode = "Components V2 (sem barra lateral)" if use_v2 else "embed clássico"
        await interaction.followup.send(
            f"Painel publicado · {mode}.{tip}", ephemeral=True
        )


@bot.tree.command(
    name="painel",
    description="Abre formulário e publica o painel (sem barra lateral no tema dark)",
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def painel(interaction: discord.Interaction):
    # preenche o form com o texto salvo, se existir
    ref = _load_panel_ref(interaction.guild_id) or {}
    modal = PainelModal(edit_existing=False)
    if ref.get("title"):
        modal.titulo.default = ref["title"]
    if ref.get("description"):
        modal.descricao.default = ref["description"]
    await interaction.response.send_modal(modal)


@bot.tree.command(
    name="reset_painel",
    description="Atualiza o painel já publicado (abre formulário de título/descrição)",
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def reset_painel(interaction: discord.Interaction):
    ref = _load_panel_ref(interaction.guild_id)
    if not ref:
        return await interaction.response.send_message(
            "Nenhum painel salvo. Usa `/painel` uma vez neste servidor.",
            ephemeral=True,
        )
    modal = PainelModal(edit_existing=True)
    if ref.get("title"):
        modal.titulo.default = ref["title"]
    if ref.get("description"):
        modal.descricao.default = ref["description"]
    await interaction.response.send_modal(modal)


# ── /banner ───────────────────────────────────────────────────────────────────

@bot.tree.command(name="banner", description="Define ou remove o banner dos painéis")
@app_commands.describe(imagem="Imagem do banner (vazio para remover)")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def banner_cmd(interaction: discord.Interaction,
                     imagem: Optional[discord.Attachment] = None):
    if imagem is None:
        try:
            os.remove(BANNER_PATH)
        except OSError:
            pass
        return await interaction.response.send_message(
            "Banner removido. Usa `/reset_painel` pra atualizar o painel.",
            ephemeral=True,
        )
    if not (imagem.content_type or "").startswith("image/"):
        return await interaction.response.send_message("Envie uma imagem.", ephemeral=True)
    if imagem.size > 8 * 1024 * 1024:
        return await interaction.response.send_message(
            "Imagem grande demais (máx 8 MB).", ephemeral=True
        )
    await interaction.response.defer(ephemeral=True)
    with open(BANNER_PATH, "wb") as f:
        f.write(await imagem.read())
    await interaction.followup.send(
        "Banner salvo. Usa `/reset_painel` pra aplicar no painel sem postar outro.",
        ephemeral=True,
    )


# ── /config_emoji — troca o emoji de todos os botões ──────────────────────────

@bot.tree.command(
    name="config_emoji",
    description="Define o emoji dos botões do painel (link CDN, id ou <:nome:id>)",
)
@app_commands.describe(
    emoji="Link do CDN (cdn.discordapp.com/emojis/...), id numérico, ou <:nome:id>"
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def config_emoji(interaction: discord.Interaction, emoji: str):
    parsed = parse_emoji_input(emoji)
    if not parsed:
        return await interaction.response.send_message(
            "Formato inválido.\n"
            "Use um destes:\n"
            "• URL: `https://cdn.discordapp.com/emojis/ID.webp?size=96&animated=true`\n"
            "• ID: `1579025296303063135`\n"
            "• Mencão: `<:nome:id>` ou `<a:nome:id>`",
            ephemeral=True,
        )
    _save_btn_emoji(parsed)
    await interaction.response.send_message(
        f"Emoji atualizado: {parsed}\n"
        f"Usa `/reset_painel` pra atualizar o painel público.\n"
        f"Painéis internos (Ferramentas, etc.) já pegam o emoji novo na próxima abertura — sem reiniciar o host.",
        ephemeral=True,
    )


# ── /config_premium ───────────────────────────────────────────────────────────




# ── /config_botao — emoji de UM botão específico (ADM) ────────────────────────

_BTN_KEYS = [
    app_commands.Choice(name="Emoji global (todos)", value="global"),
    app_commands.Choice(name="Botão Voltar", value="voltar"),
    app_commands.Choice(name="Área Perfil", value="area_perfil"),
    app_commands.Choice(name="Área Servidores", value="area_servidores"),
    app_commands.Choice(name="Área Mensagens", value="area_mensagens"),
    app_commands.Choice(name="Área Atividades", value="area_atividades"),
    app_commands.Choice(name="Área Premium", value="area_premium"),
    app_commands.Choice(name="Ferramentas (painel público)", value="ferramentas"),
]


@bot.tree.command(
    name="config_botao",
    description="[ADM] Define emoji de um botão específico (não de todos)",
)
@app_commands.describe(
    botao="Qual botão configurar",
    emoji="Link CDN, id numérico ou <:nome:id>",
)
@app_commands.choices(botao=_BTN_KEYS)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def config_botao(interaction: discord.Interaction, botao: app_commands.Choice[str], emoji: str):
    parsed = parse_emoji_input(emoji)
    if not parsed:
        return await interaction.response.send_message(
            "Formato inválido. Use URL CDN, id ou `<:nome:id>`.",
            ephemeral=True,
        )
    data = _load_btn_map()
    key = botao.value
    if key == "global":
        _save_btn_emoji(parsed)
        data["global"] = parsed
    else:
        data[key] = parsed
    _save_btn_map(data)
    await interaction.response.send_message(
        f"Emoji de **{botao.name}** → {parsed}\n"
        f"Reabra Ferramentas ou `/reset_painel` no público.",
        ephemeral=True,
    )


@bot.tree.command(name="config_premium",
                  description="Configura canal de ticket Premium e cargo VIP")
@app_commands.describe(canal="Canal onde os tickets serão criados",
                       cargo="Cargo que representa o Premium")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def config_premium(interaction: discord.Interaction,
                         canal: discord.TextChannel,
                         cargo: discord.Role):
    global VIP_ROLE_ID, PREMIUM_CHANNEL_ID
    VIP_ROLE_ID        = cargo.id
    PREMIUM_CHANNEL_ID = canal.id
    await interaction.response.send_message(
        f"✅ Configurado!\n"
        f"**Canal de ticket:** {canal.mention}\n"
        f"**Cargo VIP:** {cargo.mention}",
        ephemeral=True,
    )


# ── /auto_quest — Premium only ────────────────────────────────────────────────

@bot.tree.command(name="auto_quest",
                  description="[PREMIUM] Liga/desliga o Auto Quest automático")
@app_commands.describe(acao="ligar ou desligar")
@app_commands.choices(acao=[
    app_commands.Choice(name="Ligar",   value="on"),
    app_commands.Choice(name="Desligar", value="off"),
])
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def auto_quest_cmd(interaction: discord.Interaction,
                         acao: app_commands.Choice[str]):
    uid    = interaction.user.id
    member = interaction.user

    if not is_premium(member):
        return await interaction.response.send_message(
            "👑 Esta função é exclusiva para membros **Premium**.\nUse `/ferramentas` → Premium para assinar.",
            ephemeral=True)

    s = sessions.get(uid)
    if not s:
        saved = load_token(uid)
        if not saved:
            return await interaction.response.send_message(
                "❌ Configure sua conta primeiro com `/ferramentas`.", ephemeral=True)
        sessions[uid] = {"token": saved["token"], "uid": uid, "name": saved["name"]}
        s = sessions[uid]

    if acao.value == "on":
        if uid in auto_quest:
            return await interaction.response.send_message("🤖 Auto Quest já está ativo.", ephemeral=True)
        task = asyncio.create_task(_auto_quest_loop(uid, s["token"]), name=f"aq-{uid}")
        auto_quest[uid] = task
        await interaction.response.send_message(
            "🤖 **Auto Quest ativado!** O bot completará quests automaticamente.", ephemeral=True)
    else:
        task = auto_quest.pop(uid, None)
        if task:
            task.cancel()
        q = quests.get(uid)
        if q: q.stop()
        await interaction.response.send_message("⏹️ Auto Quest desativado.", ephemeral=True)


# ── /debug_quests ─────────────────────────────────────────────────────────────

@bot.tree.command(name="debug_quests", description="[DEBUG] Diagnóstico completo de quests")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def debug_quests(interaction: discord.Interaction):
    s = sessions.get(interaction.user.id)
    if not s or not s.get("token"):
        return await interaction.response.send_message(
            "Nenhum token configurado. Abra `/ferramentas` primeiro.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)

    import json as _json
    from quest import _headers as _qh, API_BASE as _QAPI, _is_available, _task_config

    token = s["token"]
    msgs  = []

    async with aiohttp.ClientSession(headers=_qh(token)) as sess:
        async with sess.get(f"{_QAPI}/quests/@me") as r:
            msgs.append(f"**HTTP {r.status}** — /quests/@me")
            if r.status != 200:
                msgs.append(await r.text())
                return await interaction.followup.send("\n".join(msgs), ephemeral=True)
            data = await r.json(content_type=None)

        all_q = (data.get("quests") or []) + (data.get("excluded_quests") or []) \
                if isinstance(data, dict) else (data or [])
        msgs.append(f"**Total:** {len(all_q)}")

        # testa fetch individual na primeira quest sem config
        bare = [q for q in all_q if not q.get("config")]
        if bare:
            test_id = bare[0]["id"]
            async with sess.get(f"{_QAPI}/quests/{test_id}") as tr:
                body = await tr.text()
                msgs.append(f"**Fetch individual** `{test_id}` → HTTP {tr.status}: `{body[:300]}`")
            # testa endpoint alternativo
            async with sess.get(f"{_QAPI}/quest-portal/v2/quests") as tr2:
                msgs.append(f"**quest-portal/v2** → HTTP {tr2.status}: `{(await tr2.text())[:200]}`")
            async with sess.get(f"{_QAPI}/users/@me/quests") as tr3:
                msgs.append(f"**/users/@me/quests** → HTTP {tr3.status}: `{(await tr3.text())[:200]}`")

    import time as _time
    from datetime import datetime as _dt

    for q in all_q:
        cfg   = q.get("config") or {}
        us    = q.get("user_status") or q.get("userStatus") or {}
        name  = (cfg.get("messages") or {}).get("quest_name") or q.get("id")
        exp   = cfg.get("expires_at") or "sem data"
        comp  = us.get("completed_at") or ""

        # ignora completas e expiradas
        if comp:
            continue
        if exp and exp != "sem data":
            try:
                if _dt.fromisoformat(exp.replace("Z", "+00:00")).timestamp() <= _time.time():
                    continue
            except Exception:
                pass

        tc    = _task_config(q)
        tasks = list((tc.get("tasks") or {}).keys())
        feats = cfg.get("features") or []
        avail = _is_available(q)

        # JSON bruto completo desta quest ativa
        raw = _json.dumps(q, ensure_ascii=False)
        msgs.append(
            f"\n**{name}**\n"
            f"> tasks: `{tasks}`  features: `{feats}`  disponível: `{avail}`\n"
            f"> **JSON:**\n```json\n{raw[:1200]}\n```"
        )

    if not msgs:
        msgs.append("Nenhuma quest ativa/não-completada encontrada.")

    out    = "\n".join(msgs)
    chunks = [out[i:i+1900] for i in range(0, len(out), 1900)]
    for chunk in chunks[:8]:
        await interaction.followup.send(chunk, ephemeral=True)


# ── /tutorial_add ─────────────────────────────────────────────────────────────

@bot.tree.command(name="tutorial_add", description="Adiciona/atualiza vídeo do Tutorial Token")
@app_commands.describe(plataforma="pc ou mobile", video="Arquivo .mp4 do tutorial")
@app_commands.choices(plataforma=[
    app_commands.Choice(name="PC", value="pc"),
    app_commands.Choice(name="Mobile", value="mobile"),
])
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def tutorial_add(interaction: discord.Interaction,
                       plataforma: app_commands.Choice[str],
                       video: discord.Attachment):
    if not (video.content_type or "").startswith("video/"):
        return await interaction.response.send_message("Só aceito arquivo de vídeo.", ephemeral=True)
    if video.size > 25 * 1024 * 1024:
        return await interaction.response.send_message("Vídeo grande demais (máx 25 MB).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    fname = f"token_{plataforma.value}.mp4"
    dest = os.path.join(TUTORIALS_DIR, fname)
    data = await video.read()
    with open(dest, "wb") as f:
        f.write(data)
    cfg = _load_tutorials()
    cfg[plataforma.value] = {
        "file": fname,
        "uploaded_at": int(__import__("time").time()),
        "by": interaction.user.id,
        "size": video.size,
    }
    _save_tutorials(cfg)
    await interaction.followup.send(
        f"Tutorial **{plataforma.value.upper()}** atualizado (`{fname}`).",
        ephemeral=True,
    )


# ── /mensagem — aviso com Layout V2 ───────────────────────────────────────────

@bot.tree.command(name="mensagem", description="Envia aviso no canal usando Layout V2")
@app_commands.describe(titulo="Título do aviso", texto="Conteúdo do aviso")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def mensagem_cmd(interaction: discord.Interaction, titulo: str, texto: str):
    await interaction.response.defer(ephemeral=True)
    em = btn_emoji()
    full = f"{em}  {titulo}" if em else titulo
    body = f"# {full}\n{texto}\n\n-# Discoby Tools"
    try:
        if _has_components_v2():
            layout = discord.ui.LayoutView(timeout=None)
            layout.add_item(discord.ui.Container(discord.ui.TextDisplay(body)))
            msg = await interaction.channel.send(view=layout)
        else:
            embed = discord.Embed(title=full, description=texto, color=PANEL_EMBED_COLOR)
            embed.set_footer(text="Discoby Tools")
            msg = await interaction.channel.send(embed=embed)
        await interaction.followup.send(f"Aviso enviado: {msg.jump_url}", ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"Falha ao enviar: {e}", ephemeral=True)


# ── /desativar /ativar ────────────────────────────────────────────────────────

_FEATURE_CHOICES = [
    app_commands.Choice(name="Cloner de Servidor", value="cloner_servidor"),
    app_commands.Choice(name="Cloner de Emojis", value="cloner_emojis"),
    app_commands.Choice(name="Cloner de Figurinhas", value="cloner_stickers"),
    app_commands.Choice(name="HypeSquad", value="hypesquad"),
    app_commands.Choice(name="Auto Quest", value="auto_quest"),
    app_commands.Choice(name="Farm Insignia", value="farm_insignia"),
    app_commands.Choice(name="Playtime/Activity", value="playtime"),
    app_commands.Choice(name="Status / Rich Presence", value="status_perfil"),
    app_commands.Choice(name="Clonar Perfil", value="clonar_perfil"),
    app_commands.Choice(name="Privar Conta", value="privar_conta"),
    app_commands.Choice(name="Platform Spoofer", value="platform_spoof"),
    app_commands.Choice(name="Atividades Recentes", value="atividades_rec"),
    app_commands.Choice(name="Servidores", value="servidores"),
    app_commands.Choice(name="Premium", value="premium"),
]



class DesativarModal(discord.ui.Modal, title="Desativar opção"):
    motivo = discord.ui.TextInput(
        label="Motivo",
        style=discord.TextStyle.paragraph,
        max_length=300,
        placeholder="Ex: em manutenção / testando",
    )
    volta = discord.ui.TextInput(
        label="Retorno (data OU texto livre)",
        required=False,
        max_length=120,
        placeholder="2026-12-20  ou  sem data para voltar",
    )

    def __init__(self, key: str):
        super().__init__()
        self.key = key

    async def on_submit(self, inter: discord.Interaction):
        import time
        from datetime import datetime
        until = None
        until_note = ""
        raw = str(self.volta).strip()
        if raw:
            try:
                until = int(datetime.strptime(raw, "%Y-%m-%d").timestamp())
            except ValueError:
                # texto livre: "sem data para voltar", "quando terminar os testes", etc.
                until_note = raw[:120]
        data = _load_features()
        data[self.key] = {
            "enabled": False,
            "reason": str(self.motivo),
            "until": until,
            "until_note": until_note or None,
            "by": inter.user.id,
            "at": int(time.time()),
        }
        _save_features(data)
        extra = ""
        if until:
            extra = f" · volta <t:{until}:R>"
        elif until_note:
            extra = f" · retorno: {until_note}"
        await inter.response.send_message(
            f"**{self.key}** desativado{extra}.",
            ephemeral=True,
        )


@bot.tree.command(name="desativar", description="Tira uma opção do painel do ar")
@app_commands.describe(opcao="Qual ferramenta desativar")
@app_commands.choices(opcao=_FEATURE_CHOICES)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def desativar_cmd(interaction: discord.Interaction, opcao: app_commands.Choice[str]):
    await interaction.response.send_modal(DesativarModal(opcao.value))


@bot.tree.command(name="ativar", description="Reativa uma opção do painel")
@app_commands.describe(opcao="Qual ferramenta reativar")
@app_commands.choices(opcao=_FEATURE_CHOICES)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def ativar_cmd(interaction: discord.Interaction, opcao: app_commands.Choice[str]):
    data = _load_features()
    data[opcao.value] = {"enabled": True, "reason": "", "until": None, "until_note": None}
    _save_features(data)
    await interaction.response.send_message(f"**{opcao.value}** reativado.", ephemeral=True)




@bot.tree.command(name="desativar_todas", description="[ADM] Desativa todas as opções do painel")
@app_commands.describe(motivo="Motivo exibido aos membros", retorno="Texto ou data YYYY-MM-DD (opcional)")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def desativar_todas_cmd(
    interaction: discord.Interaction,
    motivo: str = "Em manutenção",
    retorno: str = "sem data para voltar",
):
    import time
    from datetime import datetime
    until = None
    until_note = None
    raw = (retorno or "").strip()
    if raw:
        try:
            until = int(datetime.strptime(raw, "%Y-%m-%d").timestamp())
        except ValueError:
            until_note = raw[:120]
    data = _load_features()
    n = 0
    for key in list(DEFAULT_FEATURES.keys()) + [c.value for c in _FEATURE_CHOICES]:
        data[key] = {
            "enabled": False,
            "reason": motivo,
            "until": until,
            "until_note": until_note,
            "by": interaction.user.id,
            "at": int(time.time()),
        }
        n += 1
    _save_features(data)
    await interaction.response.send_message(
        f"**{n}** opções desativadas.\nMotivo: {motivo}"
        + (f"\nRetorno: {until_note or raw}" if raw else ""),
        ephemeral=True,
    )


@bot.tree.command(name="ativar_todas", description="[ADM] Reativa todas as opções do painel")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def ativar_todas_cmd(interaction: discord.Interaction):
    data = _load_features()
    n = 0
    keys = set(DEFAULT_FEATURES.keys()) | {c.value for c in _FEATURE_CHOICES} | set(data.keys())
    for key in keys:
        data[key] = {"enabled": True, "reason": "", "until": None, "until_note": None}
        n += 1
    _save_features(data)
    await interaction.response.send_message(f"**{n}** opções reativadas.", ephemeral=True)


@bot.tree.command(name="status_bot", description="[ADM] Status e atividade do bot")
@app_commands.describe(
    status="Online, Ausente, Não perturbar ou Invisível",
    tipo="Jogando, Assistindo, Ouvindo, Competindo",
    texto="Texto da atividade (ex: Discoby Tools)",
)
@app_commands.choices(
    status=[
        app_commands.Choice(name="Online", value="online"),
        app_commands.Choice(name="Ausente", value="idle"),
        app_commands.Choice(name="Não perturbar", value="dnd"),
        app_commands.Choice(name="Invisível", value="invisible"),
    ],
    tipo=[
        app_commands.Choice(name="Jogando", value="playing"),
        app_commands.Choice(name="Assistindo", value="watching"),
        app_commands.Choice(name="Ouvindo", value="listening"),
        app_commands.Choice(name="Competindo", value="competing"),
    ],
)
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def status_bot_cmd(
    interaction: discord.Interaction,
    status: app_commands.Choice[str],
    tipo: app_commands.Choice[str],
    texto: str = "Discoby Tools",
):
    data = {
        "status": status.value,
        "type": tipo.value,
        "text": (texto or "Discoby Tools").strip()[:128],
    }
    _save_bot_status(data)
    try:
        await apply_bot_status(bot)
    except Exception as e:
        return await interaction.response.send_message(f"Salvo, mas falha ao aplicar: `{e}`", ephemeral=True)
    labels = {
        "online": "Online", "idle": "Ausente", "dnd": "Não perturbar", "invisible": "Invisível",
        "playing": "Jogando", "watching": "Assistindo", "listening": "Ouvindo", "competing": "Competindo",
    }
    await interaction.response.send_message(
        f"**Status:** {labels.get(status.value, status.value)}\n"
        f"**Atividade:** {labels.get(tipo.value, tipo.value)} **{data['text']}**\n"
        f"Salvo — mantém após reiniciar o bot.",
        ephemeral=True,
    )



if __name__ == "__main__":
    bot.run(BOT_TOKEN)
