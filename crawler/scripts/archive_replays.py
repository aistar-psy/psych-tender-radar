"""Local APFS deduplication. Never remove a path or modify a database."""
import contextlib, ctypes, fcntl, hashlib, json, os, re, uuid
from pathlib import Path

def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def stamp(p):
    s=p.stat()
    return [s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]

def temp(p):
    return p.with_name('.archive-'+uuid.uuid4().hex)

def write(p,obj):
    t=temp(p)
    t.write_text(json.dumps(obj,ensure_ascii=False))
    os.replace(t,p)

def clone(src,dst,h):
    # Independent inodes: a later write to either copy cannot change the other.
    old=dst.stat() if dst.exists() else None
    before=stamp(dst) if old else None
    t=temp(dst)
    try:
        if ctypes.CDLL(None,use_errno=True).clonefile(os.fsencode(src),os.fsencode(t),0):
            raise OSError(ctypes.get_errno(),str(src))
        if digest(t)!=h: raise ValueError(t)
        if old:
            os.utime(t,ns=(old.st_atime_ns,old.st_mtime_ns))
            os.chmod(t,old.st_mode & 0o777)
            if stamp(dst)!=before or digest(dst)!=h: raise ValueError(dst)
        else:
            t.chmod(0o444)
            if dst.exists(): raise FileExistsError(dst)
        os.replace(t,dst)
    finally:
        t.unlink(missing_ok=True)

def maintain(root,apply=False,archive_only=False):
    root=root.resolve()
    pool=root/'archive-v1'
    batches=[root]+sorted(p for p in (root/'resume').glob('*') if p.is_dir())
    def guard(p):
        if p.resolve()!=p or not p.is_relative_to(root): raise ValueError(p)
    with contextlib.ExitStack() as stack:
        guard(pool)
        for b in batches:
            guard(b/'run.lock')
            f=stack.enter_context((b/'run.lock').open('rb'))
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        def load(p):
            guard(p)
            return json.loads(p.read_text()) if p.exists() else {}
        ledger=load(pool/'index.json')
        groups={}; refs={}; jobs=[]; docs=0; links=0; incomplete=0; gaps={}; successes=set(); snapshots={}; known=set()
        for b in batches:
            guard(b/'evidence')
            for p in (b/'evidence').glob('*.bin'):
                guard(p)
                if not re.fullmatch('[0-9a-f]{64}',p.stem) or digest(p)!=p.stem: raise ValueError(p)
                groups.setdefault(p.stem,[]).append(p)
                refs[str(p)]=p.stem
        for b in batches:
            for run in (b/'runs').glob('*'):
                guard(run)
                if not run.is_dir(): continue
                file=run/'documents.json'
                if file.exists():
                    snapshots[file]=digest(file)
                for doc in load(file):
                    identity=(run.name,doc['url'])
                    known.add(identity)
                    for a in doc.get('attachments',[]):
                        if not a.get('url'): continue
                        if a.get('status')=='ok': successes.add(a['url'])
                        else: gaps[a['url']]=[doc['url'],a.get('status')]
                    docs+=1
                    if not doc.get('evidence'): raise ValueError(run)
                    for ev in doc['evidence']:
                        if ev['path'] not in refs:
                            x=Path(ev['path'])
                            if x.resolve()!=x or not x.is_relative_to(root.parent) or x.name!=ev['sha256']+'.bin' or digest(x)!=ev['sha256']: raise ValueError(x)
                            refs[str(x)]=ev['sha256']
                            groups.setdefault(ev['sha256'],[]).insert(0,x)
                        if refs.get(ev['path'])!=ev['sha256']: raise ValueError(ev['path'])
                        links+=1
                    incomplete+=sum(a.get('status')!='ok' for a in doc.get('attachments',[]))
                if b==root: continue
                for p in run.rglob('*'):
                    guard(p)
                    q=root/'runs'/p.relative_to(b/'runs')
                    guard(q)
                    if p.is_file() and q.is_file() and p.stat().st_size==q.stat().st_size:
                        h=digest(p)
                        if digest(q)==h: jobs.append((q,p,h))
        cached={}
        for f in [root.parent/'reanalysis-cache/manifest.json',*root.parent.glob('*-downloads/*/manifest.json')]:
            if not f.exists() or f.resolve()!=f: continue
            rows=json.loads(f.read_text())
            for row in (rows.get('results',[]) if isinstance(rows,dict) else rows):
                u=row.get('url')
                if u in successes or u not in gaps or row.get('status')!='ok': continue
                x=(f.parent/row['path']).resolve()
                if not x.is_relative_to(root.parent) or not x.is_file(): continue
                h=digest(x)
                if h==row.get('sha256'):
                    cached.setdefault(u,set()).add(h)
                    if h not in groups: groups[h]=[x]
        if apply: pool.mkdir(exist_ok=True)
        for h,paths in groups.items():
            q=pool/(h+'.bin')
            guard(q)
            if q.exists():
                if digest(q)!=h: raise ValueError(q)
            elif apply: clone(paths[0],q,h)
            for p in paths:
                if p.is_relative_to(root/'resume') and p!=paths[0]: jobs.append((q,p,h))
        if apply:
            for file,h in snapshots.items():
                dest=pool/('documents-'+h+'.json')
                guard(dest)
                if not dest.exists(): clone(file,dest,h)
                elif digest(dest)!=h: raise ValueError(dest)
            write(pool/'snapshots.json',{str(k.relative_to(root)):v for k,v in snapshots.items()})
            write(pool/'cached-attachments.json',{u:sorted(v) for u,v in cached.items()})
            write(pool/'attachment-review.json',{k:v for k,v in gaps.items() if k not in successes})
        stats=dict(cached_urls=len(cached),batches=len(batches)-1,run_urls=len(known),unconfirmed_urls=len(set(gaps)-successes),objects=len(groups),paths=len(refs),documents=docs,
                   evidence_refs=links,attachment_non_ok=incomplete,changed=0,blocks_bytes=0)
        if archive_only: return stats
        for q,p,h in jobs:
            key=str(p.relative_to(root))
            if ledger.get(key)==[stamp(p),h]: continue
            if p.stat().st_nlink!=1 or ctypes.CDLL(None).listxattr(os.fsencode(p),None,0,0): continue
            stats['blocks_bytes']+=p.stat().st_blocks*512
            stats['changed']+=1
            if apply:
                clone(q,p,h)
                if digest(p)!=h: raise ValueError(p)
                ledger[key]=[stamp(p),h]
        if apply:
            write(pool/'index.json',ledger)
            write(pool/'latest.json',stats)
        print(json.dumps(stats),flush=True)
        return stats

if __name__=='__main__':
    import sys
    maintain(Path(__file__).resolve().parents[1]/'data/reprocessed','--apply' in sys.argv)
