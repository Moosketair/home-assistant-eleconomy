"""Collection admission. The durable exposure precedes the first callback."""

from collections import Counter
from threading import RLock

from .store import Stale

SESSION_KEY = "collection:v1"


def initial_state():
    return {"version": 1, "era": 0, "active": None, "exposed": [], "review": {}}


def validate(state, era):
    if (not isinstance(state, dict) or state.keys() != initial_state().keys()
            or type(state["version"]) is not int or state["version"] != 1
            or type(state["era"]) is not int or state["era"] != era
            or not isinstance(state["exposed"], list)
            or not all(isinstance(s, str) and s for s in state["exposed"])
            or not isinstance(state["review"], dict)
            or not all(s and reason in ("lost_signal", "conflict", "late", "overflow", "identity", "marker_capacity",
                                        "recorder_capacity", "recorder_admission")
                       for s, reason in state["review"].items())
            or (state["active"] is None and state["exposed"])
            or (state["active"] is not None and
                (not isinstance(state["active"], str) or len(state["active"]) != 32))):
        raise Stale("Unrecognized collection session; preserve the database")
    return state


class Barrier:
    """Only independent scopes can bypass a review. None means a mixed response."""

    def __init__(self):
        self.lock = RLock()
        self.pending = Counter()
        self.versions = Counter()
        self.review = {}
        self.recorder = {}
        self.admission_only = set()
        self.closed = True
        self.failed = False

    def open(self, state, recorder=None):
        with self.lock:
            self.admission_only = {s for s, reason in state["review"].items() if reason == "recorder_admission"}
            self.review = {s: reason for s, reason in state["review"].items() if s not in self.admission_only}
            self.recorder = {scope: blocked for scope, (blocked, _) in (recorder or {}).items()}
            self.closed = False

    def stop(self):
        with self.lock:
            self.closed = True

    def fail(self):
        with self.lock:
            self.failed = True

    def signal(self, scope):
        with self.lock:
            self.pending[scope] += 1
            self.invalidate((scope,))

    def invalidate(self, scopes):
        with self.lock:
            for scope in scopes:
                self.versions[scope] += 1
                self.versions[None] += 1

    def committed(self, scopes):
        with self.lock:
            for scope in scopes:
                if self.pending[scope] > 0:
                    self.pending[scope] -= 1
                if not self.pending[scope]:
                    self.pending.pop(scope, None)

    def contest(self, scope, reason):
        with self.lock:
            self.review.setdefault(scope, reason)

    def recorder_excluded(self, scope):
        return scope in self.review or scope in self.admission_only

    def stamp(self, scope=None):
        with self.lock:
            if self.closed or self.failed:
                return None
            if scope is None:
                if self.review or self.pending or any(self.recorder.values()):
                    return None
            elif scope in self.review or self.pending[scope] or self.recorder.get(scope):
                return None
            return self.versions[scope]

    def require(self, scope):
        if self.stamp(scope) is None:
            raise Stale("Collection under review; independent evidence required")
