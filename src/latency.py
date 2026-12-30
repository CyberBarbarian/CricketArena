"""Seat-local wait accounting. Times are Unix seconds, without request bodies or IDs."""
import threading
import time

FREE = 15
PER_WAIT = 120
PER_SEAT = 450


def union_seconds(intervals):
    right = total = 0.0
    for a, b in sorted(intervals):
        total += max(0, b - max(a, right))
        right = max(right, b)
    return total


def _tokens(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        return max(0, int(val))
    except (TypeError, ValueError, OverflowError):
        try:
            return max(0, int(float(val)))
        except (TypeError, ValueError, OverflowError):
            return None


class LatencyBudget:
    def __init__(self, start, deadline):
        self.start = start
        self.deadline = deadline
        self._lock = threading.RLock()
        self._active = {}
        self._by_id = {}
        self._events = []

    def _time(self, at):
        return max(self.start, time.time() if at is None else at)

    def begin(self, id, *, at=None):
        with self._lock:
            if id not in self._active:
                event = dict(start=self._time(at), state="waiting")
                self._active[id] = self._by_id[id] = event

    def _finish(self, id, state, at):
        event = self._active.pop(id, None)
        if event is not None:
            event.update(state=state, end=max(event['start'], self._time(at)))
            self._events.append(event)
            return event

    def transport(self, id, *, status=None, signature=False):
        """Keep only protocol facts, never relay content or authentication."""
        with self._lock:
            if id in self._active:
                self._active[id].update(http_status=status, signature_rejected=signature)

    def first(self, id, *, at=None):
        with self._lock:
            return self._finish(id, "first", at)

    def stream_end(self, event, complete):
        with self._lock:
            event.update(stream_seconds=round(max(0, time.time()-event["end"]), 4),
                         stream_complete=complete)

    def fail(self, id, retryable, *, at=None):
        with self._lock:
            if retryable and id in self._active:
                self._active[id].update(state="failed", failed=self._time(at))
            else:
                self._finish(id, "error", at)

    def retry(self, id, *, at=None):
        with self._lock:
            if id in self._active and "failed" in self._active[id]:
                self._finish(id, "retry", at)
            self.begin(id, at=at)

    def end(self, id, *, at=None):
        with self._lock:
            self._finish(id, "ended", at)

    def usage(self, id, *, input_tokens=None, cached_tokens=None,
              output_tokens=None, reasoning_tokens=None):
        """Record cumulative per-request token counts without storing payloads."""
        updates = {
            k: v for k, v in (
                ("input_tokens", _tokens(input_tokens)),
                ("cached_tokens", _tokens(cached_tokens)),
                ("output_tokens", _tokens(output_tokens)),
                ("reasoning_tokens", _tokens(reasoning_tokens)),
            ) if v is not None
        }
        if not updates:
            return
        with self._lock:
            if isinstance(id, dict):
                event = id
            else:
                event = self._active.get(id)
                if event is None:
                    event = self._by_id.get(id)
            if event is None:
                return
            current = event.setdefault(
                "usage",
                dict(input_tokens=0, cached_tokens=0, output_tokens=0, reasoning_tokens=0),
            )
            for k, v in updates.items():
                current[k] = max(current[k], v)

    def report(self, now=None):
        now = self._time(now)
        with self._lock:
            events = [
                {**e, **({"usage": dict(e["usage"])} if "usage" in e else {})}
                for e in (*self._events, *self._active.values())
            ]
        intervals = []
        total_in = total_cached = total_out = total_reasoning = usage_events = 0
        for e in events:
            # A failed attempt only earns its full wait/backoff once a retry
            # actually starts. Otherwise never credit unrelated future work.
            start = e["start"]
            retry = e["state"] == "retry"
            end = min(now, e["end"] if retry else e.get("failed", e.get("end", now)))
            wait = max(0., end - start)
            # Preserve the interval already credited live, even if a retry
            # turns a capped ordinary wait into a fully refundable wait.
            skip = min(FREE, max(0., wait - PER_WAIT)) if retry else FREE
            eligible = start + skip
            e["wait"] = round(wait, 4)
            e["eligible"] = round(min(PER_WAIT, max(0., end - eligible)), 4)
            if end > eligible:
                intervals.append((eligible, min(end, eligible + PER_WAIT)))
            usage = e.get("usage")
            if usage is not None:
                usage_events += 1
                total_in += usage["input_tokens"]
                total_cached += usage["cached_tokens"]
                total_out += usage["output_tokens"]
                total_reasoning += usage["reasoning_tokens"]
        union = union_seconds(intervals)
        paid = min(PER_SEAT, round(union, 4))
        elapsed = max(0., now - self.start)
        tokens = dict(
            input_tokens=total_in,
            cached_tokens=total_cached,
            output_tokens=total_out,
            reasoning_tokens=total_reasoning,
            total_tokens=total_in + total_out,
            usage_events=usage_events,
        )
        return dict(started_unix=self.start, observed_until_unix=now,
                    base_deadline_unix=self.deadline, deadline_unix=self.deadline + paid,
                    observed_seconds=round(elapsed, 3), effective_seconds=round(max(0.,elapsed-paid), 3),
                    threshold=FREE, per_wait_cap=PER_WAIT, seat_cap=PER_SEAT,
                    attempts=len(events), retries=sum(e["state"]=="retry" for e in events),
                    eligible_union=round(union,4), credited_seconds=paid,
                    tokens=tokens, events=events)
