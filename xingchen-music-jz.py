# -*- coding: utf-8 -*-
# 星尘音乐 | JZ定制PY v19 —— OK影视/TVBox Python 爬虫
# 由星尘音乐 buye T4 JS 路由改写：不依赖不夜系统。py 里跑不了 JS 引擎，
# 本版把内嵌星尘/洛雪(lx-music)音源脚本的 musicUrl 接口逐个扒出重写成
# Python 多接口竞速/兜底（无 key 接口；带第三方 key 的接口不内嵌、不用）。
# 沙箱海外出口测不通但形态正常的接口保留作兜底排在已验通接口之后，
# 国内真机能通就赚到；明确 404/已关闭的接口已砍。兼容 Python 3.8。
# 平台：QQ音乐/网易云/酷狗/酷我/咪咕，分类为各平台排行榜（筛选切换榜单）。
import base64
import json
import re
import ssl
import time
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
PLAT_NAMES = {"tx": "QQ音乐", "wy": "网易云", "kg": "酷狗", "kw": "酷我", "mg": "咪咕"}
MG_HEADERS = {"appid": "h5", "channel": "014X031", "subchannel": "014X031",
              "platform": "H5", "ua": "Android_migu", "version": "6.8.8"}

# 榜单：(榜单名, 平台榜单ID)，对齐原版不夜界面清单，拿不到的以同平台近似榜替代
BOARDS = {
    "tx": [("新歌榜", "27"), ("飙升榜", "62"), ("说唱榜", "58"), ("热歌榜", "26")],
    "wy": [("飙升榜", "19723756"), ("新歌榜", "3779629"), ("原创榜", "2884035"),
           ("热歌榜", "3778678"), ("说唱榜", "991319590")],
    "kg": [("TOP500", "8888"), ("飙升榜", "6666"), ("蜂鸟流行音乐榜", "59703"),
           ("新歌榜", "74534"), ("短视频热歌榜", "52144")],
    "kw": [("飙升榜", "93"), ("新歌榜", "17"), ("热歌榜", "16"),
           ("抖音热歌榜", "158"), ("畅销榜", "145"), ("先锋榜", "104")],
    "mg": [("新歌榜", "27553319"), ("热歌榜", "27186466"), ("全网热歌榜", "83048887"),
           ("飙升榜", "83049116"), ("抖音热歌榜", "83049014")],
}
PAGE_SIZE = 30


def _b64e(obj):
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8").rstrip("=")


def _b64d(text):
    pad = "=" * (-len(text) % 4)
    return json.loads(base64.urlsafe_b64decode(text + pad).decode("utf-8"))


