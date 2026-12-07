#!/usr/bin/env python3
"""参考片段 vs 我们的复刻 → 判卷材料。
用法: compare.py --ref ref.mp4 --ref-in 1.0 --ref-out 7.0 --ours ours.mp4 [--ours-in 0] --out work/E001/r1
产出: compare.mp4（横屏：上=参考 REF，下=复刻 OURS；竖屏参考自动改成 左=REF 右=OURS，同一时间轴，0.5 倍慢放版 compare_slow.mp4）
      grid.jpg（每 step 秒一行：左参考 / 右复刻，标时间）
两段时长取参考时长；复刻比参考短就冻结最后一帧补齐（判卷时能看出来）。
"""
import argparse, os, shutil, subprocess, tempfile, glob
from PIL import Image, ImageDraw, ImageFont
FF = os.environ.get('FFMPEG') or shutil.which('ffmpeg') or 'ffmpeg'
FONT = os.environ.get('CJK_FONT', '')  # 任意中文字体路径（如 NotoSansSC-Bold.otf）；不设就用 PIL 默认字体，标签可能不显示中文

def font(size):
    try: return ImageFont.truetype(FONT, size) if FONT else ImageFont.load_default(size)
    except Exception: return ImageFont.load_default()
W, H = 960, 540

def run(a): subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y'] + a, check=True)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ref', required=True); p.add_argument('--ref-in', type=float, default=0); p.add_argument('--ref-out', type=float, required=True)
    p.add_argument('--ours', required=True); p.add_argument('--ours-in', type=float, default=0)
    p.add_argument('--out', required=True); p.add_argument('--step', type=float, default=0.5)
    a = p.parse_args(); os.makedirs(a.out, exist_ok=True)
    d = a.ref_out - a.ref_in
    global W, H
    wh = subprocess.run([(os.environ.get('FFPROBE') or shutil.which('ffprobe') or 'ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', a.ref],
                        capture_output=True, text=True).stdout.strip().split(',')
    portrait = int(wh[1]) > int(wh[0])
    if portrait: W, H = 540, 960
    fit = f'scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x202020,fps=30,setsar=1'
    vf = (f'[0:v]trim=start={a.ref_in}:duration={d},setpts=PTS-STARTPTS,{fit}[r];'
          f'[1:v]trim=start={a.ours_in}:duration={d},setpts=PTS-STARTPTS,{fit},tpad=stop_mode=clone:stop_duration={d}[o];'
          f'[r][o]{"hstack" if portrait else "vstack"}=inputs=2,trim=duration={d}[v]')
    af = f'[0:a]atrim=start={a.ref_in}:duration={d},asetpts=PTS-STARTPTS[a]'
    cmp = os.path.join(a.out, 'compare.mp4')
    try:
        run(['-i', a.ref, '-i', a.ours, '-filter_complex', vf + ';' + af, '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', cmp])
    except subprocess.CalledProcessError:  # 参考没音轨
        run(['-i', a.ref, '-i', a.ours, '-filter_complex', vf, '-map', '[v]', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', cmp])
    run(['-i', cmp, '-vf', 'setpts=2*PTS', '-an', '-c:v', 'libx264', '-crf', '20', os.path.join(a.out, 'compare_slow.mp4')])
    # 网格（横屏：每行一个时间点 左参考/右复刻；竖屏：每列一个时间点 上参考/下复刻）
    f = font(22)
    ts = [round(i * a.step, 3) for i in range(int(d / a.step) + 1)]
    if portrait:
        tw, th = 240, 427
        grid = Image.new('RGB', (90 + tw * len(ts), th * 2 + 40), (20, 20, 20)); g = ImageDraw.Draw(grid)
        g.text((6, 40 + th // 2 - 12), 'REF', fill='white', font=f); g.text((6, 40 + th + th // 2 - 12), 'OURS', fill=(255, 200, 80), font=f)
        pos = lambda i, j: (90 + i * tw, 40 + j * th); lab = lambda i: (90 + i * tw + tw // 2 - 30, 8)
    else:
        tw, th = 480, 270
        grid = Image.new('RGB', (tw * 2 + 90, th * len(ts) + 40), (20, 20, 20)); g = ImageDraw.Draw(grid)
        g.text((90 + tw // 2 - 40, 6), 'REF 参考', fill='white', font=f); g.text((90 + tw + tw // 2 - 40, 6), 'OURS 复刻', fill=(255, 200, 80), font=f)
        pos = lambda i, j: (90 + j * tw, 40 + i * th); lab = lambda i: (8, 40 + i * th + th // 2 - 12)
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(ts):
            for j, (src, t0) in enumerate([(a.ref, a.ref_in), (a.ours, a.ours_in)]):
                fp = os.path.join(tmp, f'{i}_{j}.png')
                try: run(['-ss', str(t0 + min(t, d - 0.04)), '-i', src, '-frames:v', '1', fp])
                except subprocess.CalledProcessError: pass
                if os.path.exists(fp):
                    im = Image.open(fp).convert('RGB'); im.thumbnail((tw, th)); x, y = pos(i, j); grid.paste(im, (x + (tw - im.width) // 2, y + (th - im.height) // 2))
            g.text(lab(i), f'{t:.2f}s', fill='white', font=f)
    grid.save(os.path.join(a.out, 'grid.jpg'), quality=85)
    print('ok', a.out, f'{d:.2f}s', f'{len(ts)} 行')

if __name__ == '__main__': main()
