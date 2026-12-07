"""A preflight report: checks with a level (fail, warn, info, pass), facts about the files, and the spec source behind each check."""
from __future__ import annotations

ORDER = {"fail": 0, "warn": 1, "info": 2, "pass": 3}


class CannotRun(Exception):
    """The check could not run (missing file, unknown printer, a value the spec does not publish): exit 2."""


class Report:
    def __init__(self, target, printer, subject=None):
        self.target, self.printer, self.subject = str(target), printer, subject
        self.items, self.facts = [], {}

    def add(self, level, check, msg, src=None):
        if level not in ORDER:
            raise ValueError(f"unknown level {level!r}")
        self.items.append({"level": level, "check": check, "detail": msg, **({"spec_src": src} if src else {})})

    @property
    def status(self):
        levels = {i["level"] for i in self.items}
        return "fail" if "fail" in levels else "warn" if "warn" in levels else "pass"

    def as_dict(self):
        return {"target": self.target, "printer": self.printer, "subject": self.subject, "status": self.status,
                "facts": self.facts, "checks": sorted(self.items, key=lambda i: ORDER[i["level"]])}

    def markdown(self):
        title = f"{self.subject} for {self.printer}" if self.subject else self.printer
        lines = [f"## Preflight: {title}: {self.status.upper()}", "", f"Target: `{self.target}`", ""]
        if self.facts:
            lines += ["| Fact | Value |", "|---|---|"] + [f"| {k} | {val} |" for k, val in self.facts.items()] + [""]
        lines += ["| Level | Check | Detail |", "|---|---|---|"]
        for i in sorted(self.items, key=lambda i: ORDER[i["level"]]):
            lines.append(f"| {i['level']} | {i['check']} | {str(i['detail']).replace('|', '/')} |")
        return "\n".join(lines) + "\n"
