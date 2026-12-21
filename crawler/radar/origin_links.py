"""Extract publicly readable acquisition links. A link is a lead, never a verified notice."""
import re
import html
from urllib.parse import unquote, urlsplit, urljoin

from .candidate_urls import is_listing_url
from .fetch import canonical_url
from .public_safety import protected_url
from .origin_lookup import valid_link

UNRELATED = re.compile(
    r'操作手册|帮助手册|用户手册|操作指南|办事指南|办事流程|入驻指南|供应商注册|'
    r'名单详见|品牌商品名单|违法失信|失信名单|黑名单|信用记录|信用查询|'
    r'隐私政策|免责声明|下载(?:专区|中心|客户端)|(?:资料|资源|数据|立即|工具|客户端)下载|'
    r'APP\s*下载|下载\s*APP|CA.{0,20}指南|常见问题|网站地图|验证码|登录后|公众号|年度报告书',re.I)
ORIGIN = re.compile(r'原文|原始公告|来源网站|信息来源|查看来源|原公告链接|官方公告|原始链接|原发链接|公告原址|原始网址')
ATTACHMENT = re.compile(r'\.(?:pdf|docx?|xlsx?|zip|rar|txt)$', re.I)
INLINE = re.compile(r'https?://[^\s<>"\'，。；【】]+',re.I)
DETAIL = re.compile(r'(?:[0-9a-z_-]{15,}|\d{5,}|(?:detail|notice|article|view|content|portalDetails|ggxx|jyxx)[^/?#]*[/?])',re.I)
DIRECTORY = re.compile(r'/(?:list(?:[_-]\d+)?|index|default|home|search|register|login|download|downloads|help|contact)(?:\.\w+)?/?$',re.I)


def public_target(url):
    """Exclude redactions, signed links, listings, homepages and non-HTTP targets."""
    try:
        if not isinstance(url,str) or not valid_link(url) or is_listing_url(url):
            return False
        p=urlsplit(url)
        host=(p.hostname or '').rstrip('.').lower()
        if not valid_link('https://'+host) or '%' in host or '\\' in url or any(c.isspace()for c in p.netloc):
            return False
        _=p.port  # Ensure malformed ports fail before they enter a retrieval queue.
        if re.search(r'[\x00-\x1f<>*]|\.{3}|…|\[链接\]|【链接】',unquote(url)):
            return False
        if host.endswith(('.localhost','.invalid','.test','.internal','.local')) or host in (
             'beian.miit.gov.cn','www.beian.gov.cn','www.creditchina.gov.cn','creditchina.gov.cn',
             'qiye.qianlima.com','download.bqpoint.com','sso.bidcenter.com.cn'):
            return False
        # Navigation widgets can embed long IDs or queries and look like notices.
        if re.search(r'/(?:login|new_login|register|passport|tts|tts-front|weiboshow)(?:/|\.|$)|/exposure/jiucuo(?:\.|/)|/EbpuAIRobotService/|/llm/intelligent_service',p.path,re.I):
            return False
        if p.fragment and protected_url("https://example.org/?"+p.fragment.split('?')[-1]):
            return False
        if re.search(r'/downloads/agent\.jsp|/(?:register|login|help|guide|manual|passport)(?:/|\.)',p.path,re.I):
            return False
        if p.fragment.startswith(('/', '!/')) and DETAIL.search(p.fragment):
            return True
        if DIRECTORY.search(p.path) and not re.search(r'(?:infoId|articleId|noticeId|fileId|guid|id)=',p.query,re.I):
            return False
        return bool(p.path.strip('/') or re.search(r'(?:infoId|articleId|noticeId|fileId|guid|id)=',p.query,re.I))
    except (ValueError,TypeError,UnicodeError):
        return False


def candidates(doc,receipt):
    """Use parsed content anchors and literal public URLs, including truncated anchor labels."""
    base=receipt.get('final_url') or receipt['url']
    seen={canonical_url(base),canonical_url(receipt['url'])}
    title=doc.get('title') or ''
    anchors=[(v,'anchor') for v in doc.get('links',[])]
    anchors.extend((v,'frame') for v in receipt.get('frame_links',[]))
    anchors.extend((v,'origin') for v in receipt.get('origin_links',[]))
    for line in doc.get('text','').splitlines():
        for match in INLINE.finditer(line):
            prefix=line[max(0,match.start()-30):match.start()]
            url=match[0].rstrip('.,;:!）】、')
            if url.endswith(')') and url.count(')')>url.count('('):
                url=url[:-1]
            anchors.append(({'url':url,'text':prefix.strip()},'literal'))
    for link,method in anchors:
        try:
            href=link.get('url')
            if not isinstance(href,str) or not href.strip() or href.startswith('#'):continue
            href=html.unescape(href.strip())
            if method=='literal' and not href.lower().startswith(('http://','https://')):continue
            url=urljoin(base,href)
            if not public_target(url) or canonical_url(url) in seen:continue
            p=urlsplit(url);host=p.hostname or ''
            label=(link.get('text')or'').strip()
            filename=unquote(p.path).rsplit('/',1)[-1]
            if UNRELATED.search(label+' '+filename):continue
            if method=='frame' and re.search(r'captcha|verify|tracking|recaptcha|analytics|challenge',url,re.I):continue
            filelink=bool(ATTACHMENT.search(filename))
            fileword=bool(re.search(r'(?:附件|采购文件|招标文件|报价单|磋商文件|需求清单|技术参数|投标文件|下载)',label))
            download_route=bool(re.search(r'(?:^|/)(?:file|attach|download)|(?:fileid|attachid|attachguid)=',p.path+'?'+p.query,re.I))
            notice_route=bool(re.search(r'/(?:inviteBid/detail|info|news-|zbpage-|biddetail)/?|\.html?$',p.path,re.I))
            if method=='frame' and not (filelink or download_route or notice_route or DETAIL.search(p.path)):
                continue
            if filelink or (method=='frame' and not notice_route) or (link.get('kind')=='attachment' and
                (download_route or (not notice_route and (fileword or ATTACHMENT.search(label))))):
                reason='public_attachment'
            else:
                marked=bool(ORIGIN.search(label) or method=='origin' or (method=='frame' and notice_route))
                matched=bool(len(label)>15 and len(title)>8 and (label in title or title in label)
                             and re.search('公告|项目|采购|磋商|招标|竞价|中标|成交',title)
                             and host!=urlsplit(base).hostname)
                official=host.endswith(('.gov.cn','.edu.cn','.mil.cn','.cebpubservice.com','.zcygov.cn'))
                raw_label=bool(re.match(r'^(?:https?://|www\.)',label,re.I))
                # Ellipsized labels are not the location. Only follow the actual target.
                direct=bool(official and DETAIL.search(url[len(p.scheme)+3+len(p.netloc):]) and
                            (raw_label or method=='literal' or not label))
                if not (marked or matched or direct):continue
                reason='original_publication_candidate'
            seen.add(canonical_url(url))
            yield dict(from_url=receipt['url'],to_url=url,link_text=label or filename,
                       kind=reason,method=method,evidence_sha256=receipt['sha256'])
        except (ValueError,TypeError,UnicodeError):
            continue
