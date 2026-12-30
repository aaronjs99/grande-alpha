"""What the page of the phone app draws, ready to show: the words of execution/situation.py in the words of a phone, and the day.

Nothing here asks the engine, Android or a file, so the test of the page can judge the browser demo by it.
"""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import asdict
from datetime import datetime, timedelta

from grande_alpha.execution.candidate_profile import night_works
from grande_alpha.execution.check_words import TEST_RULES, said
from grande_alpha.execution.situation import (
    CHECK_GAP,
    UNJUDGED,
    Trouble,
    can_connect,
    daylight,
    held_times,
    holdings,
    instant,
    loss_trouble,
    market,
    meters,
    money,
    night_order,
    rests,
    rule_waits,
    sentence,
    share_prices,
    shares,
    situation,
    stretch,
    stretches,
    trades_night,
)
from grande_alpha.strategy.choices import CONFIDENCE, card
from grande_alpha.strategy.mixed_portfolio import RESIDUE_USD, AllocationPolicy
from grande_alpha.strategy.registry import STRATEGIES, Rule, parse_strategy, strategy_catalog

# What the engine's texts say for a PC, and what a phone has instead of its command line, user guide and log file.
PHONE_WORDS = (
    (r"\bPC clock\b", "Phone clock"),
    (r"\bSet it now\b", "Set it in Android's settings"),
    (r"; see '[^']*' in the user guide|[.;] [Ss]ee worker\.log", ""),
    (r" in the app or `session stop`, or continue it with `session resume`", ", or resume it on Home"),
    (r"The local worker refused startup; inspect [^\"]*",
     "GRANDE's engine did not start. Try again, or restart the phone. If neither helps, GRANDE's records on this phone may be damaged"),
    (r"The local worker did not become available; inspect [^\"]*", "GRANDE's engine does not answer. Try again in a minute"),
    (r"The local worker is running; use session shutdown, then forget the sign-in",
     "GRANDE's engine has not ended yet. Try again in a moment"),
    (r" in the app, or run 'session revoke' in the command line, then approve", ", then approve"),
    (r" or run `session stop` to record a local stop fence\. After a crash, `session resume` continues a saved session", ""),
    (r" Open Receipts to inspect the last completed step\.|, or use your own price CSV on the command line", ""),
    (r"\b[Tt]he (local |background )?worker\b", "GRANDE's engine"),
    (r"\b([Tt]his|[Tt]he) computer\b", r"\1 phone"),
)


def for_phone(text: str) -> str:
    for of_the_pc, of_the_phone in PHONE_WORDS:
        text = re.sub(of_the_pc, of_the_phone, text)
    return text


def least_confidence(document: dict) -> float:
    """The least confidence of a setup, for which the sliders show their numbers."""
    with suppress(KeyError, TypeError, ValueError):  # The file may have been edited by hand. Saving refuses it.
        (policy := AllocationPolicy(**document["allocation_policy"])).validate()
        return policy.min_regime_confidence
    return CONFIDENCE


def rules(document: dict) -> list[dict]:
    """The rules as the page offers them, first the tests that only paper has, each with its few words and sliders, what past prices say about it
    and whether it can trade at night. The sliders stand and count as in this setup."""
    confidence, saved = least_confidence(document), None
    with suppress(KeyError, TypeError, ValueError):  # An outdated rule has to be chosen again.
        saved = parse_strategy(document["strategy"])

    def told(rule: Rule) -> str:
        return (f"For paper only: {rule.paper_only}." if not rule.live else
                f"{rule.evidence} Other settings have not been tested. {rule.buying}" if rule.parameters else "")

    return [{"label": TEST_RULES[0], "what": TEST_RULES[1], "few": "GRANDE's own tests", "sliders": [], "values": [], "profile": {"name": ""}},
            *(offered | card(name := offered["profile"]["name"], saved, confidence)
              | {"told": told(STRATEGIES[name]), "night": night_works([], parse_strategy(offered["profile"]))} for offered in strategy_catalog())]


def hindrances(device: dict) -> tuple[Trouble, ...]:
    """What Android must allow for a session. Without the first and the last one the engine starts none."""
    found = []
    if device.get("battery_restricted"):
        found.append(Trouble("restricted", "Battery restricted", "Android may stop GRANDE", text="Allow GRANDE to use the battery in the background."))
    elif device.get("battery_unrestricted") is False:
        found.append(Trouble("battery", "Android may stop checks", "", text="It does so while the screen is off. Then nothing is sold, not even to limit a loss."))
    if device.get("notifications_allowed") is False:
        found.append(Trouble("alarms", "Alarms are off", "", text="You would not hear that trading ended. Allow both kinds, Session and Alerts, with sound."))
    return tuple(found)


