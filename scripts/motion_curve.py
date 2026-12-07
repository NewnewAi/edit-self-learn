#!/usr/bin/env python3
"""测运镜曲线：逐帧估计画面相对镜头首帧的缩放倍数和平移，参考和复刻各测一条。只依赖 numpy + PIL + ffmpeg。
方法：相邻两帧，在一组缩放候选里把前一帧按中心缩放，用相位相关求平移，取相关峰最高的(缩放, 平移)；逐帧累乘。
峰值太低 = 硬切/转场，标 cut 并从新镜头首帧重新起算。
用法: motion_curve.py --ref ref.mp4 --ref-in 1 --ref-out 7 [--ours ours.mp4 --ours-in 0] --out work/E001/r1
产出: motion.json（每帧 t / scale / dx / dy / cut，dx dy 单位 = 画宽比例，正 = 内容往右/下移）、motion.png
这是客观数，用来核对大模型看帧说的「推到 150%」「0.6s 缓出」对不对。纯文字/大色块画面特征少，数会抖，看趋势。
"""
import argparse, json, os, shutil, subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFont
FF = os.environ.get('FFMPEG') or shutil.which('ffmpeg') or 'ffmpeg'
FONT = os.environ.get('CJK_FONT', '')  # 任意中文字体路径（如 NotoSansSC-Bold.otf）；不设就用 PIL 默认字体，标签可能不显示中文

def font(size):
    try: return ImageFont.truetype(FONT, size) if FONT else ImageFont.load_default(size)
    except Exception: return ImageFont.load_default()
GW, GH = 256, 144
SCALES = np.round(np.arange(0.95, 1.0801, 0.005), 4)

def frames(path, t0, dur):
    raw = subprocess.run([FF, '-loglevel', 'error', '-ss', str(t0), '-t', str(dur), '-i', path, '-vf',
                          f'fps=30,scale={GW}:{GH},format=gray', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, GH, GW).astype(np.float32)

WIN = np.outer(np.hanning(GH), np.hanning(GW)).astype(np.float32)

def zoom(img, s):  # 以中心缩放 s 倍（s>1 = 放大，相当于镜头推近）
    im = Image.fromarray(img); w, h = GW / s, GH / s
    return np.asarray(im.transform((GW, GH), Image.EXTENT, ((GW - w) / 2, (GH - h) / 2, (GW + w) / 2, (GH + h) / 2), Image.BILINEAR), np.float32)

def phase(a, b):
    a = (a - a.mean()) * WIN; b = (b - b.mean()) * WIN
    F = np.fft.fft2(a) * np.conj(np.fft.fft2(b)); F /= np.abs(F) + 1e-6
    r = np.fft.ifft2(F).real; i = np.unravel_index(np.argmax(r), r.shape)
    dy, dx = [v if v <= n // 2 else v - n for v, n in zip(i, r.shape)]
    return r[i], -dx, -dy

def curve(path, t0, dur):
    fs = frames(path, t0, dur); out = []; S, X, Y = 1.0, 0.0, 0.0
    for k, f in enumerate(fs):
        cut = False
        if k:
            # 先粗搜（步长 0.01），再在最优值 ±0.005 细搜
            peak, dx, dy, s = max(((*phase(zoom(fs[k - 1], s), f), s) for s in SCALES[::2]), key=lambda x: x[0])
            peak, dx, dy, s = max([(peak, dx, dy, s)] + [(*phase(zoom(fs[k - 1], s2), f), s2) for s2 in (s - 0.005, s + 0.005)], key=lambda x: x[0])
            if peak < 0.08 or np.abs(f - fs[k - 1]).mean() > 40: cut = True; S, X, Y = 1.0, 0.0, 0.0
            else: S *= s; X = X * s + dx; Y = Y * s + dy
        out.append(dict(t=round(k / 30, 3), scale=round(S, 4), dx=round(X / GW, 4), dy=round(Y / GW, 4), cut=cut))
    return out

def plot(ref, ours, fp):
    W, H, P = 1200, 760, 60; im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im); f = font(18)
    allp = ref + ours; T = max(x['t'] for x in allp) or 1
    half = (H - 3 * P) // 2
    panels = [('scale', min(0.9, min(x['scale'] for x in allp)), max(1.2, max(x['scale'] for x in allp)), P, '缩放倍数（相对镜头首帧）'),
              ('dx', min(-0.3, min(x['dx'] for x in allp)), max(0.3, max(x['dx'] for x in allp)), 2 * P + half, '水平平移（画宽比例，负=镜头往右摇）')]
    for key, lo, hi, top, name in panels:
        xy = lambda t, v: (P + t / T * (W - 2 * P), top + half - (v - lo) / (hi - lo) * half)
        d.rectangle([P, top, W - P, top + half], outline=(180, 180, 180))
        d.text((P, top - 26), f'{name}   黑=参考  橙=复刻   范围 {lo:.2f}–{hi:.2f}', fill='black', font=f)
        for data, col in [(ref, (0, 0, 0)), (ours, (255, 140, 0))]:
            seg = []
            for x in data:
                if x['cut']:
                    if len(seg) > 1: d.line(seg, fill=col, width=3)
                    px = xy(x['t'], lo)[0]; d.line([px, top, px, top + half], fill=col, width=1); seg = []
                seg.append(xy(x['t'], x[key]))
            if len(seg) > 1: d.line(seg, fill=col, width=3)
    for s in np.arange(0, T + 0.01, 0.5): d.text((P + s / T * (W - 2 * P) - 10, H - P + 12), f'{s:g}s', fill='black', font=f)
    im.save(fp)

def summary(c):
    shots, cur = [], [c[0]]
    for x in c[1:]:
        if x['cut']: shots.append(cur); cur = [x]
        else: cur.append(x)
    shots.append(cur)
    res = []
    for s in shots:
        if len(s) <= 3: continue
        sc = [x['scale'] for x in s]; k = int(np.argmax(sc))
        res.append(f"{s[0]['t']:.2f}–{s[-1]['t']:.2f}s  缩放峰 {sc[k]:.2f}（{s[k]['t']:.2f}s）  末 {sc[-1]:.2f}  横移 {s[-1]['dx']:+.2f}")
    return res

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--ref', required=True); p.add_argument('--ref-in', type=float, default=0); p.add_argument('--ref-out', type=float, required=True)
    p.add_argument('--ours'); p.add_argument('--ours-in', type=float, default=0); p.add_argument('--out', required=True)
    a = p.parse_args(); os.makedirs(a.out, exist_ok=True); d = a.ref_out - a.ref_in
    r = curve(a.ref, a.ref_in, d); o = curve(a.ours, a.ours_in, d) if a.ours else []
    json.dump(dict(ref=r, ours=o), open(os.path.join(a.out, 'motion.json'), 'w'))
    plot(r, o, os.path.join(a.out, 'motion.png'))
    for name, c in [('参考', r), ('复刻', o)]:
        if c: print(name, *summary(c), sep='\n  ')
