# -*- coding: utf-8 -*-
"""给局域网地址发一张自签证书（只为解锁浏览器麦克风，不外传、不进仓库）。

为什么需要它：`getUserMedia` 只在「安全上下文」开放 —— https 或 127.0.0.1。
通过 `http://172.24.x.x:8000` 打开时手机上永远拿不到麦克风，除非这条地址变成 https。
自签证书能让手机在「高级 → 继续访问」之后把页面当成 https 页面，麦克风才可用。

用法：
  python make_cert.py                    # 按当前所有局域网 IP 生成/更新
  python make_cert.py --force            # 强制重做
  from make_cert import ensure_cert      # server.py 启动时调用（IP 变了会自动补）

产物：backend/certs/server.crt / server.key（.gitignore 忽略，别提交）
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
CERT_DIR = BACKEND_DIR / "certs"
CRT = CERT_DIR / "server.crt"
KEY = CERT_DIR / "server.key"


def lan_ips() -> list[str]:
    """本机所有非回环 IPv4，默认路由那条排最前（就是别人最容易连上的那条）。

    不能只用 socket.gethostbyname(hostname)：Windows 上常常返回回环地址。
    """
    ips: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    # 兜底再扫一遍网卡名（hostname 解析有时只给一个）。
    # 只认含 "IPv4" 的那一行：直接扫全文会把子网掩码（255.255.255.0）和网关也当成地址。
    try:
        out = subprocess.run(["ipconfig"], capture_output=True, text=True,
                             encoding="utf-8", errors="ignore", timeout=10).stdout
        for line in out.splitlines():
            if "IPv4" not in line:
                continue
            for token in line.replace(":", " ").split():
                parts = token.split(".")
                if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
                    continue
                if token.startswith(("127.", "169.254.", "255.")) or parts[3] in ("0", "255"):
                    continue
                if token not in ips:
                    ips.append(token)
    except Exception:
        pass
    return [ip for ip in ips if not ip.startswith("127.")] or ["127.0.0.1"]


def _openssl() -> str | None:
    """Git Bash 自带 openssl，但服务可能从 cmd / 计划任务起，PATH 里没有。"""
    found = shutil.which("openssl")
    if found:
        return found
    for cand in (r"C:\Program Files\Git\usr\bin\openssl.exe",
                 r"C:\Program Files (x86)\Git\usr\bin\openssl.exe"):
        if Path(cand).exists():
            return cand
    return None


def cert_covers(ips: list[str]) -> bool:
    """现有证书的 SAN 里是不是已经包含了这些 IP。"""
    if not (CRT.exists() and KEY.exists()):
        return False
    ossl = _openssl()
    if not ossl:
        return False
    try:
        txt = subprocess.run([ossl, "x509", "-in", str(CRT), "-noout", "-text"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="ignore", timeout=15).stdout
    except Exception:
        return False
    return all(ip in txt for ip in ips)


def ensure_cert(force: bool = False, quiet: bool = False):
    """保证 certs/ 下有一张覆盖当前局域网 IP 的证书。返回 (crt, key) 或 None。"""
    ips = lan_ips()
    if not force and cert_covers(ips):
        return CRT, KEY
    ossl = _openssl()
    if not ossl:
        if not quiet:
            print("[证书] 没找到 openssl，跳过 https（装 Git for Windows 即可自带）")
        return None
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    san = ",".join(["DNS:localhost", "IP:127.0.0.1"] + [f"IP:{ip}" for ip in ips])
    cmd = [ossl, "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-days", "825",
           "-nodes", "-keyout", str(KEY), "-out", str(CRT),
           "-subj", "/CN=shiguangji-lan",
           "-addext", f"subjectAltName={san}"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0 or not (CRT.exists() and KEY.exists()):
        if not quiet:
            print("[证书] 生成失败：" + (r.stderr or "")[-300:])
        return None
    if not quiet:
        print(f"[证书] 已生成（覆盖 {', '.join(ips)}）")
    return CRT, KEY


if __name__ == "__main__":
    got = ensure_cert(force="--force" in sys.argv)
    if got:
        print(f"  crt: {got[0]}\n  key: {got[1]}")
        print("  手机首次打开 https 地址时点「高级 → 继续访问」即可（自签证书没有第三方背书）")
    else:
        sys.exit(1)
