"""Offline regression fixtures for native positive-control searches."""
from hashlib import sha256
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from radar.native_recall import audit
from radar.native_search import save_search_page

DAY = "2026-12-14"
START = "2025-12-15"
READ = "2026-12-13T17:30:00Z"  # Beijing Dec 14
DIGEST = "c" * 64
ENDPOINT = "https://www.sxggzyjy.cn/search"
URL = "https://www.sxggzyjy.cn/jydt/notice.html"
TITLE = "学校心理咨询服务项目采购公告"
PUBLISHED = "2026-11-01"


class NativeRecallTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.out = self.root / "data/native-search"
        self.item = dict(sourceUrl=URL, title=TITLE, publishedAt=PUBLISHED,
                         intelligenceType="心理采购", sourceQuality="正文已取得")
        self.body()
        self.before = dict(builtAt="2026-12-07T07:00:00+08:00", archiveProjects=[self.item])
        self.receipt = dict(id="search", source_id="ggzy-shaanxi", provider="native_public_browser_json",
                            keyword="心理", start=START, end=DAY, checked_at=READ, recipe_sha256=DIGEST,
                            status="ok", stop_reason="exhausted", field="title_or_fulltext",
                            pagination_complete=True, field_verified=True, date_verified=True)
        self.result = dict(linkurl=URL, title=TITLE, webdate=PUBLISHED)
        self.page()

    def body(self, text=TITLE):
        body = dict(url=self.item["sourceUrl"], kind="公告正文", sha256="a"*64)
        blob = json.dumps(dict(body, text=text)).encode()
        path = self.root / "publish/bodies" / (sha256(blob).hexdigest() + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        self.item["fullTexts"] = [dict(body, path="bodies/"+path.name)]

    def page(self, *, empty=False, keyword="心理", stamp=READ, endpoint=ENDPOINT, filters=None):
        posted = dict(wd=keyword, pn=0, sdt=START, edt=DAY, fields="title;content", noParticiple="1")
        posted.update(filters or {})
        data = dict(result=dict(records=[] if empty else [self.result], totalcount=int(not empty)))
        path = save_search_page(self.out, endpoint, posted, data, stamp)
        self.receipt.update(pages=[dict(status="ok", offset=0, total=int(not empty), rows=int(not empty),
                                         evidence=str(path.relative_to(self.root)))], reported_total=int(not empty))
        return path

    def review(self, *queries):
        return audit(self.root, DAY, DIGEST, self.before, queries or [self.receipt])

    def status(self, *queries):
        return self.review(*queries)["details"][0]["status"]

    def test_current_source_receipt_and_body_are_independent(self):
        self.assertEqual(self.status(), "found")
        self.receipt.update(records=[dict(url=URL, title=TITLE, published_at=PUBLISHED)])
        self.page(empty=True)
        self.assertEqual(self.status(), "missed")
        self.receipt["pagination_complete"] = False
        self.assertEqual(self.status(), "unresolved")

    def test_different_searches_keep_separate_receipts_for_same_empty_result(self):
        first = self.page(empty=True)
        second = self.page(empty=True, keyword="心育")
        self.assertNotEqual(first, second)
        self.assertEqual(json.loads(first.read_text())["payload"]["wd"], "心理")
        self.assertEqual(first.stem, "epoint-" + sha256(first.read_bytes()).hexdigest())
        self.assertEqual(self.status(), "unresolved")

    def test_only_an_earlier_baseline_can_supply_known_notices(self):
        self.before["builtAt"] = READ
        with self.assertRaises(ValueError):
            self.review()

    def test_superseded_foreign_stale_or_wrong_window_never_counts(self):
        for delta in ({"superseded": True}, {"checked_at": "2026-12-07T07:00:00Z"},
                      {"checked_at": None}, {"provider": "index"}, {"recipe_sha256": "x"},
                      {"start": "2025-12-01"}, {"end": "2026-12-07"}, {"source_id": "ggzy-jiangxi"}):
            with self.subTest(delta=delta):
                self.assertEqual(self.status(dict(self.receipt, **delta)), "not_tested")

    def test_corrupt_or_wrong_source_page_and_missing_receipt(self):
        for params in (dict(keyword="心育"), dict(stamp="2026-12-07T07:00:00Z"),
                       dict(endpoint="https://www.sxggzyjy.cn.invalid/search")):
            self.page(**params)
            self.assertEqual(self.status(), "unresolved")
        path = self.page()
        path.write_bytes(path.read_bytes()+b" ")
        self.assertEqual(self.status(), "unresolved")
        path.unlink()
        self.assertEqual(self.status(), "unresolved")

    def test_no_match_for_conflicting_title_or_date(self):
        self.result["webdate"] = "2026-11-02"
        self.page()
        self.assertEqual(self.status(), "unresolved")
        self.result.update(webdate=PUBLISHED, title="学校心理咨询服务项目结果公告")
        self.page()
        self.assertEqual(self.status(), "unresolved")

    def test_repeated_or_incomplete_pages_cannot_prove_a_miss(self):
        self.result["linkurl"] = "/jydt/neighbour.html"
        self.page()
        self.assertEqual(self.status(), "missed")
        self.receipt["pages"] *= 2
        self.assertEqual(self.status(), "unresolved")
        self.result["linkurl"] = "https://foreign.example/jydt/neighbour.html"
        self.page()
        self.assertEqual(self.status(), "unresolved")

    def test_partial_results_can_reproduce_a_notice_without_proving_exhaustion(self):
        self.receipt.update(status="partial_error", pagination_complete=False,
                            stop_reason="fetch_error", date_verified=False)
        self.receipt["pages"].append(dict(offset=10, status="fetch_error"))
        summary = self.review()["summary"]
        self.assertEqual(summary["total"]["found"], 1)
        self.assertEqual(summary["total"]["failed_pages"], 1)
        self.assertNotIn("details", summary)

    def test_old_title_may_be_an_official_listing_label(self):
        self.result["title"] = "【某市】" + TITLE
        path = self.page()
        legacy = path.with_name("a"*64+".json")
        path.rename(legacy)
        self.receipt["pages"][0]["evidence"] = str(legacy.relative_to(self.root))
        self.assertEqual(self.status(), "unresolved")
        prior = dict(self.receipt, end="2026-12-07", checked_at=self.before["builtAt"],
                     records=[dict(url=URL, title=self.result["title"], published_at=PUBLISHED)])
        self.assertEqual(self.status(prior, self.receipt), "found")

    def test_title_only_scope_does_not_infer_hit_from_body(self):
        self.item["title"] = self.result["title"] = "综合实验室采购"
        self.page()
        self.assertEqual(self.status(), "found")
        self.receipt["field"] = "title"
        self.assertEqual(self.status(), "unresolved")

    def test_unverified_popup_is_never_a_hit_or_a_miss(self):
        self.receipt.update(source_id="aggregator_jianyu360", provider="native_public_browser")
        self.item["sourceUrl"] = "https://shanghai.jianyu360.cn/bid/notice"
        self.body()
        self.receipt["records"] = [dict(url=self.item["sourceUrl"], title=TITLE, published_at=PUBLISHED)]
        self.assertEqual(self.status(), "not_tested")

    def test_new_official_adapter_is_counted_only_with_current_receipts(self):
        sid = "ggzy-jiangsu"
        host = "jsggzy.jszwfw.gov.cn"
        (self.root / "config").mkdir()
        (self.root / "config/source_catalog.json").write_text(json.dumps([
            dict(id=sid, name="江苏公共资源交易平台", domains=[host])]))
        self.assertNotIn(sid, [s["source_id"] for s in self.review()["summary"]["sites"]])
        self.receipt["source_id"] = sid
        self.item["sourceUrl"] = self.result["linkurl"] = "https://" + host + "/jyxx/notice.html"
        self.body()
        self.item["publishedAt"] = PUBLISHED + "T16:12:01+08:00"
        self.result["infodatepx"] = PUBLISHED + " 16:12:01"
        self.result.pop("webdate")
        time = [dict(fieldName="infodatepx", startTime=START+" 00:00:00", endTime=DAY+" 23:59:59")]
        filters = dict(time=time, wd="%E5%BF%83%E7%90%86", sdt="", edt="")
        self.page(endpoint="https://" + host + "/search", filters=filters)
        self.receipt["records"] = [dict(url=self.item["sourceUrl"], title=TITLE,
                                        published_at=PUBLISHED, link_verified=False)]
        self.assertEqual(self.status(), "unresolved")
        self.receipt["records"][0]["link_verified"] = True
        self.assertEqual(self.status(), "found")
        self.page(endpoint="https://" + host + ".example/search", filters=filters)
        self.assertEqual(self.status(), "unresolved")
        self.page(endpoint="https://" + host + "/search", filters=dict(filters, wd="心理"))
        self.assertEqual(self.status(), "unresolved")
        self.receipt["checked_at"] = "2026-12-07T07:00:00Z"
        self.assertNotIn(sid, [s["source_id"] for s in self.review()["summary"]["sites"]])

    def test_out_of_range_pending_and_duplicate_notices_not_added(self):
        self.before["archiveProjects"] += [self.item, dict(self.item, publishedAt="2025-12-08"),
                                           dict(self.item, intelligenceType="待核线索")]
        self.assertEqual(self.review()["summary"]["total"]["known"], 1)
        self.item["fullTexts"][0]["path"] = "bodies/" + "0"*64 + ".json"
        self.assertEqual(self.review()["summary"]["total"]["known"], 0)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for the browser adapter")
    def test_browser_writes_unique_receipts_for_identical_zero_responses(self):
        # Invoke the actual adapter in an isolated folder with a stub browser, no network.
        source = Path(__file__).resolve().parents[1] / "scripts/epoint_browser_search.cjs"
        program = self.root / "scripts" / source.name
        program.parent.mkdir()
        shutil.copy2(source, program)
        cfg = dict(source_id="ggzy-shaanxi", endpoint=ENDPOINT, base=ENDPOINT, payload={})
        (self.root / "config").mkdir()
        (self.root / "config/native_search.json").write_text(json.dumps([cfg]))
        plan = [dict(keyword=k, start=START, end=DAY) for k in ("心理", "心育")]
        (self.out / "epoint-ggzy-shaanxi-plan.json").write_text(json.dumps(plan))
        mock = self.root / "stub.cjs"
        mock.write_text("""
            const page = {goto:async()=>{},evaluate:async(fn,args)=>args.items?[]:
              {status:200,text:JSON.stringify({result:{records:[],totalcount:0}})}};
            module.exports.chromium={launch:async()=>({newPage:async()=>page,close:async()=>{}})};
        """)
        subprocess.run(["node", str(program), "ggzy-shaanxi"], check=True, timeout=10, capture_output=True,
                       env=dict(os.environ, PLAYWRIGHT_MODULE=str(mock)))
        receipts = json.loads((self.out / "queries-browser-ggzy-shaanxi.json").read_text())
        paths = [self.root / r["pages"][0]["evidence"] for r in receipts]
        self.assertEqual(len(set(paths)), 2)
        self.assertEqual([json.loads(p.read_text())["payload"]["wd"] for p in paths], ["心理", "心育"])
        for path in paths:
            self.assertEqual(path.stem, "epoint-" + sha256(path.read_bytes()).hexdigest())
