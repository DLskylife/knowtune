"""浏览古籍验收：整本连载窗口 + 进度 + 续窗 + 位置记忆。

接口部分验：
  ① 一窗 30 段、total 正确、从 seq 起取
  ② start 越界只回剩余，不报错
  ③ 不属于古籍库的 doc 给 404
界面部分验：
  ④ 点「浏览古籍」直接进正文（30 段连续渲染），进度条可见
  ⑤ 底部「继续往下读」追加一窗，剩余段数跟着减
  ⑥ 下一段 / 方向键在窗内跳段，位置数字跟着变
  ⑦ 关掉再开，回到刚才读到的地方
"""
import json
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.load(r)


def check_api():
    docs = api("/api/classic/docs")
    assert docs, "书目为空"
    book = next(d for d in docs if d["chunks"] > 150)
    print("书目:", [(d["id"], d["title"][:16], d["chunks"]) for d in docs], flush=True)

    d = api("/api/classic/doc/%d?start=0&count=30" % book["id"])
    assert d["total"] == book["chunks"], "total 与书目段数不一致"
    assert len(d["chunks"]) == 30, "一窗应该是 30 段，实际 %d" % len(d["chunks"])
    assert d["chunks"][0]["seq"] == 0 and d["chunks"][-1]["seq"] == 29, "seq 不连续"
    assert all(c["text"] for c in d["chunks"]), "有段没正文"
    print("窗口0: total=%d 段数=%d 首段seq=%d 末段seq=%d"
          % (d["total"], len(d["chunks"]), d["chunks"][0]["seq"], d["chunks"][-1]["seq"]), flush=True)

    tail = api("/api/classic/doc/%d?start=%d&count=30" % (book["id"], d["total"] - 2))
    assert 0 < len(tail["chunks"]) <= 2, "末尾窗口段数不对：%d" % len(tail["chunks"])
    far = api("/api/classic/doc/%d?start=99999&count=30" % book["id"])
    assert far["chunks"] == [], "越界应该回空数组"
    print("末尾窗口: %d 段；越界: %d 段" % (len(tail["chunks"]), len(far["chunks"])), flush=True)

    # doc 6 在维医库（kb_id=2）；古籍接口不该放行别的库的书
    try:
        api("/api/classic/doc/6?start=0")
    except urllib.error.HTTPError as e:
        assert e.code == 404, "非古籍 doc 应该 404，实际 %s" % e.code
        print("非古籍 doc → 404", flush=True)
    else:
        raise AssertionError("非古籍 doc 居然返回了 200")
    return book


