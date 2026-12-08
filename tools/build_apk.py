"""不装 Gradle，直接用 Android SDK 的 aapt2 / javac / d8 / zipalign / apksigner 打一个 APK。

前置（一次性）：
    C:\\Android\\sdk 里有 platforms;android-34、build-tools;34.0.0、platform-tools
    JDK 17+（脚本会自动找 C:\\Program Files\\Java\\jdk-*）

跑法：
    python repo\\tools\\build_apk.py

产物：
    repo\\app\\dist\\lyf.apk       （后端 /apk/lyf.apk 就发这个）
签名用的 keystore 在 C:\\Android\\keystore\\lyf-debug.keystore（首次自动生成）。
换 keystore 后旧 APK 不能覆盖安装，只能卸载重装——发布前想清楚。

为什么要「暂存到 ASCII 目录再编」：aapt2 在 Windows 上打不开含中文的路径
（本仓库是 F:\\deepseek-harness\\华为ICT\\...），会报 failed to open directory。
所以先把源码拷到 C:\\Android\\build\\lyf 再编，最后把 APK 拷回仓库。
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PROJ = REPO / "app" / "android"
DIST = REPO / "app" / "dist"

MIN_SDK = 24
TARGET_SDK = 34
PKG = "com.lyf.app"


def env_path(*names: str, default: str = "") -> str:
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return default


SDK = Path(env_path("ANDROID_HOME", "ANDROID_SDK_ROOT", default=r"C:\Android\sdk"))
STAGE = Path(env_path("LYF_APK_STAGE", default=r"C:\Android\build\lyf"))
KEYSTORE = Path(env_path("LYF_KEYSTORE", default=r"C:\Android\keystore\lyf-debug.keystore"))


def find_java() -> Path:
    home = os.environ.get("JAVA_HOME")
    if home and (Path(home) / "bin" / "javac.exe").exists():
        return Path(home)
    for pat in (r"C:\Program Files\Java\jdk-*", r"C:\Program Files\Eclipse Adoptium\jdk-*",
                r"C:\Program Files\Microsoft\jdk-*"):
        for d in sorted(glob.glob(pat), reverse=True):
            if (Path(d) / "bin" / "javac.exe").exists():
                return Path(d)
    raise SystemExit("找不到 JDK（需要 javac）。装一个 JDK 17+ 再跑。")


def pick_build_tools() -> Path:
    root = SDK / "build-tools"
    if not root.is_dir():
        raise SystemExit("找不到 %s，先装 build-tools" % root)
    cands = [p for p in root.iterdir() if (p / "aapt2.exe").exists()]
    if not cands:
        raise SystemExit("%s 下没有可用的 aapt2.exe" % root)
    return sorted(cands, key=lambda p: [int(x) if x.isdigit() else 0 for x in p.name.split(".")])[-1]


def pick_platform() -> Path:
    root = SDK / "platforms"
    if not root.is_dir():
        raise SystemExit("找不到 %s，先装 platforms;android-%d" % (root, TARGET_SDK))
    want = root / ("android-%d" % TARGET_SDK)
    if (want / "android.jar").exists():
        return want
    cands = [p for p in root.iterdir() if (p / "android.jar").exists()]
    if not cands:
        raise SystemExit("%s 下没有 android.jar" % root)
    return sorted(cands)[-1]


def run(cmd: list[str], what: str, quiet: bool = True) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print("!! %s 失败 (exit %d)" % (what, r.returncode))
        print("   " + " ".join(str(c) for c in cmd))
        print((r.stdout or "")[-4000:])
        print((r.stderr or "")[-4000:])
        raise SystemExit(1)
    if not quiet and r.stdout:
        print(r.stdout.strip())
    return r.stdout or ""


def ensure_keystore(java: Path) -> None:
    if KEYSTORE.exists():
        return
    KEYSTORE.parent.mkdir(parents=True, exist_ok=True)
    keytool = java / "bin" / "keytool.exe"
    run([str(keytool), "-genkeypair", "-keystore", str(KEYSTORE), "-alias", "lyf",
         "-storepass", "android", "-keypass", "android", "-keyalg", "RSA", "-keysize", "2048",
         "-validity", "10000", "-dname", "CN=LYF, OU=Rehab, O=LYF, L=Shanghai, C=CN"],
        "生成 keystore")
    print("   新 keystore: %s" % KEYSTORE)


def add_dex(base_apk: Path, dex_file: Path, out_apk: Path) -> None:
    """把 classes.dex 塞进 aapt2 出的 apk；其余条目原样复制，保持 resources.arsc 不被压缩。"""
    with zipfile.ZipFile(base_apk) as src, zipfile.ZipFile(out_apk, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            dst.writestr(zi, data)
        zi = zipfile.ZipInfo("classes.dex", date_time=(2024, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_DEFLATED
        dst.writestr(zi, dex_file.read_bytes())


def main() -> int:
    java = find_java()
    bt = pick_build_tools()
    platform = pick_platform()
    android_jar = platform / "android.jar"
    aapt2 = bt / "aapt2.exe"
    zipalign = bt / "zipalign.exe"
    apksigner = bt / "apksigner.bat"
    d8 = bt / "d8.bat"

    for p in (aapt2, zipalign, apksigner, d8):
        if not p.exists():
            raise SystemExit("缺工具：%s" % p)

    # d8.bat / apksigner.bat 是批处理，靠 JAVA_HOME 找 java，必须写进进程环境
    os.environ["JAVA_HOME"] = str(java)
    os.environ["PATH"] = str(java / "bin") + os.pathsep + os.environ.get("PATH", "")

    print("SDK         %s" % SDK)
    print("build-tools %s" % bt.name)
    print("platform    %s" % platform.name)
    print("JDK         %s" % java)

    # ---- 暂存到纯 ASCII 路径（aapt2 在 Windows 上打不开中文路径）
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    shutil.copy2(PROJ / "AndroidManifest.xml", STAGE / "AndroidManifest.xml")
    shutil.copytree(PROJ / "res", STAGE / "res")
    shutil.copytree(PROJ / "src", STAGE / "src")
    build = STAGE / "build"
    (build / "gen").mkdir(parents=True)
    (build / "classes").mkdir(parents=True)
    (build / "dex").mkdir(parents=True)
    DIST.mkdir(parents=True, exist_ok=True)

    res_zip = build / "res.zip"
    run([str(aapt2), "compile", "--dir", str(STAGE / "res"), "-o", str(res_zip)], "aapt2 compile")

    base_apk = build / "base.apk"
    run([str(aapt2), "link", "-o", str(base_apk),
         "-I", str(android_jar),
         "--manifest", str(STAGE / "AndroidManifest.xml"),
         "--java", str(build / "gen"),
         "--min-sdk-version", str(MIN_SDK),
         "--target-sdk-version", str(TARGET_SDK),
         str(res_zip)], "aapt2 link")

    sources = sorted(glob.glob(str(STAGE / "src" / "**" / "*.java"), recursive=True))
    sources += sorted(glob.glob(str(build / "gen" / "**" / "*.java"), recursive=True))
    if not sources:
        raise SystemExit("没找到 Java 源码")
    run([str(java / "bin" / "javac.exe"), "-encoding", "UTF-8", "-source", "8", "-target", "8",
         "-nowarn", "-classpath", str(android_jar), "-d", str(build / "classes")] + sources,
        "javac")

    classes_jar = build / "classes.jar"
    with zipfile.ZipFile(classes_jar, "w") as z:
        for f in (build / "classes").rglob("*.class"):
            z.write(f, f.relative_to(build / "classes").as_posix())
    run([str(d8), "--lib", str(android_jar), "--min-api", str(MIN_SDK),
         "--output", str(build / "dex"), str(classes_jar)], "d8")

    dex = build / "dex" / "classes.dex"
    if not dex.exists():
        raise SystemExit("d8 没产出 classes.dex")

    unsigned = build / "unsigned.apk"
    add_dex(base_apk, dex, unsigned)

    aligned = build / "aligned.apk"
    run([str(zipalign), "-f", "-p", "4", str(unsigned), str(aligned)], "zipalign")

    ensure_keystore(java)
    signed = build / "lyf.apk"
    if signed.exists():
        signed.unlink()
    run([str(apksigner), "sign",
         "--ks", str(KEYSTORE), "--ks-key-alias", "lyf",
         "--ks-pass", "pass:android", "--key-pass", "pass:android",
         "--min-sdk-version", str(MIN_SDK),
         "--out", str(signed), str(aligned)], "apksigner sign")

    out = DIST / "lyf.apk"
    shutil.copy2(signed, out)

    verify = run([str(apksigner), "verify", "--verbose", "--print-certs", str(out)], "apksigner verify")
    badging = run([str(aapt2), "dump", "badging", str(out)], "aapt2 dump badging")

    size = out.stat().st_size
    print("\n签名校验：")
    for line in verify.splitlines():
        if line.startswith("Verified") or "SHA-256 digest" in line or line.startswith("Number of"):
            print("   " + line.strip())
    print("\n包信息：")
    for line in badging.splitlines():
        if line.startswith(("package:", "launchable-activity:", "uses-permission:", "sdkVersion")):
            print("   " + line.strip())
    print("\n产物  %s  (%.1f KB)" % (out, size / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())