import re,subprocess,zipfile,json,collections,hashlib,os,shutil,sys
from pathlib import Path
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor
def command(args):
 p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=35)
 if p.returncode:raise ValueError('format')
 return p.stdout.decode('utf8','replace')
def inspect(p):
 b=p.read_bytes()
 def result(kind,state,detail='',sample=''):
  return dict(kind=kind,state=state,detail=detail,sample=re.sub(r'\s+',' ',sample).strip()[:220])
 if hashlib.sha256(b).hexdigest()!=p.stem:return result('异常','校验失败')
 kind='未知'
 try:
  if b.startswith(b'%PDF'):
   kind='PDF'
   if b'%%EOF' not in b[-4096:]:return result(kind,'可能截断')
   info=command([shutil.which('pdfinfo') or '/opt/homebrew/bin/pdfinfo',str(p)])
   n=int(re.search(r'Pages:\s+(\d+)',info)[1])
   if not n:raise ValueError()
   text=command([shutil.which('pdftotext') or '/opt/homebrew/bin/pdftotext','-enc','UTF-8',str(p),'-'])
   pages=text.split('\f')[:n]
   count=sum(len(re.sub(r'\s','',x))>10 for x in pages)
   raster=subprocess.run([shutil.which('pdftoppm') or '/opt/homebrew/bin/pdftoppm','-scale-to','56','-gray',str(p)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=100)
   if raster.returncode or b'Error' in raster.stderr:return result(kind,'渲染待核',f'{n} 页，存在渲染提示',text)
   return result(kind,'文本可读' if count else '图像或少文字',f'{n} 页，{count} 页可提取文字',text)
  if b.startswith(b'PK'):
   kind='ZIP'
   with zipfile.ZipFile(p) as z:
    if len(z.infolist())>1500 or sum(i.file_size for i in z.infolist())>150*1024*1024:return result(kind,'超限待核')
    if z.testzip():raise ValueError()
    if 'word/document.xml' in z.namelist():
     kind='DOCX';s=BeautifulSoup(z.read('word/document.xml'),'xml').get_text(' ',strip=True)
     return result(kind,'文本可读' if s else '待核','CRC 通过',s)
    return result(kind,'压缩包可读','CRC 通过',' / '.join(z.namelist()[:8]))
  if b.startswith(b'Rar!'):
   kind='RAR'
   s=command(['/usr/bin/bsdtar','-tf',str(p)])
   if s:
    with subprocess.Popen(['/usr/bin/bsdtar','-xOf',str(p),'--','*.*'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as z:
     n=len(z.stdout.read(100000001))
     if n>100000000:z.kill()
     if z.wait()==0 and n:return result(kind,'压缩包可读','按扩展名解压读取通过',s)
   return result(kind,'目录可读' if s else '待核','仅核对目录',s)
  if b.startswith(b'\xd0\xcf'):
   kind='Office'
   if 'Workbook'.encode('utf-16le') in b:return result('XLS','待核','工作簿需额外解析器')
   if 'WordDocument'.encode('utf-16le') not in b:return result('Office','待核')
   desc=command(['/usr/bin/file','-b',str(p)])
   s=command(['/usr/bin/textutil','-convert','txt','-format','doc','-stdout',str(p)])
   return result('DOC','文本可读' if s.strip() else '待核',desc[:48],s)
  if b.startswith((b'\xff\xd8',b'\x89PNG')):
   kind='图片'
   s=command(['/usr/bin/sips','-g','pixelWidth','-g','pixelHeight',str(p)])
   return result(kind,'图像或少文字',' × '.join(re.findall(r': (\d+)',s)))
  if b'<' in b[:500]:
   x=BeautifulSoup(b,'html.parser');t=x.get_text(' ',strip=True);title=x.title.get_text(strip=True) if x.title else ''
   reason='登录或访问限制' if re.search('登录|验证码|防火墙|禁止访问|Access Denied|安全验证|访问受限',title+t[:90],re.I) else '网页或下载入口'
   return result('HTML',reason,title[:60],t)
  return result(kind,'待核')
 except Exception as e:return result(kind,'解析待核',type(e).__name__)
def scan(paths):
 with ThreadPoolExecutor(4) as ex:return dict(zip([p.stem for p in paths],ex.map(inspect,paths)))