def check_ui(book):
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE, wait_until="networkidle")
        pg.evaluate("() => localStorage.clear()")
        pg.reload(wait_until="networkidle")
        pg.click('#langSwitch button[data-lang="zh"]')
        pg.wait_for_timeout(300)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(900)
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1600)

        st = pg.evaluate("""() => ({
          n: document.querySelectorAll('#readerBody .rd-c').length,
          bar: !document.querySelector('#readerBar').hidden,
          barW: document.querySelector('#readerBarFill').style.width,
          pos: document.querySelector('#readerPos').textContent,
          sub: document.querySelector('#readerSub').textContent,
          more: (document.querySelector('[data-rd-more]') || {}).textContent || '',
          title: document.querySelector('#readerTitle').textContent,
          bodyH: document.querySelector('#readerBody').offsetHeight,
          heads: document.querySelectorAll('#readerBody .rd-k').length,
          longest: [...document.querySelectorAll('#readerBody .rd-p')]
            .map(p => p.innerHTML).sort((a, b) => b.length - a.length)[0] || '',
        })""")
        print("打开:", {k: v for k, v in st.items() if k != "longest"},
              "最长段长:", len(st["longest"]), flush=True)
        assert st["n"] == 30, "首窗应该是 30 段，实际 %d" % st["n"]
        assert st["bar"] and st["barW"], "进度条没出现"
        assert "/" in st["pos"] and str(book["chunks"]) in st["pos"], "位置没显示总数：%r" % st["pos"]
        assert "还有" in st["more"], "续读按钮文案不对：%r" % st["more"]
        assert st["heads"] > 0, "没有识别出任何小标题"
        assert len(st["longest"]) > 120 and "<br>" in st["longest"], \
            "正文没有按行重排（长行仍被 OCR 硬换行截断）"
        pg.screenshot(path="_shot/reader_book_1.png")

        # 续一窗
        pg.click("[data-rd-more]")
        pg.wait_for_timeout(900)
        st2 = pg.evaluate("""() => ({
          n: document.querySelectorAll('#readerBody .rd-c').length,
          more: (document.querySelector('[data-rd-more]') || {}).textContent || '',
        })""")
        print("续一窗:", st2, flush=True)
        assert st2["n"] == 60, "续窗后应该 60 段，实际 %d" % st2["n"]
        assert st2["more"] and st2["more"] != st["more"], "剩余段数没更新"

        # 窗内跳段 + 方向键
        pg.click("#readerNext")
        pg.wait_for_timeout(400)
        pos2 = pg.eval_on_selector("#readerPos", "e => e.textContent")
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(400)
        pos3 = pg.eval_on_selector("#readerPos", "e => e.textContent")
        print("下一段 →", pos2, "→ 方向键 →", pos3, flush=True)
        assert pos2 != st["pos"] and pos3 != pos2, "翻段没生效"
        pg.screenshot(path="_shot/reader_book_2.png")

        # 关掉再开：回到刚才那儿
        pg.click("#readerClose")
        pg.wait_for_timeout(400)
        saved = pg.evaluate("() => localStorage.getItem('kw.rd.pos')")
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1500)
        pos4 = pg.eval_on_selector("#readerPos", "e => e.textContent")
        print("关闭时存的:", saved, "重开:", pos4, flush=True)
        assert saved and pos4 != "第 1 / %d 段" % book["chunks"], "重开没有回到上次位置"
        pg.screenshot(path="_shot/reader_book_3.png")

        # 维语界面：位置文案、方向、续读按钮都得跟着走
        pg.click("#readerClose")
        pg.wait_for_timeout(300)
        pg.click('#langSwitch button[data-lang="ug"]')
        pg.wait_for_timeout(900)
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1600)
        ug = pg.evaluate("""() => ({
          pos: document.querySelector('#readerPos').textContent,
          sub: document.querySelector('#readerSub').textContent,
          dir: document.querySelector('#readerBody').dir,
          more: (document.querySelector('[data-rd-more]') || {}).textContent || '',
          bar: !document.querySelector('#readerBar').hidden,
        })""")
        print("维语:", ug, flush=True)
        # 中文原文在维语界面下必须走 LTR（auto 由首字符决定），否则句号会被
        # 甩到行首、整段右对齐。dir 是 auto，浏览器算出 ltr。
        assert "/" in ug["pos"] and ug["dir"] == "auto" and ug["bar"], "维语阅读器状态不对"
        ltr = pg.evaluate("() => getComputedStyle(document.querySelector('#readerBody .rd-p')).direction")
        assert ltr == "ltr", "中文正文被当成 RTL 排版：%r" % ltr
        assert "段" not in ug["pos"] and "第" not in ug["pos"], "维语下位置文案还是中文：%r" % ug["pos"]
        assert "\u0626" <= ug["sub"][0] <= "\u06ff", "副标题还是中文：%r" % ug["sub"]
        assert "\u0626" <= ug["more"][0] <= "\u06ff", "续读按钮还是中文：%r" % ug["more"]
        pg.screenshot(path="_shot/reader_book_ug.png")
        pg.click("#readerClose")
        pg.wait_for_timeout(300)

        print("pageerror:", errs or "无", flush=True)
        assert not errs, "页面报错"
        b.close()


def main():
    book = check_api()
    check_ui(book)
    print("\n全部通过", flush=True)


if __name__ == "__main__":
    main()
