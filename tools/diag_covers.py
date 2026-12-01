"""封面分栏验收：只有维医栏挂卡，古籍栏和预问诊栏都不挂。

验四件事：
  ① 维医栏封面 = 体质自测 + 预问诊（两张，两栏）
  ② 古籍栏封面为空，左侧「浏览古籍」仍是入口，点它能在本栏进阅读器
  ③ 预问诊栏不挂卡
  ④ 切维语后维医栏文案跟着换，古籍栏依旧无卡，且不报错
"""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"
CARDS = """() => [...document.querySelectorAll('#feat .feat-card')].map(b => ({
  feat: b.dataset.feat,
  title: (b.querySelector('b') || {}).textContent || '',
  desc: (b.querySelector('small') || {}).textContent || '',
}))"""
STATE = """() => ({
  view: document.body.dataset.view,
  hidden: !!document.querySelector('#feat').hidden,
  duo: document.querySelector('#feat').classList.contains('is-duo'),
  browse: (() => { const b = document.querySelector('#btnBrowse');
    return b ? { hidden: !!b.hidden, text: b.textContent } : null; })(),
})"""


def show(tag, pg):
    st = pg.evaluate(STATE)
    cards = pg.evaluate(CARDS)
    print("%-10s view=%-8s feat.hidden=%-5s duo=%-5s 卡 %d 张  浏览入口=%r"
          % (tag, st["view"], st["hidden"], st["duo"], len(cards),
             st["browse"] and (st["browse"]["hidden"], st["browse"]["text"])), flush=True)
    for c in cards:
        print("     · %-6s %s | %s" % (c["feat"], c["title"], c["desc"]), flush=True)
    return st, cards


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE, wait_until="networkidle")
        pg.evaluate("() => localStorage.clear()")
        pg.reload(wait_until="networkidle")
        pg.click('#langSwitch button[data-lang="zh"]')
        pg.wait_for_timeout(400)

        print("=== ① 维医栏 ===", flush=True)
        pg.click('#nav button[data-view="med"]')
        pg.wait_for_timeout(600)
        st, cards = show("med", pg)
        kinds = [c["feat"] for c in cards]
        assert kinds == ["quiz", "pv"], "维医栏封面应该只有 体质自测 + 预问诊，实际 %r" % kinds
        assert st["duo"], "维医栏两张卡应该走两栏"
        pg.screenshot(path="_shot/cover_med_zh.png")

        print("\n=== ② 古籍栏 ===", flush=True)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(1200)
        st, cards = show("classic", pg)
        assert st["hidden"] and not cards, "古籍栏不该再挂封面卡"
        assert st["browse"] and not st["browse"]["hidden"], "古籍栏「浏览古籍」入口不见了"
        pg.screenshot(path="_shot/cover_classic_zh.png")

        # 左侧入口 → 阅读器应该在本栏打开，停在第一本古籍的第一段
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1500)
        reader = pg.evaluate("""() => ({
          open: !document.querySelector('#reader').hidden,
          title: (document.querySelector('#readerTitle') || {}).textContent || '',
          chars: ((document.querySelector('#readerBody') || {}).textContent || '').length,
          view: document.body.dataset.view,
          docs: document.querySelectorAll('#readerDoc option').length,
        })""")
        print("     点浏览 → 阅读器 open=%s view=%s 标题=%s 正文字数=%d 书目数=%d"
              % (reader["open"], reader["view"], reader["title"],
                 reader["chars"], reader["docs"]), flush=True)
        assert reader["open"] and reader["chars"] > 50, "「浏览古籍」没打开原文"
        assert reader["view"] == "classic", "打开原文时被甩到别的板块"
        assert reader["docs"] >= 3, "阅读器目录里没有书目"
        assert ".pdf" not in reader["title"], "书名没去掉 .pdf 尾巴"
        pg.click("#readerClose")
        pg.wait_for_timeout(300)

        print("\n=== ③ 预问诊栏 ===", flush=True)
        pg.click('#nav button[data-view="pv"]')
        pg.wait_for_timeout(800)
        st, cards = show("pv", pg)
        assert st["hidden"] and not cards, "预问诊栏不该挂封面卡"
        assert st["browse"] and st["browse"]["hidden"], "预问诊栏还留着「浏览古籍」按钮"

        print("\n=== ④ 切维语 ===", flush=True)
        pg.click('#nav button[data-view="med"]')
        pg.wait_for_timeout(600)
        pg.click('#langSwitch button[data-lang="ug"]')
        pg.wait_for_timeout(1000)
        st, cards = show("ug/med", pg)
        assert len(cards) == 2, "切语言后维医栏卡丢了"
        assert any("\u0626" <= ch <= "\u06ff" for ch in cards[0]["title"]), \
            "维语下卡片标题还是中文：%r" % cards[0]["title"]
        hint = pg.evaluate("() => (document.querySelector('#welHint')||{}).textContent || ''")

        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(1200)
        st2, cards2 = show("ug/classic", pg)
        assert st2["hidden"] and not cards2, "维语下古籍栏冒出了封面卡"
        hint2 = pg.evaluate("() => (document.querySelector('#welHint')||{}).textContent || ''")
        print("     提示语 med=%r / classic=%r" % (hint, hint2), flush=True)
        assert "[object" not in hint + hint2 and hint2.strip(), "提示语没跟着语言换"

        print("\npageerror:", errs or "无", flush=True)
        assert not errs, "页面报错"
        pg.screenshot(path="_shot/covers.png", full_page=False)
        print("\n全部通过", flush=True)
        b.close()


if __name__ == "__main__":
    main()
