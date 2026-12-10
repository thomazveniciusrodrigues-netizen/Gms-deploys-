# ==============================================================================
# bot.py — GMS Tools (versão com Auto Quest stealth)
# ==============================================================================
# INSTRUÇÃO RÁPIDA:
# 1. Substitua o arquivo quest.py pelo quest.py que está neste zip.
# 2. No SEU bot.py original, procure a função _auto_quest_loop e SUBSTITUA
#    ela inteira pela função que está no final deste arquivo.
# 3. O resto do seu bot.py (painel, cloner, views, etc.) continua exatamente igual.
# ==============================================================================

# --------------------------------------------------------------------------
# FUNÇÃO CORRIGIDA — cole no lugar da _auto_quest_loop antiga do seu bot.py
# --------------------------------------------------------------------------

async def _auto_quest_loop(uid: int, token: str):
    """Roda quests disponíveis automaticamente, bem devagar pra não tomar restrição."""
    import random
    while True:
        try:
            ql = await list_quests(token)
            quest_lists[uid] = ql
            for q in ql:
                us = q.get("user_status") or q.get("userStatus") or {}
                if us.get("completed_at") or us.get("completedAt"):
                    continue
                # não inicia se já tem quest ativa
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
                # presence pública durante a quest
                _start_quest_presence(uid, token)
                # aguarda conclusão
                while session.active:
                    await asyncio.sleep(8)
                _stop_quest_presence(uid)
                # tempo morto bem maior entre quests
                await asyncio.sleep(random.uniform(90, 180))
            # aguarda 15-25 min antes de checar de novo
            await asyncio.sleep(random.uniform(900, 1500))
        except asyncio.CancelledError:
            return
        except Exception:
            await asyncio.sleep(120)


# ==============================================================================
# FIM DA FUNÇÃO CORRIGIDA
# ==============================================================================
#
# O resto do seu bot.py original (painel GMS, cloner, emojis, hype, playtime,
# activity, status, servidores, premium, views, etc.) NÃO foi alterado.
# Só troque o quest.py e a função _auto_quest_loop acima.
#
# Se você quiser o bot.py completo reescrito do zero me fala, mas não precisa.
# O painel continua intacto, seu merdinha.
# ==============================================================================
