#!/usr/bin/env python3
"""检索结果 → 过门槛、去重、打分排序 → 推送清单.md

输入：CSV（列见 templates/检索结果.csv），或者聊天 AI 回的 Markdown 表格（存成 .md 直接喂）。
列名认常见别名：赞/点赞、藏/收藏、评/评论、转/转发/分享、链接/URL、发布日期/日期。

  python3 rank_refs.py 检索结果.csv --top 3 --out 推送清单.md
  python3 rank_refs.py 豆包回复.md --min-likes 5000 --days 60
  python3 rank_refs.py 检索结果.csv --since 2026-12-01      # 只推这天之后取数的（定期推送用）
"""
import argparse, csv, datetime as dt, math, re, sys
from collections import OrderedDict

ALIAS = {
    '镜头': ['镜头', '镜号', 'shot'], '画面类型': ['画面类型', '类型', 'V'], '搜索词': ['搜索词', '关键词'],
    '链接': ['链接', 'URL', 'url', '地址'], '平台': ['平台'], '标题': ['标题'],
    '发布日期': ['发布日期', '发布时间', '日期'], '时长': ['时长'],
    '赞': ['赞', '点赞', '点赞数'], '评': ['评', '评论', '评论数'], '藏': ['藏', '收藏', '收藏数'], '转': ['转', '转发', '分享'],
    '片段起': ['片段起', '起'], '片段止': ['片段止', '止'], '逐秒画面': ['逐秒画面', '画面'], '出身线索': ['出身线索', '出身'],
    '取数日期': ['取数日期', '截图日期', '取数'],
}


def read_rows(path):
    text = open(path, encoding='utf-8-sig').read()
    if path.lower().endswith(('.md', '.txt')):  # Markdown 表格
        lines = [l.strip() for l in text.splitlines() if l.strip().startswith('|')]
        rows, head = [], None
        for l in lines:
            cells = [c.strip() for c in l.strip('|').split('|')]
            if all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c): continue
            if head is None or (cells[:3] == head[:3]): head = cells; continue
            rows.append(dict(zip(head, cells)))
        return rows
    return list(csv.DictReader(text.splitlines()))


def norm(row):
    out = {}
    for k, names in ALIAS.items():
        v = next((row[n] for n in names if n in row and row[n] is not None), '')
        out[k] = str(v).strip()
    return out


def num(s):
    """'1.2万' '3.4w' '5k' '12,345' → 数；'未取到'/空 → None"""
    s = (s or '').replace(',', '').replace('，', '').strip().lower()
    m = re.match(r'^([0-9.]+)\s*(万|w|k|千|亿)?', s)
    if not m: return None
    v = float(m.group(1)); u = m.group(2)
    return v * {'万': 1e4, 'w': 1e4, 'k': 1e3, '千': 1e3, '亿': 1e8}.get(u, 1)


def date(s):
    s = (s or '').strip()
    m = re.search(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})', s)
    if m: return dt.date(*map(int, m.groups()))
    m = re.search(r'(\d{4})[-/.年](\d{1,2})', s)  # 只有年月：按当月 1 号算，偏保守
    return dt.date(int(m.group(1)), int(m.group(2)), 1) if m else None