def draw(day: dict, *, running: bool) -> None:
    """Add to the day when checks ran, when nobody looked, and when something was held, in the part of the market that is drawn."""
    now, starts, ends, gap = instant(day["now"]), instant(day["starts_at"]), instant(day["ends_at"]), timedelta(seconds=CHECK_GAP)
    day["held"] = [item for item in day["held"] if item["cost"] > RESIDUE_USD]
    if day["loss"]:
        told = loss_trouble(day["loss"], now)
        day["loss"] |= {"words": told.words, "text": told.text}
    day |= {"seen": [], "gaps": [], "spans": [], "since": None}
    if starts is None:
        return
    seen = stretches(((instant(check["from"]), instant(check["to"])) for check in day["checks"]), gap)
    if seen and running and now - seen[-1][1] <= gap:
        seen[-1][1] = now
    end = min(now, ends)
    looked = any(began <= end for began, _until in seen)  # The night has checks before the day begins. If they were the last ones, all since is a gap.
    seen = [[max(began, starts), min(until, end)] for began, until in seen if began <= end and until >= starts]
    spans = held_times(day, {item["symbol"]: item["quantity"] for item in day["held"]})
    edges = [starts, *(at for span in seen for at in span), end]
    day |= {"seen": seen, "gaps": [(began, None if until == end else until) for began, until in zip(edges[::2], edges[1::2], strict=True)
                                  if until - began > gap] if looked else [],
            "spans": sorted((began, until) for began, until in ((max(began or starts, starts), min(until or end, end)) for began, until in spans) if began < until),
            "since": next((began for began, until in spans if until is None), None)}


def _spelled(trouble: Trouble) -> dict:
    """`line` is a card's sentence and may be empty, `text` goes on after `words` and has it all, `told` names it beside a worse one."""
    return {"key": trouble.key, "words": trouble.words, "told": trouble.told or trouble.words,
            "line": trouble.line and f"{trouble.line[:1].upper()}{trouble.line[1:]}.",
            "text": f"{sentence(trouble.words, trouble.line).removeprefix(trouble.words)} {trouble.text}".rstrip()}


def view(status: dict, last: dict, day: dict, device: dict, *, now: datetime, stopped: bool = False,
         seen: datetime | None = None, unchecked: float = 0, **window) -> dict:
    """The status, the day and what both mean. `last` is the engine's last answer, `seen` when it came, and `stopped` a STOP
    that no engine has confirmed; `device` is what only Android knows, and `unchecked` the seconds without a new check.
    Home on the PC is the same view; `window` is what only that window knows of its actions (`moment`, `begins`, `stop_failed`).
    A day whose records are `unread` has only its hours, and proves nothing about what is held."""
    known = None if day["unread"] else day
    android, held, live, (hours, line) = hindrances(device), holdings(status, last, known), status.get("running") is True, market(now, trades_night(status, known))
    why = rule_waits(status, held, now, day)[2]
    told = situation(status, last, known, now=now, play=False, also=android, stop_requested=stopped, seen=seen, unchecked=unchecked, unread=day["unread"], **window)
    figures = money(status, last, known, now)
    draw(day, running=live)
    return {"status": status, "day": day, "android": [_spelled(trouble) for trouble in android], "told": {
        "key": told.key, "mark": told.mark, "words": told.words, "lines": told.line.split(". ") if told.line else [],
        "troubles": [_spelled(trouble) for trouble in told.troubles], "light": daylight(told.light, live and hours == "Ready", held),
        "live": live, "free": can_connect(status), "held": None if held is None else shares(held), "check": said(status.get("last_cycle") or {}),
        "money": figures, "meters": meters(known, figures), "share_prices": share_prices(status, last), "bar": told.bar and asdict(told.bar),
        "stretch": stretch(status, known, now), "night_order": night_order(status, known, now), "rests": rests(status, known, now),
        "watch": told.watch, "signal": "" if any(trouble.key in UNJUDGED for trouble in told.troubles) else why,
        "market": line.removeprefix("Market ") if hours == "Ready" else sentence(hours, line).removeprefix("Market ").replace("the market", "it")[:-1]}}
