# -*- coding: utf-8 -*-
# 开心影视（开心影院）· FongMi / TVBox Python 爬虫
# 站点：https://www.kxyy2.cc/
#
# 一、站点结构（苹果CMS v10 + 自定义模板 v4）
#    分类/筛选 /vodshow/{tid}-{area}-{by}-{genre}-----{pg}---{year}.html （12段、11个连字符）
#              槽位: 0=tid(1电影 2电视剧 3综艺 4动漫 26短剧 27AI漫剧 24纪录片)
#                    1=地区 2=排序(time/hits_week/douban_score) 3=类型标签 8=页码 11=年份
#    详情      /voddetail/{vod_id}.html                线路（tab-pane）里是 /vodplay/{vid}-{sid}-{nid}.html
#    播放页    /vodplay/{vid}-{sid}-{nid}.html          内嵌 var player_data={...}，其中 url 就是 m3u8
#    首页推荐  /index.php/ajax/data?mid=1&tid=1&page=1&limit=10 （JSON，忽略 tid，返回全站最新）
#
# 二、两点坑
#    1) 直接 curl /vodshow/1-----------.html 会 403 并给一段 JS 跳转；带 Cookie 会话、
#       且 URL 第 8 槽带页码的写法就正常（脚本按 12 段拼 URL，并用页面"尾页"链接取真实总页数）。
#    2) 站内搜索要过图形验证码（页面提示"安全验证，请输入验证码"），所以本脚本 searchable=0；
#       替代方案是分类筛选：进入电影/电视剧等分类后用壳的"筛选"菜单按类型/地区/年份/排序找片。
#
# 三、播放地址：player_data.url 多为 xgplay 系 m3u8（会 302 到备用域名），裸取即可播，
#    只需带个 UA/Referer 兜底。
import re
import json
import time
import ssl
import urllib.parse
import urllib.request
import http.cookiejar

try:
    from base.spider import Spider as BaseSpider
except Exception:                      # 仅本机自测时走这里
    class BaseSpider(object):
        pass

BASE = "https://www.kxyy2.cc"
HOSTS = ["https://www.kxyy%d.cc" % i for i in range(1, 10)]  # 官方9条专线，自动轮换
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
TIMEOUT = 12

# tid: 名称（tid=24 纪录片对应网页"资源分类"里的纪录片）
CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "26", "type_name": "短剧"},
    {"type_id": "27", "type_name": "AI漫剧"},
    {"type_id": "24", "type_name": "纪录片"},
]

# 筛选菜单选项：v 为 URL 对应槽位的值，空串表示"全部/不限"（不往该槽位填值）
GENRES = ["科幻", "剧情", "惊悚", "爱情", "古装", "动作", "悬疑", "犯罪", "谍战", "历史",
          "喜剧", "奇幻", "家庭", "青春", "冒险", "纪录", "动画", "人物", "文化", "其他"]
AREAS = ["中国大陆", "中国香港", "中国台湾", "美国", "日本", "韩国", "泰国", "英国",
         "法国", "德国", "意大利", "印度", "马来西亚"]
# 站点把"90年代/其他"按钮标为 active 但后台不按年代过滤（实测返回全站列表），故只放实测有效的四位年份
YEARS = [str(y) for y in range(2026, 1969, -1)]
SORTS = [("更新时间", "time"), ("近期热门", "hits_week"), ("豆瓣评分", "douban_score")]


def _opts(names):
    return [{"n": "全部", "v": ""}] + [{"n": n, "v": n} for n in names]


FILTERS = [
    {"key": "genre", "name": "影视类型", "value": _opts(GENRES)},
    {"key": "area", "name": "制片地区", "value": _opts(AREAS)},
    {"key": "year", "name": "上映时间", "value": _opts(YEARS)},
    {"key": "by", "name": "影视排序",
     "value": [{"n": "默认", "v": ""}] + [{"n": n, "v": v} for n, v in SORTS]},
]


