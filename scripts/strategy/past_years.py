"""What ten years of past prices say about each rule and each step of its sliders, as numbers from two tests and the words for them.

docs/historical/SLOPES_AND_AVERAGES_2026-12-30.md tried 189 settings of five rules, docs/historical/EIGHT_RULES_2026-12-28.md the others.
Neighbours differ mostly by chance, so nothing here may mark, sort or choose a step.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

from .choices import CHOICES
from .mixed_portfolio import ETFS, AllocationPolicy
from .registry import DEFAULT_LIVE_STRATEGY, StrategyProfile, strategy_profile

OPEN, WORSE, NEVER = "open", "worse", "never buys"
NO_EDGE = "No proven edge."  # Page and window draw it strong before the line of every rule, also while there is no line yet.
LINES = {OPEN: "Ten years: no clear difference.", WORSE: "Ten years: worse than holding.", NEVER: "Ten years: it never bought.",
         None: "Ten years: not tested like this."}
# The same for the approval of a rule whose settings are not its first ones. Those have a sentence of their own in the registry.
CHANGED = {OPEN: "Ten years of prices showed no clear advantage of these settings over a steady holding of the same average size.",
           WORSE: "In ten years of prices these settings did worse than a steady holding of the same average size.",
           NEVER: "In ten years of prices these settings never bought.", None: "This rule has not been tested with your settings."}
OVERNIGHT = "It can hold the 3x fund overnight."
# Shown before each live approval of stocks; see STOCK_RESEARCH, 2026-12-26, in docs/historical.
STOCK_EVIDENCE = ("GRANDE buys a stock only after you enter its earnings report. A test on seven years of reports, "
                  "with far fewer price checks than GRANDE makes, showed no clear advantage of that rule over an "
                  "index fund.")
NIGHT_EVIDENCE = ("GRANDE trades day and night. At night it orders whole shares at a fixed price, and past prices showed no extra gain. "
                  "Day and night share the money and the daily limits, which begin anew at 8 PM New York time. If GRANDE is cut off, "
                  "a night order can stay open until then.")


class Tried(NamedTuple):
    """Percentages and points a year after costs of 0.02% for each purchase and each sale, 2015 to July 2025."""
    reading: str
    against: float | None = None  # A steady holding of QQQ and cash of the same average size, with the range that holds the truth in 95 of 100 cases.
    low: float | None = None
    high: float | None = None
    buys: float | None = None  # A year.
    wait: float | None = None  # Minutes from the opening to the first reason to buy, in the middle of all days.
    none: float | None = None  # Days without one.
    fall: float | None = None  # The largest one, with a fifth of the account in the fund.


class Money(NamedTuple):
    """An account of $1,000 with at most $100 in a fund. Only the presets were tried like this."""
    year: float
    worst: float
    fall: float
    since: float  # Points a year against the steady holding from July 2025 to December 2026.
    nights: float  # Nights with a fund.


# By the values of the sliders as a session buys: Recent move never buys below 0.30%.
TRIED: dict[str, dict[tuple, Tried]] = {
    "qqq_momentum": {
        (31, 30): Tried(WORSE, -3.7, -6.6, -0.8, 779, 32, 8.6, 27.9), (31, 45): Tried(OPEN, -1.6, -4.6, 1.5, 494, 48, 27.1, 14.8),
        (31, 60): Tried(OPEN, 0.3, -2.8, 3.4, 301, 282, 47.4, 13), (31, 100): Tried(WORSE, -2.7, -5.6, -0.2, 89, None, 80.3, 26.1),
        (45, 30): Tried(OPEN, -3.1, -6.2, 0, 782, 33, 6.3, 24.3), (45, 45): Tried(OPEN, -1.4, -4.5, 1.8, 515, 49, 22, 9.3),
        (45, 60): Tried(OPEN, -0.5, -3.9, 2.9, 332, 100, 39.8, 15.2), (45, 100): Tried(OPEN, -1.9, -6, 2.1, 114, None, 73.4, 31.9),
        (60, 30): Tried(WORSE, -4.1, -8.2, 0, 754, 33, 5.1, 36.6), (60, 45): Tried(OPEN, -2.1, -6.1, 1.6, 510, 54, 18.8, 25),
        (60, 60): Tried(OPEN, -1.8, -6.1, 2, 343, 91, 35.6, 24.2), (60, 100): Tried(OPEN, -2.8, -7.6, 1.5, 126, None, 70, 35.1),
        (75, 30): Tried(OPEN, -2.7, -6.9, 1.2, 721, 33, 4.5, 29.5), (75, 45): Tried(OPEN, 0.1, -4.4, 4.3, 498, 54, 17.4, 23.6),
        (75, 60): Tried(OPEN, 1.6, -3.2, 6.3, 344, 90, 32, 19.7), (75, 100): Tried(OPEN, -2.3, -7.2, 2, 135, None, 66.1, 34.6),
        (90, 30): Tried(OPEN, -3.6, -9.1, 1.2, 685, 33, 4, 35.2), (90, 45): Tried(OPEN, 0.4, -4.4, 4.9, 480, 54, 15.1, 25.2),
        (90, 60): Tried(OPEN, 0.3, -4.7, 5.2, 339, 96, 30.1, 25.9), (90, 100): Tried(OPEN, -3.3, -8.4, 1.1, 142, None, 63.7, 39.3),
        (105, 30): Tried(OPEN, -1.8, -6.4, 2.7, 657, 33, 3.7, 25), (105, 45): Tried(OPEN, -0.1, -4.8, 4.5, 465, 54, 14.6, 23.5),
        (105, 60): Tried(OPEN, 0, -5.5, 5.5, 336, 107, 28.3, 28.6), (105, 100): Tried(OPEN, -0.5, -4.4, 3.4, 143, None, 61.8, 23.4),
        (120, 30): Tried(OPEN, -0.9, -6, 4.1, 622, 33, 3.1, 23.2), (120, 45): Tried(OPEN, 1.2, -4.4, 6.6, 444, 54, 14.1, 23.4),
        (120, 60): Tried(OPEN, 1.9, -3.3, 7, 324, 109, 27.1, 22.3), (120, 100): Tried(OPEN, -0.1, -4.7, 4.1, 144, None, 60.2, 21.9),
    },
    "day": {
        (2,): Tried(OPEN, -1.5, -5.5, 2.8, 1007, 30, 0, 20.3), (5,): Tried(OPEN, -0.4, -4.4, 3.8, 958, 30, 0, 19.2),
        (10,): Tried(OPEN, 3, -1.4, 7.5, 840, 30, 0.2, 15), (15,): Tried(OPEN, 4.1, -0.5, 8.9, 719, 32, 0.6, 10.1),
        (20,): Tried(OPEN, 5.5, 0.7, 10.5, 605, 36, 3.4, 9.1), (30,): Tried(OPEN, 4.2, -0.8, 9.4, 434, 59, 13.6, 14.1),
        (45,): Tried(OPEN, 2.4, -2.4, 7.5, 269, 173, 34.6, 13.5),
    },
    "speed": {
        (10, 5): Tried(WORSE, -11.6, -13.8, -9.3, 1168, 30, 0, 64.1), (10, 10): Tried(WORSE, -11, -13.2, -8.8, 1152, 30, 0.1, 62),
        (10, 15): Tried(WORSE, -9.5, -11.7, -7.2, 1070, 32, 2, 55.9), (10, 20): Tried(WORSE, -7.1, -9.3, -5.1, 927, 34, 6.8, 44.3),
        (10, 30): Tried(WORSE, -4, -6.1, -1.9, 627, 49, 24.3, 26.8), (10, 45): Tried(WORSE, -2.3, -4.3, -0.2, 320, None, 52.6, 15.3),
        (10, 60): Tried(OPEN, -0.7, -2.9, 1.7, 159, None, 73.1, 12.1), (15, 5): Tried(WORSE, -11.8, -14.1, -9.5, 1162, 30, 0, 66.1),
        (15, 10): Tried(WORSE, -9.9, -12.2, -7.6, 1149, 30, 0, 59.5), (15, 15): Tried(WORSE, -8, -10.2, -5.7, 1083, 31, 1.1, 50.2),
        (15, 20): Tried(WORSE, -6.8, -9.1, -4.5, 958, 33, 4.3, 47.9), (15, 30): Tried(WORSE, -4.9, -7.4, -2.4, 686, 43, 17.7, 41.7),
        (15, 45): Tried(WORSE, -3.5, -5.7, -1.3, 379, 218, 44.2, 23.4), (15, 60): Tried(OPEN, -1, -3.3, 1.4, 206, None, 65, 11.5),
        (20, 5): Tried(WORSE, -8.8, -11.2, -6.3, 1159, 30, 0, 52.4), (20, 10): Tried(WORSE, -9, -11.3, -6.5, 1145, 30, 0, 53),
        (20, 15): Tried(WORSE, -7.3, -9.6, -4.9, 1085, 30, 0.8, 45), (20, 20): Tried(WORSE, -6, -8.3, -3.4, 976, 31, 3.1, 40.9),
        (20, 30): Tried(WORSE, -3.4, -6.1, -0.6, 721, 40, 14.4, 29.3), (20, 45): Tried(OPEN, -1, -3.5, 1.7, 421, 94, 38.3, 12.2),
        (20, 60): Tried(OPEN, -1, -3.3, 1.5, 240, None, 58.5, 10.2), (30, 5): Tried(WORSE, -8.6, -11.2, -5.7, 1151, 30, 0, 51.3),
        (30, 10): Tried(WORSE, -6.7, -9.5, -3.7, 1136, 30, 0, 40.5), (30, 15): Tried(WORSE, -6.1, -9.1, -2.9, 1076, 30, 0.4, 36.5),
        (30, 20): Tried(WORSE, -5.4, -8.3, -2.2, 981, 30, 1.9, 33.6), (30, 30): Tried(WORSE, -3.6, -6.5, -0.5, 751, 34, 10.3, 29.7),
        (30, 45): Tried(OPEN, -1.9, -4.7, 1, 472, 59, 29.8, 10.7), (30, 60): Tried(OPEN, -0.4, -3.2, 2.7, 287, 356, 49.3, 9.9),
        (45, 5): Tried(WORSE, -7.7, -11.3, -4, 1133, 30, 0, 47.3), (45, 10): Tried(WORSE, -6.5, -10.3, -2.7, 1101, 30, 0, 38.8),
        (45, 15): Tried(WORSE, -6.2, -9.9, -2.3, 1029, 30, 0.3, 36.8), (45, 20): Tried(WORSE, -6.2, -9.9, -2.3, 936, 30, 1.4, 37),
        (45, 30): Tried(WORSE, -5.5, -8.9, -2.1, 731, 35, 8.5, 35.2), (45, 45): Tried(OPEN, 0.9, -2.3, 4.1, 475, 59, 24.5, 9.3),
        (45, 60): Tried(OPEN, 1.5, -2.2, 5.2, 311, 160, 42.6, 11.1), (60, 5): Tried(WORSE, -4.2, -8.5, 0, 1065, 30, 0, 33.9),
        (60, 10): Tried(WORSE, -4.3, -8.5, -0.2, 1015, 30, 0, 33.3), (60, 15): Tried(OPEN, -4.1, -8.4, 0.1, 942, 30, 0.4, 29.8),
        (60, 20): Tried(WORSE, -4.5, -9, -0.2, 851, 30, 1.1, 33.1), (60, 30): Tried(OPEN, -3.4, -7.2, 0.4, 673, 35, 7.1, 31.8),
        (60, 45): Tried(OPEN, -1.6, -5.4, 2, 459, 62, 21.4, 15.2), (60, 60): Tried(OPEN, -0.2, -5.6, 4.6, 305, 120, 39.4, 21.5),
        (120, 5): Tried(OPEN, -4.6, -10.6, 1.2, 749, 30, 0, 39.4), (120, 10): Tried(OPEN, -3.9, -9.7, 1.7, 698, 30, 0, 39.1),
        (120, 15): Tried(OPEN, -3.1, -8.8, 2.5, 646, 30, 0.2, 36), (120, 20): Tried(OPEN, -3.3, -9.1, 2.2, 591, 30, 1, 38.1),
        (120, 30): Tried(OPEN, -1.8, -8, 4.2, 492, 35, 5.9, 36.9), (120, 45): Tried(OPEN, 0.3, -5.3, 5.8, 364, 62, 18.6, 26),
        (120, 60): Tried(OPEN, 0.7, -4.9, 6.2, 269, 122, 33, 27.7),
    },
    "bend": {
        (10, 5): Tried(WORSE, -9.7, -11, -8.4, 1171, 32, 0, 56.2), (10, 10): Tried(WORSE, -9.2, -10.4, -8, 1159, 33, 0.1, 54.1),
        (10, 15): Tried(WORSE, -8.4, -9.6, -7.1, 1074, 35, 2.5, 49.5), (10, 20): Tried(WORSE, -6.7, -7.9, -5.5, 920, 38, 7.8, 40.3),
        (10, 30): Tried(WORSE, -4.9, -6.2, -3.7, 615, 56, 26.7, 28.6), (10, 45): Tried(WORSE, -3.4, -4.7, -2.1, 311, None, 55.3, 20.1),
        (10, 60): Tried(WORSE, -2.3, -3.5, -1.3, 153, None, 75, 13.1), (15, 5): Tried(WORSE, -10, -11.6, -8.5, 1167, 32, 0, 57.7),
        (15, 10): Tried(WORSE, -9.5, -11, -8.1, 1154, 33, 0, 55.5), (15, 15): Tried(WORSE, -8.2, -9.7, -6.7, 1087, 35, 1.5, 48.7),
        (15, 20): Tried(WORSE, -7.2, -8.8, -5.7, 958, 38, 4.9, 43.1), (15, 30): Tried(WORSE, -5.2, -6.8, -3.8, 684, 50, 20, 33),
        (15, 45): Tried(WORSE, -3.5, -4.8, -2.1, 377, 280, 46.3, 23), (15, 60): Tried(WORSE, -2.5, -3.8, -1.3, 201, None, 67.1, 14.8),
        (20, 5): Tried(WORSE, -8.9, -10.4, -7.4, 1163, 32, 0, 52.3), (20, 10): Tried(WORSE, -9, -10.5, -7.4, 1153, 34, 0, 52.4),
        (20, 15): Tried(WORSE, -7.9, -9.4, -6.4, 1095, 36, 1, 46.8), (20, 20): Tried(WORSE, -6.9, -8.4, -5.4, 987, 38, 3.7, 41.3),
        (20, 30): Tried(WORSE, -4.6, -6.1, -3.1, 725, 48, 16.1, 29.4), (20, 45): Tried(WORSE, -2.9, -4.6, -1.3, 422, 135, 41.2, 20.3),
        (20, 60): Tried(WORSE, -3.1, -4.4, -1.8, 244, None, 60.7, 19.9), (30, 5): Tried(WORSE, -8.3, -10.5, -5.8, 1159, 33, 0, 49.6),
        (30, 10): Tried(WORSE, -8.1, -10.2, -5.6, 1147, 34, 0, 48.3), (30, 15): Tried(WORSE, -7.7, -9.8, -5.4, 1098, 36, 0.7, 46.3),
        (30, 20): Tried(WORSE, -6.9, -8.9, -4.8, 1003, 38, 2.9, 42.2), (30, 30): Tried(WORSE, -4.9, -6.6, -3, 769, 46, 12.6, 32.5),
        (30, 45): Tried(WORSE, -3.6, -5.3, -1.9, 483, 82, 33.4, 21.6), (30, 60): Tried(OPEN, -2, -4, 0.2, 293, None, 52.8, 15.6),
        (45, 5): Tried(WORSE, -7.9, -9.9, -5.6, 1156, 35, 0, 46.9), (45, 10): Tried(WORSE, -7.3, -9.3, -5.3, 1142, 38, 0, 44.1),
        (45, 15): Tried(WORSE, -7.6, -9.7, -5.4, 1085, 43, 0.5, 45.7), (45, 20): Tried(WORSE, -7.4, -9.6, -5, 990, 47, 2, 44.9),
        (45, 30): Tried(WORSE, -5.6, -7.8, -3.4, 780, 54, 10.6, 37), (45, 45): Tried(WORSE, -2.8, -5.1, -0.6, 507, 81, 28.1, 25.1),
        (45, 60): Tried(WORSE, -2.7, -4.7, -0.8, 328, 286, 46.3, 20.9), (60, 5): Tried(WORSE, -7.1, -9.4, -4.7, 1153, 35, 0, 43.2),
        (60, 10): Tried(WORSE, -6.7, -9, -4.3, 1129, 38, 0.1, 40), (60, 15): Tried(WORSE, -7.5, -9.9, -5, 1062, 43, 0.6, 44.9),
        (60, 20): Tried(WORSE, -6.8, -9.4, -4.1, 968, 48, 1.8, 43.5), (60, 30): Tried(WORSE, -5.3, -7.6, -2.9, 766, 61, 9.1, 35.1),
        (60, 45): Tried(WORSE, -4, -6.7, -1.4, 514, 85, 24.8, 30.7), (60, 60): Tried(WORSE, -3.2, -5.5, -0.7, 337, 193, 43.4, 27.5),
        (120, 5): Tried(WORSE, -7.3, -11.4, -3.3, 1003, 35, 0, 50.2), (120, 10): Tried(WORSE, -4.9, -8.7, -1.1, 932, 38, 0.2, 40),
        (120, 15): Tried(WORSE, -4.7, -8.5, -1, 859, 43, 0.6, 40.7), (120, 20): Tried(WORSE, -5.4, -9.6, -1.6, 775, 48, 2, 44.4),
        (120, 30): Tried(WORSE, -4.8, -8.8, -1.2, 629, 61, 8.4, 41.5), (120, 45): Tried(WORSE, -3.9, -8.4, 0, 450, 101, 22.4, 38.1),
        (120, 60): Tried(OPEN, -3.2, -7.1, 0.1, 321, 169, 37.2, 32.6),
    },
    "band": {
        (10, 1): Tried(WORSE, -7.4, -9.3, -5.4, 1127, 30, 0, 46), (10, 1.5): Tried(WORSE, -7, -8.8, -5.3, 1127, 32, 0, 44.6),
        (10, 2): Tried(WORSE, -7.9, -9.6, -6.3, 1132, 36, 0, 48.7), (10, 2.5): Tried(WORSE, -5.6, -7.6, -3.6, 780, 103, 2.7, 34.4),
        (10, 3): Tried(NEVER, 0, 0, 0, 0, None, 100, 0), (15, 1): Tried(WORSE, -8.3, -10.2, -6.4, 1122, 30, 0, 51.8),
        (15, 1.5): Tried(WORSE, -7, -9, -5, 1124, 32, 0, 44.8), (15, 2): Tried(WORSE, -7.6, -9.4, -5.8, 1124, 37, 0, 47.5),
        (15, 2.5): Tried(WORSE, -8.5, -10.6, -6.5, 1068, 64, 0, 51.5), (15, 3): Tried(OPEN, -1.1, -2.5, 0.2, 245, 281, 38.6, 12.4),
        (20, 1): Tried(WORSE, -8.7, -10.9, -6.6, 1122, 30, 0, 54.3), (20, 1.5): Tried(WORSE, -8.4, -10.4, -6.4, 1123, 32, 0, 52.2),
        (20, 2): Tried(WORSE, -8.5, -10.6, -6.2, 1128, 39, 0, 52.7), (20, 2.5): Tried(WORSE, -7.9, -10, -5.8, 1082, 62, 0, 48.8),
        (20, 3): Tried(WORSE, -3.2, -5.3, -1.3, 427, 194, 17.6, 21.2), (30, 1): Tried(WORSE, -10.1, -12.7, -7.7, 1124, 30, 0, 61.9),
        (30, 1.5): Tried(WORSE, -10.2, -12.8, -7.6, 1125, 34, 0, 61.4), (30, 2): Tried(WORSE, -8.4, -10.6, -6.3, 1122, 42, 0, 52.2),
        (30, 2.5): Tried(WORSE, -7.1, -9.8, -4.4, 1050, 68, 0, 44.9), (30, 3): Tried(WORSE, -4.8, -7.1, -2.5, 503, 168, 10.8, 28.1),
        (45, 1): Tried(WORSE, -10.8, -13.4, -8.2, 1122, 30, 0, 63.8), (45, 1.5): Tried(WORSE, -11.4, -13.8, -9, 1119, 34, 0, 65.2),
        (45, 2): Tried(WORSE, -9.9, -12.5, -7.4, 1104, 49, 0, 59.2), (45, 2.5): Tried(WORSE, -7.8, -11.4, -4.3, 923, 82, 0, 49.1),
        (45, 3): Tried(WORSE, -6.2, -9.6, -2.9, 455, 189, 11.4, 37), (60, 1): Tried(WORSE, -10.9, -13.8, -8, 1114, 30, 0, 63.2),
        (60, 1.5): Tried(WORSE, -11.7, -14.6, -8.8, 1099, 34, 0, 66.4), (60, 2): Tried(WORSE, -8.9, -12.5, -5.4, 1032, 50, 0, 54.5),
        (60, 2.5): Tried(WORSE, -9.2, -13, -5.2, 787, 95, 0.2, 55.3), (60, 3): Tried(WORSE, -5.5, -9.1, -1.7, 393, 216, 14.2, 32.4),
        (120, 1): Tried(WORSE, -13.2, -17.2, -9.2, 988, 30, 0, 73.1), (120, 1.5): Tried(WORSE, -14.2, -18.9, -9.8, 886, 34, 0, 75.6),
        (120, 2): Tried(WORSE, -9.2, -13.8, -4.8, 728, 50, 0.1, 57.9), (120, 2.5): Tried(WORSE, -6.5, -11.1, -2.1, 476, 137, 2.9, 43.2),
        (120, 3): Tried(OPEN, -2, -6.3, 2.4, 239, 294, 28.4, 21.8),
    },
}
MONEY = {
    "qqq_momentum": Money(-7.24, -104.44, 207.37, -11.0, 45),
    "day": Money(5.49, -33.68, 117.84, -8.6, 57),
    "speed": Money(-51.44, -92.54, 547.55, -9.5, 6),
    "bend": Money(-53.76, -108.44, 571.45, -9.8, 1),
    "band": Money(-55.95, -92.20, 600.99, -6.8, 0),
}
# The other rules were tried at their presets alone, with bars of one and of five minutes: the result by bar, then dollars and nights of both.
EIGHT = {
    "opening_breakout": ({60: Tried(OPEN, 2.0, -2.7, 6.7, 574, 64, 6.5, 13), 300: Tried(OPEN, 3.0, -1.9, 7.9, 449, 75, 8.8, 13)}, "+$9 to +$18", "52 to 59%"),
    "close_momentum": ({60: Tried(OPEN, 1.5, -3.0, 6.2, 188, 361, 26.3, 13), 300: Tried(OPEN, 1.7, -2.8, 6.4, 176, 365, 30.1, 13)}, "+$11 to +$12", "69 to 71%"),
    "first_half_hour_momentum": ({60: Tried(OPEN, -3.3, -7.0, 0.3, 142, 361, 43.6, 25), 300: Tried(OPEN, -3.1, -6.9, 0.7, 142, 365, 43.6, 25)}, "−$12 to −$13", "56%"),
    "ema_momentum": (dict.fromkeys((60, 300), Tried(WORSE, -3.8, -5.2, -2.4, fall=24)), "−$30 to −$37", None),
    "multi_horizon_trend": (dict.fromkeys((60, 300), Tried(WORSE, -5.9, -7.3, -4.6, fall=35)), "−$45 to −$46", None),
    "conservative_ensemble": (dict.fromkeys((60, 300), Tried(WORSE, -7.4, -9.2, -5.7, fall=46)), "−$42 to −$50", None),
    "cost_aware_trend": (dict.fromkeys((60, 300), Tried(NEVER)), None, None),
}
HOLDING = "Holding means QQQ and cash of the same average size. All after costs, 2015 to July 2025."
TRIES = "189 settings of five rules were tried. The best of them is mostly luck."
SOONER = "Looking back less does not buy sooner."
NIGHT = "These ten years are the day alone. In past prices the night added no gain."
UNKNOWN = "Past prices say nothing about these settings yet."
OTHER_SETUP = "The tests traded both funds, with the preset allocation limits."
NOTHING = {"cash": "Cash buys nothing, and sells what is still held.", "cost_aware_trend": "Its limit was never reached in ten years."}
TRADING_DAYS = 251  # A year.


def _signed(value: float) -> str:
    return f"{value:+.1f}".replace("-", "−")


def _dollars(value: float) -> str:
    return f"{'−' if value < 0 else '+'}${abs(value):,.0f}"


def _as_tested(funds: Iterable[str], policy: AllocationPolicy) -> bool:
    """Whether a rule buys in this setup when it did in the tests. They traded both funds, and only these limits decide about the moment. The
    other ones change the dollars, and each figure in dollars names its own."""
    first = AllocationPolicy()
    return ETFS <= set(funds) and all(getattr(policy, name) == getattr(first, name) for name in (
        "min_regime_confidence", "max_spread_bps", "max_daily_volatility", "max_etf_holding_days"))


def _tried(profile: StrategyProfile, funds: Iterable[str], policy: AllocationPolicy) -> Tried | None:
    """The result for exactly this rule in such a setup."""
    if profile.name == "cash":
        return Tried(NEVER)
    sliders = CHOICES[profile.name].sliders
    moved = {slider.key: getattr(profile.config, slider.key) for slider in sliders}
    untouched = strategy_profile(profile.name, interval_seconds=profile.interval_seconds)
    if not _as_tested(funds, policy):
        return None
    if profile.name in EIGHT:
        return EIGHT[profile.name][0][profile.interval_seconds] if profile == untouched else None
    return TRIED[profile.name].get(tuple(slider.buys(moved[slider.key], policy.min_regime_confidence) if slider.buys else moved[slider.key] for slider in sliders))


def _looking_back(name: str) -> bool:
    """Whether the table shows that a shorter look back brings the first purchase no sooner."""
    preset = tuple(getattr(strategy_profile(name).config, slider.key) for slider in CHOICES[name].sliders)
    waits = [result.wait for at, result in TRIED[name].items() if at[1:] == preset[1:]]
    return len(preset) > 1 and None not in waits and max(waits) - min(waits) <= 2


def approval_evidence(symbols: Iterable[str], strategy: StrategyProfile = DEFAULT_LIVE_STRATEGY, policy: AllocationPolicy | None = None, *, night: bool = False) -> str:
    """What past prices say about the rules that may trade these symbols in such a setup, and what the owner approves with the night."""
    symbols, parts = set(symbols), []
    if symbols & ETFS:
        tried = _tried(strategy, symbols, policy or AllocationPolicy())
        parts = [strategy.rule.evidence] if tried and not strategy.changed else [CHANGED[tried.reading if tried else None], OVERNIGHT]
    parts += [STOCK_EVIDENCE] if symbols - ETFS - {"QQQ"} else []
    parts += [NIGHT_EVIDENCE] if night else []
    return " ".join([*parts, "Every order costs money. Use only money you can afford to lose."])


def past(profile: StrategyProfile, funds: Iterable[str] = ETFS, policy: AllocationPolicy | None = None) -> dict:
    """The line below the picture, which follows NO_EDGE, and the sheet behind it: `facts` with a name each, then sentences. `policy` is by
    default the one that every new setup begins with."""
    policy = policy or AllocationPolicy()
    name, tried, alike = profile.name, _tried(profile, funds, policy), _as_tested(funds, policy)
    preset, facts, words = tried is not None and profile == strategy_profile(name, interval_seconds=profile.interval_seconds), [], []
    money = MONEY.get(name) if preset else None
    if tried:
        year, nights = (_dollars(money.year), f"{money.nights:.0f}%") if money else EIGHT[name][1:] if name in EIGHT else (None, None)
        compared, first = tried.reading in (OPEN, WORSE), tried.wait
        facts = [(label, text) for label, known, text in (
            ("With $1,000, at most $100 in a fund", year, f"{year} a year"),
            ("Its worst year", money, money and _dollars(money.worst)),
            ("Its largest fall", money, money and _dollars(-money.fall)),
            ("Largest fall, a fifth in a fund", tried.fall is not None and not money and compared, f"{tried.fall or 0:.0f}%"),
            ("Nights with a fund", nights, nights),
            ("Buys", tried.buys, f"about {(tried.buys or 0) / TRADING_DAYS:.1f} a day"),
            ("Against holding", compared, compared and f"{_signed(tried.against)} points a year"),
            ("Likely between", compared, compared and f"{_signed(tried.low)} and {_signed(tried.high)}"),
            ("Since July 2025", compared, f"{_signed(money.since)} points a year" if money else "Not tested"),
            ("First buy, usually", first, first and (f"{first:.0f} min after the opening" if first < 120 else f"{first / 60:.0f} hours after the opening")),
            ("Days without a buy", tried.none is not None, f"{tried.none or 0:.0f}%"),
        ) if known]
    if name in NOTHING:
        words = [NOTHING[name]]
    elif tried is None:
        words = [UNKNOWN] if alike else [UNKNOWN, OTHER_SETUP]
    if name in TRIED and alike:
        words += [*([SOONER] if _looking_back(name) else []), *([NIGHT] if name == "qqq_momentum" else []), TRIES]
    if tried and tried.reading in (OPEN, WORSE):
        words.append(HOLDING)
    return {"line": LINES[tried.reading if tried else None], "facts": [list(fact) for fact in facts], "words": words}
