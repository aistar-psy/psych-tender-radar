import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from radar.enrichment import parsed_evidence

class EvidenceCacheTests(unittest.TestCase):
 def test_same_bytes_and_url_reuse_current_parser_across_memory_cache_eviction(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);raw=b'<html><title>school</title><body>psychology</body></html>'
   for name in ('first','second'):
    p=root/(name+'.bin');p.write_bytes(raw);p.with_suffix('.json').write_text(json.dumps({'evidence':{'url':'https://e.example/notice'}}))
   with patch('radar.enrichment.PARSE_CACHE_DIR',root/'cache'),patch('radar.enrichment.parser_signature',return_value='current'),patch('radar.documents.parse_document',return_value={'status':'ok','text':'actual notice'}) as parse:
    parsed_evidence.cache_clear();a=parsed_evidence(str(root/'first.bin'));parsed_evidence.cache_clear();b=parsed_evidence(str(root/'second.bin'))
    self.assertEqual(a,b);self.assertEqual(parse.call_count,1)
   parsed_evidence.cache_clear()

 def test_parser_revision_invalidates_saved_parse(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);p=root/'body.bin';p.write_bytes(b'<html>notice</html>');p.with_suffix('.json').write_text(json.dumps({'evidence':{'url':'https://e.example/notice'}}))
   with patch('radar.enrichment.PARSE_CACHE_DIR',root/'cache'),patch('radar.documents.parse_document',return_value={'status':'ok','text':'body'}) as parse:
    for version in ('old','new'):
     parsed_evidence.cache_clear()
     with patch('radar.enrichment.parser_signature',return_value=version):parsed_evidence(str(p))
    self.assertEqual(parse.call_count,2)
   parsed_evidence.cache_clear()

 def test_tampered_cached_text_is_reparsed_from_saved_raw(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);p=root/'body.bin';p.write_bytes(b'<html>real notice</html>');p.with_suffix('.json').write_text(json.dumps({'evidence':{'url':'https://e.example/notice'}}))
   with patch('radar.enrichment.PARSE_CACHE_DIR',root/'cache'),patch('radar.enrichment.parser_signature',return_value='current'),patch('radar.documents.parse_document',return_value={'status':'ok','text':'real notice'}) as parse:
    parsed_evidence.cache_clear();parsed_evidence(str(p));f=next((root/'cache').glob('*.json'));bad=json.loads(f.read_text());bad['parsed']['text']='unverified replacement';f.write_text(json.dumps(bad))
    parsed_evidence.cache_clear();result=parsed_evidence(str(p));self.assertEqual(result['text'],'real notice');self.assertEqual(parse.call_count,2)
   parsed_evidence.cache_clear()
