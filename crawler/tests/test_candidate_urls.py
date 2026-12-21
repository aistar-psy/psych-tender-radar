import unittest
from radar.candidate_urls import is_listing_url


class CandidateUrlTests(unittest.TestCase):
    def test_procurement_homepages_and_henan_columns_are_discovery_only(self):
        for url in (
            'https://puyang.zfcg.henan.gov.cn/',
            'https://www.sxggzyjy.cn',
            'https://www.uwh.edu.cn/',
            'https://www.qhpolice.edu.cn/',
            'https://www.gdpt.edu.cn/main/index/index.html',
            'https://www.qhpolice.edu.cn/39/list.htm',
            'https://www.bidcenter.com.cn/newssearchyz-30355360.html',
            'https://www.bidcenter.com.cn/newssearchzb-187204168.html',
            'https://xuchang.zfcg.henan.gov.cn/puyang',
            'https://ruzhou.zfcg.henan.gov.cn/ruzhou/',
            'https://zhecheng.zfcg.henan.gov.cn/henan/list2?bz=1&pageNo=24&pageSize=20',
        ):
            with self.subTest(url=url): self.assertTrue(is_listing_url(url))

    def test_henan_content_and_query_routed_homepage_notices_survive(self):
        for url in (
            'https://puyang.zfcg.henan.gov.cn/puyang/content?channelCode=H701401&infoId=2030625',
            'https://example.edu.cn/?noticeId=123',
            'https://example.edu.cn/puyang/',
        ):
            with self.subTest(url=url): self.assertFalse(is_listing_url(url))

    def test_keyword_hotlists_are_not_notices(self):
        for url in (
            'https://www.bidcenter.com.cn/hotlist-1-5206-5d9a96040d5d22a66cd59fe5da1dd410.html',
            'https://www.qianlima.com/hot4200465/',
            'https://m.bidcenter.com.cn/enterprise/szswjqjyj/',
            'https://www.jianyu360.cn/jycms/i_0601/440600_---1.html',
        ):
            with self.subTest(url=url): self.assertTrue(is_listing_url(url))

    def test_hotlist_names_do_not_block_other_hosts_or_real_notice_routes(self):
        for url in (
            'https://example.edu.cn/hot4200465/',
            'https://sxs.qianlima.com/zbcontent-621908232.html',
            'https://www.bidcenter.com.cn/news-444881426-4.html',
            'https://xinjiang.jianyu360.cn/jybx/20261007_26100691082271.html',
        ):
            with self.subTest(url=url): self.assertFalse(is_listing_url(url))

    def test_known_aggregate_and_official_directories(self):
        for url in (
            'https://www.bidcenter.com.cn/zhaobiao/agencies_1141_360803_0/',
            'https://m.bidcenter.com.cn/zhaobiao/zbkeyw-65905-0-2.html',
            'https://www.qianlima.com/gjxx/27509_2703_0',
            'https://www.ccgp.gov.cn/cggg/zygg/gkzb/index_3.htm',
            'https://www.hnnkyy.com/index.php?m=content&c=index&a=lists&catid=750',
        ):
            with self.subTest(url=url): self.assertTrue(is_listing_url(url))

    def test_real_announcements_and_query_routed_notices_survive(self):
        for url in (
            'https://www.bidcenter.com.cn/news-308232188-1.html',
            'https://www.qianlima.com/bid-630696332.html',
            'https://www.ccgp.gov.cn/cggg/zygg/gkzb/202609/t20260921_1.htm',
            'https://www.hnnkyy.com/index.php?a=show&c=index&catid=744&id=8764&m=content',
            'https://example.edu.cn/zbcontent/123.html',
        ):
            with self.subTest(url=url): self.assertFalse(is_listing_url(url))

    def test_observed_jszhaobiao_and_zhaobiao_result_directories(self):
        for url in (
            'https://www.jszhaobiao.cn/s5595/',
            'https://new.zhaobiao.cn/ts_i_02_s_0_a_0_t_03050041_p_1.html',
            'https://new.zhaobiao.cn/ts_i_0201_s_0_a_0_t_03050041_p_1.html',
            'https://s.zhaobiao.cn/search_q_心理_f_02_s_01_p_1.html',
        ):
            with self.subTest(url=url): self.assertTrue(is_listing_url(url))

    def test_observed_aggregate_notice_links_and_other_hosts_survive(self):
        for url in (
            'https://www.jszhaobiao.cn/notice-detail-333842804.html',
            'https://www.jszhaobiao.cn/negotiate-detail-333839566.html',
            'https://zb.zhaobiao.cn/bidding_v_33a64d1f0cd2f1af29c304ee2b66debd.html',
            'https://example.edu.cn/s5595/',
            'https://example.edu.cn/ts_i_02_s_0_a_0_t_03050041_p_1.html',
        ):
            with self.subTest(url=url): self.assertFalse(is_listing_url(url))

    def test_university_cms_columns_and_observed_procurement_indexes(self):
        from radar.diary_intake import identity_url
        from radar.documents import parse_document
        for url in (
            'https://www.njxzc.edu.cn/1/main.psp',
            'https://zbcg.example.edu.cn/main.psp?page=2',
            'https://example.edu.cn/tzgg/list.htm',
            'https://example.edu.cn/29/list10.htm',
            'https://example.edu.cn/29/list_2.html',
            'https://zbcg.zzdc.com.cn/zzdc/portal/index',
            'https://b2b.10086.cn/b2b/main/preIndex.html',
            'https://www.yandu.gov.cn/module/xxgk/search_custom.jsp?fieldConfigId=108090&fields=',
        ):
            with self.subTest(url=url):
                self.assertTrue(is_listing_url(url))
                self.assertFalse(identity_url(url))
                html = '<html><body><h1>中学心理服务采购公告</h1><main>项目概况 预算10万元</main></body></html>'
                self.assertEqual(parse_document(html.encode(),url,'text/html')['page_kind'], 'non_notice')

    def test_cms_detail_routes_and_other_domains_remain_usable(self):
        for url in (
            'https://www.njxzc.edu.cn/2e/74/c3561a142964/page.htm',
            'https://www.njxzc.edu.cn/49/63/c5698a149859/page.htm',
            'https://example.edu.cn/29/main.psp?articleId=108070',
            'https://example.edu.cn/list.htm?infoId=124',
            'https://b2b.10086.cn/b2b/main/preIndex.html#/notice/detail/234567',
            'https://example.org/1/main.psp',
            'https://example.org/module/xxgk/search_custom.jsp',
        ):
            with self.subTest(url=url):
                self.assertFalse(is_listing_url(url))
