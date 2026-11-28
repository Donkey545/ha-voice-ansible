#!/usr/bin/env python3
import copy
import json
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8080/v1/chat/completions"
FIXTURE_PATH = "fixtures/ha_prompt.json"

TEST_CASES = [
    ("Turn on the office desk lamp", "HassTurnOn", {"name": "Office Desk Lamp"}),
    ("Dim the kitchen pendant lights to 40 percent", "HassLightSet", {"name": "Kitchen Pendant Lights", "brightness": 40}),
    ("Set the thermostat to 69 degrees", "HassClimateSetTemperature", {"temperature": 69}),
    ("Lock the front door", "HassTurnOn", {"name": "Front Door Lock"}),
    ("Is the garage door open right now?", "GetLiveContext", {}),
]


def post_chat(payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(URL, data=data, headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return body, elapsed_ms


def main():
    with open(FIXTURE_PATH, "r", encoding="utf-8") as f:
        base_payload = json.load(f)

    # 1. Cold prefix warmup
    _, cold_ms = post_chat(base_payload)
    print(f"Cold prefix pass: {cold_ms:.1f} ms\n")

    passed = 0
    latencies = []

    for utterance, expected_tool, expected_args in TEST_CASES:
        payload = copy.deepcopy(base_payload)
        payload["messages"][-1]["content"] = utterance
        resp, ms = post_chat(payload)
        latencies.append(ms)

        msg = resp["choices"][0]["message"]
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            print(f"[FAIL] '{utterance}' -> no tool_calls returned ({ms:.1f} ms)")
            continue

        fn = tool_calls[0]["function"]
        name = fn.get("name")
        try:
            args = json.loads(fn.get("arguments", "{}"))
        except json.JSONDecodeError:
            print(f"[FAIL] '{utterance}' -> invalid JSON args: {fn.get('arguments')} ({ms:.1f} ms)")
            continue

        args_ok = all(
            str(args.get(k, "")).lower() == str(v).lower()
            for k, v in expected_args.items()
        )
        if name == expected_tool and args_ok:
            passed += 1
            print(f"[PASS] '{utterance}' -> {name}({args}) [{ms:.1f} ms]")
        else:
            print(f"[FAIL] '{utterance}' -> got {name}({args}), expected {expected_tool}({expected_args}) [{ms:.1f} ms]")

    avg_ms = sum(latencies) / len(latencies)
    print(f"\nSummary: {passed}/{len(TEST_CASES)} passed | Avg warm latency: {avg_ms:.1f} ms")
    sys.exit(0 if passed == len(TEST_CASES) else 1)


if __name__ == "__main__":
    main()