def vid(url):
    m = re.search(r'(?:video/|modal_id=|BV)([0-9A-Za-z]{8,})', url or '')
    return m.group(1) if m else (url or '').split('?')[0].rstrip('/')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('src'); ap.add_argument('--out', default='推送清单.md')
    ap.add_argument('--top', type=int, default=3, help='每个镜头推几条（默认 3）')
    ap.add_argument('--min-likes', type=float, default=1e4, help='赞门槛（默认 1 万）')
    ap.add_argument('--min-save-ratio', type=float, default=0.3, help='藏/赞门槛，二选一过即可（默认 0.3）')
    ap.add_argument('--days', type=int, default=90, help='发布在取数日期前多少天内（默认 90）')
    ap.add_argument('--since', help='只要这天之后取数的条目（YYYY-MM-DD），定期推送用')
    a = ap.parse_args()

    rows = [norm(r) for r in read_rows(a.src)]
    rows = [r for r in rows if r['链接']]
    if not rows: sys.exit('没读到带链接的行：检查列名（见 templates/检索结果.csv）')
    since = date(a.since) if a.since else None
    today = dt.date.today()

    merged = OrderedDict()  # 同一条视频的多个片段合并
    for r in rows:
        key = (r['镜头'], vid(r['链接']))
        if key in merged:
            m = merged[key]; m['片段'].append((r['片段起'], r['片段止'], r['逐秒画面']))
            for k in ('赞', '藏', '评', '转'):
                if num(r[k]) and not num(m[k]): m[k] = r[k]
            continue
        r['片段'] = [(r['片段起'], r['片段止'], r['逐秒画面'])]; merged[key] = r

    passed, failed = {}, []
    for r in merged.values():
        likes, saves = num(r['赞']), num(r['藏'])
        pub, got = date(r['发布日期']), date(r['取数日期']) or today
        why = []
        if since and (date(r['取数日期']) or today) < since: continue
        if likes is None: why.append('赞未取到')
        ratio = saves / likes if (likes and saves is not None) else None
        if likes is not None and likes < a.min_likes and not (ratio is not None and ratio >= a.min_save_ratio):
            why.append(f'赞 {likes:.0f} < {a.min_likes:.0f} 且藏/赞 {"未取到" if ratio is None else f"{ratio:.2f}"} < {a.min_save_ratio}')
        age = (got - pub).days if pub else None
        if pub is None: why.append('发布日期未取到')
        elif age > a.days: why.append(f'发布 {age} 天前，超过 {a.days} 天')
        if why: r['原因'] = '；'.join(why); failed.append(r); continue
        r['分'] = math.log10(max(likes, 1)) + 2 * min(ratio or 0, 1) + (0.5 if age <= 30 else 0)
        r['藏赞比'] = ratio; r['天'] = age
        passed.setdefault((r['镜头'], r['画面类型']), []).append(r)

    L = [f'# 推送清单（{today}）', '',
         f'来源：`{a.src}`，共 {len(merged)} 条（已合并同一视频的多个片段），过门槛 {sum(map(len, passed.values()))} 条。',
         f'门槛：赞 ≥{a.min_likes:.0f} 或 藏/赞 ≥{a.min_save_ratio}；发布 ≤{a.days} 天。排序分 = log10(赞) + 2×min(藏/赞,1) + 近 30 天 0.5。', '']
    for (shot, vt), rs in sorted(passed.items(), key=lambda kv: str(kv[0])):
        rs.sort(key=lambda r: -r['分'])
        L += [f'## 镜头 {shot or "?"} · {vt or "未标类型"}', '']
        for i, r in enumerate(rs[:a.top], 1):
            ratio = '未取到' if r['藏赞比'] is None else f"{r['藏赞比']:.2f}"
            L += [f"### {i}. {r['标题'][:40] or '（无标题）'}",
                  f"- 链接：{r['链接']}（{r['平台'] or '平台未填'}）",
                  f"- 数据：赞 {r['赞']}｜藏 {r['藏'] or '未取到'}｜评 {r['评'] or '未取到'}｜藏/赞 {ratio}｜发布 {r['发布日期']}（{r['天']} 天前）｜分 {r['分']:.2f}",
                  f"- 出身线索：{r['出身线索'] or '未记'}"]
            for s, e, d in r['片段']:
                L.append(f"- 片段 {s or '?'}–{e or '?'}s：{d or '未记逐秒画面'}")
            L += ['- 下一步（原视频只在本地学习用）：',
                  '  ```',
                  f"  python3 scripts/source_check.py --video work/videos/<编号>.mp4 --in {r['片段'][0][0] or 'A'} --out {r['片段'][0][1] or 'B'}",
                  f"  python3 scripts/keyframes.py --video work/videos/<编号>.mp4 --in {r['片段'][0][0] or 'A'} --out {r['片段'][0][1] or 'B'} --dir work/<编号>/spec",
                  '  ```', '']
        if len(rs) > a.top: L += [f'（另有 {len(rs) - a.top} 条过线，未推送）', '']
    if failed:
        L += ['## 没过门槛（人工看要不要捞回来）', '', '| 镜头 | 标题 | 链接 | 原因 |', '|---|---|---|---|']
        L += [f"| {r['镜头']} | {r['标题'][:30]} | {r['链接']} | {r['原因']} |" for r in failed]
    open(a.out, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    print(f'{len(merged)} 条 → 过门槛 {sum(map(len, passed.values()))}，没过 {len(failed)} → {a.out}')


if __name__ == '__main__':
    main()
