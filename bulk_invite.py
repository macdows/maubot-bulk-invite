from __future__ import annotations

import asyncio
from urllib.parse import quote

from maubot import Plugin, MessageEvent
from maubot.handlers import command
from mautrix.util.config import BaseProxyConfig, ConfigUpdateHelper
from mautrix.types import RoomID, UserID


class Config(BaseProxyConfig):
    def do_update(self, helper: ConfigUpdateHelper) -> None:
        helper.copy("homeserver")
        helper.copy("users")
        helper.copy("rooms")
        helper.copy("allowed_users")
        helper.copy("delay")


class SynapseAdminPath:
    def __init__(self, path: str = "") -> None:
        self.path = path

    def __truediv__(self, other: str) -> SynapseAdminPath:
        return SynapseAdminPath(f"{self.path}/{quote(str(other), safe='')}")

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
        self._cancel: bool = False
        self._task: asyncio.Task | None = None

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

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
        try:
            homeserver = self.config["homeserver"]
            path = SYNAPSE_ADMIN / "join" / room
            url = f"https://{homeserver}/{path}"
            self.log.debug(f"Admin join URL: {url}")
            resp = await self.http.post(
                url,
                json={"user_id": user},
                headers={"Authorization": f"Bearer {self.client.api.token}"},
            )
            if not resp.ok:
                body = await resp.text()
                if "already in the room" in body.lower():
                    return "already_joined"
                return f"error: admin join failed ({resp.status}): {body}"
            return "ok"
        except Exception as e:
            return f"error: {e}"

    async def _bulk_invite(self, users: list[str], rooms: list[str]) -> str:
        self._cancel = False
        try:
            delay = self.config["delay"]
            ok = 0
            skipped = 0
            cancelled = False
            errors: list[str] = []
            first = True

            for room_str in rooms:
                if self._cancel:
                    cancelled = True
                    break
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
                    if self._cancel:
                        cancelled = True
                        break

            status = "**Bulk invite stopped:**" if cancelled else "**Bulk invite complete:**"
            lines = [f"{status} {ok} invited, {skipped} already joined, {len(errors)} errors"]
            if errors:
                shown = errors[:20]
                for err in shown:
                    lines.append(f"- {err}")
                if len(errors) > 20:
                    lines.append(f"- ... and {len(errors) - 20} more errors")
            return "\n".join(lines)
        finally:
            self._task = None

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

        if self._task and not self._task.done():
            await evt.reply("A bulk invite is already running. Use `!bulk-invite cancel` first.")
            return

        await evt.reply(f"Starting bulk invite: {len(users)} users x {len(rooms)} rooms...")
        self._task = asyncio.create_task(self._bulk_invite(users, rooms))
        report = await self._task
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

        if self._task and not self._task.done():
            await evt.reply("A bulk invite is already running. Use `!bulk-invite cancel` first.")
            return

        await evt.reply(f"Inviting {len(users)} user(s) to {room}...")
        self._task = asyncio.create_task(self._bulk_invite(users, [room]))
        report = await self._task
        await evt.reply(report)

    @bulk_invite.subcommand("cancel", help="Cancel a running bulk invite")
    async def cancel(self, evt: MessageEvent) -> None:
        if not self._is_allowed(evt.sender):
            await evt.reply("You are not allowed to use this command.")
            return
        if not self._task or self._task.done():
            await evt.reply("No bulk invite is currently running.")
            return
        self._cancel = True
        self.log.warning(f"Bulk invite stop requested by {evt.sender}")
        await evt.reply("Stopping bulk invite after current operation...")

    @bulk_invite.subcommand("status", help="Show current config summary")
    async def status(self, evt: MessageEvent) -> None:
        if not self._is_allowed(evt.sender):
            await evt.reply("You are not allowed to use this command.")
            return

        users = self.config["users"]
        rooms = self.config["rooms"]
        allowed = self.config["allowed_users"]

        lines = [
            f"**Users:** {len(users)} configured",
            f"**Rooms:** {len(rooms)} configured",
            f"**Allowed users:** {'anyone' if not allowed else ', '.join(allowed)}",
        ]
        await evt.reply("\n".join(lines))
