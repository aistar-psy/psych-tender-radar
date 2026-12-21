import os,sys,json,hashlib,time,threading,collections,uuid,datetime
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from urllib.parse import urlsplit,urljoin
ROOT=Path(os.environ['RADAR']) if __name__=='__main__' and os.environ.get('RADAR') else Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from radar.http import secure_session
from radar.paths import public_dir
from radar.documents import MAX_BYTES
sys.path.insert(0,str(public_dir(ROOT)))
from fetch_public_notices import public_url
A=ROOT/'data/reprocessed/archive-v1'
def read(p):return json.loads(p.read_text()) if p.exists() else {}
def save(p,x):
 t=p.with_name(uuid.uuid4().hex+'.tmp');t.write_text(json.dumps(x,ensure_ascii=False));os.replace(t,p)
def sha(b):return hashlib.sha256(b).hexdigest()
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
DEADLINE=60
locks=collections.defaultdict(lambda:threading.Semaphore(2))
def fetch(u,out):
 row=dict(url=u,kind='attachment',read_at=now(),provider='attachment_retry',status='failed')
 try:
  with locks[urlsplit(u).hostname],secure_session() as s:
   target=u; started=time.monotonic()
   try:
    for _ in range(6):
     public_url(target,resolve=True)
     with s.get(target,stream=True,allow_redirects=False,timeout=(6,15)) as r:
      row.update(status_code=r.status_code,final_url=r.url)
      if r.is_redirect:
       target=urljoin(target,r.headers['Location']);continue
      if r.status_code!=200:raise ValueError('HTTP_'+str(r.status_code))
      body=bytearray()
      for buf in r.iter_content(65536):
       body.extend(buf)
       if time.monotonic()-started>DEADLINE:raise ValueError("read_deadline")
       if len(body)>MAX_BYTES:raise ValueError('oversize')
      if not body:raise ValueError('empty')
      if not r.headers.get('Content-Encoding') and r.headers.get('Content-Length') and len(body)!=int(r.headers['Content-Length']):raise ValueError('truncated')
      h=sha(body);p=out/(h+'.bin')
      if not p.exists():
       t=out/(uuid.uuid4().hex+'.tmp');t.write_bytes(body);os.replace(t,p)
      if sha(p.read_bytes())!=h:raise ValueError('checksum')
      row.update(status='ok',path=p.name,sha256=h,content_type=r.headers.get('Content-Type',''))
      return row
    raise ValueError('redirect_limit')
   finally:time.sleep(.42)
 except Exception as e:row['error_type']=getattr(e,'category',None) or (str(e)[:32] if type(e)==ValueError else type(e).__name__)
 return row
def batch(urls,out):
 out.mkdir(parents=True,exist_ok=True)
 f=out/'receipts.json';rows=read(f)
 queues=collections.defaultdict(list)
 for u in urls:
  if u not in rows:queues[urlsplit(u).hostname].append(u)
 order=[]
 while any(queues.values()):order.extend(q.pop() for q in queues.values() if q)
 with ThreadPoolExecutor(6) as ex:
  for task in as_completed([ex.submit(fetch,u,out) for u in order]):
   row=task.result();rows[row['url']]=row
   if len(rows)%20==0:
    save(f,rows);print(len(rows),collections.Counter(v.get('error_type','received') for v in rows.values()),flush=True)
 save(f,rows);return rows