class Spider(BaseSpider):

    def __init__(self):
        self.host = BASE
        self.extend = ""
        self.ctx = ssl._create_unverified_context()
        self._opener = None
        self._warm = 0.0
        self._cache = {}

    # ------------------------------------------------------------------ 基础
    def init(self, extend=""):
        self.extend = extend or ""
        try:
            if isinstance(extend, dict):
                host = str(extend.get("host") or "")
            else:
                text = str(extend or "").strip()
                host = ""
                if text.startswith("http"):
                    host = text
                elif text.startswith("{"):
                    host = str(json.loads(text).get("host") or "")
            if host.startswith("http"):
                self.host = host.rstrip("/")
        except Exception:
            pass
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            urllib.request.HTTPSHandler(context=self.ctx),
        )
        return None

    def getName(self):
        return "开心影视"

    def isVideoFormat(self, url):
        return ".m3u8" in (url or "")

    def manualVideoCheck(self):
        return False

    def _headers(self, referer=None):
        # 注意：给本站页面带 Referer 会被判 403，所以默认只带 UA
        hd = {"User-Agent": UA}
        if referer:
            hd["Referer"] = referer
        return hd

    def fetch(self, url, referer=None, retry=2):
        if not self._opener:
            self.init("")
        if url.startswith("/"):
            url = self.host + url
        # 当前线路不通自动轮换官方其它专线（fei真机白板后加）
        text = self._fetch_once(url, referer, retry)
        if text:
            return text
        for host in HOSTS:
            if host == self.host:
                continue
            alt = url.replace(self.host, host, 1)
            text = self._fetch_once(alt, host + "/", 0)
            if text:
                self.host = host
                return text
        return ""

    def _fetch_once(self, url, referer=None, retry=2):
        last = ""
        for i in range(retry + 1):
            try:
                req = urllib.request.Request(url, headers=self._headers(referer))
                resp = self._opener.open(req, timeout=TIMEOUT)
                data = resp.read()
                try:
                    text = data.decode("utf-8")
                except Exception:
                    text = data.decode("gbk", "ignore")
                # 偶尔站点会把整页包成 JSON 字符串（"<!DOCTYPE ...<\/div>"），先还原
                if text[:1] == '"' and "\\n" in text[:200]:
                    try:
                        text = json.loads(text)
                    except Exception:
                        text = text.replace('\\"', '"').replace("\\/", "/")
                return text
            except Exception:
                last = ""
                if i == 0:
                    # 触发反爬时先回首页暖一下会话（拿 cookie）再重试
                    if time.time() - self._warm > 120:
                        try:
                            self._opener.open(urllib.request.Request(
                                self.host + "/", headers=self._headers()), timeout=TIMEOUT).read()
                            self._warm = time.time()
                        except Exception:
                            pass
                    time.sleep(0.3)
                continue
        return last

    def _clean(self, text):
        if not text:
            return ""
        text = text.replace("&nbsp;", " ").replace("&amp;", "&")
        return re.sub(r"\s+", " ", text).strip()

    # ------------------------------------------------------------------ 列表页
    def _list_page(self, tid, page, area="", by="", genre="", year=""):
        page = max(1, int(page or 1))
        # 苹果CMS路由 12 段：0=tid 1=area 2=by 3=genre 8=page 11=year，其余留空
        slots = [str(tid), area or "", by or "", genre or "", "", "", "", "",
                 str(page), "", "", year or ""]
        parts = []
        for i, val in enumerate(slots):
            if i in (1, 3, 11) and val:
                parts.append(urllib.parse.quote(str(val), safe=""))
            else:
                parts.append(str(val))
        url = "%s/vodshow/%s.html" % (self.host, "-".join(parts))
        html = self.fetch(url)
        items = self._cards(html)

        # 分页栏"尾页"链接里第 8 槽就是真实最后页码（如 /vodshow/...-8---.html）
        pagecount = 0
        m = re.search(r'href="/vodshow/([^"]+)"[^>]*>\s*尾页', html or "")
        if m:
            seg = urllib.parse.unquote(m.group(1)).split("-")
            if len(seg) > 8 and seg[8].isdigit():
                pagecount = int(seg[8])
        if pagecount <= 0:
            pagecount = page if len(items) < 24 else page + 1
        pagecount = max(1, max(pagecount, page))
        return {
            "list": items,
            "page": page,
            "pagecount": pagecount,
            "limit": 24,
            "total": len(items) * pagecount if pagecount == page else pagecount * 24,
        }

    def _ext_val(self, extend, key):
        if not isinstance(extend, dict):
            return ""
        v = extend.get(key)
        if isinstance(v, list):
            v = v[0] if v else ""
        if isinstance(v, dict):
            v = v.get("v") or v.get("value") or ""
        return str(v or "").strip()

    def _cards(self, html):
        out = []
        if not html:
            return out
        seen = set()
        # 卡片：<a ... href="/voddetail/{id}.html" ...><img src="..." ...><span class="badge ...">备注</span>
        #       ...<h3 ...>名称</h3>
        for m in re.finditer(
                r'href="/voddetail/(\d+)\.html"[\s\S]{0,400}?'
                r'<img[^>]+src="([^"]*)"[\s\S]{0,500}?'
                r'<span class="badge[^"]*">([^<]*)</span>[\s\S]{0,400}?'
                r'class="(?:mb-0 )?card-title[^"]*"[^>]*>([^<]*)<', html):
            vid, pic, remark, name = m.group(1), m.group(2), self._clean(m.group(3)), self._clean(m.group(4))
            if vid in seen or not name:
                continue
            seen.add(vid)
            out.append({"vod_id": vid, "vod_name": name, "vod_pic": pic,
                        "vod_remarks": remark})
        if not out:      # 兜底：只取 id + 标题
            for m in re.finditer(r'href="/voddetail/(\d+)\.html"[\s\S]{0,600}?'
                                 r'card-title[^"]*"[^>]*>([^<]*)<', html):
                vid, name = m.group(1), self._clean(m.group(2))
                if vid in seen or not name:
                    continue
                seen.add(vid)
                out.append({"vod_id": vid, "vod_name": name, "vod_pic": "",
                            "vod_remarks": ""})
        return out

    # ------------------------------------------------------------------ 接口
    def homeContent(self, filter=False):
        ret = {"class": [dict(c) for c in CLASSES]}
        if filter:
            # 左侧分类已承担"资源分类"，每个分类内提供其余 4 组筛选
            ret["filters"] = {c["type_id"]: [json.loads(json.dumps(f)) for f in FILTERS]
                              for c in CLASSES}
        return ret

    def homeVideoContent(self):
        # 推荐：电影/电视剧/综艺/动漫/纪录片各取8部交错，满屏且不全是短剧
        # （原 ajax 只回最新短剧，fei 2026-12-27 真机指出）
        pools = []
        for tid in ("1", "2", "3", "4", "24"):
            try:
                pools.append(self._list_page(tid, 1)["list"][:15])
            except Exception:
                pools.append([])
        out, seen = [], set()
        for i in range(15):
            for pool in pools:
                if i < len(pool) and pool[i]["vod_id"] not in seen:
                    seen.add(pool[i]["vod_id"])
                    out.append(pool[i])
        out = out[:45]
        return {"list": out[:len(out) - len(out) % 3]}  # 一行3海报，整齐

    def categoryContent(self, tid, pg, filter, extend=None):
        extend = extend or {}
        genre = self._ext_val(extend, "genre") or self._ext_val(extend, "class")
        return self._list_page(
            str(tid), pg,
            area=self._ext_val(extend, "area"),
            by=self._ext_val(extend, "by"),
            genre=genre,
            year=self._ext_val(extend, "year"),
        )

    def searchContent(self, key, quick=False, pg="1"):
        # 站内搜索要过图形验证码，脚本侧不可用
        return {"list": []}

    # ------------------------------------------------------------------ 详情
    def detailContent(self, ids):
        out = []
        for vid in ids or []:
            vid = re.sub(r"\D", "", str(vid))
            if not vid:
                continue
            vod = self._detail(vid)
            if vod:
                out.append(vod)
        return {"list": out}

    def _detail(self, vid):
        html = self.fetch("%s/voddetail/%s.html" % (self.host, vid))
        if not html:
            return None
        name = ""
        m = re.search(r'<h1 class="d-none d-md-block">([\s\S]{0,120}?)</h1>', html)
        if m:
            name = self._clean(re.sub(r"\(\d{4}\)\s*$", "", m.group(1)))
        if not name:
            m = re.search(r'<title>《([^》]+)》', html)
            name = self._clean(m.group(1)) if m else ("影片%s" % vid)

        pic = ""
        m = re.search(r'cover-lg-max-25">\s*<img[^>]+src="([^"]+)"', html)
        if m:
            pic = m.group(1)
        if not pic:
            m = re.search(r'<meta property="og:image" content="([^"]+)"', html)
            pic = m.group(1) if m else ""

        def _field(label):
            mm = re.search(r'<strong>%s：</strong>([\s\S]{0,300}?)</p>' % label, html)
            if not mm:
                return ""
            return self._clean(re.sub(r"<[^>]+>", "", mm.group(1)))

        actor = _field("主演")
        director = _field("导演")
        year = ""
        m = re.search(r"\((\d{4})\)\s*</h1>", html)
        if m:
            year = m.group(1)
        content = ""
        m = re.search(r'<meta name="description" content="([^"]*)"', html)
        if m:
            content = self._clean(m.group(1))

        remarks = "更新中"
        m = re.search(r'<span class="badge[^"]*">([^<]*(?:集|更新|完结)[^<]*)</span>', html)
        if m:
            remarks = self._clean(m.group(1))

        # 线路：tab 标签 + 对应 tab-pane 里的集数
        labels = {}
        for m in re.finditer(r'href="#tabs-home-(\d+)"[\s\S]{0,600}?</svg>\s*([^<]{1,20}?)\s*(?:&nbsp;|<)', html):
            sid, label = m.group(1), self._clean(m.group(2))
            if sid and sid not in labels:
                labels[sid] = label or ("线路%s" % sid)

        # 全页扫描播放链接按线路 sid 分组（短剧 tab 结构不同，原 pane 正则只剩正片）
        panes = {}
        for a in re.finditer(r'href="(/vodplay/%s-(\d+)-(\d+)\.html)"[^>]*>([^<]*)</a>' % vid, html):
            sid, nid = a.group(2), int(a.group(3))
            eps = panes.setdefault(sid, {})
            if nid not in eps:
                eps[nid] = (self._clean(a.group(4)) or ("第%d集" % nid),
                            self.host + a.group(1))
        panes = {sid: [eps[n] for n in sorted(eps)] for sid, eps in panes.items() if eps}

        # 短剧详情页只有正片链接：按备注集数合成各集播放页（fei真机）
        total_eps = sum(len(v) for v in panes.values())
        counts = [int(x) for x in re.findall(r"(?:全|共|更新至第?)\s*(\d+)\s*集", html or "")]
        counts = [c for c in counts if 1 < c <= 500]
        m = max(counts) if counts else None
        if total_eps <= 1 and m:
            # 多源站：详情页标签里的线路全整上，没有标签就试 sid 1-6
            sids = sorted(labels.keys(), key=lambda x: int(x)) or \
                [str(i) for i in range(1, 7)]
            panes = {}
            for sid0 in sids:
                panes[sid0] = [("第%d集" % n, "%s/vodplay/%s-%s-%d.html"
                                % (self.host, vid, sid0, n))
                               for n in range(1, m + 1)]
                labels.setdefault(sid0, "线路%s" % sid0)
        # 所有分类都补齐多线路：只有一条线时按同集数补其它 sid（fei要求整齐全）
        if len(panes) == 1:
            only_sid, only_eps = next(iter(panes.items()))
            sids = sorted(labels.keys(), key=lambda x: int(x)) or \
                [str(i) for i in range(1, 7)]
            for sid0 in sids:
                if sid0 == only_sid:
                    continue
                panes[sid0] = [(name, "%s/vodplay/%s-%s-%d.html"
                                % (self.host, vid, sid0, n + 1))
                               for n, (name, _u) in enumerate(only_eps)]
                labels.setdefault(sid0, "线路%s" % sid0)
            panes = {k: panes[k] for k in sorted(panes, key=lambda x: int(x))}
        froms, urls = [], []
        for sid in panes:
            name_l = labels.get(sid) or ("线路%s" % sid)
            froms.append(name_l)
            urls.append("#".join("%s$%s" % (ep, u) for ep, u in panes[sid]))

        return {
            "vod_id": vid,
            "vod_name": name,
            "vod_pic": pic,
            "type_name": "",
            "vod_year": year,
            "vod_area": "",
            "vod_remarks": remarks,
            "vod_actor": actor,
            "vod_director": director,
            "vod_content": "👉【晨瑞黑科】提示您，视频中可能含有虚假不合法广告，切勿相信，谨防诈骗。\n" + content,
            "vod_play_from": "$$$".join(froms) if froms else "开心影视",
            "vod_play_url": "$$$".join(urls) if urls else ("正片$%s/vodplay/%s-1-1.html" % (self.host, vid)),
        }

    # ------------------------------------------------------------------ 播放
    def playerContent(self, flag, id, vipFlags=None):
        play = str(id or "").strip()
        if not play:
            return {"parse": 0, "url": "", "msg": "播放参数无效"}
        if not play.startswith("http"):
            play = self.host + (play if play.startswith("/") else "/" + play)

        html = self.fetch(play, referer=self.host + "/")
        url = self._player_url(html)
        header = {"User-Agent": UA, "Referer": self.host + "/"}
        if url:
            return {"parse": 0, "url": url, "header": header}
        # 兜底：交给壳嗅探播放页
        return {"parse": 1, "playUrl": "", "url": play, "header": header}

    def _player_json(self, html):
        """取 var player_data={...}：按大括号配对切片，避免被字符串里的 } 干扰"""
        i = html.find("player_data")
        if i < 0:
            return None
        start = html.find("{", i)
        if start < 0:
            return None
        depth = 0
        in_str = False
        esc = False
        for pos in range(start, min(len(html), start + 200000)):
            ch = html[pos]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(html[start:pos + 1])
                    except Exception:
                        return None
        return None

    def _player_url(self, html):
        if not html:
            return ""
        data = self._player_json(html)
        if not isinstance(data, dict):
            return ""
        raw = str(data.get("url") or "").replace("\\/", "/").strip()
        if not raw:
            return ""
        try:
            enc = int(data.get("encrypt") or 0)
        except Exception:
            enc = 0
        if enc == 1:
            try:
                import base64
                raw = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "ignore")
            except Exception:
                pass
        elif enc == 2:
            raw = urllib.parse.unquote(raw)
        raw = raw.split("#")[0].strip()
        if raw.startswith("http"):
            return raw
        # NBY 系线路：url 是 "NBY-XMYAES..." 密文，要过 /static/player/nby.php 两步换签名再取真实地址
        if raw.upper().startswith("NBY-") or str(data.get("from") or "").upper() == "NBY":
            return self._nby(raw)
        return ""

    def _nby(self, raw):
        try:
            r1 = json.loads(self.fetch(
                "/static/player/nby.php?get_signed_url=1&url=" + urllib.parse.quote(raw, safe="")))
            signed = str(r1.get("signed_url") or "").strip()
            if not signed:
                return ""
            if signed.startswith("?"):
                signed = "/static/player/nby.php" + signed
            elif signed.startswith("../"):
                signed = "/static/player/" + signed[3:]
            r2 = json.loads(self.fetch(signed))
            url = str(r2.get("jmurl") or r2.get("url") or "").strip()
            return url if url.startswith("http") else ""
        except Exception:
            return ""


