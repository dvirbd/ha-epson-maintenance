"""Read-only Epson usage counters via certificate-verified Web Config HTTPS."""

import math
import re
from html.parser import HTMLParser

PATH = "/PRESENTATION/ADVANCED/INFO_MENTINFO/TOP"


class CounterParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.capture = None
        self.parts = []
        self.key = None
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag in ("dt", "dd"):
            self.capture = tag
            self.parts = []

    def handle_data(self, data):
        if self.capture:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != self.capture:
            return
        value = " ".join("".join(self.parts).replace("\xa0", " ").split()).strip(" :")
        if tag == "dt":
            self.key = value
        elif self.key:
            self.values[self.key] = value
        self.capture = None


def parse_counters(html):
    parser = CounterParser()
    parser.feed(html)
    values = {}
    for key, label in [
        ("color", "Total Number of Color Pages"),
        ("black", "Total Number of B&W Pages"),
        ("total", "Total Number of Pages"),
    ]:
        raw = parser.values.get(label)
        if raw is None or not re.fullmatch(r"\d+(?:,\d{3})*", raw):
            raise ValueError("Missing or invalid Epson counter: " + key)
        values[key] = int(raw.replace(",", ""))
        if values[key] > 2**53:
            raise ValueError("Counter out of range")
    if values["color"] + values["black"] != values["total"]:
        raise ValueError("Inconsistent Epson page counters")
    return values


def observe(state, sample, now, expected_interval=180):
    """Persisted counter baseline. Return whether this proves a new colour page.

    Two low samples are required to accept a reset. A lone corrupt low sample
    must not turn a subsequent normal sample into a false colour-print event.
    """
    if (
        not isinstance(sample, dict)
        or any(
            type(sample.get(k)) is not int or not 0 <= sample[k] <= 2**32
            for k in ("color", "black", "total")
        )
        or sample["color"] + sample["black"] != sample["total"]
    ):
        raise ValueError("Invalid counter sample")
    previous = state.get("counters")
    if previous is None:
        state.update(counters=sample.copy(), counter_observed_at=now, counter_status="validated")
        return False
    if any(sample[k] < previous[k] for k in ("color", "black", "total")):
        candidate = state.get("counter_reset_candidate")
        if candidate and all(sample[k] >= candidate[k] for k in ("color", "black", "total")):
            state.update(
                counters=sample.copy(), counter_observed_at=now, counter_status="reset_rebased"
            )
            state.pop("counter_reset_candidate", None)
        else:
            state["counter_reset_candidate"] = sample.copy()
            state["counter_status"] = "reset_pending_confirmation"
        return False
    gap = max(0, now - state.get("counter_observed_at", now))
    # 20 pages/minute is deliberately above this model's rated speed.
    if sample["total"] - previous["total"] > max(60, math.ceil(gap / 60 * 20) + 60):
        raise ValueError("Implausible counter jump")
    changed = sample["color"] > previous["color"]
    if changed:
        # After a monitoring outage the actual print time is only known to be
        # within [previous poll, now]. Use the earlier bound conservatively.
        inferred = (
            now if gap <= expected_interval * 2 + 60 else state.get("counter_observed_at", now)
        )
        state["last_color_print"] = max(state.get("last_color_print", 0), inferred)
        state["last_color_detected_at"] = now
    state.update(counters=sample.copy(), counter_observed_at=now, counter_status="validated")
    state.pop("counter_reset_candidate", None)
    return changed
