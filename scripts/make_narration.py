"""Generate the French voice-over of the demo video with Azure AI Speech (neural text-to-speech).

Reads docs/media/narration.json and writes one WAV per segment to docs/media/narration/.
Uses the Foundry resource (multi-service AI Services) — no extra Azure resource needed.

    python scripts/make_narration.py                # all segments
    python scripts/make_narration.py --only 02-triage

Auth: the resource key is read at runtime with the Azure CLI (never printed, never written to disk).
Override with AZURE_SPEECH_KEY / AZURE_SPEECH_REGION if needed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import wave
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "docs" / "media" / "narration.json"
OUT = ROOT / "docs" / "media" / "narration"

# Pronunciation help for a non-multilingual French voice (English product names)
ALIASES = {
    "Microsoft Foundry": "Microsoft Faoundri",
    "workflow": "ouorkflo",
    "OpenAPI": "Open A P I",
    "MCP": "M C P",
    "JSON": "djézone",
    "API": "A P I",
    "Azure App Service": "Azure App Sèrvisse",
    "GitHub": "Guite-Heub",
    "FAQ": "F A Q",
}


def load_env() -> dict:
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return {**env, **os.environ}


def az(*args: str) -> str:
    return subprocess.run(["az", *args, "-o", "tsv"], check=True, capture_output=True, text=True).stdout.strip()


def credentials(env: dict) -> tuple[str, str]:
    key, region = env.get("AZURE_SPEECH_KEY"), env.get("AZURE_SPEECH_REGION")
    if key and region:
        return key, region
    resource = urlparse(env["FOUNDRY_PROJECT_ENDPOINT"]).hostname.split(".")[0]  # e.g. ai103-...-resource
    rg = env["RESOURCE_GROUP"]
    region = region or az("cognitiveservices", "account", "show", "-n", resource, "-g", rg, "--query", "location")
    key = key or az("cognitiveservices", "account", "keys", "list", "-n", resource, "-g", rg, "--query", "key1")
    return key, region


def pick_voice(key: str, region: str, wanted: list[str]) -> str:
    req = urllib.request.Request(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list",
        headers={"Ocp-Apim-Subscription-Key": key},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        available = {v["ShortName"] for v in json.load(r)}
    for v in wanted:
        if v in available:
            return v
    raise SystemExit(f"None of {wanted} available in {region}")


def ssml(text: str, voice: str, lang: str, rate: str) -> str:
    body = escape(text)
    if "Multilingual" not in voice:
        # one pass, longest terms first, whole words only (so "API" never matches inside "OpenAPI")
        terms = sorted(ALIASES, key=len, reverse=True)
        pattern = re.compile(r"(?<![\w-])(" + "|".join(re.escape(escape(t)) for t in terms) + r")(?![\w-])")
        body = pattern.sub(lambda m: f'<sub alias="{escape(ALIASES[m.group(1)])}">{m.group(1)}</sub>', body)
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{lang}">'
        f'<voice name="{voice}"><prosody rate="{rate}">{body}</prosody></voice></speak>'
    )


def synthesize(key: str, region: str, doc: str, out: Path) -> float:
    req = urllib.request.Request(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        data=doc.encode("utf-8"),
        method="POST",
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-48khz-16bit-mono-pcm",
            "User-Agent": "contosopay-demo",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out.write_bytes(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Speech API error {e.code}: {e.read()[:300]!r}") from e
    with wave.open(str(out)) as w:
        return w.getnframes() / w.getframerate()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="segment ids to (re)generate")
    args = ap.parse_args()

    spec = json.loads(SCRIPT.read_text(encoding="utf-8"))
    key, region = credentials(load_env())
    voice = pick_voice(key, region, spec["voices"])
    print(f"Region: {region} | voice: {voice}")
    OUT.mkdir(parents=True, exist_ok=True)

    report = []
    for seg in spec["segments"]:
        if args.only and seg["id"] not in args.only:
            continue
        doc = ssml(seg["text"], voice, spec["language"], spec.get("rate", "0%"))
        dur = synthesize(key, region, doc, OUT / f"{seg['id']}.wav")
        window = seg["end"] - seg["start"]
        flag = "" if window == 0 or dur <= window - 0.4 else f"  (> window {window:.1f}s: video will be extended)"
        print(f"{seg['id']:14s} {dur:5.1f}s{flag}")
        report.append({"id": seg["id"], "seconds": round(dur, 2)})
    (OUT / "durations.json").write_text(json.dumps({"voice": voice, "segments": report}, indent=2), encoding="utf-8")
    print(f"WAV files → {OUT.relative_to(ROOT)}/")


if __name__ == "__main__":
    sys.exit(main())