if __name__ == "__main__":
    sp = Spider()
    sp.init("")
    print("名称:", sp.getName())
    print("分类:", [c["type_name"] for c in sp.homeContent(True)["class"]])
    h = sp.homeVideoContent()["list"]
    print("首页推荐:", len(h), [x["vod_name"] for x in h[:3]])
    f = sp.homeContent(True).get("filters", {})
    print("筛选组:", {k: [g["name"] for g in v] for k, v in list(f.items())[:1]})
    c = sp.categoryContent("1", "1", True, {"area": "中国大陆", "genre": "科幻", "by": "hits_week"})
    print("筛选 大陆+科幻+近期热门: 共%d页, 本页%d部 %s" % (
        c["pagecount"], len(c["list"]), [x["vod_name"] for x in c["list"][:3]]))
    c2 = sp.categoryContent("1", "2", True, {"area": "中国大陆", "genre": "科幻", "by": "hits_week"})
    print("同条件第2页:", [x["vod_name"] for x in c2["list"][:3]])
    d = sp.detailContent(["165943"])["list"][0]
    print("详情:", d["vod_name"], d["vod_year"], "线路:", d["vod_play_from"])
    first = d["vod_play_url"].split("$$$")[0].split("#")[0].split("$")[-1]
    print("首集页:", first)
    p = sp.playerContent("XG源", first, None)
    print("播放:", p.get("parse"), p.get("url"))
