"""2026-12-20: the Catch prize secret check tells "the website did not answer" (retry, no alarm) from "the secret is different"
(alarm, once). Before, a failure of the Netlify forwarder looked like a wrong secret. Run: python test_prize_secret_check.py"""
import asyncio
import os
import tempfile

TMP = tempfile.mkdtemp()
os.environ.update({"EVENTS_DB_PATH": os.path.join(TMP, "events.db"), "EVENTS_CHAT_ID": "-1001111", "BOT_OWNER_ID": "42",
                   "CATCH_PRIZE_SECRET": "test-secret"})
import db  # noqa: E402
db.init_db()
import events  # noqa: E402
import events_config as cfg  # noqa: E402

assert cfg.PARADOX_PRIZE_CARD_API.startswith("https://api.iwillrugu.com/"), cfg.PARADOX_PRIZE_CARD_API


def answer(status, d):
    def f(url, body=None):
        assert "prizeCheck=" in url
        return status, d
    return f


def boom(url, body=None):
    raise OSError("connection refused")


cases = [((200, {"ok": True, "configured": True, "valid": True}), "ok"),
         ((200, {"ok": True, "configured": True, "valid": False}), "mismatch"),
         ((200, {"ok": True, "configured": False, "valid": False}), "unreachable"),
         ((502, {}), "unreachable"), ((404, {"error": "x"}), "unreachable"), ((200, {}), "unreachable")]
for (st, d), want in cases:
    events._http_json = answer(st, d)
    got = events._prize_secret_check()
    assert got == want, (st, d, got)
events._http_json = boom
assert events._prize_secret_check() == "unreachable"


class Bot:
    def __init__(self): self.sent = []
    async def send_message(self, chat_id, text): self.sent.append((chat_id, text))


class JobQueue:
    def __init__(self): self.jobs = []
    def get_jobs_by_name(self, name): return [j for j in self.jobs if j[1] == name]
    def run_once(self, cb, when, name=None): self.jobs.append((when, name))


class Ctx:
    def __init__(self): self.bot, self.job_queue = Bot(), JobQueue()


async def main():
    events._register_legacy_codes = lambda: (0, None)
    # the website does not answer: no message to the Owner, ONE retry in 10 min (not one per failure)
    c = Ctx(); events._http_json = answer(502, {})
    await events.prize_secret_job(c); await events.prize_secret_job(c)
    assert c.bot.sent == [] and c.job_queue.jobs == [(600, "prize_retry")], (c.bot.sent, c.job_queue.jobs)
    # the secret is really different: one message, not repeated
    c = Ctx(); events._http_json = answer(200, {"ok": True, "configured": True, "valid": False})
    await events.prize_secret_job(c); await events.prize_secret_job(c)
    assert len(c.bot.sent) == 1 and "VPS" in c.bot.sent[0][1], c.bot.sent
    # it matches again: the alarm resets
    c = Ctx(); events._http_json = answer(200, {"ok": True, "configured": True, "valid": True})
    await events.prize_secret_job(c)
    assert db.get_config("prize_secret_alert") == "" and c.bot.sent == []
    print("test_prize_secret_check: OK")

asyncio.run(main())
