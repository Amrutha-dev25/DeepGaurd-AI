"""What one investigation may use, and how much of it is left. Counted from the trace, so a
restart gives nothing back."""

import time
from collections.abc import Callable

from app.core.config import settings
from app.investigation.execution import RunLimits
from app.investigation.models import ActionStatus, InvestigationState, Limits

MAX_OBJECTIVES = 20


def from_settings() -> Limits:
    return Limits(
        tool_calls=settings.investigation_tool_calls, planner_calls=settings.investigation_planner_calls,
        seconds=settings.investigation_seconds, tool_seconds=settings.investigation_tool_seconds,
        tool_memory_mb=settings.investigation_tool_memory_mb)


class Budget:
    def __init__(self, limits: Limits, state: InvestigationState, clock: Callable[[], float] = time.monotonic) -> None:
        self.limits, self._clock = limits, clock
        self._before, self._started = state.active_ms / 1000, clock()

    def seconds_left(self) -> float:
        return max(0.0, self.limits.seconds - self._before - (self._clock() - self._started))

    def tool_calls_left(self, state: InvestigationState) -> int:
        """Refused calls did not run, so they do not count here. Each one still costs a planner call."""
        return max(0, self.limits.tool_calls - sum(a.status is not ActionStatus.REFUSED for a in state.actions))

    def planner_calls_left(self, state: InvestigationState) -> int:
        return max(0, self.limits.planner_calls - len(state.planner_calls))

    def for_tool(self) -> RunLimits:
        return RunLimits(tool_seconds=self.limits.tool_seconds, tool_memory_mb=self.limits.tool_memory_mb,
                         total_seconds=self.seconds_left())
