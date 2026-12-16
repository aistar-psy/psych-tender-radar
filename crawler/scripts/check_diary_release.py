"""Read-only check of a diary deployment. No connector login, credentials or writes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def read_archive():
    # Keep the snapshot in memory. Print only the health check and checksum.
    proc=subprocess.run(['node','-e', '''require('./scripts/read_daily.cjs').archive()
        .then(d=>process.stdout.write(JSON.stringify(d)))
        .catch(e=>{process.exitCode=e.message==='access_required'?2:1})'''],
        cwd=ROOT,capture_output=True,timeout=70)
    if proc.returncode==2:
        raise PermissionError('restricted')
    if proc.returncode:
        raise ValueError('browser read unavailable')
    return json.loads(proc.stdout)


def snapshot(d):
    if 'content' in d:
        return {'revision':d['metadata']['current_sequence'],
                'blocks':[b['markdown'] for b in d['content']['blocks'] if b.get('kind')=='markdown']}
    return d


def check(live,expected=None):
    blocks=live['blocks']
    if not isinstance(live['revision'],int) or not isinstance(blocks,list) or not all(isinstance(b,str) for b in blocks):
        raise ValueError('invalid archive')
    dates=[s for s in blocks if re.fullmatch(r'#\s*\d{4}年\d{1,2}月\d{1,2}日\s*',s)]
    if not dates or len(set(dates))!=len(dates):
        raise ValueError('invalid dates')
    digest=hashlib.sha256(json.dumps(blocks,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    same=None if expected is None else (live['revision']==expected['revision'] and blocks==expected['blocks'])
    return dict(status='readable' if same is None else 'verified' if same else 'different',
                revision=live['revision'],issues=len(dates),blocks=len(blocks),sha256=digest)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--expected',type=Path,help='Current source Page JSON or reviewed release snapshot')
    args=parser.parse_args()
    try:
        result=check(read_archive(),snapshot(json.loads(args.expected.read_text())) if args.expected else None)
    except PermissionError:
        result=dict(status='restricted')
    except (ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError) as e:
        result=dict(status='unverified',reason=type(e).__name__)
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result['status'] in ('readable','verified') else 1


if __name__=='__main__':
    raise SystemExit(main())
