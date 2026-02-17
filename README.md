# Maubot Bulk Invite

A [maubot](https://github.com/maubot/maubot) plugin that bulk-invites Matrix users to rooms. Supports standard Matrix invites and Synapse admin API force-joins.

## Installation

Build the plugin package and upload it to your maubot instance:

```sh
make build
```

Then upload `bulk_invite.mbp` via the maubot admin UI.

## Configuration

```yaml
mode: invite          # "invite" (standard) or "admin" (Synapse admin API force-join)
users: []             # User list (e.g., ["@alice:example.com", "@bob:example.com"])
rooms: []             # Room list (e.g., ["#general:example.com", "!abc123:example.com"])
allowed_users: []     # Who can run commands (empty = anyone)
delay: 4.0            # Seconds to wait between each invite (rate limit throttling)
```

### Modes

- **invite** — Standard Matrix invite. The bot must have permission to invite users in the target rooms.
- **admin** — Uses the Synapse admin API (`/_synapse/admin/v1/join/{room}`) to force-join users. The bot account must be a Synapse server admin.

## Commands

| Command | Description |
|---------|-------------|
| `!bulk-invite run` | Invite all configured users to all configured rooms |
| `!bulk-invite invite <room> <user1> [user2...]` | Ad-hoc invite specific users to a room |
| `!bulk-invite stop` | Stop a running bulk invite |
| `!bulk-invite status` | Show current configuration summary |

### Examples

```
!bulk-invite status
!bulk-invite invite #general:example.com @alice:example.com @bob:example.com
!bulk-invite run
!bulk-invite stop
```

## Rate Limiting

The plugin includes built-in rate limit handling:

- A configurable `delay` (default 4.0s) is applied between each invite to avoid hitting server rate limits.
- If the server returns a 429 (Too Many Requests), the plugin automatically retries up to 5 times with exponential backoff.

Increase `delay` if you still encounter rate limits, or decrease it if your server is more permissive.

## Error Handling

- Users already in a room are detected and counted as skipped.
- Errors are collected and reported at the end (up to 20 shown in chat).
- Processing continues on failure — a single failed invite won't stop the rest.
