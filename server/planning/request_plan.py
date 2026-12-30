"""Canonical research boundaries, independent of model response formats."""
from dataclasses import dataclass
from server.planning.request_dates import RequestDates


class InvalidRequestPlan(ValueError):
    def __init__(self, code='invalid_contract'):
        self.code=code
        super().__init__('The requested scope could not be interpreted safely.')


@dataclass(frozen=True)
class SubjectPlan:
    scope: str
    phrase: str
    direction: str

    def as_dict(self):
        return dict(scope=self.scope,phrase=self.phrase,direction=self.direction)


@dataclass(frozen=True)
class RequestPlan:
    dates: RequestDates
    subjects: tuple = ()
    global_direction: str = "either"
    evidence_strategy: str = "investigate"
    daily_covered: tuple = ()

    def as_dict(self):
        return {**self.dates.as_dict(),'subjects':[subject.as_dict() for subject in self.subjects],
                'global_direction':self.global_direction,'evidence_strategy':self.evidence_strategy,
                **({'daily_covered':list(self.daily_covered)} if self.daily_covered else {})}
