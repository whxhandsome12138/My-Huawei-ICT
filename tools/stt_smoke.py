r"""语音转写冒烟：直连 app/stt.py，再打一遍部署副本的 /api/stt。

用法：
    python repo\tools\stt_smoke.py                        # 只测直连（默认音频 media_share\voice_note.wav）
    python repo\tools\stt_smoke.py 某段.wav
    python repo\tools\stt_smoke.py --server http://127.0.0.1:9740 --code LYF-XXXX-XXXX

直连部分要 DashScope key（见 app/stt.py:key()）；打服务那段还要一个能登录的邀请码。
断言：直连出非空文本；服务端真 WAV 200、错 Content-Type 415、假 WAV 415、无 Cookie 401。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "app")
sys.path.insert(0, APP)

DEFAULT_WAV = os.path.join(
    os.path.dirname(os.path.dirname(HERE)), "media_share", "voice_note.wav"
)

fails = []


def check(name, ok, detail=""):
    print(f"  [{'ok' if ok else 'FAIL'}] {name}{(' — ' + str(detail)) if detail else ''}")
    if not ok:
        fails.append(name)


def parse_args(argv):
    wav, server, code = DEFAULT_WAV, "", ""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--server":
            i += 1
            server = argv[i].rstrip("/")
        elif a == "--code":
            i += 1
            code = argv[i]
        else:
            wav = a
        i += 1
    return wav, server, code


def post(url, body, headers, timeout=180):
    req = urllib.request.Request(url, data=body, method="POST")
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def main():
    wav, server, code = parse_args(sys.argv[1:])
    if not os.path.exists(wav):
        print(f"音频不存在：{wav}")
        return 2
    raw = open(wav, "rb").read()
    print(f"音频 {wav}  {len(raw):,} B")

    import stt

    print("1) 直连 stt.transcribe()")
    if not stt.key():
        check("找到 DashScope key", False, "没有 LYF_STT_KEY / app/data/stt_key.txt / %TEMP%\\stt_key.txt")
    else:
        check("找到 DashScope key", True, stt.key()[:10] + "…")
        t0 = time.time()
        try:
            res = stt.transcribe(raw)
            check("转写返回文本", bool(res["text"]), f"{time.time() - t0:.1f} s，{res['seconds']} s 音频")
            print("     文本：" + res["text"])
            check("带 language / emotion", bool(res.get("language")), f"{res.get('language')} / {res.get('emotion')}")
        except stt.SttError as e:
            check("转写返回文本", False, f"{e.code} {e.message}")

    if not server:
        print("2) 跳过 /api/stt（没给 --server）")
    elif not code:
        print("2) 跳过 /api/stt（没给 --code）")
    else:
        print(f"2) 部署副本 {server}/api/stt")
        st, hdrs, body = post(server + "/api/login", json.dumps({"code": code}).encode(),
                              {"Content-Type": "application/json"})
        check("邀请码登录", st == 200, st)
        if st != 200:
            return 1
        cookie = (hdrs.get("Set-Cookie") or "").split(";")[0]
        check("拿到会话 Cookie", cookie.startswith("app_session="), cookie[:24] + "…")

        t0 = time.time()
        st, _, body = post(server + "/api/stt", raw,
                           {"Content-Type": "audio/wav", "Cookie": cookie})
        ok = st == 200
        detail = f"{time.time() - t0:.1f} s"
        if ok:
            j = json.loads(body)
            detail += f"，{j.get('ms')} ms，{len(j.get('text') or '')} 字"
            print("     文本：" + (j.get("text") or ""))
        else:
            detail += f"，{body[:120]!r}"
        check("真 WAV → 200", ok, detail)
        if ok:
            check("文本非空", bool(j.get("text")), len(j.get("text") or ""))

        st, _, body = post(server + "/api/stt", b"{}",
                           {"Content-Type": "application/json", "Cookie": cookie})
        check("错 Content-Type → 415", st == 415, f"{st} {body[:80]!r}")

        st, _, body = post(server + "/api/stt", b"not a wave file at all",
                           {"Content-Type": "audio/wav", "Cookie": cookie})
        check("假 WAV → 415", st == 415, f"{st} {body[:80]!r}")

        st, _, body = post(server + "/api/stt", raw, {"Content-Type": "audio/wav"})
        check("无 Cookie → 401", st == 401, f"{st} {body[:80]!r}")

    print(f"\n{'全部通过' if not fails else '失败：' + ', '.join(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())