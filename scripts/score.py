#!/usr/bin/env python3
"""自审打分：不靠别的 AI 判卷，直接从画面和音轨量出动画参数，按参数差给复刻打分。
用法: score.py --ref ref.mp4 --ref-in 1 --ref-out 7 --ours ours.mp4 [--ours-in 0] --out work/E001/r1
产出: score.json（六项 0–5 分 + 每项的实测参数 + 改法提示）、params.png（参考/复刻的参数曲线对照）

六项和量法（都是从像素/波形算的，不看内容）：
  运镜轨迹  motion_curve 的缩放/平移曲线，逐帧误差
  时间节奏  画面变化能量的峰（= 元素出现/动作发生的时刻）对齐误差 + 静止占比
  缓动手感  每段运镜的速度曲线形状相关性（缓出急停 vs 线性 vs 缓入缓出）
  高亮样式  高饱和像素（荧光/描边/标签）的色相分布和面积随时间变化
  转场      硬切/过渡的时刻和时长
  声音卡点  音频起音点对齐（±80ms 算命中）
另加一项「画面设计」（单独 0–5 分，不进动效 30 分，但过线也要 ≥4）：
  版式      均匀抽 12 帧，比内容落在画面哪里（6×6 格的边缘密度分布 + 视觉重心）
  配色      同样的帧，比色彩分布（色相×饱和×明度 108 格直方图交集）和整体明暗
  量不了的：字号层级、材质质感（纯色卡 vs 渐变/高光/颗粒），这两样还得 AI 看全分辨率帧
"""
import argparse, json, os, subprocess, shutil
import numpy as np
from PIL import Image, ImageDraw
import motion_curve as mc

FF = mc.FF
FPS = 30

