"""How the owner chooses a rule: a few words, sliders with steps, and why a rule buys or sells. Phone and desktop take all of it from here.

A slider shows the move at which a session really buys. Its steps are kept as the rule stores them, so that a step always
means exactly the setting that was tested, whatever the rounded number beside it says.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from .intraday import full_move
from .mixed_portfolio import AllocationPolicy
from .registry import StrategyProfile, rule_parameters, strategy_profile
from .rolling import FULL_MOVE
from .slopes import SURE

CONFIDENCE = AllocationPolicy().min_regime_confidence  # What a new setup asks for, and what every test of past years used.


@dataclass(frozen=True, slots=True)
class Slider:
    key: str  # The setting of the rule.
    label: str
    stops: tuple[float, ...]  # As the rule stores them.
    draws: str  # What it moves in the picture: the time looked at (band), the price to reach (level), or a line beside the price.
    unit: str = "%"  # A percentage is stored in hundredths of a percent.
    spoken: str = "percent"
    digits: int = 2
    buys: Callable[[float, float], float] | None = None  # From which move a session buys, for the stored setting and a confidence.
    shows_buys: bool = False  # Whether that move is shown, because the stored setting alone never buys.

    def show(self, stored: float, confidence: float) -> float:
        value = self.buys(stored, confidence) if self.shows_buys else stored
        return round(value / 100 if self.unit == "%" else value, self.digits)

    def store(self, shown: float, confidence: float) -> float:
        """A step by its place in the list, never by dividing: 0.10% from the range is stored as 3, not as 2.94."""
        if (step := next((stop for stop in self.stops if self.show(stop, confidence) == shown), None)) is not None:
            return step
        if self.unit == "min":
            if shown != int(shown):
                raise ValueError(f"{self.label}: enter a whole number")
            return int(shown)
        far = 10_000  # Large enough that the smallest full move plays no part.
        return round(shown * 100 / (self.buys(far, confidence) / far if self.shows_buys else 1), 6) if self.unit == "%" else shown

    def ends(self, confidence: float) -> tuple[float, float]:
        return self.show(self.stops[0], confidence), self.show(self.stops[-1], confidence)

    def told(self, value: float) -> str:
        """A value with its unit, as beside the slider."""
        return f"{value:.{self.digits}f}{' min' if self.unit == 'min' else self.unit}"


@dataclass(frozen=True, slots=True)
class Choice:
    few: str  # What traders call it, or when it acts, in two or three words under its name.
    sliders: tuple[Slider, ...] = ()
    # Why it buys the fund for rising prices, the one for falling prices, and why it sells.
    why: tuple[str, str, str] = ("Up together", "Down together", "No longer agree")
    misses: int | None = None  # So many minutes after the opening a start still lets it buy that day. None: at any time.


def _minutes(key: str, *stops: int, label: str = "Look back", draws: str = "band") -> Slider:
    return Slider(key, label, stops, draws, "min", "minutes", 0)


def _in_proportion(least: float, confidence: float) -> float:
    return max(least, least * confidence / SURE)


def _of_the_day(least: float, confidence: float) -> float:
    return max(least, confidence * full_move(least))


_SLOPE = (_minutes("slope_minutes", 10, 15, 20, 30, 45, 60, 120),
          Slider("slope_bps", "Smallest move", (5., 10., 15., 20., 30., 45., 60.), "level", buys=_in_proportion))
_CLOSING = Slider("close_momentum_bps", "Smallest move", (5., 10., 15., 20., 30.), "level", buys=_of_the_day, shows_buys=True)

CHOICES = {
    "qqq_momentum": Choice("Last hours", (
        _minutes("lookback_minutes", 31, 45, 60, 75, 90, 105, 120),
        Slider("entry_bps", "Smallest move", (30., 45., 60., 100.), "level", buys=lambda least, confidence: max(least, confidence * FULL_MOVE * 10_000))),
        ("Up {move} in {minutes} min", "Down {move} in {minutes} min", "The move turned")),
    "day": Choice("Like VWAP", (Slider("average_bps", "Distance", (2., 5., 10., 15., 20., 30., 45.), "line", buys=_in_proportion),),
                  ("{move} above average", "{move} below average", "Crossed the average"), misses=15),
    "opening_breakout": Choice("Opening range", (
        _minutes("opening_range_minutes", 15, 30, 45, 60, label="Opening range"),
        Slider("breakout_buffer_bps", "Distance", (1., 2., 3., 4., 6., 9.), "line",
               buys=lambda edge, confidence: edge + confidence * full_move(edge), shows_buys=True)),
        ("Above the first range", "Below the first range", "Back in the range"), misses=0),
    "close_momentum": Choice("Last half hour", (_CLOSING,), ("Up {move} since the opening", "Down {move} since the opening", "The day turned"), misses=0),
    "first_half_hour_momentum": Choice("Last half hour", (_CLOSING,), (
        "Up {move} after the first half hour", "Down {move} after the first half hour", "The day ends"), misses=25),
    "speed": Choice("First derivative", _SLOPE, ("Rises {move} in {minutes} min", "Falls {move} in {minutes} min", "The slope turned")),
    "bend": Choice("Second derivative", _SLOPE, ("Rises {move}, faster", "Falls {move}, faster", "Slows down")),
    "band": Choice("Bollinger bands", (
        _minutes("band_minutes", 10, 15, 20, 30, 45, 60, 120),
        Slider("band_width", "Width", (1., 1.5, 2., 2.5, 3.), "line", "×", "deviations", 1, buys=_in_proportion)),
        ("{widths} widths below average", "{widths} widths above average", "Back at the average")),
    "ema_momentum": Choice("EMA crossover", (_minutes("fast_ema", 5, 8, 13, label="Fast", draws="line"), _minutes("slow_ema", 15, 21, 34, 55, label="Slow", draws="line")),
                           ("Fast above slow", "Fast below slow", "They crossed again")),
    "multi_horizon_trend": Choice("All must agree"),
    "cost_aware_trend": Choice("Very strict"),
    "conservative_ensemble": Choice("Two must agree"),
    "cash": Choice("Buys nothing", why=("", "", "Cash holds nothing")),
}
# The order of the cards. `f` is real money, and Cash is last because it is no way to trade.
ORDER = {"f": ("qqq_momentum", "day", "opening_breakout", "close_momentum", "first_half_hour_momentum", "cash"),
         "paper": ("speed", "bend", "qqq_momentum", "day", "band", "opening_breakout", "close_momentum", "first_half_hour_momentum",
                   "ema_momentum", "multi_horizon_trend", "cost_aware_trend", "conservative_ensemble", "cash")}


def values(profile: StrategyProfile, confidence: float = CONFIDENCE) -> list[float]:
    """Where the sliders of this rule stand."""
    return [slider.show(getattr(profile.config, slider.key), confidence) for slider in CHOICES[profile.name].sliders]


def card(name: str, saved: StrategyProfile | None = None, confidence: float = CONFIDENCE) -> dict:
    """What a rule's card and sliders need. `values` is where the sliders begin: as saved, or else at the preset."""
    preset, choice = strategy_profile(name), CHOICES[name]
    sliders = [{"key": slider.key, "label": slider.label, "unit": slider.unit, "spoken": slider.spoken, "digits": slider.digits, "draws": slider.draws,
                "stops": [slider.show(stop, confidence) for stop in slider.stops], "preset": first, **dict(zip(("min", "max"), slider.ends(confidence), strict=True))}
               for slider, first in zip(choice.sliders, values(preset, confidence), strict=True)]
    return {"few": choice.few, "sliders": sliders, "values": values(saved if saved and saved.name == name else preset, confidence)}


