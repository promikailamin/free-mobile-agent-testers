# Free Mobile Agent Testers (5+5)

Run **5 parallel AI mobile testers** on GitHub Actions with **$0 in API fees** by pairing:

- **5 model runners** (`ubuntu-latest` CPU) running fast, small Ollama vision models exposed through ephemeral Cloudflare Quick Tunnels (`trycloudflare.com`).
- **5 Android emulator runners** (`ubuntu-latest` + KVM) paired 1-to-1 with those model endpoints, each testing your app with a different device persona.

Total concurrency: **10 jobs** (comfortably within GitHub Free's ~20 concurrent job limit).

## Architecture

1. Each `model-runner` (slots `0–4`) installs Ollama + `cloudflared`, pulls/caches the chosen vision model, starts a Quick Tunnel, uploads the URL as a short-lived artifact (`tunnel-url-<slot>`), and waits.
2. Each `tester-runner` (slots `0–4`) polls the GitHub API for its paired `tunnel-url-<slot>` artifact, boots a Pixel 6 Android 14 emulator with its persona settings (font scale, locale, dark mode), runs `scripts/agent_loop.py` against `<tunnel-url>/v1/chat/completions`, uploads screenshots + `report.jsonl`, and emits a `done-<slot>` artifact so its paired model server shuts down cleanly.

## Supported Models

Selectable directly in the **Actions → Run workflow** dropdown:

| Model | Size (approx.) | Best for |
| --- | --- | --- |
| `qwen3-vl:2b` *(default)* | ~1.9 GB | Fastest CPU option with vision + tool-use support |
| `qwen2.5vl:3b` | ~3.2 GB | Screenshot understanding, UI elements, coordinate localization |
| `qwen3-vl:4b` | ~3–4 GB | Stronger reasoning when you can tolerate slower CPU turns |
| `gemma3:4b` | ~3.3 GB | Multilingual UI testing |

## How to Run

1. Go to the **Actions** tab in this repository.
2. Select **Free 5+5 AI Mobile Testers**.
3. Click **Run workflow** and configure:
   - `model`: Vision model to pull on the 5 model runners.
   - `max_turns`: Maximum UI steps per tester (start with `15–25` on CPU).
   - `app_id`: Android package ID (defaults to `com.android.settings` for a smoke test).
   - `apk_url`: Optional direct URL to an APK to install before launching.
4. When finished, download the `results-slot-*` artifacts for numbered screenshots and `report.jsonl`.

## Practical Trade-offs & Security Notes

- **CPU speed:** Free GitHub-hosted Linux runners have no GPU, so each vision turn takes noticeably longer than a cloud API. Keep `max_turns` modest for initial runs.
- **Public tunnel artifacts:** On a public repo, workflow logs mask the tunnel URL, but short-lived artifacts (`tunnel-url-<slot>`) are downloadable by repo viewers while the run is active. If you test sensitive apps, wrap Ollama behind a bearer-token proxy or use a private runner.
- **Small-model accuracy:** Small quantized VLMs occasionally mis-tap or report false positives—always review the captured screenshots alongside `report.jsonl`.
