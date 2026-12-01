"""封面分栏验收：每个板块的首屏只挂自己的功能；古籍栏按书溯源。

验四件事：
  ① 维医栏封面 = 体质自测 + 预问诊（不再有跨库的"古籍溯源"）
  ② 古籍栏封面 = 书目卡片（书名已去掉 .pdf 尾巴），点一张进阅读器
  ③ 预问诊栏不挂卡
  ④ 切维语后封面跟着换文案，且不报错
"""
import json
import time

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
  books: document.querySelector('#feat').classList.contains('is-books'),
})"""


def show(tag, pg):
    st = pg.evaluate(STATE)
    cards = pg.evaluate(CARDS)
    print("%-8s view=%-8s hidden=%-5s books=%-5s 卡 %d 张"
          % (tag, st["view"], st["hidden"], st["books"], len(cards)), flush=True)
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
        assert pg.evaluate("() => document.querySelector('#feat').classList.contains('is-duo')"), \
            "维医栏两张卡应该走两栏"
        pg.screenshot(path="_shot/cover_med_zh.png")

        print("\n=== ② 古籍栏 ===", flush=True)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(1500)
        st, cards = show("classic", pg)
        assert st["books"] and len(cards) >= 3, "古籍栏应该铺书目卡"
        assert all(c["feat"] == "book" for c in cards), "古籍栏封面出现了非书卡"
        assert not any(".pdf" in c["title"] for c in cards), "书名没去掉 .pdf 尾巴"
        assert not any("luckclub" in c["title"] for c in cards), "书名还挂着导入批次名"
        pg.screenshot(path="_shot/cover_classic_zh.png")

        # 点第一本书 → 阅读器应该在当前栏打开，并停在这本书的第一段
        pg.click("#feat .feat-card")
        pg.wait_for_timeout(1500)
        reader = pg.evaluate("""() => ({
          open: !document.querySelector('#reader').hidden,
          title: (document.querySelector('#readerTitle') || {}).textContent || '',
          chars: ((document.querySelector('#readerBody') || {}).textContent || '').length,
          view: document.body.dataset.view,
        })""")
        print("     点第一本 → 阅读器 open=%s view=%s 标题=%s 正文字数=%d"
              % (reader["open"], reader["view"], reader["title"], reader["chars"]), flush=True)
        assert reader["open"] and reader["chars"] > 50, "书卡没有打开原文"
        assert reader["view"] == "classic", "打开原文时被甩到别的板块"
        pg.click("#readerClose") if pg.query_selector("#readerClose") else None
        pg.wait_for_timeout(300)

        print("\n=== ③ 预问诊栏 ===", flush=True)
        pg.click('#nav button[data-view="pv"]')
        pg.wait_for_timeout(800)
        st, cards = show("pv", pg)
        assert st["hidden"] or not cards, "预问诊栏不该挂封面卡"

        print("\n=== ④ 切维语 ===", flush=True)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(1200)
        pg.click('#langSwitch button[data-lang="ug"]')
        pg.wait_for_timeout(1200)
        st, cards = show("ug/classic", pg)
        assert len(cards) >= 3, "切语言后书卡丢了"
        hint = pg.evaluate("() => (document.querySelector('#welHint')||{}).textContent || ''")
        print("     提示语:", hint, flush=True)
        assert "[object" not in hint and hint.strip(), "提示语没跟着语言换"

        print("\npageerror:", errs or "无", flush=True)
        assert not errs, "页面报错"
        pg.screenshot(path="_shot/covers.png", full_page=False)
        print("\n全部通过", flush=True)
        b.close()


if __name__ == "__main__":
    main()
