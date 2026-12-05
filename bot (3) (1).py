import asyncio
import base64
import io
import json
import os
import sys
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

DATA_DIR           = os.environ.get("DATA_DIR", "data")
BANNER_URL         = os.environ.get("BANNER_URL")
BANNER_PATH        = os.path.join(DATA_DIR, "banner.png")
VIP_ROLE_ID        = int(os.environ.get("VIP_ROLE_ID", "0"))
PREMIUM_CHANNEL_ID = int(os.environ.get("PREMIUM_CHANNEL_ID", "0"))
os.makedirs(DATA_DIR, exist_ok=True)

API = "https://discord.com/api/v10"
CDN = "https://cdn.discordapp.com"
UA  = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FALLBACK_TYPE = {5: 0, 15: 0, 13: 2}

# Paleta — sem linha colorida: cor igual ao fundo escuro do Discord
C_INVISIBLE = 0x2b2d31   # mesma cor do fundo → linha some
C_GOLD      = 0xF59E0B
C_GREEN     = 0x10B981
C_RED       = 0xEF4444
C_DARK      = 0x1E1E2E
C_PURPLE    = 0x7C3AED   # usado só onde faz sentido ter destaque

HOUSES = {
    1: ("Bravery",    0x9C84EF, 1 << 6),
    2: ("Brilliance", 0xF47B67, 1 << 7),
    3: ("Balance",    0x45DDC0, 1 << 8),
}

_QTYPE_ICON = {
    "WATCH_VIDEO":     "Assistir Video",
    "PLAY_ON_DESKTOP": "Jogar no PC",
    "STREAM":          "Fazer Stream",
    "PLAY_ACTIVITY":   "Mini Game",
}
_QTYPE_LABEL = _QTYPE_ICON

sessions    = {}
running     = set()
quests      = {}
quest_lists = {}
playtime    = {}
activity    = {}
auto_quest  = {}

# cache de emojis do servidor: {guild_id: {nome: "<:nome:id>"}}
_emoji_cache: dict[int, dict[str, str]] = {}


# ══════════════════════════════════════════════════════════════════════════════
# Emojis personalizados do servidor
# ══════════════════════════════════════════════════════════════════════════════

async def _refresh_emoji_cache(guild: discord.Guild):
    """Recarrega o cache de emojis do servidor."""
    _emoji_cache[guild.id] = {
        e.name: f"<{'a' if e.animated else ''}:{e.name}:{e.id}>"
        for e in guild.emojis
    }


def ge(guild: Optional[discord.Guild], name: str, fallback: str = "") -> str:
    """
    Retorna o emoji personalizado do servidor pelo nome, ou fallback se não existir.
    Nunca usa emojis unicode padrão — se não tiver o emoji, retorna texto puro.
    """
    if not guild:
        return fallback
    cache = _emoji_cache.get(guild.id, {})
    return cache.get(name, fallback)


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


def save_token(user_id: int, token: str, name: str):
    data = _load_tokens()
    data[str(user_id)] = {"token": token, "name": name}
    _save_tokens(data)


def load_token(user_id: int) -> Optional[dict]:
    return _load_tokens().get(str(user_id))


def delete_token(user_id: int):
    data = _load_tokens()
    data.pop(str(user_id), None)
    _save_tokens(data)


def is_premium(member) -> bool:
    if not VIP_ROLE_ID:
        return False
    if not isinstance(member, discord.Member):
        return False
    return any(r.id == VIP_ROLE_ID for r in member.roles)


# ══════════════════════════════════════════════════════════════════════════════
# API wrapper
# ══════════════════════════════════════════════════════════════════════════════

class RateLimited(RuntimeError):
    pass


class Api:
    def __init__(self, token):
        self.s = aiohttp.ClientSession(
            headers={"Authorization": token, "User-Agent": UA},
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
                    msg = data.get("message") if isinstance(data, dict) else data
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
# Clone logic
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
            try: await api.call("PATCH", f"/guilds/{dst_id}/roles/{dst_id}",
                                json={"permissions": r["permissions"]})
            except RuntimeError as e: errors.append(f"permissões @everyone: {e}")
    ordered = [r for r in sorted(roles, key=lambda r: r["position"])
               if r["id"] != src_id and not r.get("managed")]
    for r in ordered:
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/roles",
                                 json={"name": r["name"], "permissions": r["permissions"],
                                       "color": r["color"], "hoist": r["hoist"],
                                       "mentionable": r["mentionable"]})
            role_map[r["id"]] = new["id"]
        except RuntimeError as e: errors.append(f"criar cargo {r['name']}: {e}")
    if role_map:
        positions = [{"id": role_map[r["id"]], "position": i + 1}
                     for i, r in enumerate(x for x in ordered if x["id"] in role_map)]
        try: await api.call("PATCH", f"/guilds/{dst_id}/roles", json=positions)
        except RuntimeError as e: errors.append(f"ordem cargos: {e}")
    return role_map


async def clone_channels(api, src_id, dst_id, role_map, errors):
    chans  = sorted(await api.call("GET", f"/guilds/{src_id}/channels"),
                    key=lambda c: c.get("position", 0))
    ch_map = {}
    for ch in chans:
        if ch["type"] != 4: continue
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/channels",
                                 json={"name": ch["name"], "type": 4,
                                       "position": ch.get("position", 0),
                                       "permission_overwrites": map_overwrites(ch, role_map, src_id, dst_id)})
            ch_map[ch["id"]] = new["id"]
        except RuntimeError as e: errors.append(f"criar categoria {ch['name']}: {e}")
    for ch in chans:
        if ch["type"] == 4: continue
        parent = ch_map.get(ch.get("parent_id"))
        ow     = map_overwrites(ch, role_map, src_id, dst_id)
        ctype  = ch["type"]
        try:
            new = await api.call("POST", f"/guilds/{dst_id}/channels",
                                 json=channel_payload(ch, ctype, parent, ow))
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


