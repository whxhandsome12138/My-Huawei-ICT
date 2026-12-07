# -*- coding: utf-8 -*-
"""生成自签证书（给 deploy/windows/tls_proxy.py 做 HTTPS 用）。

为什么需要它：
    浏览器只在「安全上下文」里提供 navigator.mediaDevices —— https，或 localhost/127.0.0.1。
    队友从 http://26.146.64.1:3300 打开页面时没有麦克风，必须先有一个 https 入口。

证书里会把常见访问地址都写进 SAN（IP + localhost），换一台机器只要地址在列表里就不用重签。
私钥只落本机 deploy/tls/，不提交仓库（.gitignore 已排除）。

用法：
    python tools/make_tls_cert.py                          # 默认地址集合
    python tools/make_tls_cert.py --ip 192.168.1.20        # 追加地址（可多次）
    python tools/make_tls_cert.py --days 730
"""
from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_IPS = [
    "127.0.0.1",
    "26.146.64.1",
    "100.81.23.253",
    "192.168.138.1",
    "192.168.183.1",
    "192.168.137.1",
    "10.200.213.181",
]

OUT_DIR = Path(__file__).resolve().parents[1] / "deploy" / "tls"


def build(ips: list[str], days: int, out_dir: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Liaoyu Youfang"),
            x509.NameAttribute(NameOID.COMMON_NAME, "liaoyu-nexent"),
        ]
    )

    sans: list[x509.GeneralName] = [x509.DNSName("localhost")]
    for raw in ips:
        ip = ipaddress.ip_address(raw)
        sans.append(x509.IPAddress(ip))
    sans.append(x509.IPAddress(ipaddress.ip_address("::1")))

    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    key_path = out_dir / "server.key"
    crt_path = out_dir / "server.crt"
    der_path = out_dir / "server.cer"

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    der_path.write_bytes(cert.public_bytes(serialization.Encoding.DER))

    print(f"[tls] key  {key_path}  {key_path.stat().st_size} B")
    print(f"[tls] crt  {crt_path}  {crt_path.stat().st_size} B")
    print(f"[tls] der  {der_path}  {der_path.stat().st_size} B  ← 双击安装到「受信任的根证书颁发机构」")
    print(f"[tls] 有效期 {days} 天；SAN:")
    for name in sans:
        print(f"        {name.value}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", action="append", default=[], help="追加一个地址，可重复")
    ap.add_argument("--days", type=int, default=825)
    ap.add_argument("--out", default=str(OUT_DIR))
    args = ap.parse_args()

    ips = list(dict.fromkeys(DEFAULT_IPS + args.ip))
    build(ips, args.days, Path(args.out))


if __name__ == "__main__":
    main()