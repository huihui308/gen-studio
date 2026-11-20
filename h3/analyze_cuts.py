#!/usr/bin/env python3
"""对每段 H3 成片测「相对首帧的漂移」，给出安全取用区间。
判据：亮度漂移 |dY| <= 25 且 平均绝对差 <= 35 视为可用，超出的第一档就是切断点。"""
import subprocess, os, sys, json
import numpy as np
from PIL import Image

OUT = "/mnt/sdb1/soft/deploy-models/h3/outputs/wuxia"
GR  = "/mnt/sdb1/soft/deploy-models/qwen-image/out_wuxia/graded"
TIMES = [0.5,1.0,1.5,2.0,2.5,3.0,3.5,4.0,4.5,4.9]
DY_MAX, DIFF_MAX = 25.0, 35.0

TARGET = {"s01":2.53,"s02":2.50,"s03":1.50,"s04":2.00,"s05":1.50,
          "s06":2.00,"s07":1.00,"s08":2.00,"s09":2.50,"s10":2.48}

def frame(clip, t):
    p = f"/tmp/_cut_{os.path.basename(clip)}_{t}.png"
    subprocess.run(["ffmpeg","-v","error","-y","-ss",str(t),"-i",clip,"-frames:v","1",p], check=True)
    return Image.open(p).convert("YCbCr")

def analyze(tag):
    clip = f"{OUT}/{tag}_h3.mp4"
    srcp = f"{GR}/{tag}_graded.png"
    if not os.path.exists(clip): return None
    src = Image.open(srcp).convert("YCbCr")
    a = np.asarray(src, dtype=np.float32)
    rows, safe = [], 0.0
    for t in TIMES:
        f = frame(clip, t).resize(src.size, Image.LANCZOS)
        b = np.asarray(f, dtype=np.float32)
        diff = float(np.abs(a[...,0]-b[...,0]).mean())
        dy   = float(b[...,0].mean()-a[...,0].mean())
        ok = abs(dy) <= DY_MAX and diff <= DIFF_MAX
        rows.append({"t":t,"diff":round(diff,1),"dy":round(dy,1),"ok":ok})
        if ok: safe = t
        else: break
    tgt = TARGET.get(tag, 2.0)
    cut = min(safe if safe>0 else 1.0, 5.0)
    return {"shot":tag,"target":tgt,"safe":cut,"speed":round(tgt/cut,2),"rows":rows}

if __name__ == "__main__":
    tags = sys.argv[1:] or [f"s{i:02d}" for i in range(1,11)]
    res = {}
    for tag in tags:
        r = analyze(tag)
        if not r: continue
        res[tag] = r
        flag = "" if r["speed"] <= 1.25 else "  <-- 要放慢"
        print(f'{tag}  target {r["target"]:.2f}s  安全窗口 {r["safe"]:.1f}s  '
              f'时间缩放 {r["speed"]:.2f}x{flag}')
        print("      " + "  ".join(f'{x["t"]}:{x["diff"]:.0f}/{x["dy"]:+.0f}{"" if x["ok"] else "!"}' for x in r["rows"]))
    with open(f"{OUT}/cutlist.json","w") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print("\n写出", f"{OUT}/cutlist.json")