def rgb_frames(path, t0, dur, w=160, h=90):
    raw = subprocess.run([FF, '-loglevel', 'error', '-ss', str(t0), '-t', str(dur), '-i', path, '-vf',
                          f'fps={FPS},scale={w}:{h},format=rgb24', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32)

def audio_onsets(path, t0, dur, sr=16000):
    """起音点：每 10ms 的响度（dB）对 20ms 前的上升量，取局部峰"""
    raw = subprocess.run([FF, '-loglevel', 'error', '-ss', str(t0), '-t', str(dur), '-i', path, '-vn', '-ac', '1', '-ar', str(sr),
                          '-f', 's16le', '-'], capture_output=True).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    hop = sr // 100; n = len(x) // hop
    if n < 30: return []
    db = 20 * np.log10(np.sqrt(np.array([np.mean(x[i * hop:(i + 1) * hop] ** 2) for i in range(n)]) + 1e-9))
    fl = np.maximum(db[2:] - db[:-2], 0); thr = max(3.0, np.percentile(fl, 85)); out = []
    for i in range(1, len(fl) - 1):
        if fl[i] >= thr and fl[i] >= fl[i - 1] and fl[i] >= fl[i + 1] and db[i + 2] > -50:
            if not out or (i + 1) / 100 - out[-1] > 0.12: out.append(round((i + 1) / 100, 2))
    return out

def visual_params(path, t0, dur):
    f = rgb_frames(path, t0, dur)
    g = f.mean(axis=3)
    act = np.r_[0, np.abs(np.diff(g, axis=0)).mean(axis=(1, 2))]           # 每帧画面变化量
    mx, mn = f.max(axis=3), f.min(axis=3)
    sat = (mx - mn) / (mx + 1e-6)
    acc = (sat > 0.55) & (mx > 120)                                          # 高饱和亮色 = 荧光/描边/标签
    area = acc.mean(axis=(1, 2))
    r, gg, b = f[..., 0], f[..., 1], f[..., 2]
    hue = (np.degrees(np.arctan2(np.sqrt(3) * (gg - b), 2 * r - gg - b)) + 360) % 360
    hh = np.histogram(hue[acc], bins=12, range=(0, 360))[0].astype(float)
    hh = hh / hh.sum() if hh.sum() else hh
    return dict(act=act, area=area, hue_hist=hh)

def design_params(path, t0, dur, n=12):
    f = rgb_frames(path, t0, dur, w=192, h=108); idx = np.linspace(0, len(f) - 1, n).astype(int); out = []
    for k in idx:
        im = f[k]; g = im.mean(axis=2)
        e = np.abs(np.diff(g, axis=1))[:-1] + np.abs(np.diff(g, axis=0))[:, :-1]
        H, W = e.shape; grid = e[:H // 6 * 6, :W // 6 * 6].reshape(6, H // 6, 6, W // 6).mean(axis=(1, 3)); grid = grid / (grid.sum() + 1e-6)
        ys, xs = np.mgrid[0:H, 0:W]; tot = e.sum() + 1e-6; cen = (float((xs * e).sum() / tot / W), float((ys * e).sum() / tot / H))
        mx, mn = im.max(axis=2), im.min(axis=2); sat = (mx - mn) / (mx + 1e-6); val = mx / 255
        r, gg, b = im[..., 0], im[..., 1], im[..., 2]
        hue = (np.degrees(np.arctan2(np.sqrt(3) * (gg - b), 2 * r - gg - b)) + 360) % 360
        hb = np.where(sat < 0.15, 0, (hue // 30).astype(int) + 1)            # 低饱和单独一格（黑白灰）
        code = hb * 9 + np.minimum((sat * 3).astype(int), 2) * 3 + np.minimum((val * 3).astype(int), 2)
        hist = np.bincount(code.ravel().astype(int), minlength=13 * 9).astype(float); hist /= hist.sum()
        out.append(dict(grid=grid, cen=cen, hist=hist, lum=float(g.mean() / 255)))
    return out

def peaks(sig, k=2.5, gap=0.2):
    if len(sig) < 3: return []
    base = np.median(sig); mad = np.median(np.abs(sig - base)) + 1e-6; thr = base + k * 1.4826 * mad
    out = []
    for i in range(1, len(sig) - 1):
        if sig[i] > thr and sig[i] >= sig[i - 1] and sig[i] >= sig[i + 1]:
            if not out or i / FPS - out[-1] > gap: out.append(round(i / FPS, 3))
    return out

def match(a, b, tol):
    """a=参考事件 b=复刻事件 → (命中率 F1, 平均偏差秒, 每个参考事件的偏差)"""
    if not a and not b: return 1.0, 0.0, []
    if not a or not b: return 0.0, None, []
    used, offs = set(), []
    for t in a:
        j = min((j for j in range(len(b)) if j not in used), key=lambda j: abs(b[j] - t), default=None)
        if j is not None and abs(b[j] - t) <= tol: used.add(j); offs.append(round(b[j] - t, 3))
        else: offs.append(None)
    hit = sum(o is not None for o in offs); p = hit / len(b); r = hit / len(a)
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    m = float(np.mean([abs(o) for o in offs if o is not None])) if hit else None
    return f1, m, offs

def lin(v, good, bad):
    """误差 v：≤good 得 5，≥bad 得 0，中间线性"""
    if v is None: return 0.0
    return float(np.clip(5 * (bad - v) / (bad - good), 0, 5))

def speed(c):
    s = np.array([x['scale'] for x in c]); dx = np.array([x['dx'] for x in c]); cut = np.array([x['cut'] for x in c])
    v = np.r_[0, np.abs(np.diff(np.log(s))) * 4 + np.abs(np.diff(dx))]; v[cut] = 0
    return v

def move_events(c):
    """运镜起步/停稳时刻：速度越过阈值的上下沿"""
    v = np.convolve(speed(c), np.ones(3) / 3, 'same'); mov = v > max(0.004, 0.25 * np.percentile(v, 95))
    return [round(k / FPS, 3) for k in range(1, len(mov)) if mov[k] != mov[k - 1]]

def merge(*lists, gap=0.1):
    out = []
    for t in sorted(t for l in lists for t in l):
        if not out or t - out[-1] > gap: out.append(t)
    return out

def score(ref, ref_in, ref_out, ours, ours_in):
    d = ref_out - ref_in
    cr, co = mc.curve(ref, ref_in, d), mc.curve(ours, ours_in, d)
    n = min(len(cr), len(co)); cr, co = cr[:n], co[:n]
    vr, vo = visual_params(ref, ref_in, d), visual_params(ours, ours_in, d)
    m = min(len(vr['act']), len(vo['act']))
    res, fix = {}, []

    # 1 运镜轨迹：缩放取 log 比较（1.5x 和 1.65x 差 0.095），平移按画宽比例
    ls = np.abs(np.log([x['scale'] for x in cr]) - np.log([x['scale'] for x in co]))
    ddx = np.abs(np.array([x['dx'] for x in cr]) - np.array([x['dx'] for x in co]))
    e_cam = float(np.mean(ls) + np.mean(ddx))
    res['运镜轨迹'] = dict(score=lin(e_cam, 0.03, 0.30), err=round(e_cam, 3),
                       ref_peak=round(max(x['scale'] for x in cr), 2), ours_peak=round(max(x['scale'] for x in co), 2))
    if res['运镜轨迹']['score'] < 4:
        k = int(np.argmax(ls + ddx)); fix.append(f"运镜：{cr[k]['t']}s 差最大，参考 scale={cr[k]['scale']} dx={cr[k]['dx']}，复刻 scale={co[k]['scale']} dx={co[k]['dx']}")

    # 2 时间节奏：画面变化峰对齐 + 静止占比
    pr = merge(peaks(vr['act'][:m]), move_events(cr)); po = merge(peaks(vo['act'][:m]), move_events(co))
    f1, off, offs = match(pr, po, 0.2)
    still = lambda a: float(np.mean(a[1:m] < max(0.6, np.percentile(a[1:m], 30) * 0.5)))
    sr_, so_ = still(vr['act']), still(vo['act'])
    res['时间节奏'] = dict(score=round(0.7 * 5 * f1 + 0.3 * lin(abs(sr_ - so_), 0.05, 0.4), 2), events_ref=pr, events_ours=po,
                       offsets=offs, still_ref=round(sr_, 2), still_ours=round(so_, 2))
    for t, o in zip(pr, offs):
        if o is None: fix.append(f"节奏：参考 {t}s 有动作，复刻 ±0.2s 内没有")
        elif abs(o) > 0.07: fix.append(f"节奏：参考 {t}s 的动作，复刻{'晚' if o > 0 else '早'} {abs(o):.2f}s")

    # 3 缓动手感：速度曲线形状（相关系数）
    sr2, so2 = speed(cr), speed(co)
    k5 = np.ones(5) / 5; sr2, so2 = np.convolve(sr2, k5, 'same'), np.convolve(so2, k5, 'same')
    corr = float(np.corrcoef(sr2, so2)[0, 1]) if sr2.std() > 1e-5 and so2.std() > 1e-5 else (1.0 if sr2.std() <= 1e-5 and so2.std() <= 1e-5 else 0.0)
    res['缓动手感'] = dict(score=lin(1 - corr, 0.1, 0.9), speed_corr=round(corr, 2))
    if res['缓动手感']['score'] < 4: fix.append(f"缓动：速度曲线相关 {corr:.2f}，看 params.png 第 3 栏，对齐加速/刹车位置")

    # 4 高亮样式：亮色色相分布 + 面积曲线
    hd = float(0.5 * np.abs(vr['hue_hist'] - vo['hue_hist']).sum())
    ar, ao = vr['area'][:m], vo['area'][:m]
    ad = float(np.mean(np.abs(ar - ao)) / (np.mean(ar) + np.mean(ao) + 1e-4))
    res['高亮样式'] = dict(score=round(0.5 * lin(hd, 0.1, 0.8) + 0.5 * lin(ad, 0.1, 0.8), 2), hue_dist=round(hd, 2), area_dist=round(ad, 2),
                       hue_ref=int(np.argmax(vr['hue_hist']) * 30 + 15), hue_ours=int(np.argmax(vo['hue_hist']) * 30 + 15))
    if res['高亮样式']['score'] < 4: fix.append(f"高亮：主色相 参考 {res['高亮样式']['hue_ref']}° / 复刻 {res['高亮样式']['hue_ours']}°，面积差 {ad:.0%}")

    # 5 转场：硬切时刻 + 大变化窗口时长
    cut_r = [x['t'] for x in cr if x['cut']]; cut_o = [x['t'] for x in co if x['cut']]
    cf1, _, coffs = match(cut_r, cut_o, 0.1)
    big = lambda a: float(np.sum(a[1:m] > np.percentile(a[1:m], 90))) / FPS
    res['转场'] = dict(score=round(0.7 * 5 * cf1 + 0.3 * lin(abs(big(vr['act']) - big(vo['act'])), 0.05, 0.5), 2), cuts_ref=cut_r, cuts_ours=cut_o)
    for t, o in zip(cut_r, coffs):
        if o is None: fix.append(f"转场：参考 {t}s 有切点/过渡，复刻没对上")

    # 6 声音卡点
    # 只算「卡在画面动作上」的起音（±0.1s 内有画面事件）。参考起音太密（>3 个/秒，多半有口播或鼓点 BGM）时
    # 音效和人声分不开，这一项标「测不了」不计分，交给人听（或先用人声分离工具把口播去掉再测）。
    raw_r, raw_o = audio_onsets(ref, ref_in, d), audio_onsets(ours, ours_in, d)
    sync = lambda ons, ev: [t for t in ons if any(abs(t - e) <= 0.1 for e in ev)]
    if len(raw_r) / d > 3:
        res['声音卡点'] = dict(score=None, note=f'参考起音 {len(raw_r) / d:.1f} 个/秒，口播/BGM 太密，自动测不了，需人工听', hits_ours=sync(raw_o, po))
    else:
        ar_, ao_ = sync(raw_r, pr), sync(raw_o, po)
        sf1, soff, soffs = match(ar_, ao_, 0.08)
        res['声音卡点'] = dict(score=round(5 * sf1, 2), hits_ref=ar_, hits_ours=ao_)
        for t, o in zip(ar_, soffs):
            if o is None: fix.append(f"声音：参考 {t}s 的动作上卡了一声，复刻 ±80ms 内没有")

    # 7 画面设计（单独计分）：版式 + 配色
    dr, do = design_params(ref, ref_in, d), design_params(ours, ours_in, d)
    lay = float(np.mean([1 - 0.5 * np.abs(a['grid'] - b['grid']).sum() for a, b in zip(dr, do)]))      # 内容分布重合度 0–1
    cen = float(np.mean([np.hypot(a['cen'][0] - b['cen'][0], a['cen'][1] - b['cen'][1]) for a, b in zip(dr, do)]))
    col = float(np.mean([np.minimum(a['hist'], b['hist']).sum() for a, b in zip(dr, do)]))           # 色彩分布重合度 0–1
    lum = float(np.mean([abs(a['lum'] - b['lum']) for a, b in zip(dr, do)]))
    s_lay = 0.6 * lin(1 - lay, 0.35, 0.7) + 0.4 * lin(cen, 0.05, 0.25)   # 换了内容 + 运镜大时重合度天然只有 0.6 左右；阈值按 E001 定，样本少
    s_col = 0.6 * lin(1 - col, 0.25, 0.75) + 0.4 * lin(lum, 0.04, 0.3)
    design = dict(score=round(0.5 * s_lay + 0.5 * s_col, 2), 版式=round(s_lay, 2), 配色=round(s_col, 2), layout_overlap=round(lay, 2),
                  centroid_dist=round(cen, 3), color_overlap=round(col, 2), lum_ref=round(np.mean([a['lum'] for a in dr]), 2), lum_ours=round(np.mean([b['lum'] for b in do]), 2))
    if s_lay < 4:
        k = int(np.argmax([0.5 * np.abs(a['grid'] - b['grid']).sum() for a, b in zip(dr, do)])); t = round(k * d / (len(dr) - 1), 2)
        fix.append(f"版式：{t}s 内容位置差最大，参考重心 ({dr[k]['cen'][0]:.2f},{dr[k]['cen'][1]:.2f})，复刻 ({do[k]['cen'][0]:.2f},{do[k]['cen'][1]:.2f})（0–1，左上为 0）")
    if s_col < 4: fix.append(f"配色：色彩分布重合 {col:.0%}，整体亮度 参考 {design['lum_ref']} / 复刻 {design['lum_ours']}")

    got = [v['score'] for v in res.values() if v['score'] is not None]
    total = round(sum(got) / len(got) * 6, 1)          # 有测不了的项时按已测项折算到 30 分
    passed = all(x >= 4 for x in got) and design['score'] >= 4
    return dict(total=total, measured=len(got), passed=passed, design=design, scores={k: (None if v['score'] is None else round(v['score'], 1)) for k, v in res.items()},
                detail=res, fix=fix[:10],
                _plot=(cr, co, vr, vo, m))

def plot(cr, co, vr, vo, m, fp):
    W, H, P = 1200, 1000, 50; im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im); f = mc.font(16)
    rows = [('缩放', [x['scale'] for x in cr], [x['scale'] for x in co]), ('水平平移', [x['dx'] for x in cr], [x['dx'] for x in co]),
            ('运镜速度', speed(cr), speed(co)), ('画面变化', vr['act'][:m], vo['act'][:m]), ('高亮面积', vr['area'][:m], vo['area'][:m])]
    h = (H - P * (len(rows) + 1)) // len(rows)
    for i, (name, a, b) in enumerate(rows):
        top = P + i * (h + P); lo = float(min(np.min(a), np.min(b))); hi = float(max(np.max(a), np.max(b))); hi = hi if hi > lo else lo + 1
        d.rectangle([P, top, W - P, top + h], outline=(190, 190, 190)); d.text((P, top - 22), f'{name}   黑=参考 橙=复刻', fill='black', font=f)
        for s, col in [(a, (0, 0, 0)), (b, (255, 140, 0))]:
            T = max(len(s) - 1, 1)
            d.line([(P + k / T * (W - 2 * P), top + h - (float(v) - lo) / (hi - lo) * h) for k, v in enumerate(s)], fill=col, width=2)
    im.save(fp)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--ref', required=True); p.add_argument('--ref-in', type=float, default=0); p.add_argument('--ref-out', type=float, required=True)
    p.add_argument('--ours', required=True); p.add_argument('--ours-in', type=float, default=0); p.add_argument('--out', required=True)
    a = p.parse_args(); os.makedirs(a.out, exist_ok=True)
    r = score(a.ref, a.ref_in, a.ref_out, a.ours, a.ours_in)
    plot(*r.pop('_plot'), os.path.join(a.out, 'params.png'))
    json.dump(r, open(os.path.join(a.out, 'score.json'), 'w'), ensure_ascii=False, indent=1, default=float)
    print(f"动效 {r['total']}/30（{r['measured']} 项实测）  {'✅ 过线' if r['passed'] else '未过线'}  " + '  '.join(f'{k} {"测不了" if v is None else v}' for k, v in r['scores'].items())
          + f"  ｜ 画面设计 {r['design']['score']:.1f}/5（版式 {r['design']['版式']:.1f} 配色 {r['design']['配色']:.1f}）")
    for x in r['fix']: print('  -', x)
