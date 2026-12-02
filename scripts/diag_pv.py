"""复现预问诊两个问题：新对话按钮、就诊小结消失。只读页面，不改库。"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

SITE = "http://127.0.0.1:8800/"


def log(pg, tag: str) -> None:
    st = pg.evaluate(
        """() => {
        const btn = document.getElementById('btnNewChat');
        const sum = document.getElementById('btnPvSum');
        const box = document.getElementById('pvSum');
        return {
          view: document.body.dataset.view,
          newChat: btn ? {text: btn.innerText, hidden: btn.hidden,
                          disp: getComputedStyle(btn).display} : null,
          sumBtn: sum ? {text: sum.innerText, hidden: sum.hidden,
                         disp: getComputedStyle(sum).display} : null,
          sumPanel: box ? {hidden: box.hidden, disp: getComputedStyle(box).display} : null,
          msgs: document.querySelectorAll('#pvMsgs .msg').length,
          greet: document.querySelector('#pvMsgs .msg')?.innerText.slice(0, 24) || '',
        };
      }"""
    )
    print(tag, st)


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    errs: list[str] = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(SITE, wait_until="networkidle")
    pg.wait_for_timeout(1200)
    # 切中文
    for label in ("中文", "汉语", "ZH"):
        loc = pg.get_by_text(label, exact=True)
        if loc.count():
            loc.first.click()
            pg.wait_for_timeout(600)
            break
    # 切预问诊
    nav = pg.locator('[data-view="pv"]')
    print("pv nav count:", nav.count())
    if nav.count():
        nav.first.click()
        pg.wait_for_timeout(900)
    log(pg, "进入预问诊")

    # 走两轮对话
    for text in ("肚子疼", "上腹，十天了，有点恶心"):
        pg.locator("#q").fill(text)
        pg.locator("#q").press("Enter")
        pg.wait_for_timeout(9000)
        print("说话后 msgs:", pg.locator("#pvMsgs .msg").count())
    log(pg, "对话后")

    # 点开启新对话
    btn = pg.locator("#btnNewChat")
    if btn.count():
        print("newChat visible:", btn.first.is_visible())
        btn.first.click()
        pg.wait_for_timeout(1200)
    log(pg, "点新对话后")

    # 再走两轮，测小结
    for text in ("肚子疼", "上腹，十天了，有点恶心"):
        pg.locator("#q").fill(text)
        pg.locator("#q").press("Enter")
        pg.wait_for_timeout(9000)
    log(pg, "再对话后")

    sumbtn = pg.locator("#btnPvSum")
    print("sumBtn visible:", sumbtn.first.is_visible() if sumbtn.count() else "missing")
    if sumbtn.count() and sumbtn.first.is_visible():
        sumbtn.first.click()
        pg.wait_for_timeout(1000)
        log(pg, "点小结后1s")
        pg.wait_for_timeout(7000)
        log(pg, "点小结后8s")
        print("sum body:", pg.locator("#pvSumBody").inner_text()[:200] if pg.locator("#pvSumBody").count() else "")

    for e in errs[:10]:
        print("console:", e[:200])
    b.close()
print("done")