class Spider(BaseSpider):
    def __init__(self):
        self.timeout = 15
        self._cache = {}

    def init(self, extend=""):
        pass

    def getName(self):
        return "🎸星尘音乐 | JZ定制PY"

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(mp3|m4a|flac|aac|ogg)(\?|$)", url or "", re.I))

    def manualVideoCheck(self):
        return False

    # ---------- 网络 ----------
    def _fetch(self, url, referer=None, data=None, timeout=None, headers=None, json_data=None):
        hdrs = {"User-Agent": UA}
        if referer:
            hdrs["Referer"] = referer
        if headers:
            hdrs.update(headers)
        body = data
        if json_data is not None:
            body = json.dumps(json_data).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        elif data is not None:
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=body, headers=hdrs)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler(),
            urllib.request.HTTPSHandler(context=ctx),
        )
        with opener.open(req, timeout=timeout or self.timeout) as resp:
            return resp.read().decode("utf-8", "ignore")

    def _fetch_json(self, url, referer=None, data=None, timeout=None, headers=None, json_data=None):
        text = self._fetch(url, referer=referer, data=data, timeout=timeout,
                           headers=headers, json_data=json_data).strip()
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1]
        return json.loads(text)

    def _validate_url(self, url):
        """真请求直链头几 KB，确认是能播的音频流（防接口回假链/死链占位，
        fei 真机咪咕 320/FLAC 双挂即此因：listen 回链但播不出，兜底没触发）。"""
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Range": "bytes=0-8191"})
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler(),
                urllib.request.HTTPSHandler(context=ctx))
            with opener.open(req, timeout=5) as resp:
                if resp.status not in (200, 206):
                    return False
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if any(x in ctype for x in ("text/html", "application/json",
                                            "text/plain", "text/xml")):
                    return False
                head = resp.read(8192)
                if len(head) < 1024:
                    return False
                low = head[:512].lower()
                if b"<html" in low or b"<!doctype" in low or low.lstrip().startswith(b"{"):
                    return False
                return True
        except Exception:
            return False

    def _try_all(self, funcs):
        """多接口竞速兜底：按序试，第一个出且真验通音频流的直链胜出。"""
        last = ""
        for fn in funcs:
            try:
                u = fn()
                if u and isinstance(u, str) and u.startswith("http"):
                    if self._validate_url(u):
                        return u
                    last = "直链验不通: " + u[:80]
            except Exception as e:
                last = str(e)
        raise Exception("全部接口失败: " + last)

    # ---------- 榜单 ----------
    def _board_tx(self, board_id):
        url = ("https://c.y.qq.com/v8/fcg-bin/fcg_v8_toplist_cp.fcg?tpl=3&page=detail"
               "&topid=%s&type=top&song_begin=0&song_num=100&g_tk=5381&loginUin=0"
               "&hostUin=0&format=json&inCharset=utf8&outCharset=utf-8&notice=0"
               "&platform=yqq.json&needNewCode=0" % board_id)
        data = self._fetch_json(url, referer="https://y.qq.com/")
        out = []
        for it in data.get("songlist") or []:
            d = it.get("data") or {}
            if not d.get("songmid"):
                continue
            pic = ""
            if d.get("albummid"):
                pic = ("https://y.gtimg.cn/music/photo_new/T002R300x300M000%s.jpg"
                       % d["albummid"])
            out.append({"s": "tx", "id": d["songmid"], "name": d.get("songname", ""),
                        "artist": "/".join(s.get("name", "") for s in d.get("singer") or []),
                        "pic": pic})
        return out

    def _board_wy(self, board_id):
        if board_id in self._cache:
            return self._cache[board_id]
        url = "https://music.163.com/api/playlist/detail?id=%s" % board_id
        data = self._fetch_json(url, referer="https://music.163.com/", timeout=25)
        tracks = ((data.get("result") or {}).get("tracks")) or []
        out = []
        for it in tracks:
            out.append({"s": "wy", "id": str(it.get("id", "")), "name": it.get("name", ""),
                        "artist": "/".join(a.get("name", "") for a in it.get("artists") or []),
                        "pic": ((it.get("album") or {}).get("picUrl")) or ""})
        out = [x for x in out if x["id"]]
        self._cache[board_id] = out
        return out

    def _board_kg(self, board_id):
        # 酷狗 mobilecdn 接口沙箱空响应，官网榜单页可解析歌名/歌手，播放走跨平台兜底
        url = "https://www.kugou.com/yy/rank/home/1-%s.html" % board_id
        html = self._fetch(url, referer="https://www.kugou.com/", timeout=20)
        out, seen = [], set()
        for artist, name in re.findall(r'title="([^"]+?) - ([^"]+?)"', html):
            key = (artist.strip(), name.strip())
            if key in seen or len(name) > 60:
                continue
            seen.add(key)
            out.append({"s": "kg", "id": "", "name": name.strip(),
                        "artist": artist.strip(), "pic": ""})
        return out

    def _board_kw(self, board_id):
        url = ("http://kbangserver.kuwo.cn/ksong.s?from=pc&fmt=json&pn=0&rn=100"
               "&type=bang&data=content&id=%s&show_copyright_off=1&pcmp4=1&isbang=1"
               % board_id)
        data = self._fetch_json(url, timeout=20)
        out = []
        for it in data.get("musiclist") or []:
            if not it.get("id"):
                continue
            out.append({"s": "kw", "id": str(it["id"]), "name": it.get("name", ""),
                        "artist": it.get("artist", ""), "pic": ""})
        return out

    def _board_mg(self, board_id):
        url = ("https://app.c.nf.migu.cn/pc/bmw/rank/rank-info/v1.0?rankId=%s"
               "&pageNo=1&pageSize=100" % board_id)
        data = self._fetch_json(url, referer="https://music.migu.cn/",
                                headers=MG_HEADERS, timeout=20)
        out = []
        for it in ((data.get("data") or {}).get("contents")) or []:
            out.append({"s": "mg", "id": str(it.get("copyrightId") or ""),
                        "cid": str(it.get("resId") or ""), "name": it.get("txt", ""),
                        "artist": it.get("txt2", ""), "pic": it.get("img", "")})
        return [x for x in out if x["name"]]

    def _board(self, platform, board_id):
        fn = {"tx": self._board_tx, "wy": self._board_wy, "kg": self._board_kg,
              "kw": self._board_kw, "mg": self._board_mg}[platform]
        for _ in range(2):
            try:
                songs = fn(board_id)
                if songs:
                    return songs
            except Exception:
                pass
            time.sleep(0.8)
        return []

    # ---------- 搜索 ----------
    def _search_tx(self, keyword, limit=20):
        # 先试带 albummid 封面的 client_search_cp（沙箱空响应、真机可能通），不行回 smartbox
        try:
            url = ("https://c.y.qq.com/soso/fcgi-bin/client_search_cp?ct=24&qqmusic_ver=1298"
                   "&new_json=1&remoteplace=txt.yqq.song&t=0&aggr=1&cr=1&catZhida=1"
                   "&lossless=0&flag_qc=0&p=1&n=%d&w=%s&g_tk=5381&loginUin=0&hostUin=0"
                   "&format=json&inCharset=utf8&outCharset=utf-8&notice=0"
                   "&platform=yqq.json&needNewCode=0"
                   % (limit, urllib.parse.quote(keyword)))
            data = self._fetch_json(url, referer="https://y.qq.com/", timeout=10)
            lst = (((data.get("data") or {}).get("song") or {}).get("list")) or []
            out = []
            for it in lst:
                if not it.get("mid"):
                    continue
                alb = (it.get("album") or {}).get("mid") or ""
                out.append({"s": "tx", "id": it["mid"], "name": it.get("name", ""),
                            "artist": "/".join(s.get("name", "") for s in it.get("singer") or []),
                            "pic": ("https://y.gtimg.cn/music/photo_new/T002R300x300M000%s.jpg" % alb) if alb else ""})
            if out:
                return out
        except Exception:
            pass
        url = ("https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?key="
               + urllib.parse.quote(keyword)
               + "&format=json&inCharset=utf8&outCharset=utf-8")
        data = self._fetch_json(url, referer="https://y.qq.com/")
        items = (((data.get("data") or {}).get("song") or {}).get("itemlist")) or []
        return [{"s": "tx", "id": it["mid"], "name": it.get("name", ""),
                 "artist": it.get("singer", ""), "pic": ""}
                for it in items[:limit] if it.get("mid")]

    def _search_wy(self, keyword, page=1, limit=20):
        offset = (max(1, page) - 1) * limit
        url = ("https://music.163.com/api/cloudsearch/pc?s="
               + urllib.parse.quote(keyword)
               + "&type=1&limit=%d&offset=%d" % (limit, offset))
        data = self._fetch_json(url, referer="https://music.163.com/")
        out = []
        for it in ((data.get("result") or {}).get("songs")) or []:
            out.append({"s": "wy", "id": str(it.get("id", "")), "name": it.get("name", ""),
                        "artist": "/".join(a.get("name", "") for a in it.get("ar") or []),
                        "pic": ((it.get("al") or {}).get("picUrl")) or ""})
        return [x for x in out if x["id"]]

    def _search_kw(self, keyword, page=1, limit=20):
        pn = max(0, page - 1)
        url = ("http://search.kuwo.cn/r.s?client=kt&all=" + urllib.parse.quote(keyword)
               + "&pn=%d&rn=%d&uid=794762570&ver=kwplayer_ar_9.2.2.1&vipver=1"
                 "&show_copyright_off=1&newver=1&ft=music&cluster=0&strategy=2012"
                 "&encoding=utf8&rformat=json&vermerge=1&mobi=1&issubtitle=1&_=%d"
               % (pn, limit, int(time.time() * 1000)))
        data = self._fetch_json(url)
        out = []
        for it in data.get("abslist") or []:
            rid = str(it.get("DC_TARGETID") or "")
            if not rid:
                m = re.search(r"(\d+)", str(it.get("MUSICRID") or ""))
                rid = m.group(1) if m else ""
            if not rid:
                continue
            pic = it.get("web_albumpic_short", "")
            if pic and not pic.startswith("http"):
                pic = "https://img4.kuwo.cn/star/albumcover/" + pic
            out.append({"s": "kw", "id": rid, "name": it.get("SONGNAME", ""),
                        "artist": it.get("ARTIST", ""), "pic": pic})
        return out

    def _search_mg(self, keyword, page=1, limit=20):
        url = ("https://app.u.nf.migu.cn/pc/resource/song/item/search/v1.0?text=%s"
               "&pageNo=%d&pageSize=%d" % (urllib.parse.quote(keyword), page, limit))
        data = self._fetch_json(url, referer="https://music.migu.cn/",
                                headers=MG_HEADERS, timeout=15)
        out = []
        for it in data if isinstance(data, list) else []:
            singers = "/".join(s.get("name", "") for s in it.get("singers") or [])
            pic = ""
            for img in it.get("imgItems") or []:
                if img.get("img"):
                    pic = img["img"]
                    break
            out.append({"s": "mg", "id": str(it.get("copyrightId") or ""),
                        "cid": str(it.get("contentId") or ""),
                        "name": it.get("songName", ""), "artist": singers, "pic": pic})
        return [x for x in out if x["name"]]

    def _search(self, platform, keyword, page=1):
        try:
            if platform == "tx":
                return self._search_tx(keyword)
            if platform == "wy":
                return self._search_wy(keyword, page)
            if platform == "kw":
                return self._search_kw(keyword, page)
            if platform == "mg":
                return self._search_mg(keyword, page)
        except Exception:
            return []
        return []

    def _to_vod(self, song):
        plat = PLAT_NAMES.get(song["s"], song["s"])
        return {
            "vod_id": _b64e(song),
            "vod_name": song.get("name") or "未知歌曲",
            "vod_pic": song.get("pic") or "",
            "vod_remarks": ("%s · %s" % (song.get("artist", ""), plat)).strip(" ·"),
        }

    # ---------- TVBox 接口 ----------
    def homeContent(self, filter=False):
        # 底栏第一位🏆排行榜；任一分类点开筛选菜单都显示五平台全部榜单
        # （对齐原版不夜右下角菜单，fei 2026-12-27 真机要求）
        classes = [{"type_id": "rank", "type_name": "🏆排行榜"}] + [
            {"type_id": p, "type_name": "🎵" + PLAT_NAMES[p]}
            for p in ("tx", "wy", "kg", "kw", "mg")]
        # 五个平台各一组筛选，壳子按组分行显示：一平台一行（fei 要求）
        groups = []
        for p in ("tx", "wy", "kg", "kw", "mg"):
            groups.append({
                "key": "board_" + p, "name": PLAT_NAMES[p],
                "value": [{"n": "%s·%s" % ({"tx":"QQ","wy":"网易","kg":"酷狗","kw":"酷我","mg":"咪咕"}[p], name), "v": "%s:%s" % (p, bid)}
                          for name, bid in BOARDS[p]],
            })
        filters = {}
        for c in classes:
            filters[c["type_id"]] = groups
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        # 推荐：网易热歌+QQ热歌+酷我热歌+咪咕热歌交错混合，单歌手最多2首
        pools = [self._board("wy", "3778678")[:20], self._board("tx", "26")[:20],
                 self._board("kw", "16")[:20], self._board("mg", "27186466")[:20]]
        out, seen, artist_count = [], set(), {}
        # 单依纯推荐：QQ/网易各纯妹妹+独白两张专辑共4首，各自对应封面
        for plat in ("tx", "wy"):
            for album in ("纯妹妹", "独白"):
                for s in self._search(plat, "单依纯 " + album):
                    if "单依纯" in (s.get("artist") or "") and album in s["name"]:
                        s = dict(s)
                        if album == "纯妹妹":
                            # 纯妹妹专辑封面是七彩红那张（2025版图），fei真机指正
                            s["pic"] = ("http://p1.music.126.net/V34GxyIJdz7vcdptDI_g-g==/"
                                        "109951172495731859.jpg")
                        if not s.get("pic"):
                            for cand in self._search("wy", "单依纯 " + album):
                                if cand.get("pic"):
                                    s["pic"] = cand["pic"]
                                    break
                        seen.add((s["name"], s["artist"]))
                        out.append(self._to_vod(s))
                        break
        for i in range(20):
            for pool in pools:
                if i >= len(pool):
                    continue
                s = pool[i]
                key = (s["name"], s["artist"])
                if key in seen or artist_count.get(s["artist"], 0) >= 2:
                    continue
                seen.add(key)
                artist_count[s["artist"]] = artist_count.get(s["artist"], 0) + 1
                out.append(self._to_vod(s))
        return {"list": out[:42]}

    def categoryContent(self, tid, pg, filter, extend=None):
        extend = extend or {}
        boards = BOARDS.get(tid) or []
        board_id = ""
        picked = [v for k, v in extend.items() if k.startswith("board") and v]
        if picked:
            # 壳子多组色块不清旧：与上次比，新增的那个就是刚点的
            prev = getattr(self, "_prev_boards", [])
            fresh = [v for v in picked if v not in prev]
            board_id = fresh[-1] if fresh else picked[-1]
            self._prev_boards = picked
        board_id = board_id or (boards[0][1] if boards else "wy:3778678")
        if ":" in str(board_id):
            tid, board_id = str(board_id).split(":", 1)
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        songs = self._board(tid, board_id)
        if not songs:
            # 榜单偶发空：同平台其它榜单兜底，别只剩单依纯一个
            for _name, bid in BOARDS.get(tid, []):
                if bid != board_id:
                    songs = self._board(tid, bid)
                    if songs:
                        break
        if page == 1:
            # 各平台首页第一个强加单依纯（fei 2026-12-27）
            try:
                fav = []
                if tid == "tx":
                    # QQ榜单强加改独白（fei 2026-12-28：想你时风起是旧热歌，
                    # 挂新歌榜太假），封面用独白专辑图
                    fav = [x for x in self._search("tx", "单依纯 独白")
                           if "单依纯" in (x.get("artist") or "")
                           and x.get("name") == "独白"]
                    if fav:
                        fav[0] = dict(fav[0])
                        fav[0]["pic"] = ("http://p2.music.126.net/"
                                         "jTLjykNmGO4NqVUaC-i-Eg==/"
                                         "109951174498623279.jpg")
                if not fav:
                    for plat in (tid, "kw", "wy", "tx", "mg"):
                        fav = [x for x in self._search(plat, "单依纯")
                               if "单依纯" in (x.get("artist") or "")]
                        if fav:
                            break
                if fav:
                    f = dict(fav[0])
                    if not f.get("pic"):
                        for cand in self._search("wy", "单依纯 " + f.get("name", "")):
                            if cand.get("pic"):
                                f["pic"] = cand["pic"]
                                break
                    songs = [f] + [x for x in songs
                                   if (x["name"], x["artist"]) != (f["name"], f["artist"])]
            except Exception:
                pass
        chunk = songs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
        return {"list": [self._to_vod(s) for s in chunk],
                "page": page,
                "pagecount": max(1, (len(songs) + PAGE_SIZE - 1) // PAGE_SIZE),
                "limit": len(chunk), "total": len(songs)}

    def searchContent(self, key, quick=False, pg="1"):
        try:
            page = int(pg)
        except Exception:
            page = 1
        raw = []
        for plat in ("tx", "wy", "kw", "mg"):
            raw.extend(self._search(plat, key, page))
        # 精确歌名优先，单依纯优先，免得搜续写翻不到
        raw.sort(key=lambda s: (0 if s.get("name") == key else 1,
                                0 if "单依纯" in (s.get("artist") or "") else 1))
        out = [self._to_vod(s) for s in raw]
        return {"list": out, "page": page, "pagecount": page,
                "limit": len(out), "total": len(out)}

    # ---------- 播放接口（洛雪脚本扒出重写，无 key） ----------
    def _pick_url(self, data, fields=("url", "data.url", "data.data.url")):
        for f in fields:
            cur = data
            for k in f.split("."):
                if not isinstance(cur, dict):
                    cur = None
                    break
                cur = cur.get(k)
            if cur and isinstance(cur, str) and cur.startswith("http"):
                return cur
        return ""

    def _api_xunhuisi(self, mid, quality):
        # 巡回寺：high=320K AAC 已验通；flac 返回 decrypt 链接（沙箱500、真机待验）
        last = ""
        for _ in range(4 if quality == "high" else 2):
            try:
                url = ("https://api.xunhuisi.store/API/QQMusic/Song.php?id=%s"
                       "&quality=%s&type=json" % (urllib.parse.quote(mid), quality))
                text = self._fetch(url, timeout=15).strip()
                if text:
                    u = json.loads(text).get("music_url") or ""
                    if u.startswith("http"):
                        return u
            except Exception as e:
                last = str(e)
            time.sleep(0.5)
        raise Exception("巡回寺失败 " + last)

    def _api_vkeys(self, mid, quality):
        # 落月 vkeys：8=320k 10=flac 16=flac24bit（沙箱503、形态正常保留兜底）
        url = ("https://api.vkeys.cn/v2/music/tencent/geturl?mid=%s&quality=%s"
               % (urllib.parse.quote(mid), quality))
        data = self._fetch_json(url, timeout=12)
        u = self._pick_url(data)
        if u and "试听" not in str((data.get("data") or {}).get("quality") or ""):
            return u
        raise Exception("vkeys无URL")

    def _api_tang(self, mid, field):
        data = self._fetch_json("https://tang.api.s01s.cn/music_open_api.php?mid=%s"
                                % urllib.parse.quote(mid), timeout=12)
        u = data.get(field) or ""
        if u.startswith("http"):
            return u
        raise Exception("tang无URL")

    def _api_wwwweb(self, source, song_id, quality):
        # ikun 无 key 版（沙箱403、真机待验）
        data = self._fetch_json("https://c.wwwweb.top/music/url", timeout=12,
                                headers={"User-Agent": "lx-music-desktop/2.10.1"},
                                json_data={"source": source, "musicId": song_id,
                                           "quality": quality})
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("wwwweb无URL")

    def _api_zddyr(self, source, song_id, quality):
        url = ("https://yy.zddyr.top/lx/api/?source=%s&songmid=%s&quality=%s"
               % (source, urllib.parse.quote(str(song_id)), quality))
        data = self._fetch_json(url, timeout=12)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("zddyr无URL")

    def _api_haitang(self, source, rid, level):
        # 长青海棠（沙箱报缺 sign/ticket、形态正常保留兜底，真机待验）
        data = self._fetch_json("https://musicserver.haitangw.cc/v1/music/resolve-url",
                                timeout=12, json_data={"source": source, "rid": rid,
                                                       "level": level})
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("海棠无URL")

    def _api_bugpk(self, song_id, level):
        url = ("https://api.bugpk.com/api/163_music?type=json&ids=%s&level=%s"
               % (urllib.parse.quote(song_id), level))
        data = self._fetch_json(url, timeout=15)
        u = data.get("url") or ""
        if u.startswith("http") and "outer/url" not in u:
            return u
        raise Exception("bugpk无直链")

    def _api_nianxin(self, song_id, level):
        data = self._fetch_json("https://mcp.nianxinxz.com/share/ceshi/wy.php?id=%s&level=%s"
                                % (urllib.parse.quote(song_id), level), timeout=12)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("念心无URL")

    def _api_s0o1(self, song_id, yz):
        data = self._fetch_json("https://api.s0o1.com/API/wyy_music/?id=%s&yz=%s"
                                % (urllib.parse.quote(song_id), yz), timeout=12)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("s0o1无URL")

    def _api_meting(self, song_id, br):
        url = ("https://metingapi.nanorocky.top/?server=netease&type=url&br=%s&id=%s"
               % (br, urllib.parse.quote(song_id)))
        text = self._fetch(url, timeout=12).strip()
        if text.startswith("http"):
            return text.split()[0]
        raise Exception("meting无URL")

    def _api_gdstudio(self, song_id, br):
        url = ("https://music-api.gdstudio.xyz/api.php?types=url&source=netease&id=%s&br=%s"
               % (urllib.parse.quote(song_id), br))
        data = self._fetch_json(url, timeout=12)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("gdstudio无URL")

    def _api_kw_mobi(self, rid, br, car=False):
        # 酷我官方 mobi：320kmp3 已真机验通；2000kflac 无损（沙箱地区拦、真机待验）
        if car:
            url = ("http://mobi.kuwo.cn/mobi.s?f=web&user=0"
                   "&source=kwplayercar_ar_6.0.0.9_B_jiakong_vh.apk"
                   "&type=convert_url_with_sign&br=%s&sig=0&rid=%s"
                   % (br, urllib.parse.quote(str(rid))))
        else:
            url = ("http://nmobi.kuwo.cn/mobi.s?f=web&user=0"
                   "&source=kwplayerhd_ar_6.6.6.6_tianbao_T1A_qirui.apk"
                   "&type=convert_url_with_sign&rid=%s&br=%s"
                   % (urllib.parse.quote(str(rid)), br))
        data = self._fetch_json(url, timeout=15)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("酷我解析失败: " + str(data.get("msg") or data.get("code")))

    def _api_mg_listen(self, song, tone):
        # 咪咕官方 listen：PQ/HQ/SQ无损（沙箱地区拦、真机待验）
        url = ("https://app.c.nf.migu.cn/MIGUM3.0/strategy/pc/listen/v1.0"
               "?resourceType=2&copyrightId=%s&contentId=%s&toneFlag=%s"
               % (urllib.parse.quote(song.get("id", "")),
                  urllib.parse.quote(song.get("cid", "")), tone))
        data = self._fetch_json(url, referer="https://music.migu.cn/",
                                headers=MG_HEADERS, timeout=15)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("咪咕listen无URL")

    def _api_oiapi_mg(self, song, br):
        kw = ("%s %s" % (song.get("name", ""), song.get("artist", ""))).strip()
        url = ("https://oiapi.net/api/MiGu_Music?msg=%s&br=%s&n=1"
               % (urllib.parse.quote(kw), br))
        data = self._fetch_json(url, timeout=12)
        u = self._pick_url(data)
        if u:
            return u
        raise Exception("oiapi无URL")

    def _cross_kw(self, song, br):
        """跨平台同名兜底：去酷我找同名歌出声（fei 真机已证通）。"""
        keyword = ("%s %s" % (song.get("name", ""), song.get("artist", ""))).strip()
        for cand in self._search_kw(keyword, 1, 10):
            if song.get("name") and song["name"] in cand.get("name", ""):
                return self._try_all([
                    lambda: self._api_kw_mobi(cand["id"], br, car=True),
                    lambda: self._api_kw_mobi(cand["id"], br),
                ])
        raise Exception("酷我无同名歌")

    def _cross_320(self, song):
        """320跨平台：网易→咪咕→酷我，酷我最后躲登录过期语音。"""
        return self._try_all([
            lambda: self._cross_play("wy", song),
            lambda: self._cross_play("mg", song),
            lambda: self._cross_kw(song, "320kmp3"),
        ])

    def _cross_play(self, plat, song):
        if plat == song.get("s"):
            raise Exception("同平台跳过")
        keyword = ("%s %s" % (song.get("name", ""), song.get("artist", ""))).strip()
        for cand in self._search(plat, keyword):
            if song.get("name") and song["name"] in cand.get("name", ""):
                return self._play(cand, "320k")
        raise Exception("无同名歌")

    def _cross_flac(self, plat, song):
        """跨平台同名无损：网易/咪咕优先，酷我最后（酷我会回登录过期语音）。"""
        keyword = ("%s %s" % (song.get("name", ""), song.get("artist", ""))).strip()
        for cand in self._search(plat, keyword):
            if song.get("name") and song["name"] in cand.get("name", ""):
                return self._play_flac(cand)
        raise Exception("无同名歌")

    # ---------- 播放链路（已验通在前，洛雪兜底在后） ----------
    def _play(self, song, quality):
        s = song["s"]
        if quality == "flac":
            return self._play_flac(song)
        if s == "tx":
            return self._try_all([
                lambda: self._api_xunhuisi(song["id"], "high"),
                lambda: self._api_vkeys(song["id"], "8"),
                lambda: self._api_tang(song["id"], "song_play_url_hq"),
                lambda: self._api_wwwweb("tx", song["id"], "320k"),
                lambda: self._api_zddyr("tx", song["id"], "320k"),
                lambda: self._cross_320(song),
            ])
        if s == "kw":
            br = quality if quality in ("320kmp3", "128kmp3") else "320kmp3"
            return self._try_all([
                lambda: self._api_kw_mobi(song["id"], br),
                lambda: self._api_kw_mobi(song["id"], br, car=True),
                lambda: self._api_wwwweb("kw", song["id"], "320k"),
            ])
        if s == "wy":
            try:
                return self._try_all([
                    lambda: self._api_bugpk(song["id"], "exhigh"),
                    lambda: self._cross_320(song),
                    lambda: self._api_nianxin(song["id"], "exhigh"),
                    lambda: self._api_meting(song["id"], "320"),
                    lambda: self._api_wwwweb("wy", song["id"], "320k"),
                ])
            except Exception:
                return ("https://music.163.com/song/media/outer/url?id=%s.mp3"
                        % song["id"])
        if s == "mg":
            return self._try_all([
                lambda: self._api_mg_listen(song, "HQ"),
                lambda: self._api_oiapi_mg(song, "HQ"),
                lambda: self._cross_320(song),
            ])
        # kg：无 hash，跨平台同名兜底
        return self._cross_320(song)

    def _play_flac(self, song):
        """无损档：沙箱多为地区拦/503 未验成，接口形态正常保留，真机验；
        全部失败最后回退 320K 保证出声（不假装无损）。"""
        s = song["s"]
        try:
            if s == "tx":
                # QQ无损接口真机全挂（fei 2026-12-27），酷我同名无损提前兜底
                return self._try_all([
                    lambda: self._api_vkeys(song["id"], "10"),
                    lambda: self._cross_flac("wy", song),
                    lambda: self._cross_flac("mg", song),
                    lambda: self._cross_kw(song, "2000kflac"),
                    lambda: self._api_xunhuisi(song["id"], "flac"),
                    lambda: self._api_tang(song["id"], "song_play_url_sq"),
                    lambda: self._api_wwwweb("tx", song["id"], "flac"),
                    lambda: self._api_zddyr("tx", song["id"], "flac"),
                ])
            if s == "kw":
                return self._try_all([
                    lambda: self._api_kw_mobi(song["id"], "2000kflac", car=True),
                    lambda: self._api_kw_mobi(song["id"], "2000kflac"),
                    lambda: self._api_wwwweb("kw", song["id"], "flac"),
                ])
            if s == "wy":
                return self._try_all([
                    lambda: self._api_nianxin(song["id"], "lossless"),
                    lambda: self._api_s0o1(song["id"], "3"),
                    lambda: self._api_meting(song["id"], "999"),
                    lambda: self._api_gdstudio(song["id"], "999"),
                    lambda: self._api_bugpk(song["id"], "lossless"),
                    lambda: self._api_wwwweb("wy", song["id"], "flac"),
                    lambda: self._api_zddyr("wy", song["id"], "flac"),
                    lambda: self._cross_kw(song, "2000kflac"),
                ])
            if s == "mg":
                return self._try_all([
                    lambda: self._api_mg_listen(song, "SQ"),
                    lambda: self._api_oiapi_mg(song, "SQ"),
                    lambda: self._cross_kw(song, "2000kflac"),
                ])
            return self._cross_kw(song, "2000kflac")
        except Exception:
            return self._play(song, "320k")

    def _player_impl(self, song, quality):
        url = self._play(song, quality)
        referer = {"tx": "https://y.qq.com/", "wy": "https://music.163.com/",
                   "kw": "https://www.kuwo.cn/", "mg": "https://music.migu.cn/",
                   "kg": "https://www.kugou.com/"}.get(song["s"], "https://y.qq.com/")
        return {"parse": 0, "playUrl": "", "url": url,
                "header": {"User-Agent": UA, "Referer": referer}}

    # ---------- 详情/歌词/关联 ----------
    def _lyric_raw(self, song):
        try:
            if song["s"] == "wy":
                url = ("https://music.163.com/api/song/lyric?id=%s&lv=1&kv=1&tv=-1"
                       % urllib.parse.quote(song["id"]))
                data = self._fetch_json(url, referer="https://music.163.com/")
                return ((data.get("lrc") or {}).get("lyric")) or ""
            if song["s"] == "tx":
                url = ("https://api.xunhuisi.store/API/QQMusic/Song.php?id=%s"
                       "&quality=high&type=json" % urllib.parse.quote(song["id"]))
                for _ in range(3):
                    text = self._fetch(url, timeout=12).strip()
                    if text:
                        return json.loads(text).get("lyric") or ""
            if song["s"] == "kw":
                url = ("https://m.kuwo.cn/newh5/singles/songinfoandlrc?musicId=%s"
                       % urllib.parse.quote(song["id"]))
                data = self._fetch_json(url, referer="https://m.kuwo.cn/")
                lines = ((data.get("data") or {}).get("lrclist")) or []
                return "\n".join(x.get("lineLyric", "") for x in lines)
        except Exception:
            pass
        # 本平台没歌词（咪咕/酷狗等）：跨平台同名歌找歌词兜底
        try:
            keyword = ("%s %s" % (song.get("name", ""),
                                  (song.get("artist") or "").split("/")[0])).strip()
            for plat in ("wy", "kw"):
                if plat == song["s"]:
                    continue
                for cand in self._search(plat, keyword):
                    if song.get("name") and song["name"] in cand.get("name", ""):
                        text = self._lyric_raw(cand) if plat != "wy" else ""
                        if not text and plat == "wy":
                            url = ("https://music.163.com/api/song/lyric?id=%s"
                                   "&lv=1&kv=1&tv=-1" % urllib.parse.quote(cand["id"]))
                            data = self._fetch_json(url, referer="https://music.163.com/")
                            text = ((data.get("lrc") or {}).get("lyric")) or ""
                        if text:
                            return text
                        break
        except Exception:
            pass
        return ""

    def _lyric(self, song):
        text = self._lyric_raw(song)
        lines = []
        for line in (text or "").splitlines():
            line = re.sub(r"^\[[^\]]*\]", "", line).strip()
            if line:
                lines.append(line)
        return "\n".join(lines)

    def _related(self, song, limit=15):
        """同歌手关联歌曲（参考原版 16 首关联选集）。"""
        artist = (song.get("artist") or "").split("/")[0].strip()
        if not artist:
            return []
        plat = song["s"] if song["s"] in ("tx", "wy", "kw", "mg") else "kw"
        out, seen = [], {(song.get("name"), song.get("artist"))}
        # 本平台优先，不够再用酷我/网易云同歌手补满 15 首
        for p in [plat] + [x for x in ("kw", "wy") if x != plat]:
            for cand in self._search(p, artist):
                key = (cand.get("name"), cand.get("artist"))
                if key in seen:
                    continue
                seen.add(key)
                out.append(cand)
                if len(out) >= limit:
                    return out
        return out


def _detail(self, ids):
    song = _b64d(ids[0])
    plat = PLAT_NAMES.get(song["s"], song["s"])
    songs = [song] + self._related(song)
    if song["s"] == "kw":
        lines = [("JZ-FLAC无损", "flac"), ("JZ-320K", "320kmp3"), ("JZ-128K", "128kmp3")]
    else:
        lines = [("JZ-FLAC无损", "flac"), ("JZ-320K", "320k")]
    play_from, play_url = [], []
    for line_name, q in lines:
        eps = []
        for sg in songs:
            ep_name = "%s - %s·%s" % (sg.get("name") or "未知歌曲",
                                      sg.get("artist", ""),
                                      PLAT_NAMES.get(sg["s"], sg["s"]))
            ep_name = re.sub(r"[$#]", " ", ep_name)
            eps.append("%s$%s" % (ep_name, _b64e({"song": sg, "q": q})))
        play_from.append(line_name)
        play_url.append("#".join(eps))
    if song.get("artist") and "单依纯" in song["artist"]:
        if song.get("name") in ("独白", "过活", "本来就不可能", "烈", "纤维"):
            song["pic"] = ("http://p2.music.126.net/jTLjykNmGO4NqVUaC-i-Eg==/"
                           "109951174498623279.jpg")
    if not song.get("pic"):
        for cand in self._search("wy", "%s %s" % (song.get("artist", ""), song.get("name", ""))):
            if cand.get("pic") and song.get("name") in cand.get("name", ""):
                song["pic"] = cand["pic"]
                break
    lyric = self._lyric(song)
    vod = {
        "vod_id": ids[0],
        "vod_name": song.get("name") or "未知歌曲",
        "vod_pic": song.get("pic") or "",
        "vod_actor": song.get("artist", ""),
        "vod_director": "JZ定制PY",
        "vod_area": plat,
        "vod_remarks": "%s · %s · %d首关联" % (song.get("artist", ""), plat, len(songs)),
        "vod_content": ("%s - %s · %s\n%s" % (song.get("name", ""),
                        song.get("artist", ""), plat,
                        lyric.replace("\n", " / "))).strip(),
        "vod_play_from": "$$$".join(play_from),
        "vod_play_url": "$$$".join(play_url),
    }
    return {"list": [vod]}


def _player(self, flag, id, vipFlags=None):
    payload = _b64d(id)
    return self._player_impl(payload["song"], payload.get("q", "320k"))


Spider.detailContent = _detail
Spider.playerContent = _player


if __name__ == "__main__":
    sp = Spider()
    sp.init("")
    print("名称:", sp.getName())
    home = sp.homeContent(True)
    print("分类:", [c["type_name"] for c in home["class"]])
    for plat, boards in BOARDS.items():
        for name, bid in boards:
            songs = sp._board(plat, bid)
            print("%s·%s: %d首" % (PLAT_NAMES[plat], name, len(songs)),
                  [(s["name"], s["artist"]) for s in songs[:2]],
                  "封面" if songs and songs[0].get("pic") else "无封面")
    rec = sp.homeVideoContent()["list"]
    print("推荐:", len(rec), [r["vod_remarks"] for r in rec[:8]])
    res = sp.searchContent("晴天 周杰伦")
    print("全平台搜索:", len(res["list"]))
    tx = sp._search("tx", "晴天 周杰伦")[0]
    detail = sp.detailContent([sp._to_vod(tx)["vod_id"]])["list"][0]
    print("详情:", detail["vod_name"], detail["vod_remarks"],
          "线路:", detail["vod_play_from"],
          "选集数:", len(detail["vod_play_url"].split("$$$")[0].split("#")))
    ep_id = detail["vod_play_url"].split("$$$")[0].split("#")[0].split("$", 1)[1]
    play = sp.playerContent("JZ-320K", ep_id)
    print("播放 parse:", play["parse"], "url:", play["url"][:140])
