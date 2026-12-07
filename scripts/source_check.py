#!/usr/bin/env python3
"""来源初筛：这条参考片是人剪的（真实录屏 + 手工包装），还是代码模板做的（HTML/Remotion 重建界面）？
学去 AI 味只能跟人剪的学。代码模板做的片子，学得越像 AI 味越重。

程序只做初筛，看两个像素特征：
  硬边比例  强边缘里一步到位的硬边占多少。代码渲染的文字和卡片边缘锐利；录屏放大后会发虚
  底噪      平坦区域的细小起伏。真实录屏经过缩放和多次压缩，底噪更高；代码画面更干净
  判别分 = 硬边比例 − 0.13 × 底噪，大于 0.04 偏代码模板
v0.1 实测（实验性，只当旁证）：
  - 在作者剪辑库同一套截图上（10 条人剪、11 条代码模板），留一法判对 17/21。
  - 但直接从视频抽帧时底噪整体偏低，人剪的 E001 被误判成代码模板。抽帧方式一变，阈值就得重定。
所以定案靠 AI 按下面的清单看全分辨率帧（作者库里这一条最可靠）：
  1. 界面是真实录屏（像素发虚、有真实光标、数据真实），还是重新搭的仿制界面（文字过分锐利、布局过分整齐、数据是编的）
  2. 有没有代码模板的标志：胶囊进度条、等宽小标签（STEP 1、PROMPT 1/4）、整套统一的 CSS 卡片
  3. 运镜曲线（motion_curve.py）能不能被一条标准贝塞尔贴到 10px 以内；手 K 帧常有回弹和停顿
用法: source_check.py --video ref.mp4 [--in 0 --out 10]  或  source_check.py --frames 帧1.png 帧2.png ...
"""
import argparse, json, os, subprocess, tempfile, glob
import numpy as np
from PIL import Image
import motion_curve as mc

def feats(fp):
    im = Image.open(fp).convert('L'); im = im.resize((540, 960) if im.height > im.width else (960, 540))
    g = np.asarray(im, dtype=float)
    e = np.concatenate([np.abs(np.diff(g, axis=1)).ravel(), np.abs(np.diff(g, axis=0)).ravel()])
    strong = e[e > 20]; sharp = float(np.mean(strong > 80)) if len(strong) else 0.0
    h, w = g.shape; std = g[:h // 16 * 16, :w // 16 * 16].reshape(h // 16, 16, w // 16, 16).std(axis=(1, 3))
    quiet = std[(std > 0) & (std < 4)]; noise = float(np.median(quiet)) if len(quiet) else 0.0
    return sharp, noise

def judge(frames):
    f = np.array([feats(x) for x in frames]); sharp, noise = f.mean(axis=0); s = sharp - 0.13 * noise
    lean = '🤖 偏代码模板' if s > 0.04 else '✋ 偏人工剪辑'
    sure = '程序旁证，必须看帧定案'
    return dict(verdict=lean, confidence=sure, score=round(float(s), 3), sharp=round(float(sharp), 3), noise=round(float(noise), 2), frames=len(frames))

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--video'); p.add_argument('--in', dest='t0', type=float, default=0); p.add_argument('--out', dest='t1', type=float)
    p.add_argument('--frames', nargs='*'); p.add_argument('--json')
    a = p.parse_args()
    if a.frames: fr = a.frames
    else:
        d = tempfile.mkdtemp(); t1 = a.t1 or float(subprocess.run([(os.environ.get('FFPROBE') or __import__('shutil').which('ffprobe') or 'ffprobe'), '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.video],
                                                                   capture_output=True, text=True).stdout.strip())
        for k, t in enumerate(np.linspace(a.t0 + 0.3, t1 - 0.3, 8)):
            subprocess.run([mc.FF, '-loglevel', 'error', '-y', '-ss', f'{t:.2f}', '-i', a.video, '-frames:v', '1', f'{d}/f{k}.png'], check=True)
        fr = sorted(glob.glob(f'{d}/f*.png'))
    r = judge(fr)
    print(f"{r['verdict']}（{r['confidence']}）  判别分 {r['score']}（>0.04 偏代码）  硬边 {r['sharp']}  底噪 {r['noise']}")
    print('下一步：按文件头的 3 条清单看全分辨率帧定案，写进 spec.json 的 source 字段（判定 + 依据）')
    if a.json: json.dump(r, open(a.json, 'w'), ensure_ascii=False, indent=1)
