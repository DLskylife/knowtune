"""维语阅读器：译文段落放大 + 工具栏字号，以及中文原文不受影响。"""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE, wait_until="networkidle")
        pg.evaluate("() => localStorage.clear()")
        pg.reload(wait_until="networkidle")
        pg.click('#langSwitch button[data-lang="ug"]')
        pg.wait_for_timeout(600)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(800)
        assert not pg.eval_on_selector("#btnBrowse", "b => b.hidden"), "维语下浏览古籍按钮没出现"
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1200)

        zhs = pg.evaluate("""() => {
          const p = document.querySelector('#readerBody .rd-p');
          const t = document.querySelector('#readerTitle');
          const btn = document.querySelector('#readerNext');
          const pos = document.querySelector('#readerPos');
          const g = (e) => { const c = getComputedStyle(e);
            return { size: c.fontSize, lh: c.lineHeight, lang: e.lang || '',
                     font: c.fontFamily.split(',')[0].replace(/["']/g,'') }; };
          return { p: g(p), title: g(t), btn: g(btn), pos: g(pos) };
        }""")
        print("原文态=", zhs, flush=True)
        assert zhs["p"]["lang"] == "", "中文原文不该带 lang=ug"
        assert zhs["p"]["size"] == "15px", "中文原文被改小了：%s" % zhs["p"]["size"]
        pg.screenshot(path="_shot/rd_ug_zh.png")

        # 切译文
        pg.click("#readerTr")
        pg.wait_for_timeout(200)
        busy = pg.eval_on_selector("#readerTr", "b => ({t: b.textContent.trim(), busy: b.classList.contains('is-busy')})")
        print("busy=", busy, flush=True)
        for _ in range(30):
            done = pg.evaluate("""() => {
              const p = document.querySelector('#readerBody .rd-p[data-tr="1"]');
              return p ? { size: getComputedStyle(p).fontSize,
                           lang: p.lang,
                           lh: getComputedStyle(p).lineHeight,
                           text: p.textContent.slice(0, 24) } : null;
            }""")
            if done:
                break
            pg.wait_for_timeout(500)
        print("译文态=", done, flush=True)
        assert done, "译文没写到段落上"
        assert done["lang"] == "ug", "译文段没标 lang=ug：%r" % done["lang"]
        assert done["size"] == "18px", "译文没有按维语基准放大：%s" % done["size"]
        pg.screenshot(path="_shot/rd_ug_tr.png")

        # 退回原文：lang 要摘掉、字号回落
        pg.click("#readerTr")
        pg.wait_for_timeout(400)
        back = pg.evaluate("""() => {
          const p = document.querySelector('#readerBody .rd-p');
          const all = document.querySelector('#readerBody').innerHTML;
          return { lang: p.lang || '', size: getComputedStyle(p).fontSize,
                   tr: p.dataset.tr || '',
                   flow: all.includes('<br') || all.includes('rd-k') };
        }""")
        print("回原文=", back, flush=True)
        assert back["lang"] == "", "退回原文后 lang 没摘掉"
        assert back["size"] == "15px", "退回原文后字号没回落：%s" % back["size"]
        assert back["tr"] == "0", "退回原文后 data-tr 没复位"
        assert back["flow"], "退回原文丢了行级排版"

        assert not errs, "pageerror: %s" % errs[:2]
        print("done", flush=True)
        b.close()


if __name__ == "__main__":
    main()
