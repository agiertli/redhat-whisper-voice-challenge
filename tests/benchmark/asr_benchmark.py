#!/usr/bin/env python3
"""ASR accuracy/latency benchmark through the live player path.

Synthesizes every challenge phrase with macOS `say`, posts it to the UI's
/transcribe-stream (UI -> vLLM, streaming, as a browser does) and scores the
transcript with the UI's own /api/accuracy. Sequential, like a single booth.

Synthetic TTS is clean, accent-free speech: absolute scores are optimistic
versus booth players. Use it to compare backends on identical audio.

Usage: asr_benchmark.py UI_URL LABEL [lang ...]   (macOS only; stdlib only)
"""
import json
import os
import ssl
import statistics
import subprocess
import sys
import time
import urllib.request
import uuid

VOICES = {
    'en': 'Samantha', 'de': 'Anna', 'es': 'Mónica', 'fr': 'Thomas', 'pl': 'Zosia',
    'it': 'Alice', 'pt': 'Joana', 'nl': 'Xander', 'ja': 'Kyoko', 'ko': 'Yuna',
    'ar': 'Majed', 'zh': 'Tingting', 'cs': 'Zuzana', 'sk': 'Laura',
}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def synthesize(lang, index, phrase, cache):
    path = os.path.join(cache, f'{lang}-{index}.wav')
    if not os.path.exists(path):
        subprocess.run(['say', '-v', VOICES[lang], '-o', path,
                        '--data-format=LEI16@16000', '--file-format=WAVE', phrase], check=True)
    return path


def transcribe(ui, lang, wav):
    boundary = uuid.uuid4().hex
    with open(wav, 'rb') as f:
        audio = f.read()
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="language"\r\n\r\n{lang}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="audio"; filename="a.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode() + audio + f'\r\n--{boundary}--\r\n'.encode()
    req = urllib.request.Request(ui + '/transcribe-stream', data=body, method='POST',
                                 headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    start = time.perf_counter()
    first = None
    text = ''
    model = None
    try:
        with urllib.request.urlopen(req, timeout=120, context=CTX) as resp:
            model = resp.headers.get('X-ASR-Model')
            for raw in resp:
                line = raw.decode().strip()
                if not line.startswith('data: '):
                    continue
                event = json.loads(line[6:])
                if 'text' in event:
                    first = first or time.perf_counter()
                    text += event['text']
                if event.get('done'):
                    break
    except urllib.error.HTTPError as error:
        return None, None, f'HTTP {error.code}: {error.read().decode()[:160]}', None
    end = time.perf_counter()
    return text.strip(), ((first or end) - start, end - start), None, model


def accuracy(ui, lang, phrase, text):
    req = urllib.request.Request(ui + '/api/accuracy', method='POST',
                                 data=json.dumps({'language': lang, 'phrase': phrase, 'transcription': text}).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30, context=CTX) as resp:
        return json.load(resp)['raw_accuracy']


def main():
    ui, label, langs = sys.argv[1].rstrip('/'), sys.argv[2], sys.argv[3:]
    phrases = json.load(open(os.path.join(ROOT, 'helm/whisper/challenges.json')))
    langs = langs or [l for l in VOICES if l in phrases]
    cache = os.path.join('/tmp', 'asr-bench-audio')
    os.makedirs(cache, exist_ok=True)
    rows = []
    for lang in langs:
        for i, phrase in enumerate(phrases[lang]):
            wav = synthesize(lang, i, phrase, cache)
            text, timing, error, model = transcribe(ui, lang, wav)
            acc = accuracy(ui, lang, phrase, text) if text is not None else 0.0
            rows.append({'lang': lang, 'model': model, 'phrase': phrase, 'text': text, 'error': error, 'accuracy': acc,
                         'ttft_s': timing and round(timing[0], 3), 'total_s': timing and round(timing[1], 3)})
            print(f'{lang} {acc:5.2f} {timing[1] if timing else 0:5.2f}s  {phrase!r} -> {text if error is None else error!r}',
                  flush=True)
    out = f'/tmp/asr-bench-{label}.json'
    json.dump(rows, open(out, 'w'), ensure_ascii=False, indent=1)
    print(f'\n{label}: lang  n  mean_acc  win@0.80  p50_total  p95_total  model(s)')
    for lang in langs + ['ALL']:
        r = [x for x in rows if lang in ('ALL', x['lang'])]
        t = sorted(x['total_s'] for x in r if x['total_s'])
        p95 = t[min(len(t) - 1, int(0.95 * len(t)))] if t else 0
        print(f'{lang:>4} {len(r):3d}  {statistics.mean(x["accuracy"] for x in r):7.3f}  '
              f'{sum(x["accuracy"] >= 0.80 for x in r) / len(r):7.0%}  '
              f'{statistics.median(t) if t else 0:8.2f}s {p95:8.2f}s  {",".join(sorted({str(x["model"]) for x in r}))}')
    print(f'raw results: {out}')


if __name__ == '__main__':
    main()
