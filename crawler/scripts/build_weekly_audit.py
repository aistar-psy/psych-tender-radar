"""Build a release receipt only from dated local evidence and the current public snapshot."""
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.fetch import canonical_url
from radar.diary_intake import identity_url
from radar.paths import public_dir
from radar.search_recipes import load_recipes
from radar.sop_export import query_summary
from radar.source_matrix import query_logs, current_receipt
from scripts.recovery_report import read_snapshot, selected, metrics

def read(file, default):
    return json.loads(file.read_text()) if file.exists() else default


def reconcile(rows, seeds):
    from radar.store import placeholder_identity
    rows=[r for r in rows if not placeholder_identity(r)]
    by_id = {r['id']: r for r in rows}
    urls = {}
    for row in rows:
        if row.get('sharedSource'):
            continue
        for link in [row['sourceUrl'], *(r.get('url') for r in row.get('sourceLinks', [])),
                     *(r.get('url') for r in row.get('events', []))]:
            if link and identity_url(link):
                urls.setdefault(canonical_url(link), row)
    details = []
    for seed in seeds:
        row = next((by_id[i] for i in [seed['id'], *seed.get('existingIds', [])] if i in by_id), None)
        if not row and not seed.get('sharedSource'):
            row = next((urls[canonical_url(u)] for u in [seed['url'], *seed.get('aliases', [])]
                        if identity_url(u) and canonical_url(u) in urls), None)
        details.append(dict(seed_id=seed['id'], project_id=row['id'] if row else None,
                            quality=row.get('sourceQuality') if row else None,
                            type=row.get('intelligenceType') if row else None))
    return details


