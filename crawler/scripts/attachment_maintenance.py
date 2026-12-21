"""Local-only attachment audit. No changes to original snapshots or credentials."""
import datetime,fcntl,sys,collections,re,time
from pathlib import Path
from radar_attachment_retry import ROOT,A,read,save,now,batch
from archive_replays import clone,digest
from attachment_check import scan
from radar.fetch import canonical_url
D=ROOT/'data/attachment-integrity'
VALID={'文本可读','图片文字已识别','首页已识别','压缩包可读','图像或少文字'}
STOP={'HTTP_401','HTTP_403','HTTP_410','HTTP_418','HTTP_451','oversize','non_public_target','invalid_url'}
def usable(r):
 return r.get('state') in VALID and not r.get('render') and r.get('kind') not in ('HTML','未知')
def checked_copy(src,dst,h):
 if not re.fullmatch('[0-9a-f]{64}',h) or src.is_symlink() or dst.is_symlink():raise ValueError('unsafe path')
 if not dst.exists():
  if digest(src)!=h:raise ValueError('checksum mismatch')
  clone(src,dst,h)
 elif digest(dst)!=h:raise ValueError('archive mismatch')
def catalogue():
 # Incremental per-snapshot map retains all parents for reused URLs.
 maps=D/'maps';maps.mkdir(exist_ok=True)
 parents=collections.defaultdict(set);files=collections.defaultdict(set);blocked=set()
 for h in set(read(A/'snapshots.json').values()):
  if not re.fullmatch('[0-9a-f]{64}',h):raise ValueError('bad snapshot')
  index=maps/(h+'.json')
  if not index.exists():
   p=A/('documents-'+h+'.json')
   if not p.is_file() or digest(p)!=h:raise ValueError('snapshot mismatch')
   rows=[]
   for doc in read(p):
    evs=doc.get('evidence',[])[1:]
    for item in doc.get('attachments',[]):
     u=item.get('url')
     if not u:continue
     matches=[e['sha256'] for e in evs if e.get('url') and canonical_url(e['url'])==canonical_url(u)]
     rows.append([u,doc['url'],matches,item.get('status')])
   save(index,rows)
  for u,parent,hs,status in read(index):
   parents[u].add(parent);files[u].update(hs)
   if status in ('access_page','access_challenge','blocked'):blocked.add(u)
 for u,hs in read(A/'cached-attachments.json').items():files[u].update(hs)
 return parents,files,blocked
def assess(files,checks):
 paths=[];missing=set()
 for h in set().union(*files.values()):
  if not re.fullmatch('[0-9a-f]{64}',h):raise ValueError('bad hash')
  p=A/(h+'.bin')
  if not p.is_file() or p.is_symlink() or digest(p)!=h:missing.add(h)
  elif h not in checks:paths.append(p)
 checks.update(scan(paths))
 return missing
def publish_valid(folder,rows,checks):
 # Private input to the next replay only. Never upload files or publish unverified pages.
 accepted=[]
 for u,row in rows.items():
  h=row.get('sha256')
  if h and usable(checks[h]) and (A/(h+'.bin')).stat().st_size<=30*1024**2:
   accepted.append(dict(row,path='bodies/'+h+'.bin',kind='attachment'))
 if not accepted:return
 dst=ROOT/'data/public-downloads'/('audit-'+folder.name+'-attachments')
 (dst/'bodies').mkdir(parents=True,exist_ok=True)
 for row in accepted:
  h=row['sha256'];checked_copy(A/(h+'.bin'),dst/row['path'],h)
 save(dst/'manifest.json',accepted)
def ingest(folder,rows,checks,history,files):
 for u,row in rows.items():
  h=row.get('sha256')
  if h:
   checked_copy(folder/(h+'.bin'),A/(h+'.bin'),h)
   files[u].add(h)
   if h not in checks:checks.update(scan([A/(h+'.bin')]))
  history.setdefault(u,{})[folder.name]=[row['read_at'],h,row.get('error_type')]
 publish_valid(folder,rows,checks)
 save(D/'checks.json',checks);save(D/'history.json',history)
def classify(files,parents,blocked,checks,history,missing):
 report={}
 for u,ps in parents.items():
  hs=files[u];rs=[checks[h] for h in hs if h not in missing]
  past=sorted(history.get(u,{}).values(),key=lambda r:r[0])
  n=len(past);err=past[-1][2] if past else ''
  if hs&missing:state='存档缺失或校验失败'
  elif any(usable(r) for r in rs):state='已有可读文件'
  elif u in blocked or err in STOP or any(r['state']=='登录或访问限制' for r in rs):state='访问受限或超限'
  elif any(r['state'] in ('加密待核','目录可读','超限待核') for r in rs):state='需人工解析'
  elif n>=3:state='三次未取到有效文件'
  else:state='待补抓'
  report[u]=dict(parents=sorted(ps),hashes=sorted(hs),state=state,attempts=n,last=past[-1][0] if n else '',error=err)
 return report
def maintain(online=True):
 D.mkdir(exist_ok=True)
 with (D/'audit.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  parents,files,blocked=catalogue()
  history=read(D/'history.json');checks=read(D/'checks.json')
  for u,attempts in history.items():
   for _,h,_ in attempts.values():
    if h:files[u].add(h)
  missing=assess(files,checks)
  save(D/'checks.json',checks)
  report=classify(files,parents,blocked,checks,history,missing)
  today=datetime.date.today().isoformat()
  folder=D/('weekly-'+today)
  if online and not (folder/'complete.json').exists():
   queue=[]
   for u,r in report.items():
    if r['state']!='待补抓':continue
    if r['last'] and time.time()-datetime.datetime.fromisoformat(r['last']).timestamp()<86400*min(7,2**r['attempts']):continue
    queue.append(u)
   queue.sort(key=lambda u:(report[u]['attempts'],report[u]['last'],u))
   if queue or (folder/'receipts.json').exists():
    folder.mkdir(exist_ok=True)
    if not (folder/'queue.json').exists():save(folder/'queue.json',queue[:24])
    rows=batch(read(folder/'queue.json'),folder)
    ingest(folder,rows,checks,history,files)
    save(folder/'complete.json',dict(time=now(),count=len(rows)))
    report=classify(files,parents,blocked,checks,history,missing)
  counts=dict(collections.Counter(r['state'] for r in report.values()))
  save(D/'latest.json',dict(time=now(),counts=counts,links=report))
  print('附件检查',counts,file=sys.stderr)
  return report
if __name__=='__main__':maintain('--online' in sys.argv)
