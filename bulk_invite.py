from __future__ import annotations

import asyncio

from maubot import Plugin, MessageEvent
from maubot.handlers import command
from mautrix.util.config import BaseProxyConfig, ConfigUpdateHelper
from mautrix.types import RoomID, UserID
from mautrix.errors import MatrixRequestError, MForbidden


class Config(BaseProxyConfig):
    def do_update(self, helper: ConfigUpdateHelper) -> None:
        helper.copy("mode")
        helper.copy("users")
        helper.copy("rooms")
        helper.copy("allowed_users")
        helper.copy("delay")


class SynapseAdminPath:
    def __init__(self, path: str = "") -> None:
        self.path = path

    def __truediv__(self, other: str) -> SynapseAdminPath:
        return SynapseAdminPath(f"{self.path}/{other}")

    def __repr__(self) -> str:
        return self.path

    def __str__(self) -> str:
        return self.path


SYNAPSE_ADMIN = SynapseAdminPath("_synapse/admin/v1")


class BulkInviteBot(Plugin):
    @classmethod
    def get_config_class(cls) -> type[BaseProxyConfig]:
        return Config

    async def start(self) -> None:
        self.config.load_and_update()

    def _is_allowed(self, sender: UserID) -> bool:
        allowed = self.config["allowed_users"]
        if not allowed:
            return True
        return sender in allowed

    async def _resolve_room(self, room: str) -> RoomID:
        if room.startswith("!"):
            return RoomID(room)
        resp = await self.client.resolve_room_alias(room)
        return resp.room_id

    async def _do_invite(self, user: UserID, room: RoomID) -> str:
        for attempt in range(5):
            try:
                if self.config["mode"] == "admin":
                    return await self._admin_join(user, room)
                await self.client.invite_user(room, user)
                return "ok"
            except MForbidden as e:
                if "already in the room" in str(e).lower():
                    return "already_joined"
                return f"error: {e}"
            except MatrixRequestError as e:
                msg = str(e)
                if "already in the room" in msg.lower():
                    return "already_joined"
                if e.http_status == 429:
                    retry_after = getattr(e, "retry_after_ms", None)
                    wait = (retry_after / 1000.0) if retry_after else (2 ** attempt)
                    self.log.warning(f"Rate limited inviting {user} to {room}, retrying in {wait:.1f}s")
                    await asyncio.sleep(wait)
                    continue
                return f"error: {e}"
            except Exception as e:
                return f"error: {e}"
        return f"error: rate limited after 5 retries"

    async def _admin_join(self, user: UserID, room: RoomID) -> str:
        await self.client.api.request(
            "POST",
            SYNAPSE_ADMIN / "join" / room,
            content={"user_id": user},
        )
        return "ok"

    async def _bulk_invite(self, users: list[str], rooms: list[str]) -> str:
        delay = self.config["delay"]
        ok = 0
        skipped = 0
        errors: list[str] = []
        first = True

        for room_str in rooms:
            try:
                room_id = await self._resolve_room(room_str)
            except Exception as e:
                errors.append(f"Failed to resolve {room_str}: {e}")
                continue

            for user in users:
                if not first and delay > 0:
                    await asyncio.sleep(delay)
                first = False
                result = await self._do_invite(UserID(user), room_id)
                if result == "ok":
                    ok += 1
                elif result == "already_joined":
                    skipped += 1
                else:
                    errors.append(f"{user} -> {room_str}: {result}")

        lines = [f"**Bulk invite complete:** {ok} invited, {skipped} already joined, {len(errors)} errors"]
        if errors:
            shown = errors[:20]
            for err in shown:
                lines.append(f"- {err}")
            if len(errors) > 20:
                lines.append(f"- ... and {len(errors) - 20} more errors")
        return "\n".join(lines)

    @command.new(name="bulk-invite", require_subcommand=True)
    async def bulk_invite(self, evt: MessageEvent) -> None:
        pass

    @bulk_invite.subcommand("run", help="Execute bulk invite using configured user/room lists")
    async def run(self, evt: MessageEvent) -> None:
        if not self._is_allowed(evt.sender):
            await evt.reply("You are not allowed to use this command.")
            return

        users = self.config["users"]
        rooms = self.config["rooms"]
        if not users or not rooms:
            await evt.reply("No users or rooms configured. Set them in the plugin config.")
            return

        await evt.reply(f"Starting bulk invite: {len(users)} users x {len(rooms)} rooms...")
        report = await self._bulk_invite(users, rooms)
        await evt.reply(report)

    @bulk_invite.subcommand("invite", help="Invite specific users to a room: !bulk-invite invite <room> <user1> [user2...]")
    @command.argument("tail", pass_raw=True)
    async def invite(self, evt: MessageEvent, tail: str) -> None:
        if not self._is_allowed(evt.sender):
            await evt.reply("You are not allowed to use this command.")
            return

        parts = tail.strip().split()
        if len(parts) < 2:
            await evt.reply("Usage: `!bulk-invite invite <room> <user1> [user2...]`")
            return

        room = parts[0]
        users = parts[1:]

        await evt.reply(f"Inviting {len(users)} user(s) to {room}...")
        report = await self._bulk_invite(users, [room])
        await evt.reply(report)

    @bulk_invite.subcommand("status", help="Show current config summary")
    async def status(self, evt: MessageEvent) -> None:
        if not self._is_allowed(evt.sender):
            await evt.reply("You are not allowed to use this command.")
            return

        mode = self.config["mode"]
        users = self.config["users"]
        rooms = self.config["rooms"]
        allowed = self.config["allowed_users"]

        lines = [
            f"**Mode:** {mode}",
            f"**Users:** {len(users)} configured",
            f"**Rooms:** {len(rooms)} configured",
            f"**Allowed users:** {'anyone' if not allowed else ', '.join(allowed)}",
        ]
        await evt.reply("\n".join(lines))
