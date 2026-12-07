# spec.json 格式（AI 看 keyframes.jpg + measure.json 后自己写）

时间一律用片段内秒数（片段起点记作 0），坐标一律用画面比例 0–1（左上角 0,0）。运镜倍数、事件时刻以 measure.json 为准。

```json
{
  "entry": "{E}",
  "duration": 6.0,
  "source": {"url": "原片链接", "likes": 26000, "saves": 21000, "date": "2026-10-20",
             "verdict": "✋人工剪辑|🤖代码模板|🔀混合|❓待定",
             "evidence": ["界面是真实 GitHub 录屏，放大后发虚", "source_check.py 判别分 0.16（只作旁证）"]},
  "layout": {"aspect": "16:9|9:16", "main_area": [0, 0, 1, 1], "bg": "#FFFFFF", "palette": ["#FFE500", "#FF0000"],
             "type_scale": "标题/正文/注释字号，看 frames/ 全分辨率帧量", "texture": "纯色|渐变|高光|颗粒，四角加中心采样"},
  "shots": [
    {
      "t0": 0.0, "t1": 1.4,
      "content": "这一镜画面上是什么（一句）",
      "transition_in": {"type": "硬切|闪黑|白闪|擦除|缩放穿越|无", "dur": 0.2},
      "camera": [
        {"t0": 0.0, "t1": 1.2, "from": {"cx": 0.5, "cy": 0.5, "scale": 1.0, "rot": 0, "tilt": 10},
         "to": {"cx": 0.2, "cy": 0.1, "scale": 1.5, "rot": 0, "tilt": 0},
         "easing": "缓出急停|缓入缓出|线性|弹簧过冲", "motion_blur": false}
      ],
      "fx": [
        {"type": "荧光划线|描边框|下划线|压暗聚光|放大拎出|胶囊标签|打字|计数跳动|点击波纹|其他(写清)",
         "t0": 0.3, "dur_in": 0.25, "t_out": null,
         "rect": [0.01, 0.06, 0.2, 0.06],
         "style": {"color": "#FFE500", "opacity": 0.5, "width_px_at_1080p": 3, "radius_px": 8, "dim": 0.35},
         "how_it_appears": "从左往右擦出 / 淡入 / 弹出带过冲 …"}
      ],
      "sfx": [{"t": 0.3, "kind": "whoosh|tick|pop|click|impact|无", "on": "卡在哪个动作"}]
    }
  ],
  "how": [
    {"fx": "荧光划线", "tutorial": "教程标题 + 链接 + 赞/藏", "ae": "用的效果和图层，例：形状图层矩形 + 修剪路径 结束 0→100%，混合模式 正片叠底",
     "keyframes": "关键帧和速度曲线，例：14 帧线性，无缓动", "remotion": "对应写法，例：interpolate(frame,[0,14],[0,1]) 控 clipPath 宽度"}
  ],
  "rules": ["这段手法里可以换内容复用的规律，例：每次只亮一个焦点，焦点切换前先停 ≥0.4s"],
  "unsure": ["看不清 / 不确定的地方，逐条写，不许编"]
}
```

- `source`：先判出身再学。只有 ✋ 能当「去 AI 味」的老师，🤖 只学版式和节奏。
- `layout`：画面设计。score.py 量得出版式和配色，字号层级和质感量不出，要在这里写清楚，复刻时对着做。
- `how`：每个效果都去检索对应的 AE 教程（按赞和收藏排），写清 AE 里怎么做，再写 Remotion 对应写法。成片告诉你「做成什么样」，教程告诉你「怎么做出来」。
