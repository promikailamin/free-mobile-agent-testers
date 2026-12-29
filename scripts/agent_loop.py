#!/usr/bin/env python3
"""Lightweight screenshot-driven mobile QA agent loop for Ollama OpenAI-compatible endpoints."""

import base64
import json
import os
import re
import subprocess
import time
import urllib.request


def adb(*args):
    return subprocess.run(["adb", *args], check=False, capture_output=True)


def take_screenshot(path: str) -> str:
    data = adb("exec-out", "screencap", "-p").stdout
    with open(path, "wb") as f:
        f.write(data)
    return base64.b64encode(data).decode("ascii")


def parse_json_response(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def call_model(model_url: str, model_name: str, persona: str, img_b64: str, history: list) -> dict:
    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"You are an automated mobile QA tester playing persona '{persona}'. "
                    "Inspect the Android screenshot (1080x2400) for broken flows, clipped/overlapping text, "
                    "untranslated labels, contrast issues, or layout bugs. "
                    "Reply with ONLY valid JSON matching this schema: "
                    '{"action":"tap|swipe|type|back|done","x":540,"y":1200,"text":"",'
                    '"bug":"short bug description or empty string","reason":"short reason"}.'
                ),
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Recent steps: {json.dumps(history[-4:])}. Choose the next exploratory action.",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{img_b64}"},
                    },
                ],
            },
        ],
        "temperature": 0.2,
        "max_tokens": 220,
    }
    req = urllib.request.Request(
        f"{model_url}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = body["choices"][0]["message"]["content"]
    return parse_json_response(content)


def main() -> None:
    model_url = os.environ["MODEL_URL"].rstrip("/")
    model_name = os.environ["MODEL_NAME"]
    max_turns = int(os.environ.get("MAX_TURNS", "25"))
    persona = os.environ.get("PERSONA", "default-en")

    os.makedirs("results", exist_ok=True)
    log_path = "results/report.jsonl"
    history = []

    with open(log_path, "w", encoding="utf-8") as out:
        for turn in range(1, max_turns + 1):
            shot_path = f"results/step_{turn:02d}.png"
            img_b64 = take_screenshot(shot_path)

            try:
                decision = call_model(model_url, model_name, persona, img_b64, history)
            except Exception as exc:
                decision = {"action": "wait", "bug": "", "reason": f"model_error: {exc}"}

            action = str(decision.get("action", "wait")).lower()
            if action == "tap":
                x = max(0, min(1080, int(decision.get("x", 540))))
                y = max(0, min(2400, int(decision.get("y", 1200))))
                adb("shell", "input", "tap", str(x), str(y))
            elif action == "swipe":
                adb("shell", "input", "swipe", "540", "1700", "540", "700", "300")
            elif action == "type":
                text = str(decision.get("text", "")).replace(" ", "%s")
                if text:
                    adb("shell", "input", "text", text)
            elif action == "back":
                adb("shell", "input", "keyevent", "4")
            elif action == "done":
                entry = {"turn": turn, "screenshot": shot_path, "decision": decision}
                out.write(json.dumps(entry) + "\n")
                out.flush()
                print(f"[turn {turn}] done: {decision.get('reason', '')}")
                break

            entry = {"turn": turn, "screenshot": shot_path, "decision": decision}
            history.append(decision)
            out.write(json.dumps(entry) + "\n")
            out.flush()
            print(f"[turn {turn}] action={action} bug={decision.get('bug', '')!r}")
            time.sleep(2)


if __name__ == "__main__":
    main()
