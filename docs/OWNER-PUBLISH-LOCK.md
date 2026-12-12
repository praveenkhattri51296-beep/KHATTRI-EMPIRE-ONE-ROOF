# Owner publish lock

One file decides whether anything may be published: `config/owner-publish-lock.json`.
It is read only through `scripts/owner_publish_lock.py`, and the check is the
**first** statement of every publish entry point, before a file is even opened:

| lane | entry point |
| --- | --- |
| `ch1` | `scripts/ch1_youtube_publish.py::publish` |
| `ch2` | `scripts/ch2_youtube_publish.py::publish` |
| `ch3` | `scripts/ch3_youtube_publish.py::publish_video` |
| `facebook` | `scripts/facebook_graph_publish.py::publish_video` |
| `instagram` | `scripts/instagram_graph_publish.py::publish_reel` |

While the lock says `LOCKED`, all five refuse with
`owner publish lock refuses <LANE>: LOCKED_BY_OWNER`. The scheduled workflows
also read the lock before doing work (`ch1-publish-approved.yml`,
`ch1-daily-produce.yml`, `ch3-daily-produce.yml`, `instagram-daily-produce.yml`,
`facebook-daily-produce.yml`), so a locked lane reports `LOCKED` plainly instead
of half-running.

Production, rendering, review copies, Telegram previews, reports, analytics and
all read-only checks keep working. Only the publish call is refused.

## Reopening one lane

The lock never grants publishing by itself — it can only remove a refusal. A
lane is authorised only when **all** of the following hold:

1. `state` is exactly the string `"OPEN"`.
2. `lanes.<lane>.authorized` is exactly the JSON boolean `true`.
3. The file is not a symlink, is under 64 KiB, and parses as `OWNER_PUBLISH_LOCK_V1`.

Anything else fails closed (`BLOCKED_LOCK_UNREADABLE`, `BLOCKED_UNKNOWN_LANE`,
`LANE_NOT_AUTHORIZED`). There is no wildcard and no way to authorise every lane
in one edit: open one lane per reviewed change, with the owner's instruction
quoted in `lanes.<lane>.owner_instruction`.

Even with a lane open, the lane's own gates still apply — channel control gate,
owner approval, readiness gate, strict/luxury media QC, dedup, credential
checks. The lock sits in front of them; it does not replace them.

## Why it exists

On 2026-12-11 and 2026-12-12 the lanes published without the owner's GO:
Instagram Reels went out (editions 15 and 16), CH1 uploaded three videos from a
render that its own annotation described as `distinct=2` pictures over the whole
runtime, and the channel kits all declared `default_enabled: false` while doing
it. The kits were documentation, not enforcement. This lock is enforcement.

## Checking it

```bash
python3 scripts/owner_publish_lock.py ch1    # exit 0 = authorized, 1 = not
python3 -m pytest tests/test_owner_publish_lock.py -q
```
