"""WebSocket consumer for real-time 'Don't Say the Same Thing as Me' gameplay."""

import asyncio
import time
import weakref
from typing import Optional

from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .game_state import (
    active_players,
    add_player,
    adjudicate_oral_round,
    advance_next_round,
    ai_arbitrate_answer,
    ai_check_duplicates,
    ai_check_oral_answers,
    ai_clarify_ruling,
    ai_rejudge_round,
    append_event,
    change_player_color,
    end_game,
    evaluate_and_reveal_round,
    expire_round_if_timed_out,
    get_game,
    get_round_deadline,
    get_sanitized_player_view,
    is_player_admin,
    kick_player,
    reroll_prompt,
    reset_game,
    save_game,
    start_game,
    submit_answer,
    submit_the_me_answer,
    toggle_answer_clash,
    toggle_answer_obscure,
    toggle_answer_validity,
    toggle_spectator,
    transfer_host,
    update_settings,
)

_LOOP_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()
_LOOP_TIMEOUT_TASKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Task]] = (
    weakref.WeakKeyDictionary()
)


def _get_room_lock(code: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    room_map = _LOOP_LOCKS.setdefault(loop, {})
    lock = room_map.get(code)
    if lock is None:
        lock = asyncio.Lock()
        room_map[code] = lock
    return lock


def _cancel_room_timeout(code: str) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    tasks = _LOOP_TIMEOUT_TASKS.get(loop)
    if not tasks:
        return
    task = tasks.pop(code, None)
    if task and not task.done():
        task.cancel()


def _schedule_round_timeout(channel_layer, group_name: str, code: str, round_num: int, deadline: float) -> None:
    _cancel_room_timeout(code)
    loop = asyncio.get_running_loop()
    tasks = _LOOP_TIMEOUT_TASKS.setdefault(loop, {})

    async def _wait_and_expire():
        try:
            delay = max(0.0, (deadline - time.time()) + 0.35)
            await asyncio.sleep(delay)
            async with _get_room_lock(code):
                latest = get_game(code)
                cur_deadline = get_round_deadline(latest)
                if (
                    not latest
                    or latest.get("phase") != "answering"
                    or latest.get("round_num") != round_num
                    or cur_deadline is None
                    or time.time() < cur_deadline - 0.2
                ):
                    return
                if latest.get("settings", {}).get("ai_validation", True):
                    await channel_layer.group_send(
                        group_name,
                        {
                            "type": "game.event",
                            "event_type": "ai_thinking",
                            "message": "⏰ Time's up! AI Judge is reviewing answers...",
                            "server_time": time.time(),
                        },
                    )
                ok = await asyncio.to_thread(expire_round_if_timed_out, latest, round_num)
                if ok:
                    await channel_layer.group_send(group_name, {"type": "dontsay.state.sync"})
                else:
                    await channel_layer.group_send(
                        group_name,
                        {
                            "type": "game.event",
                            "event_type": "ai_thinking_done",
                            "server_time": time.time(),
                        },
                    )
        except asyncio.CancelledError:
            return

    tasks[code] = asyncio.create_task(_wait_and_expire())


class DontSayConsumer(AsyncJsonWebsocketConsumer):
    """Real-time zero-spoiler anti-hivemind consumer for 'Don't Say the Same Thing as Me'."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.code: str = ""
        self.group_name: str = ""
        self.player_id: Optional[str] = None
        self.player_token: Optional[str] = None
        self.player_name: Optional[str] = None

    async def connect(self):
        self.code = self.scope["url_route"]["kwargs"]["code"].upper()
        self.group_name = f"dontsay_{self.code}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        state = get_game(self.code)
        player = state.get("players", {}).get(self.player_id) if self.player_id else None
        if player:
            player["connected"] = False
            if player.get("channel_name") == self.channel_name:
                player["channel_name"] = None
            save_game(self.code, state)
            if not any(p.get("connected") for p in state.get("players", {}).values()):
                _cancel_room_timeout(self.code)
            await self.broadcast_sync()
        else:
            _cancel_room_timeout(self.code)
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    def _sync_timeout_for_state(self, state: dict) -> None:
        deadline = get_round_deadline(state)
        if state.get("phase") == "answering" and deadline is not None:
            _schedule_round_timeout(
                self.channel_layer,
                self.group_name,
                self.code,
                int(state.get("round_num", 0)),
                deadline,
            )
        else:
            _cancel_room_timeout(self.code)

    def _is_admin(self, state: dict) -> bool:
        if not self.player_id:
            return False
        player = state.get("players", {}).get(self.player_id)
        return is_player_admin(state, player)

    async def broadcast_sync(self):
        await self.channel_layer.group_send(self.group_name, {"type": "dontsay.state.sync"})

    async def send_state_to_self(self, state: Optional[dict] = None):
        if state is None:
            state = get_game(self.code)
        await self.send_json(get_sanitized_player_view(state, self.player_token or self.player_id))

    async def send_error(self, msg: str):
        await self.send_json({"type": "error", "msg": msg, "server_time": time.time()})

    async def send_ai_thinking(self, message: str):
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "game.event",
                "event_type": "ai_thinking",
                "message": message,
                "server_time": time.time(),
            },
        )

    async def send_ai_thinking_done(self):
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "game.event",
                "event_type": "ai_thinking_done",
                "server_time": time.time(),
            },
        )

    async def dontsay_state_sync(self, event):
        state = get_game(self.code)
        if not state:
            return
        if self.player_id and self.player_id in state.get("players", {}):
            self.player_name = state["players"][self.player_id].get("name", self.player_name)
        await self.send_state_to_self(state)

    async def game_event(self, event):
        await self.send_json(event)

    async def receive_json(self, content):
        action = content.get("action")
        state = get_game(self.code)

        if action == "join":
            await self._handle_join(state, content)
            return

        if not self.player_id or self.player_id not in state.get("players", {}):
            await self.send_error("You must join the room before performing actions.")
            return

        if action == "chat":
            await self._handle_chat(state, content)
        elif action == "change_color":
            target_pid = content.get("player_id") or self.player_id
            new_color = str(content.get("color") or "").strip()
            ok = change_player_color(
                state,
                target_player_id=target_pid,
                new_color=new_color,
                requested_by_admin=self._is_admin(state),
                requester_player_id=self.player_id or "",
            )
            if ok:
                await self.broadcast_sync()
        elif action == "update_settings":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can change room settings.")
            update_settings(state, content.get("settings") or content)
            await self.broadcast_sync()
        elif action == "toggle_spectator":
            target_id = content.get("player_id") or self.player_id
            if target_id != self.player_id and not self._is_admin(state):
                return await self.send_error("Only the Host can toggle other players' spectator mode.")
            toggle_spectator(state, target_id)
            await self.broadcast_sync()
        elif action == "kick_player":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can kick players.")
            target_id = str(content.get("player_id", ""))
            if target_id == self.player_id:
                return await self.send_error("Host cannot kick themselves.")
            kick_player(state, target_id, by_name=self.player_name or "Host")
            await self.broadcast_sync()
        elif action == "transfer_host":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can transfer room ownership.")
            target_id = content.get("target_id") or content.get("player_id")
            if target_id and transfer_host(state, target_id):
                await self.broadcast_sync()
        elif action == "start_game":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can start the game.")
                settings = state.get("settings", {})
                if settings.get("ai_prompts") or str(settings.get("custom_theme") or "").strip():
                    await self.send_ai_thinking("✨ Generating AI prompt...")
                await asyncio.to_thread(start_game, state)
                self._sync_timeout_for_state(state)
                await self.broadcast_sync()
        elif action == "submit_the_me_answer":
            answer = str(content.get("answer", ""))
            if submit_the_me_answer(state, self.player_id, answer):
                self._sync_timeout_for_state(state)
                await self.broadcast_sync()
        elif action == "submit_answer":
            answer = str(content.get("answer", ""))
            client_game_time = content.get("client_game_time")
            round_num = content.get("round_num")
            seq = content.get("seq")
            try:
                client_gt = float(client_game_time) if client_game_time is not None else None
            except (TypeError, ValueError):
                client_gt = None
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                settings = state.get("settings", {})
                game_mode = settings.get("game_mode", "classic")
                the_me_id = state.get("the_me_player_id")
                player = state.get("players", {}).get(self.player_id)
                will_eval = False
                if (
                    state.get("phase") == "answering"
                    and player
                    and not player.get("is_spectator")
                    and not player.get("eliminated")
                    and not (game_mode == "the_me" and self.player_id == the_me_id)
                    and settings.get("ai_validation", True)
                ):
                    if game_mode == "the_me":
                        actives = [
                            p["id"] for p in active_players(state) if p.get("connected") and p["id"] != the_me_id
                        ]
                    else:
                        actives = [p["id"] for p in active_players(state) if p.get("connected")]
                    submitted = set(state.get("round_answers", {}).keys()) | {self.player_id}
                    will_eval = bool(actives and all(pid in submitted for pid in actives))
                if will_eval:
                    await self.send_ai_thinking("🤖 AI Judge is reviewing answers...")
                ok = await asyncio.to_thread(submit_answer, state, self.player_id, answer, client_gt, round_num)
                if state.get("phase") != "answering":
                    _cancel_room_timeout(self.code)
                saved_ans = (state.get("round_answers", {}).get(self.player_id) or {}).get("raw", "")
                await self.send_json(
                    {
                        "type": "answer_ack",
                        "ok": bool(ok),
                        "seq": seq,
                        "answer": saved_ans,
                        "round_num": state.get("round_num"),
                        "answer_phase": state.get("phase"),
                        "server_time": time.time(),
                        "msg": "" if ok else "Time's up or round already closed.",
                    }
                )
                if ok:
                    await self.broadcast_sync()
                else:
                    if will_eval:
                        await self.send_ai_thinking_done()
                    deadline = get_round_deadline(state)
                    if state.get("phase") == "answering" and deadline is not None and time.time() >= deadline - 0.2:
                        _cancel_room_timeout(self.code)
                        if settings.get("ai_validation", True):
                            await self.send_ai_thinking("⏰ Time's up! AI Judge is reviewing answers...")
                        if await asyncio.to_thread(expire_round_if_timed_out, state, round_num):
                            await self.broadcast_sync()
        elif action == "round_timeout":
            round_num = content.get("round_num")
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                deadline = get_round_deadline(state)
                if state.get("phase") == "answering" and deadline is not None and time.time() >= deadline - 0.2:
                    _cancel_room_timeout(self.code)
                    if state.get("settings", {}).get("ai_validation", True):
                        await self.send_ai_thinking("⏰ Time's up! AI Judge is reviewing answers...")
                    ok = await asyncio.to_thread(expire_round_if_timed_out, state, round_num)
                    if ok:
                        await self.broadcast_sync()
                    else:
                        await self.send_ai_thinking_done()
        elif action == "adjudicate_oral_round":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can adjudicate oral rounds.")
            verdicts = content.get("verdicts", {})
            adjudicate_oral_round(state, verdicts)
            await self.broadcast_sync()
        elif action == "ai_check_oral":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can request AI oral checking.")
                await self.send_ai_thinking("🤖 AI Judge is checking spoken answers...")
                res = await asyncio.to_thread(ai_check_oral_answers, state, content.get("answers") or {})
                await self.send_ai_thinking_done()
                await self.send_json(
                    {
                        "type": "oral_ai_suggestions",
                        "verdicts": res.get("verdicts", {}),
                        "commentary": res.get("commentary", ""),
                        "ai_used": bool(res.get("ai_used", False)),
                    }
                )
        elif action == "oral_countdown":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can trigger countdown.")
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.event",
                    "event_type": "oral_countdown",
                    "duration": int(content.get("duration", 3)),
                    "server_time": time.time(),
                },
            )
        elif action == "reveal_round":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can trigger early reveal.")
                _cancel_room_timeout(self.code)
                if state.get("phase") == "answering" and state.get("settings", {}).get("ai_validation", True):
                    await self.send_ai_thinking("🤖 AI Judge is reviewing answers...")
                await asyncio.to_thread(evaluate_and_reveal_round, state)
                await self.broadcast_sync()
        elif action == "toggle_validity":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can arbitrate answer validity.")
            target_pid = str(content.get("player_id", ""))
            is_valid = bool(content.get("is_valid", True))
            toggle_answer_validity(state, target_pid, is_valid)
            await self.broadcast_sync()
        elif action == "toggle_clash":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can arbitrate answer collisions.")
            target_pid = str(content.get("player_id", ""))
            toggle_answer_clash(state, target_pid)
            await self.broadcast_sync()
        elif action == "toggle_obscure":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can award or cancel uniqueness bonus points.")
            target_pid = str(content.get("player_id", ""))
            if toggle_answer_obscure(state, target_pid):
                await self.broadcast_sync()
        elif action == "ai_arbitrate":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can request AI arbitration.")
                target_pid = str(content.get("player_id", ""))
                if not target_pid:
                    return
                await self.send_ai_thinking("🤖 AI Judge is checking answer...")
                ok = await asyncio.to_thread(ai_arbitrate_answer, state, target_pid)
                if ok:
                    await self.broadcast_sync()
                else:
                    await self.send_ai_thinking_done()
        elif action == "ai_rejudge_round":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can request AI re-judging.")
                await self.send_ai_thinking("🤖 AI Judge is re-evaluating the full round...")
                ok = await asyncio.to_thread(ai_rejudge_round, state)
                if not ok:
                    await self.send_error("AI Judge is currently unavailable. Please try again or arbitrate manually.")
                await self.broadcast_sync()
        elif action == "ai_check_duplicates":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can run AI Duplicate Check.")
                apply_merges = bool(content.get("apply_merges", True))
                host_note = str(content.get("host_note") or "")
                await self.send_ai_thinking("🧠 AI is scanning all answers for conceptual & multilingual duplicates...")
                ok, msg = await asyncio.to_thread(ai_check_duplicates, state, apply_merges, host_note)
                if ok:
                    await self.broadcast_sync()
                else:
                    await self.send_ai_thinking_done()
                    await self.send_error(msg)
        elif action == "ai_clarify":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can ask AI for clarification.")
                target_pid = content.get("player_id") or None
                question = str(content.get("question") or "")
                await self.send_ai_thinking("🔍 AI Judge is preparing a detailed clarification...")
                ok, msg = await asyncio.to_thread(ai_clarify_ruling, state, target_pid, question)
                if ok:
                    await self.broadcast_sync()
                else:
                    await self.send_ai_thinking_done()
                    await self.send_error(msg)
        elif action == "reroll_prompt":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can draw a new prompt.")
                prefer_ai = bool(content.get("prefer_ai", True))
                await self.send_ai_thinking("🎲 Generating a fresh prompt...")
                ok = await asyncio.to_thread(reroll_prompt, state, prefer_ai)
                if ok:
                    self._sync_timeout_for_state(state)
                    await self.broadcast_sync()
                else:
                    await self.send_ai_thinking_done()
        elif action == "next_round":
            async with _get_room_lock(self.code):
                state = get_game(self.code)
                if not self._is_admin(state):
                    return await self.send_error("Only the Host can advance to the next round.")
                from_round = content.get("from_round") or content.get("current_round")
                settings = state.get("settings", {})
                if settings.get("ai_prompts") or str(settings.get("custom_theme") or "").strip():
                    await self.send_ai_thinking("✨ Generating next AI prompt...")
                ok = await asyncio.to_thread(advance_next_round, state, from_round=from_round)
                if not ok:
                    await self.send_ai_thinking_done()
                    return  # Drop duplicate or debounced next_round requests
                self._sync_timeout_for_state(state)
                await self.broadcast_sync()
        elif action == "end_game":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can end the match.")
            _cancel_room_timeout(self.code)
            end_game(state, by_name=self.player_name or "Host")
            await self.broadcast_sync()
        elif action == "suggest_prompt":
            text = (content.get("text") or "").strip()
            domain = content.get("domain", state.get("settings", {}).get("pack", "mix"))
            sample_answers = content.get("sample_answers", [])
            from channels.db import database_sync_to_async

            from gamerooms.models import create_user_prompt_suggestion

            ok, msg, _ = await database_sync_to_async(create_user_prompt_suggestion)(
                text=text,
                domain=domain,
                game_type="dontsay",
                sample_answers=sample_answers,
                submitter_name=self.player_name or "Player",
                submitter_room=self.code,
            )
            if ok:
                await self.send_json(
                    {
                        "type": "prompt_suggestion_ack",
                        "success": True,
                        "message": (
                            "💡 Question submitted for review! It has been queued in the deck curation dashboard."
                        ),
                    }
                )
            else:
                return await self.send_error(msg)
        elif action == "reset_game":
            if not self._is_admin(state):
                return await self.send_error("Only the Host can reset the game.")
            _cancel_room_timeout(self.code)
            reset_game(state)
            await self.broadcast_sync()

    async def _handle_join(self, state: dict, content: dict):
        raw_name = (content.get("name") or "Player").strip()
        token = content.get("token")
        admin_token = content.get("admin_token")
        is_admin = bool(admin_token and admin_token == state.get("admin_token"))

        state, player, _ = add_player(
            state,
            name=raw_name,
            token=token,
            is_admin=is_admin,
            channel_name=self.channel_name,
        )
        self.player_id = player["id"]
        self.player_token = player["token"]
        self.player_name = player["name"]
        await self.send_state_to_self(state)
        await self.broadcast_sync()

    async def _handle_chat(self, state: dict, content: dict):
        msg = " ".join(str(content.get("msg") or "").strip().split())[:200]
        if not msg:
            return
        append_event(state, self.player_name or "Player", f"💬 {msg}")
        save_game(self.code, state)
        await self.broadcast_sync()
