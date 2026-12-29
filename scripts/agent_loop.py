#!/usr/bin/env python3
"""Lightweight screenshot-driven mobile QA agent loop for Ollama OpenAI-compatible endpoints."""

import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "free-mobile-agent-testers/1.0"


def emit_annotation(level: str, message: str) -> None:
    safe = (
        str(message)
        .replace("%", "%25")
        .replace("\r", " ")
        .replace("\n", " | ")
    )
    print(f"::{level}::{safe}", flush=True)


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


def wait_for_model(model_url: str, timeout_s: int = 90) -> tuple[bool, str]:
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        for ep in ("/v1/models", "/api/tags"):
            req = urllib.request.Request(
                f"{model_url}{ep}",
                headers={"User-Agent": USER_AGENT},
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if resp.status == 200:
                        return True, f"{ep} HTTP 200"
            except urllib.error.HTTPError as exc:
                last_err = f"{ep} HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
            except Exception as exc:
                last_err = f"{ep}: {exc}"
        time.sleep(5)
    return False, last_err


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
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", "replace")[:240]
        raise RuntimeError(f"HTTP {exc.code}: {err_body}") from exc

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
    ok_turns = 0
    err_turns = 0
    first_error = ""
    bugs_found = []
    action_counts: dict[str, int] = {}

    ready, status_msg = wait_for_model(model_url, timeout_s=90)
    if not ready:
        msg = f"[{persona}] Model endpoint unreachable after 90s: {status_msg}"
        emit_annotation("error", msg)
        print(msg, flush=True)
        sys.exit(1)
    print(f"[{persona}] Model endpoint ready ({status_msg})", flush=True)

    with open(log_path, "w", encoding="utf-8") as out:
        for turn in range(1, max_turns + 1):
            shot_path = f"results/step_{turn:02d}.png"
            img_b64 = take_screenshot(shot_path)

            try:
                decision = call_model(model_url, model_name, persona, img_b64, history)
                ok_turns += 1
            except Exception as exc:
                err_turns += 1
                if not first_error:
                    first_error = str(exc)[:240]
                decision = {"action": "wait", "bug": "", "reason": f"model_error: {exc}"}

            action = str(decision.get("action", "wait")).lower()
            action_counts[action] = action_counts.get(action, 0) + 1
            bug = str(decision.get("bug", "")).strip()
            if bug:
                bugs_found.append(f"t{turn}: {bug}")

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
                print(f"[turn {turn}] done: {decision.get('reason', '')}", flush=True)
                break

            entry = {"turn": turn, "screenshot": shot_path, "decision": decision}
            history.append(decision)
            out.write(json.dumps(entry) + "\n")
            out.flush()
            print(f"[turn {turn}] action={action} bug={bug!r}", flush=True)
            time.sleep(2)

    actions_str = ", ".join(f"{k}:{v}" for k, v in sorted(action_counts.items()))
    bugs_str = "; ".join(bugs_found[:5]) if bugs_found else "none"
    summary = (
        f"[{persona}] model={model_name} ok_turns={ok_turns} err_turns={err_turns} "
        f"actions=[{actions_str}] bugs_count={len(bugs_found)} bugs=[{bugs_str}]"
    )
    if err_turns > 0:
        summary += f" first_error=[{first_error}]"

    if ok_turns == 0:
        emit_annotation("error", summary)
        sys.exit(1)
    elif err_turns > 0:
        emit_annotation("warning", summary)
    else:
        emit_annotation("notice", summary)

    print(summary, flush=True)


if __name__ == "__main__":
    main()