def chosen(begins: StrategyProfile, shown: list[float], confidence: float = CONFIDENCE) -> StrategyProfile:
    """The rule with its sliders at these values. `begins` is the saved rule or the preset: what has no slider stays as it is there, and so does
    a value that nobody moved, also where no slider reaches it."""
    sliders = CHOICES[begins.name].sliders
    if not isinstance(shown, list) or len(shown) != len(sliders) or any(type(value) not in (int, float) or not math.isfinite(value) for value in shown):
        raise ValueError(f"{begins.rule.label} needs {len(sliders)} number{'' if len(sliders) == 1 else 's'}")
    parameters = rule_parameters(begins.name, begins.config)
    for slider, value, stood in zip(sliders, shown, values(begins, confidence), strict=True):
        if value == stood:
            continue
        low, high = slider.ends(confidence)
        if not low <= value <= high:
            raise ValueError(f"{slider.label}: {low:.{slider.digits}f} to {high:.{slider.digits}f} {slider.spoken}")
        parameters[slider.key] = slider.store(value, confidence)
    if "slow_ema" in parameters:  # The slow average has to be complete before the first signal.
        parameters["warmup_bars"] = max(parameters["warmup_bars"], parameters["slow_ema"] + 2)
    return strategy_profile(begins.name, interval_seconds=begins.interval_seconds, **parameters)


def in_words(profile: StrategyProfile, confidence: float = CONFIDENCE) -> str:
    """The rule with the values of its sliders: "Recent move, 120 min, 0.30%"."""
    return ", ".join((profile.rule.label, *(slider.told(value) for slider, value in zip(CHOICES[profile.name].sliders, values(profile, confidence), strict=True))))


def buys_from(profile: StrategyProfile, confidence: float, shown_at: float | None = None) -> str:
    """Said below a slider that buys at another number than the one it shows, else empty. `shown_at` is the confidence for which the
    sliders show their numbers, if that is not the least one that buys: Practice has none."""
    for slider in CHOICES[profile.name].sliders:
        if slider.buys:
            stored = getattr(profile.config, slider.key)
            real = round(slider.buys(stored, confidence) / (100 if slider.unit == "%" else 1), slider.digits)
            if real != slider.show(stored, confidence if shown_at is None else shown_at):
                return f"Buys from {slider.told(real)}"
    return ""
