"""维语界面字体体检：截首页、问答、键盘、阅读器译文，并打印异常项。

判定"异常"的口径：含维吾尔字母的最内层文本节点，字体既不是 Microsoft
Uighur 也不是 Tahoma（说明掉进了中文/拉丁字体），或字号小于 12.5px
（Uighur 在这个尺寸上笔画会糊），或还带着 letter-spacing（会把连写撑开）。
"""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"

SCAN = """() => {
  const UG = /[\\u0600-\\u06ff]/;
  const bad = [];
  document.querySelectorAll('body *').forEach((el) => {
    if (el.childElementCount || !el.textContent || !UG.test(el.textContent)) return;
    const c = getComputedStyle(el);
    const f = c.fontFamily.split(',')[0].replace(/["']/g, '');
    const sz = parseFloat(c.fontSize);
    const ls = c.letterSpacing;
    if (!['Microsoft Uighur', 'Tahoma'].includes(f) || sz < 12.5
        || (ls !== 'normal' && parseFloat(ls) > 0.01)) {
      bad.push({ tag: el.tagName, cls: String(el.className || '').slice(0, 24),
                 font: f, size: c.fontSize, ls, text: el.textContent.trim().slice(0, 14) });
    }
  });
  return bad;
}"""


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
        pg.wait_for_timeout(700)
        pg.screenshot(path="_shot/font_ug_home.png")

        pg.evaluate("""() => {
          const id = 'diag-font-' + Date.now();
          chats.unshift({ id, c: 'med', at: Date.now(), title: '字体体检',
            msgs: [{ q: 'باش ئاغرىقىغا نېمە قىلىش كېرەك؟',
              a: 'باش ئاغرىقى كۆپ سەۋەبلەردىن كېلىپ چىقىدۇ. ئۇيقۇسىزلىق، زىيانلىق '
               + 'يېمەكلىك ۋە جىددىيلىك ئاساسلىق سەۋەب. ئەگەر ئۇزۇن مۇددەت '
               + 'داۋاملاشسا، دوختۇرخانىغا بېرىڭ.',
              ug: 'باش ئاغرىقى كۆپ سەۋەبلەردىن كېلىپ چىقىدۇ. ئۇيقۇسىزلىق، زىيانلىق '
               + 'يېمەكلىك ۋە جىددىيلىك ئاساسلىق سەۋەب. ئەگەر ئۇزۇن مۇددەت '
               + 'داۋاملاشسا، دوختۇرخانىغا بېرىڭ.' }] });
          saveChats(); renderSessions(); openChat(id);
        }""")
        pg.wait_for_timeout(600)
        pg.screenshot(path="_shot/font_ug_chat.png")

        ladder = pg.evaluate("""() => {
          const g = (s) => { const e = document.querySelector(s);
            return e ? parseFloat(getComputedStyle(e).fontSize) : null; };
          return { wel: g('#welText'), ans: g('#msgs .msg.bot .answer'),
                   user: g('#msgs .msg.user'), chip: g('.chip'),
                   meta: g('.side-meta'), nav: g('.nav-item') };
        }""")
        print("字号阶梯=", ladder, flush=True)
        assert ladder["ans"] and ladder["user"] and ladder["ans"] > ladder["user"], \
            "答案与提问的字号关系不对：%r" % ladder

        pg.click('#nav button[data-view="med"]')
        pg.wait_for_timeout(300)
        if pg.query_selector(".kb-btn"):
            pg.click(".kb-btn")
            pg.wait_for_timeout(400)
            pg.screenshot(path="_shot/font_ug_kb.png")
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(200)

        bad = pg.evaluate(SCAN)
        print("字体异常项=", len(bad), flush=True)
        for r in bad[:20]:
            print("  ", r, flush=True)

        assert not bad, "还有 %d 处维语字体异常" % len(bad)
        assert not errs, "pageerror: %s" % errs[:2]
        print("done", flush=True)
        b.close()


if __name__ == "__main__":
    main()
