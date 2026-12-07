r"""语音识别链路冒烟：本机 WAV -> Nexent 后端 /voice/stt/ws -> DashScope。

用法：python repo\tools\stt_smoke.py [音频.wav]
要求：后端 STT 模型已配置（Qwen3-ASR realtime），且本机 9710 转发在跑。
注意：每帧 8192 字节（前端 ScriptProcessor 4096 样本，16 kHz/16 bit），
      用小帧（640 B）只会转写出前几个字。
"""
import os
import asyncio, json, sys, wave, time
import numpy as np
import websockets
KEY = os.environ.get("DASHSCOPE_API_KEY", "")
WAV = sys.argv[1] if len(sys.argv) > 1 else r"F:\deepseek-harness\华为ICT\_asr_short.wav"
URL = "ws://127.0.0.1:3300/api/voice/stt/ws"

def load(path):
    with wave.open(path, "rb") as w:
        ch, sw, fr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        a = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float32)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if fr != 16000:
        idx = np.linspace(0, len(a) - 1, int(len(a) * 16000 / fr))
        a = np.interp(idx, np.arange(len(a)), a)
    return a.astype("<i2").tobytes()

async def main():
    pcm = load(WAV)
    print("dur:", round(len(pcm) / 32000, 2))
    cfg = {"language": "zh", "api_key": KEY, "model": "qwen3-asr-flash-realtime",
           "base_url": "ws://192.168.138.1:9710/api-ws/v1/realtime"}
    t0 = time.time()
    async with websockets.connect(URL, open_timeout=10, ping_interval=None) as ws:
        await ws.send(json.dumps(cfg))
        print("ready:", (await asyncio.wait_for(ws.recv(), 8))[:40])
        for i in range(0, len(pcm), 8192):
            await ws.send(pcm[i:i + 8192])
            await asyncio.sleep(0.256)
        for _ in range(60):
            await ws.send(b"\x00" * 8192)
            await asyncio.sleep(0.256)
        end = time.time() + 10
        while time.time() < end:
            try:
                msg = await asyncio.wait_for(ws.recv(), 2)
            except asyncio.TimeoutError:
                break
            ev = json.loads(msg)
            mark = "FINAL" if ev.get("is_final") else ""
            print(f"  +{time.time()-t0:5.1f}s {mark:5} {ev.get('text') or str(msg)[:90]}")
asyncio.run(main())