async def _wipe_emojis(api, dst_id, errors):
    """Apaga todos os emojis do servidor destino antes de clonar."""
    try:
        emojis = await api.call("GET", f"/guilds/{dst_id}/emojis")
    except Exception as e:
        errors.append(f"listar emojis destino: {e}"); return
    for e in emojis:
        try:
            await api.call("DELETE", f"/guilds/{dst_id}/emojis/{e['id']}")
        except RuntimeError as ex:
            errors.append(f"apagar emoji {e['name']}: {ex}")


async def clone_emojis(api, src_id, dst_id, errors, progress):
    """
    Clona emojis do src para dst.
    SEMPRE apaga todos os emojis do destino antes de copiar.
    """
    await progress("Apagando emojis do destino...")
    await _wipe_emojis(api, dst_id, errors)

    emojis   = await api.call("GET", f"/guilds/{src_id}/emojis")
    total    = len(emojis)
    done = failures = 0
    for i, e in enumerate(emojis, 1):
        if i % 5 == 1: await progress(f"Clonando emojis... {i}/{total}")
        ext = "gif" if e.get("animated") else "png"
        try:   img = await api.data_uri(f"{CDN}/emojis/{e['id']}.{ext}")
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
    """Cloner de emojis standalone — apaga destino e copia tudo do zero."""
    errors = []
    async with Api(token) as api:
        done = await clone_emojis(api, src_id, dst_id, errors, progress)
    return done, errors


# ══════════════════════════════════════════════════════════════════════════════
# Visual helpers
# ══════════════════════════════════════════════════════════════════════════════

def read_banner():
    try:
        with open(BANNER_PATH, "rb") as f: return f.read()
    except OSError: return None


def with_banner(embed):
    data = read_banner()
    if data:
        embed.set_image(url="attachment://banner.png")
        return [discord.File(io.BytesIO(data), filename="banner.png")]
    if BANNER_URL:
        embed.set_image(url=BANNER_URL)
    return []


def _avatar_url():
    return bot.user.display_avatar.url if bot.user else None


def _embed(title: str, desc: str, color: int = C_INVISIBLE) -> discord.Embed:
    """
    Embed sem linha colorida lateral (color = cor do fundo do Discord).
    set_author em vez de title para evitar a barra colorida que o title cria
    em alguns clientes.
    """
    e = discord.Embed(description=desc, color=color)
    e.set_author(name=title, icon_url=_avatar_url())
    e.set_footer(text="Ghovy Tools")
    return e


# ══════════════════════════════════════════════════════════════════════════════
# Tela inicial — conta
# ══════════════════════════════════════════════════════════════════════════════

def account_embed(uid: int) -> discord.Embed:
    saved = load_token(uid)
    if saved:
        desc  = f"Conta conectada: **{saved['name']}**\n\nSelecione uma opção abaixo para continuar."
        color = C_GREEN
    else:
        desc = (
            "Nenhuma conta conectada.\n\n"
            "**Como obter seu token:**\n"
            "1. Acesse `discord.com` pelo navegador\n"
            "2. Pressione `F12` e va na aba **Network**\n"
            "3. Copie o valor de `Authorization` em qualquer requisicao\n"
            "4. Cole abaixo — sem espacos ou quebras de linha"
        )
        color = C_DARK
    return _embed("Ghovy Tools  —  Contas", desc, color)


