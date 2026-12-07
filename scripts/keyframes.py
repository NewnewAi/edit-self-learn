#!/usr/bin/env python3
"""自己抽帧：按画面事件（运镜起步/停稳、元素出现、切点）自动抽关键帧，拼成一张带时间标注的总览图，
再加一份实测参数表，AI 看图 + 看数写拆解（spec.json），不需要另一个 AI 当老师。
用法: keyframes.py --video ref.mp4 --in 1.7 --out 6.8 --dir work/E001/spec
产出: keyframes.jpg（每个事件前/中/后 3 帧一行）、frames/（全分辨率关键帧 PNG，量像素坐标用）、measure.json（运镜曲线摘要、事件时刻、高亮主色、起音点）
"""
import argparse, json, os, subprocess
import numpy as np
from PIL import Image, ImageDraw
import motion_curve as mc
import score as sc

def grab(path, t, fp):
    subprocess.run([mc.FF, '-loglevel', 'error', '-y', '-ss', f'{t:.3f}', '-i', path, '-frames:v', '1', fp], check=True)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--video', required=True); p.add_argument('--in', dest='t0', type=float, default=0)
    p.add_argument('--out', dest='t1', type=float, required=True); p.add_argument('--dir', required=True)
    a = p.parse_args(); d = a.t1 - a.t0; fd = os.path.join(a.dir, 'frames'); os.makedirs(fd, exist_ok=True)
    c = mc.curve(a.video, a.t0, d); v = sc.visual_params(a.video, a.t0, d)
    ev = sc.merge(sc.peaks(v['act']), sc.move_events(c), [x['t'] for x in c if x['cut']])
    ons = sc.audio_onsets(a.video, a.t0, d)
    rows = []
    for t in ev:
        trio = []
        for dt in (-0.1, 0.0, 0.2):
            tt = min(max(t + dt, 0), d - 0.04); fp = os.path.join(fd, f't{tt:06.3f}.png')
            if not os.path.exists(fp): grab(a.video, a.t0 + tt, fp)
            trio.append((tt, fp))
        rows.append(trio)
    W = 400; f = mc.font(18); ims = []
    for trio in rows:
        row = []
        for tt, fp in trio:
            im = Image.open(fp).convert('RGB'); im = im.resize((W, int(im.height * W / im.width)))
            ImageDraw.Draw(im).rectangle([0, 0, 120, 26], fill='black'); ImageDraw.Draw(im).text((6, 3), f'{tt:.2f}s', fill='white', font=f)
            row.append(im)
        ims.append(row)
    if ims:
        h = ims[0][0].height; sheet = Image.new('RGB', (W * 3 + 8, (h + 4) * len(ims)), 'white')
        for i, row in enumerate(ims):
            for j, im in enumerate(row): sheet.paste(im, (j * (W + 4), i * (h + 4)))
        sheet.save(os.path.join(a.dir, 'keyframes.jpg'), quality=88)
    hue = int(np.argmax(v['hue_hist']) * 30 + 15) if v['hue_hist'].sum() else None
    m = dict(events=ev, shots=mc.summary(c), accent_hue_deg=hue, accent_area_max=round(float(v['area'].max()), 3),
             audio_onsets=ons, audio_onsets_per_sec=round(len(ons) / d, 1),
             still_ratio=round(float(np.mean(v['act'][1:] < max(0.6, np.percentile(v['act'][1:], 30) * 0.5))), 2))
    json.dump(m, open(os.path.join(a.dir, 'measure.json'), 'w'), ensure_ascii=False, indent=1)
    print(f"{len(ev)} 个事件：{ev}"); print(*m['shots'], sep='\n'); print('高亮主色相', hue, '° ｜ 起音', m['audio_onsets_per_sec'], '个/秒 ｜ 静止占比', m['still_ratio'])
