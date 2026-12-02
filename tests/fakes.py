"""A fake model backend, so the AI pipeline runs in tests without a key, network or quota.

It speaks the same OpenAI-compatible JSON as Gemini. Reading requests are answered with the keyword
reader; dispatcher requests are answered by a small scripted policy that reads the situation report,
so the whole loop (report -> tool calls -> control room -> world) is exercised.
"""
import json
import re

from sosync import intake

USAGE = {"prompt_tokens": 2000, "completion_tokens": 300}


def response(text="", calls=(), finish=None) -> dict:
    msg = {"role": "assistant", "content": text or None}
    if calls:
        msg["tool_calls"] = [{"id": f"call_{i}_{name}", "type": "function",
                              "function": {"name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(calls)]
    return {"choices": [{"message": msg, "finish_reason": finish or ("tool_calls" if calls else "stop")}], "usage": USAGE}


class FakeModel:
    def __init__(self, agent_policy=None):
        self.calls = 0
        self.read_calls = 0
        self.agent_calls = 0
        self.payloads = []
        self.agent_policy = agent_policy or simple_policy

    def chat(self, payload):
        self.calls += 1
        self.payloads.append(payload)
        if payload.get("response_format"):
            self.read_calls += 1
            blocks = re.findall(r'<message id="(M\d+)" time="[^"]*" channel="[^"]*"( answers_question="[^"]*")?>\n(.*?)\n</message>',
                                payload["messages"][-1]["content"], flags=re.S)
            items = []
            for mid, q, text in blocks:
                r = intake.rule_read({"id": mid, "text": text, "question": q})
                r.pop("by", None)
                items.append(r)
            return {"choices": [{"message": {"role": "assistant", "content": "```json\n" + json.dumps({"items": items}) + "\n```"},
                                 "finish_reason": "stop"}], "usage": USAGE}
        self.agent_calls += 1
        if payload["messages"][-1]["role"] == "tool":  # second step of a turn
            return response(calls=[("end_turn", {"summary": "done"})])
        return response("Filing new messages and dispatching.", self.agent_policy(payload["messages"][1]["content"]))


def simple_policy(report: str) -> list:
    """Open a case for each new message that has a place, dispatch free boats to the top case, end the turn."""
    calls = []
    new = report.split("NEW MESSAGES", 1)[1].split("OFFICIAL ALERTS", 1)[0]
    for block in re.split(r"\n(?=M\d{3} )", new):
        m = re.match(r"(M\d{3}) ", block.strip())
        if not m or "already in" in block:
            continue
        place = re.search(r"places: ((?:A-[A-Z]{2}-\d+-\d+)|L\d\d)", block)
        if "read: sos" in block and place:
            calls.append(("create_case", {"message_ids": [m.group(1)], "place_id": place.group(1), "people": 3,
                                          "vulnerable": [], "priority": "high", "summary": "fake"}))
        elif "read: scam" in block or "read: rumour" in block:
            calls.append(("flag_message", {"message_id": m.group(1), "label": "scam" if "scam" in block else "rumour",
                                           "reason": "fake"}))
    cases = re.findall(r"^(C-\d+) score .*?ETA (B\d) ", report, flags=re.M)
    free = re.findall(r"^(B\d) .*: FREE", report, flags=re.M)
    for case_id, _ in cases[:len(free)]:
        calls.append(("dispatch", {"resource_id": free.pop(0), "case_id": case_id, "reason": "fake"}))
    calls.append(("end_turn", {"summary": f"{len(calls)} actions"}))
    return calls