def build():
    snapshot = read_snapshot(public_dir(ROOT) / 'data.js')
    day = snapshot['builtAt'][:10]
    stamp = day.replace('-', '')
    base = ROOT / 'data'
    folder = base / 'weekly' / stamp
    folder.mkdir(exist_ok=True, parents=True)
    cfg = load_recipes()
    sha = cfg['source_sha256']
    if snapshot['sourceCoverage']['summary'].get('asOf') != day:
        raise ValueError('snapshot and source audit dates differ')
    logs = query_logs()
    receipts = query_summary(logs, sha, snapshot['builtAt'])
    queries = [r for r in logs if current_receipt(r, day, sha) and r.get('status') not in
               (None,'not_executed','planned','queued','running','not_configured')]
    channels = Counter()
    branches, sites = set(), set()
    for r in queries:
        channel = r.get('channel') or ('annual_delta' if r.get('start') == snapshot['yearRange']['start'] else 'weekly_original')
        channels[channel] += 1
        if channel in ('annual_delta', 'weekly_original') and r.get('atom_id') and r.get('domain'):
            branches.add(r['atom_id'])
            sites.add(r['source_id'])
    probe = read(base / 'source-audit/summary.json', {})
    if probe.get('generated_at','')[:10] != day:
        raise ValueError('missing current source receipt')
    native = {}
    for f in (base / 'native-search').glob('queries-browser-*.json'):
        for r in read(f, []):
            if not current_receipt(r, day, sha) or r.get('superseded'):
                continue
            c = native.setdefault(r['source_id'], Counter())
            c['attempts'] += 1
            c['pages'] += sum(t.get('status') == 'ok' for t in r.get('pages', []))
            c[r.get('stop_reason') or 'unknown'] += 1
    intake = base / 'diary-intake' / stamp
    selection=read(intake/'browser-selection.json',{})
    receipt=read(intake/'browser-receipt.json',{})
    use_browser=(selection.get('imported') and receipt.get('complete') and
                 selection.get('readAt')==receipt.get('finishedAt'))
    blocks = read(intake / ('browser-snapshot.json' if use_browser else 'page-snapshot.json'), {}).get('content', {}).get('blocks', [])
    seeds = read(base / 'intelligence/watchlist.json', [])
    baseline = base/'intelligence/snapshots'/(stamp+'-start')/'before.js'
    prior = read_snapshot(baseline) if baseline.exists() else {}
    weekly = selected(snapshot, snapshot['weekRange'])
    annual = selected(snapshot, snapshot['yearRange'])
    details = reconcile(annual, seeds)
    from radar.diary_comparison import compare_cards
    cards = compare_cards(read(intake/'classified.json',None),seeds,details,day)
    if cards:
        (folder/'classified_matches.json').write_text(json.dumps(cards,ensure_ascii=False,indent=2))
    matched = sum(bool(r['project_id']) for r in details)
    (folder/'daily_matches.json').write_text(json.dumps(details, ensure_ascii=False, indent=2))
    counts = snapshot['sourceCoverage']['summary']
    added = sum((r.get('firstDiscoveredAt') or '')[:10] == day for r in seeds)
    prior_matches = reconcile(selected(prior,prior['yearRange']),seeds) if prior else []
    prior_known = sum(bool(m['project_id']) for seed,m in zip(seeds,prior_matches)
                      if (seed.get('firstDiscoveredAt') or '')[:10] == day)
    body = sum(r['quality']=='正文已取得' for r in details)
    notes = [
        f"共探测 {probe['probed']} 个来源入口，HTTP 读取到页面的有 {probe['accessible']} 个。"
        f"站内检索取得 {counts['nativePages']} 页结果，已核实完成全分支、全年分页的来源为 {counts['complete']} 个。",
        f"逐站原式尝试 {receipts['queriesAttempted']} 次，周增量 {channels['weekly_original']} 次，年度差异 {channels['annual_delta']} 次。"
        f"其中可判读 {receipts['queriesExecuted']} 次，含首屏未返回结果 {sum(r.get('status') in ('completed_empty_results','empty') and r.get('channel','') not in ('adjacent_discovery','mother_bundle_wide','regional_original') and current_receipt(r,day,sha) for r in logs)} 次，"
        f"首批索引结果待核 {receipts['unverifiedIndexQueries']} 次，失败或不符合条件 {receipts['failedQueries']} 次。"
        f"涉及 {len(sites)} 个来源和 {len(branches)} 个不同分支。索引返回空结果不能证明站内无公告。",
        f"另执行地区查询 {channels['regional_original']} 次、相邻需求 {channels['adjacent_discovery']} 次、"
        f"母包宽检索 {channels['mother_bundle_wide']} 次，均不计入逐站原式完成数。",
        "按单位、完整项目号和分包归并，使用合同号辅助核对验收公告。"
        f"全档案关联 {snapshot.get('contractLinks', 0)} 条验收记录。重复证据保留，金额按项目和口径分别计算。",
    ]
    if blocks:
        notes.append(f"交叉巡检台账 {len(seeds)} 条，本次首次登记 {added} 条。"
                     f"按标识或来源链接在年度情报中匹配 {matched} 条，其中 {body} 条对应已取得正文的记录。"
                     "同一项目可对应多条巡检记录，匹配不代表全部字段已核验。")
        if prior:
            notes.append(f"本次首次登记的 {added} 条中，上期年度快照已有 {prior_known} 条标识或链接匹配。"
                         "其余仍可能是新发布、迟收录或跨站转载，不能据此直接判为漏采。")
    for key, name in [('ggzy-jiangxi','江西'),('ggzy-shaanxi','陕西'),('ggzy-jiangsu','江苏'),('ggzy-chongqing','重庆'),('aggregator_jianyu360','剑鱼')]:
        if key not in native:
            continue
        c = native[key]
        gaps = '，'.join(f'{label} {c[k]} 次' for k,label in [('count_mismatch','结果数不一致'),
            ('fetch_error','翻页失败'),('visible_page_limit','到达可见上限')] if c[k])
        notes.append(f"{name}公开检索尝试 {c['attempts']} 个宽种子，读取 {c['pages']} 页。"
                     + (gaps+'。' if gaps else '') + ('尚未核实对应网址的列表标题不作为项目发布。' if key=='aggregator_jianyu360' else ''))
    notes.append('商业站权限、部分省级平台动态检索、扫描件及企业非公开采购仍存在缺口。')
    controls=read(folder/'sources/controls.json',[])
    if controls:
        notes.append(f"本轮 {len(controls)} 个新增来源用已知公告做限域反查，首屏找回同一网址 {sum(bool(x.get('matched')) for x in controls)} 个。其余来源仍需站内核实。")
    review=read(folder/'ai-checked.json',{})
    sync=review.get('sync') or {}
    if review.get('verifiedReceipt') and sync.get('readAt')==selection.get('readAt') and sync.get('readAt'):
        c=sync['aiReview']['counts']
        notes.append(f"日报原分组中，清单或需求 {c['ai']} 条、仅品名 {c['names']} 条、关联待核 {c['pending']} 条、应用案例 {c['cases']} 条、相关参考 {c['related']} 条。周报以同一分项的技术和心理任务为准，单有产品名或机构名不确认 AI 应用。")
    if cards:
        c=cards['summary']
        notes.append(f"日报分类页另有 {c['total']} 张跨期项目卡片。按链接对应一条台账 {c['single']} 张，同链接按标题区分 {c['distinguished']} 张，多条候选待核 {c['ambiguous']} 张，同名索引待核 {c['directory']} 张，未关联 {c['unmatched']} 张。")
    summary = dict(date=day, batch_id=stamp, classified=cards['summary'] if cards else None, executed_at=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        vocabulary={k:cfg[k] for k in ('version','updated','source_sha256')},
        current_week=snapshot['weekRange'], previous_complete_week=snapshot['previousWeekRange'],
        annual_window=snapshot['yearRange'], source_probe=probe, query_receipts=receipts,
        query_channels=channels, native=native, diary_blocks=len(blocks),
        diary_editions=sum(bool(re.match(r'^# \d{4}年\d+月\d+日', b.get('markdown',''))) for b in blocks),
        diary_intake_records=len(seeds), new_intake_records=added, matched=matched,
        prior_new_matches=prior_known if prior else None, matched_with_body=body,
        notes=notes, final_snapshot=dict(builtAt=snapshot['builtAt'], annual=metrics(annual),
            week=metrics(weekly), previous=metrics(selected(snapshot,snapshot['previousWeekRange']))))
    (folder/'execution_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__ == '__main__':
    print(json.dumps(build(),ensure_ascii=False))