class AccountView(discord.ui.View):
    def __init__(self, uid: int):
        super().__init__(timeout=300)
        self._uid = uid
        saved = load_token(uid)
        if saved:
            self.children[0].label = "Trocar Conta"
            self.children[0].style = discord.ButtonStyle.primary

    @discord.ui.button(label="Adicionar Conta", style=discord.ButtonStyle.success, row=0)
    async def add_account(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(AddAccountModal())

    @discord.ui.button(label="Remover Conta", style=discord.ButtonStyle.danger, row=1)
    async def remove_account(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        delete_token(uid)
        sessions.pop(uid, None)
        await interaction.response.edit_message(
            embed=account_embed(uid), view=AccountView(uid), attachments=[])

    @discord.ui.button(label="Entrar nas Ferramentas", style=discord.ButtonStyle.primary, row=2)
    async def open_tools(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid   = interaction.user.id
        saved = load_token(uid)
        if not saved:
            return await interaction.response.send_message(
                "Adicione uma conta primeiro.", ephemeral=True)
        s = sessions.setdefault(uid, {})
        s.update({"token": saved["token"], "uid": uid, "name": saved["name"]})
        # atualiza cache de emojis do servidor
        if interaction.guild:
            await _refresh_emoji_cache(interaction.guild)
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


class AddAccountModal(discord.ui.Modal, title="Adicionar Conta"):
    token = discord.ui.TextInput(
        label="Token da conta Discord",
        placeholder="Cole aqui seu token...",
        max_length=200,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        tk = self.token.value.strip().strip('"')
        try:
            async with Api(tk) as api:
                me = await api.call("GET", "/users/@me")
        except Exception:
            return await interaction.followup.send(
                "Token invalido.\n\n"
                "Verifique se copiou o token corretamente:\n"
                "• Abra o Discord no navegador (discord.com)\n"
                "• Pressione F12 -> aba Network\n"
                "• Procure por Authorization em qualquer requisicao\n"
                "• Cole o valor sem espacos ou quebras de linha",
                ephemeral=True,
            )
        uid  = interaction.user.id
        name = me.get("global_name") or me.get("username", "?")
        save_token(uid, tk, name)
        s = sessions.setdefault(uid, {})
        s.update({"token": tk, "uid": uid, "name": name})
        await interaction.followup.send(f"Conta **{name}** conectada!", ephemeral=True)


# ══════════════════════════════════════════════════════════════════════════════
# Hub central
# ══════════════════════════════════════════════════════════════════════════════

def hub_embed(interaction: discord.Interaction) -> discord.Embed:
    uid  = interaction.user.id
    s    = sessions.get(uid) or {}
    name = s.get("name", "?")
    g    = interaction.guild
    prem = is_premium(interaction.user)

    # emojis do servidor — sem fallback unicode
    ic_clone    = ge(g, "cloner",   "")
    ic_emoji    = ge(g, "emojis",   "")
    ic_hype     = ge(g, "hypesquad","")
    ic_quest    = ge(g, "quest",    "")
    ic_playtime = ge(g, "playtime", "")
    ic_activity = ge(g, "activity", "")
    ic_premium  = ge(g, "premium",  "")
    ic_crown    = ge(g, "crown",    "")

    prem_line = (
        f"{ic_crown} **Premium  —  Ativo**  |  Funcoes exclusivas liberadas."
        if prem else
        f"{ic_premium} **Premium**  |  Desbloqueie funcoes avancadas."
    )

    desc = (
        f"Conectado como **{name}**\n"
        f"Selecione uma ferramenta no menu abaixo.\n\n"
        f"{ic_clone} **Cloner de Servidor**  —  Clone canais, cargos e visual\n"
        f"{ic_emoji} **Cloner de Emojis**  —  Transfira emojis entre servidores\n"
        f"{ic_hype} **HypeSquad**  —  Troque sua casa HypeSquad\n"
        f"{ic_quest} **Auto Quest**  —  Complete quests automaticamente\n"
        f"{ic_playtime} **Playtime Spoofer**  —  Registre horas de jogo\n"
        f"{ic_activity} **Activity Spoofer**  —  Alterne status de atividade\n"
        f"{prem_line}"
    )
    return _embed("Ghovy Tools  —  Ferramentas", desc)


class HubView(discord.ui.View):
    def __init__(self, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._uid  = interaction.user.id
        self._prem = is_premium(interaction.user)

    @discord.ui.select(
        placeholder="Selecione uma ferramenta...",
        options=[
            discord.SelectOption(label="Cloner de Servidor",  value="cloner",
                                 description="Clone canais, cargos e visual de servidores"),
            discord.SelectOption(label="Cloner de Emojis",    value="emojis",
                                 description="Transfira emojis entre servidores"),
            discord.SelectOption(label="HypeSquad",           value="hype",
                                 description="Troque sua casa HypeSquad"),
            discord.SelectOption(label="Auto Quest",          value="quest",
                                 description="Complete quests automaticamente"),
            discord.SelectOption(label="Playtime Spoofer",    value="playtime",
                                 description="Registre horas de jogo no perfil"),
            discord.SelectOption(label="Activity Spoofer",    value="activity",
                                 description="Alterne o status de atividade"),
            discord.SelectOption(label="Premium",             value="premium",
                                 description="Desbloqueie funcoes avancadas"),
        ],
        row=0,
    )
    async def tool_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val  = select.values[0]
        prem = is_premium(interaction.user)
        if val == "premium" and prem:
            return await interaction.response.send_message(
                "Voce ja e Premium! Aproveite as funcoes exclusivas.", ephemeral=True)
        await open_subpanel(interaction, val)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        await interaction.response.edit_message(
            embed=account_embed(uid), view=AccountView(uid), attachments=[])


async def open_subpanel(interaction: discord.Interaction, kind: str):
    uid = interaction.user.id
    s   = sessions.get(uid)
    if not s:
        return await interaction.response.send_message(
            "Sessao expirada. Clique em Ferramentas de novo.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)

    quest_error: str = ""
    if kind == "quest":
        try:
            ql = await list_quests(s["token"])
            quest_lists[uid] = ql
        except Exception as eq:
            quest_lists.setdefault(uid, [])
            quest_error = str(eq)

    try:
        embed, view, files = await build_subpanel(kind, s, interaction, quest_error)
    except RuntimeError as e:
        return await interaction.followup.send(f"Erro: {e}", ephemeral=True)
    # Edita a mensagem original do hub em vez de criar uma nova
    # (edit_original_response edita a mensagem deferida da interaction)
    await interaction.edit_original_response(embed=embed, view=view, attachments=files)


async def build_subpanel(kind: str, s: dict, interaction: discord.Interaction, quest_error: str = ""):
    if kind == "cloner":
        e = clone_panel_embed(s)
        return e, PanelView(), with_banner(e)
    if kind == "emojis":
        e = emoji_panel_embed(s)
        return e, EmojiView(), with_banner(e)
    if kind == "hype":
        async with Api(s["token"]) as api:
            me = await api.call("GET", "/users/@me")
        e = hype_panel_embed(me)
        return e, HypeView(), with_banner(e)
    if kind == "quest":
        ql = quest_lists.get(s.get("uid"), [])
        e  = quest_list_embed(s, ql, interaction.guild, quest_error)
        return e, QuestView(s, ql, interaction), with_banner(e)
    if kind == "playtime":
        e = playtime_embed(s)
        return e, PlaytimeView(s), with_banner(e)
    if kind == "activity":
        e = activity_embed(s)
        return e, ActivityView(s), with_banner(e)
    if kind == "premium":
        e = premium_embed(interaction)
        return e, PremiumView(), with_banner(e)
    raise RuntimeError(f"painel desconhecido: {kind}")


# ══════════════════════════════════════════════════════════════════════════════
# Embeds dos sub-painéis
# ══════════════════════════════════════════════════════════════════════════════

def clone_panel_embed(s: dict) -> discord.Embed:
    src = f"{s['src_name']}  (`{s['src']}`)" if s.get("src") else "Nao definido"
    dst = f"{s['dst_name']}  (`{s['dst']}`)" if s.get("dst") else "Nao definido"
    desc = (
        f"Conta: **{s.get('name','?')}**\n\n"
        f"Origem:  {src}\n"
        f"Destino: {dst}\n\n"
        "O servidor de destino sera completamente apagado antes da clonagem.\n"
        "Apenas canais, cargos e configuracoes visuais sao copiados."
    )
    return _embed("Cloner de Servidor", desc)


def emoji_panel_embed(s: dict) -> discord.Embed:
    src = f"{s['src_name']}  (`{s['src']}`)" if s.get("src") else "Nao definido"
    dst = f"{s['dst_name']}  (`{s['dst']}`)" if s.get("dst") else "Nao definido"
    desc = (
        f"Conta: **{s.get('name','?')}**\n\n"
        f"Origem:  {src}\n"
        f"Destino: {dst}\n\n"
        "Todos os emojis do destino serao apagados antes de copiar.\n"
        "O limite de slots do servidor e respeitado."
    )
    return _embed("Cloner de Emojis", desc)


def hype_panel_embed(me: dict) -> discord.Embed:
    flags = me.get("public_flags", 0)
    hid   = next((h for h, (_, _, bit) in HOUSES.items() if flags & bit), None)
    hname = HOUSES[hid][0] if hid else "Nenhuma"
    color = HOUSES[hid][1] if hid else C_INVISIBLE
    desc  = (
        f"Conta: **{me.get('username','?')}**\n"
        f"Casa atual: **{hname}**\n\n"
        "Selecione uma casa abaixo para alterar seu perfil HypeSquad,\n"
        "ou remova a casa atual."
    )
    return _embed("HypeSquad", desc, color)


def quest_list_embed(s: dict, quest_list: list,
                     guild: Optional[discord.Guild] = None,
                     fetch_error: str = "") -> discord.Embed:
    uid = s.get("uid")
    q   = quests.get(uid)
    pct = int(q.progress * 100) if q else 0
    aq  = uid in auto_quest

    if q and q.active:
        tname       = _QTYPE_LABEL.get(_quest_type(q.quest), "")
        status_line = f"Em execucao  —  {q.label}  [{tname}]\nProgresso: **{pct}%**  —  {q.status}"
        color = C_GREEN
    elif q and q.error:
        status_line = f"Erro:  {q.error[:100]}"
        color = C_RED
    elif q:
        tname       = _QTYPE_LABEL.get(_quest_type(q.quest), "")
        status_line = f"Ultima:  {q.label}  [{tname}]  —  {q.status}"
        color = C_INVISIBLE
    else:
        status_line = "Nenhuma quest em andamento."
        color = C_INVISIBLE

    aq_line = "Auto Quest: **ATIVO** (modo automatico rodando)" if aq else "Auto Quest: desligado"

    lines = []
    if quest_list:
        for qd in quest_list[:8]:
            us       = qd.get("user_status") or qd.get("userStatus") or {}
            enrolled = us.get("enrolled_at") or us.get("enrolledAt")
            tag      = "Aceita" if enrolled else "Disponivel"
            tname    = _QTYPE_LABEL.get(_quest_type(qd), "")
            lines.append(f"**{_quest_label(qd)[:40]}**  [{tname}]  —  {tag}")
        quests_block = "\n".join(lines) + "\n\nSelecione uma quest abaixo para iniciar."
    elif fetch_error:
        quests_block = f"Erro ao buscar quests:\n`{fetch_error[:200]}`\nTente recarregar."
    else:
        quests_block = "Nenhuma quest disponivel no momento.\nRecarregue ou verifique o Discord."

    desc = (
        f"Conta: **{s.get('name','?')}**\n"
        f"Status: {status_line}\n"
        f"{aq_line}\n\n"
        f"**Quests disponíveis ({len(quest_list)}):**\n"
        f"{quests_block}"
    )
    return _embed("Auto Quest", desc, color)


def playtime_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp  = playtime.get(uid)
    if sp and sp.active:
        pct    = int(sp.progress * 100)
        status = f"Em execucao  —  {sp.status}\nProgresso: **{pct}%**  —  {sp.forged}/{sp.total} jogos  /  {sp.logged_hours:.0f}h registradas"
        color  = C_GREEN
    elif sp:
        status = f"Parado  —  {sp.status}"
        color  = C_INVISIBLE
    else:
        status = "Aguardando inicio."
        color  = C_INVISIBLE
    desc = (
        f"Conta: **{s.get('name','?')}**\n"
        f"Status: {status}\n\n"
        "Registra horas de jogo retroativamente via analytics do Discord."
    )
    return _embed("Playtime Spoofer", desc, color)


def activity_embed(s: dict) -> discord.Embed:
    uid = s.get("uid")
    sp  = activity.get(uid)
    if sp and sp.active:
        status = f"Em execucao  —  {sp.status}\nTrocas realizadas: **{sp.count}**"
        color  = C_GREEN
    elif sp:
        status = sp.status
        color  = C_INVISIBLE
    else:
        status = "Aguardando inicio."
        color  = C_INVISIBLE
    desc = (
        f"Conta: **{s.get('name','?')}**\n"
        f"Status: {status}\n\n"
        "Alterna o status de jogo do perfil a cada aproximadamente 1 minuto."
    )
    return _embed("Activity Spoofer", desc, color)


def premium_embed(interaction: discord.Interaction) -> discord.Embed:
    prem = is_premium(interaction.user)
    body = (
        "Voce ja possui o Premium ativo. Aproveite todas as funcoes exclusivas."
        if prem else
        "Desbloqueie o acesso completo ao Ghovy Tools e automatize tudo sem limites."
    )
    extras = (
        "\n\n**O que esta incluido:**\n"
        "Auto Quest Automatico — o bot detecta e completa quests sozinho\n"
        "Cloner Avancado — opcoes extras de clonagem\n"
        "Execucao Prioritaria — seus processos entram na frente da fila\n"
        "Suporte Direto — atendimento exclusivo com o desenvolvedor"
    )
    if not prem:
        extras += (
            "\n\n**Como adquirir:**\n"
            "Clique em Abrir Ticket abaixo.\n"
            "O desenvolvedor entrara em contato e o cargo sera entregue apos confirmacao."
        )
    return _embed("Ghovy Tools  —  Premium", body + extras, C_GOLD)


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
            return await interaction.followup.send("Sessao expirada.", ephemeral=True)
        sid = self.sid.value.strip()
        if not sid.isdigit():
            return await interaction.followup.send("ID invalido.", ephemeral=True)
        try:
            async with Api(s["token"]) as api:
                g = await api.call("GET", f"/guilds/{sid}")
        except RuntimeError as e:
            return await interaction.followup.send(f"Nao consegui acessar: {e}", ephemeral=True)
        s[self.key]           = sid
        s[self.key + "_name"] = g["name"]
        if self.kind == "emojis":
            embed = emoji_panel_embed(s)
            view  = EmojiView()
        else:
            embed = clone_panel_embed(s)
            view  = PanelView()
        files = with_banner(embed)
        await interaction.edit_original_response(embed=embed, view=view, attachments=files)


# ══════════════════════════════════════════════════════════════════════════════
# Views dos sub-painéis
# ══════════════════════════════════════════════════════════════════════════════

def _back_to_hub(view_cls):
    """Mixin: botao Voltar ao hub."""
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))
    return voltar


# ── Cloner ────────────────────────────────────────────────────────────────────

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)

    @discord.ui.button(label="Definir Origem",   style=discord.ButtonStyle.secondary, row=0)
    async def origem(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("src"))

    @discord.ui.button(label="Definir Destino",  style=discord.ButtonStyle.secondary, row=0)
    async def destino(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("dst"))

    @discord.ui.button(label="Clonar Servidor",  style=discord.ButtonStyle.danger,    row=1)
    async def clonar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s or not s.get("token"):
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        if not s.get("src") or not s.get("dst"):
            return await interaction.response.send_message("Defina origem e destino primeiro.", ephemeral=True)
        if s["src"] == s["dst"]:
            return await interaction.response.send_message("Origem e destino sao iguais.", ephemeral=True)
        if uid in running:
            return await interaction.response.send_message("Ja tem um clone em andamento.", ephemeral=True)
        running.add(uid)
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("Clonando...", ephemeral=True, wait=True)
        async def progress(text):
            try: await msg.edit(content=text)
            except discord.HTTPException: pass
        try:
            roles, chans, errors = await asyncio.wait_for(
                run_clone(s["token"], s["src"], s["dst"], progress), timeout=1800)
            text = f"Clone concluido: **{roles}** cargos  **{chans}** canais."
            if errors: text += f"\n{len(errors)} avisos:\n" + "\n".join(errors[:8])
        except asyncio.TimeoutError:
            text = "Timeout apos 30 min."
        except Exception as e:
            text = f"Erro: {e}"
        finally:
            running.discard(uid)
        await progress(text[:1900])

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── Emojis ────────────────────────────────────────────────────────────────────

class EmojiView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)

    @discord.ui.button(label="Definir Origem",  style=discord.ButtonStyle.secondary, row=0)
    async def origem(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("src", "emojis"))

    @discord.ui.button(label="Definir Destino", style=discord.ButtonStyle.secondary, row=0)
    async def destino(self, interaction: discord.Interaction, _btn):
        if interaction.user.id not in sessions:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.send_modal(IdModal("dst", "emojis"))

    @discord.ui.button(label="Copiar Emojis",   style=discord.ButtonStyle.primary,   row=1)
    async def copiar(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s or not s.get("src") or not s.get("dst"):
            return await interaction.response.send_message("Defina origem e destino primeiro.", ephemeral=True)
        if uid in running:
            return await interaction.response.send_message("Ja em andamento.", ephemeral=True)
        running.add(uid)
        await interaction.response.defer(ephemeral=True)
        msg = await interaction.followup.send("Copiando emojis...", ephemeral=True, wait=True)
        async def progress(text):
            try: await msg.edit(content=text)
            except discord.HTTPException: pass
        try:
            done, errors = await asyncio.wait_for(
                run_emojis(s["token"], s["src"], s["dst"], progress), timeout=1800)
            text = f"**{done}** emojis copiados."
            if errors: text += f"\n{len(errors)} avisos:\n" + "\n".join(errors[:8])
        except asyncio.TimeoutError:
            text = "Timeout apos 30 min."
        except Exception as e:
            text = f"Erro: {e}"
        finally:
            running.discard(uid)
        await progress(text[:1900])

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=2)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── HypeSquad ─────────────────────────────────────────────────────────────────

class HypeView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=1800)

    async def _apply(self, interaction: discord.Interaction, house):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.defer()
        try:
            async with Api(s["token"]) as api:
                if house:
                    await api.call("POST", "/hypesquad/online", json={"house_id": house})
                else:
                    await api.call("DELETE", "/hypesquad/online")
                me = await api.call("GET", "/users/@me")
        except RuntimeError as e:
            return await interaction.followup.send(f"Erro: {e}", ephemeral=True)
        embed = hype_panel_embed(me)
        files = with_banner(embed)
        await interaction.edit_original_response(embed=embed, view=HypeView(), attachments=files)

    @discord.ui.button(label="Bravery",      style=discord.ButtonStyle.primary,   row=0)
    async def bravery(self, i, _): await self._apply(i, 1)

    @discord.ui.button(label="Brilliance",   style=discord.ButtonStyle.danger,    row=0)
    async def brilliance(self, i, _): await self._apply(i, 2)

    @discord.ui.button(label="Balance",      style=discord.ButtonStyle.success,   row=0)
    async def balance(self, i, _): await self._apply(i, 3)

    @discord.ui.button(label="Remover casa", style=discord.ButtonStyle.secondary, row=1)
    async def remover(self, i, _): await self._apply(i, None)

    @discord.ui.button(label="Voltar",       style=discord.ButtonStyle.secondary, row=2)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── Quest ─────────────────────────────────────────────────────────────────────

class QuestView(discord.ui.View):
    def __init__(self, s: dict, quest_list: list, interaction: discord.Interaction):
        super().__init__(timeout=1800)
        self._s   = s
        self._ql  = quest_list
        self._prem = is_premium(interaction.user)
        self._guild = interaction.guild

        # select com todas as quests disponíveis (até 25)
        opts = []
        for i, q in enumerate(quest_list[:25]):
            tname = _QTYPE_LABEL.get(_quest_type(q), "")
            label = f"{_quest_label(q)[:40]}  [{tname}]"
            opts.append(discord.SelectOption(label=label[:100], value=str(i)))

        if opts:
            sel = discord.ui.Select(
                placeholder="Selecione uma quest para iniciar...",
                options=opts, row=0,
            )
            sel.callback = self._on_select
            self.add_item(sel)

        # botao recarregar
        btn_reload = discord.ui.Button(
            label="Recarregar", style=discord.ButtonStyle.secondary, row=1)
        btn_reload.callback = self._reload
        self.add_item(btn_reload)

        # botao parar
        btn_stop = discord.ui.Button(
            label="Parar Quest", style=discord.ButtonStyle.danger, row=1)
        btn_stop.callback = self._stop
        self.add_item(btn_stop)

        # botao auto quest — aparece sempre, trava pra nao-premium
        aq_label = "Auto Quest: DESLIGAR" if s.get("uid") in auto_quest else "Auto Quest: LIGAR  [Premium]"
        btn_aq = discord.ui.Button(
            label=aq_label, style=discord.ButtonStyle.success, row=2)
        btn_aq.callback = self._toggle_auto
        self.add_item(btn_aq)

        # botao voltar
        btn_back = discord.ui.Button(
            label="Voltar", style=discord.ButtonStyle.secondary, row=3)
        btn_back.callback = self._voltar
        self.add_item(btn_back)

    async def _on_select(self, interaction: discord.Interaction):
        idx = int(interaction.data["values"][0])
        q   = self._ql[idx]
        uid = interaction.user.id
        s   = self._s
        cur = quests.get(uid)
        if cur and cur.active:
            return await interaction.response.send_message(
                f"Ja rodando: **{cur.label}** — pare antes.", ephemeral=True)
        await interaction.response.defer()
        session = QuestSession(s["token"], q)
        quests[uid] = session
        session.start()

        # aguarda ate 10s para capturar erro inicial
        for _ in range(10):
            await asyncio.sleep(1)
            if session.error or not session.active:
                break

        if session.error:
            return await interaction.followup.send(
                f"Erro na quest **{session.label}**:\n`{session.error}`", ephemeral=True)

        ql    = self._ql
        embed = quest_list_embed(s, ql, self._guild)
        files = with_banner(embed)
        await interaction.edit_original_response(
            embed=embed, view=QuestView(s, ql, interaction), attachments=files)

        # updater de progresso a cada 15s
        async def _updater():
            try:
                while session.active:
                    await asyncio.sleep(15)
                    if not session.active: break
                    try:
                        ql2  = quest_lists.get(uid, [])
                        emb2 = quest_list_embed(s, ql2, self._guild)
                        await interaction.edit_original_response(
                            embed=emb2,
                            view=QuestView(s, ql2, interaction),
                            attachments=with_banner(emb2))
                    except Exception:
                        break
                await asyncio.sleep(1)
                try:
                    ql3  = quest_lists.get(uid, [])
                    emb3 = quest_list_embed(s, ql3, self._guild)
                    await interaction.edit_original_response(
                        embed=emb3,
                        view=QuestView(s, ql3, interaction),
                        attachments=with_banner(emb3))
                except Exception:
                    pass
            except asyncio.CancelledError:
                pass
        asyncio.create_task(_updater(), name=f"quest-upd-{uid}")

    async def _reload(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = self._s
        if not sessions.get(uid):
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        await interaction.response.defer()
        fetch_error = ""
        try:
            ql = await list_quests(s["token"])
            quest_lists[uid] = ql
            self._ql = ql
        except Exception as e:
            fetch_error = str(e)
        embed = quest_list_embed(s, self._ql, self._guild, fetch_error)
        files = with_banner(embed)
        await interaction.edit_original_response(
            embed=embed, view=QuestView(s, self._ql, interaction), attachments=files)

    async def _stop(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = self._s
        await interaction.response.defer()
        q = quests.get(uid)
        if q: q.stop()
        ql    = self._ql
        embed = quest_list_embed(s, ql, self._guild)
        files = with_banner(embed)
        await interaction.edit_original_response(
            embed=embed, view=QuestView(s, ql, interaction), attachments=files)

    async def _toggle_auto(self, interaction: discord.Interaction):
        uid = interaction.user.id
        s   = self._s
        if not self._prem:
            return await interaction.response.send_message(
                "Funcao exclusiva Premium.\nClique em Premium no hub para assinar.",
                ephemeral=True)
        if uid in auto_quest:
            task = auto_quest.pop(uid)
            task.cancel()
            q = quests.get(uid)
            if q: q.stop()
            await interaction.response.send_message(
                "Auto Quest desativado.", ephemeral=True)
        else:
            task = asyncio.create_task(
                _auto_quest_loop(uid, s["token"]), name=f"aq-{uid}")
            auto_quest[uid] = task
            await interaction.response.send_message(
                "Auto Quest ativado! O bot completara quests automaticamente.", ephemeral=True)
        # reload embed pra atualizar label do botao
        await asyncio.sleep(0.3)
        try:
            ql    = self._ql
            embed = quest_list_embed(s, ql, self._guild)
            files = with_banner(embed)
            # nao pode editar a mesma interaction duas vezes; usa followup
            await interaction.followup.send(
                embed=embed, view=QuestView(s, ql, interaction),
                files=files, ephemeral=True)
        except Exception:
            pass

    async def _voltar(self, interaction: discord.Interaction):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── Playtime ─────────────────────────────────────────────────────────────────

class PlaytimeView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s

    async def _reload(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        embed = playtime_embed(s)
        files = with_banner(embed)
        await interaction.edit_original_response(embed=embed, view=PlaytimeView(s), attachments=files)

    @discord.ui.button(label="Iniciar  —  2.000h / 100 jogos",
                       style=discord.ButtonStyle.success, row=0)
    async def start_sm(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        if (sp := playtime.get(uid)) and sp.active:
            return await interaction.response.send_message("Ja esta rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = PlaytimeSpoofer(s["token"], total_hours=2000, titles=100)
        playtime[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Iniciar  —  5.000h / 200 jogos",
                       style=discord.ButtonStyle.primary, row=0)
    async def start_lg(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        if (sp := playtime.get(uid)) and sp.active:
            return await interaction.response.send_message("Ja esta rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = PlaytimeSpoofer(s["token"], total_hours=5000, titles=200)
        playtime[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Parar",     style=discord.ButtonStyle.danger,     row=1)
    async def stop(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        if sp := playtime.pop(interaction.user.id, None):
            sp.stop()
        await self._reload(interaction)

    @discord.ui.button(label="Atualizar", style=discord.ButtonStyle.secondary,  row=1)
    async def refresh(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        await self._reload(interaction)

    @discord.ui.button(label="Voltar",    style=discord.ButtonStyle.secondary,  row=2)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── Activity ─────────────────────────────────────────────────────────────────

class ActivityView(discord.ui.View):
    def __init__(self, s: dict):
        super().__init__(timeout=1800)
        self._s = s

    async def _reload(self, interaction: discord.Interaction):
        s = sessions.get(interaction.user.id)
        if not s:
            return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        embed = activity_embed(s)
        files = with_banner(embed)
        await interaction.edit_original_response(embed=embed, view=ActivityView(s), attachments=files)

    @discord.ui.button(label="Iniciar  —  troca a cada 1 min",
                       style=discord.ButtonStyle.success, row=0)
    async def start(self, interaction: discord.Interaction, _btn):
        uid = interaction.user.id
        s   = sessions.get(uid)
        if not s: return await interaction.response.send_message("Sessao expirada.", ephemeral=True)
        if (sp := activity.get(uid)) and sp.active:
            return await interaction.response.send_message("Ja esta rodando.", ephemeral=True)
        await interaction.response.defer()
        sp = ActivitySpoofer(s["token"], interval_s=61)
        activity[uid] = sp
        sp.start()
        await self._reload(interaction)

    @discord.ui.button(label="Parar",     style=discord.ButtonStyle.danger,    row=0)
    async def stop(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        if sp := activity.pop(interaction.user.id, None):
            sp.stop()
        await self._reload(interaction)

    @discord.ui.button(label="Atualizar", style=discord.ButtonStyle.secondary, row=1)
    async def refresh(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer()
        await self._reload(interaction)

    @discord.ui.button(label="Voltar",    style=discord.ButtonStyle.secondary, row=2)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ── Premium ───────────────────────────────────────────────────────────────────

class PremiumView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    @discord.ui.button(label="Abrir Ticket de Compra", style=discord.ButtonStyle.success, row=0)
    async def open_ticket(self, interaction: discord.Interaction, _btn):
        await interaction.response.defer(ephemeral=True)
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
                    f"Ola {user.mention}!\n\n"
                    f"Voce abriu um ticket para comprar o Premium do Ghovy Tools.\n"
                    f"O dono entrara em contato em breve.\n\n"
                    f"Vantagens do Premium:\n"
                    f"Auto Quest Automatico\n"
                    f"Cloner Avancado\n"
                    f"Execucao prioritaria\n"
                    f"Suporte exclusivo"
                )
                return await interaction.followup.send(
                    f"Ticket criado! Acesse: {thread.mention}", ephemeral=True)
            except Exception:
                pass
        # fallback: DM dono
        try:
            app   = await bot.application_info()
            owner = app.owner
            await owner.send(
                f"Novo interesse em Premium!\n"
                f"Usuario: {user} (`{user.id}`)\n"
                f"Servidor: {interaction.guild} (`{interaction.guild_id}`)"
            )
            await interaction.followup.send(
                "Sua solicitacao foi enviada! O dono entrara em contato.", ephemeral=True)
        except Exception:
            await interaction.followup.send(
                "Configure o canal com /config_premium ou entre em contato com o dono.",
                ephemeral=True)

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, _btn):
        h = hub_embed(interaction)
        await interaction.response.edit_message(
            embed=h, view=HubView(interaction), attachments=with_banner(h))


# ══════════════════════════════════════════════════════════════════════════════
# Auto Quest loop
# ══════════════════════════════════════════════════════════════════════════════

async def _auto_quest_loop(uid: int, token: str):
    while True:
        try:
            ql = await list_quests(token)
            quest_lists[uid] = ql
            for q in ql:
                us = q.get("user_status") or q.get("userStatus") or {}
                if us.get("completed_at") or us.get("completedAt"):
                    continue
                cur = quests.get(uid)
                if cur and cur.active:
                    await asyncio.sleep(10)
                    continue
                s = sessions.get(uid)
                if not s:
                    return
                session = QuestSession(token, q)
                quests[uid] = session
                session.start()
                while session.active:
                    await asyncio.sleep(5)
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(60)


# ══════════════════════════════════════════════════════════════════════════════
# Bot + Comandos
# ══════════════════════════════════════════════════════════════════════════════

class GhovyBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()

    async def on_ready(self):
        print(f"Online como {self.user} ({self.user.id})", flush=True)
        await self.change_presence(activity=discord.Game(name="Ghovy Tools"))


bot = GhovyBot()


@bot.tree.command(name="ferramentas", description="Abre o painel de ferramentas Ghovy")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def ferramentas(interaction: discord.Interaction):
    if interaction.guild:
        await _refresh_emoji_cache(interaction.guild)
    uid   = interaction.user.id
    embed = account_embed(uid)
    files = with_banner(embed)
    await interaction.response.send_message(
        embed=embed, view=AccountView(uid), files=files, ephemeral=True)


@bot.tree.command(name="painel", description="Publica o painel publico do bot neste canal")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def painel(interaction: discord.Interaction):
    """
    Envia o painel como mensagem do proprio bot (nao como reply da interaction),
    para nao aparecer 'portuga usou painel'.
    """
    desc = (
        "Personalize seu perfil, organize servidores "
        "e explore atividades em um so lugar.\n\n"
        "**Como comecar:**\n"
        "1. Clique em **Ferramentas** abaixo\n"
        "2. Adicione sua conta Discord\n"
        "3. Escolha a ferramenta que quer usar"
    )
    embed = discord.Embed(description=desc, color=C_INVISIBLE)
    embed.set_author(name="Ghovy Tools", icon_url=_avatar_url())
    embed.set_footer(text="Ghovy Tools")
    files = with_banner(embed)

    view = discord.ui.View(timeout=None)
    btn  = discord.ui.Button(
        label="Ferramentas",
        style=discord.ButtonStyle.primary,
        custom_id="ghovy:open_tools",
    )
    async def _open(inter: discord.Interaction):
        if inter.guild:
            await _refresh_emoji_cache(inter.guild)
        uid  = inter.user.id
        emb  = account_embed(uid)
        fils = with_banner(emb)
        await inter.response.send_message(embed=emb, view=AccountView(uid), files=fils, ephemeral=True)
    btn.callback = _open
    view.add_item(btn)

    # ACK a interaction de forma silenciosa (efemera vazia) e manda como bot
    await interaction.response.defer(ephemeral=True)
    await interaction.channel.send(embed=embed, view=view, files=files)
    await interaction.followup.send("Painel publicado.", ephemeral=True)


@bot.tree.command(name="banner", description="Define ou remove o banner dos paineis")
@app_commands.describe(imagem="Imagem do banner (vazio para remover)")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def banner_cmd(interaction: discord.Interaction,
                     imagem: Optional[discord.Attachment] = None):
    if imagem is None:
        try: os.remove(BANNER_PATH)
        except OSError: pass
        return await interaction.response.send_message("Banner removido.", ephemeral=True)
    if not (imagem.content_type or "").startswith("image/"):
        return await interaction.response.send_message("Envie uma imagem.", ephemeral=True)
    if imagem.size > 8 * 1024 * 1024:
        return await interaction.response.send_message("Imagem grande demais (max 8 MB).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    with open(BANNER_PATH, "wb") as f:
        f.write(await imagem.read())
    await interaction.followup.send("Banner salvo! Use /painel para publicar.", ephemeral=True)


@bot.tree.command(name="config_premium",
                  description="Configura canal de ticket Premium e cargo VIP")
@app_commands.describe(canal="Canal onde os tickets serao criados",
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
        f"Configurado!\nCanal de ticket: {canal.mention}\nCargo VIP: {cargo.mention}",
        ephemeral=True,
    )


@bot.tree.command(name="debug_quests", description="[DEBUG] Diagnostico completo de quests")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def debug_quests(interaction: discord.Interaction):
    s = sessions.get(interaction.user.id)
    if not s or not s.get("token"):
        return await interaction.response.send_message(
            "Nenhum token configurado. Abra /ferramentas primeiro.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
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
    for q in all_q:
        cfg  = q.get("config") or {}
        us   = q.get("user_status") or q.get("userStatus") or {}
        name = (cfg.get("messages") or {}).get("quest_name") or q.get("id")
        exp  = cfg.get("expires_at") or "sem data"
        comp = us.get("completed_at") or ""
        enr  = us.get("enrolled_at") or ""
        tc   = _task_config(q)
        tasks = list((tc.get("tasks") or {}).keys())
        avail = _is_available(q)
        msgs.append(
            f"\n**{name}**\n"
            f"> expires: `{exp}`  completed: `{comp or 'nao'}`  enrolled: `{enr or 'nao'}`\n"
            f"> tasks: `{tasks}`  disponivel: `{avail}`\n"
            f"> userStatus: `{json.dumps(us)[:150]}`"
        )
    out    = "\n".join(msgs)
    chunks = [out[i:i+1900] for i in range(0, len(out), 1900)]
    for chunk in chunks[:4]:
        await interaction.followup.send(chunk, ephemeral=True)


if __name__ == "__main__":
    bot.run(BOT_TOKEN)
