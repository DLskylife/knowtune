"""译文按钮验收：翻译中 / 成功 / 失败三态，以及切回原文后版式是否还在。

翻译不是本地渲染，要经小牛中转（QPS 5，冷文本 2~5 秒）。要验的正是这段
"没有回音"的时间：按钮必须当场说自己在译，失败必须明说可以重试。

  ① 点「译文」→ 立即进 busy：文案「翻译中…」、disabled、有转圈类
  ② 译文回来 → 正文变维语，按钮变「原文」
  ③ 再点 → 回到原文，且行级排版（<br> / <b class="rd-k">）没被抹平
  ④ 接口 500 → 按钮变「翻译失败，重试」且仍可点（不是死按钮）
"""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"

# 让 localize 慢 1.5 秒，才有机会抓到 busy 态；__failTr 打开时直接 500。
SLOW_FETCH = """
() => {
  if (window.__slowWrapped) return;
  window.__slowWrapped = true;
  const orig = window.fetch.bind(window);
  window.fetch = (u, o) => {
    if (String(u).indexOf('/api/answer/localize') < 0) return orig(u, o);
    if (window.__failTr) {
      return Promise.resolve(new Response('{"detail":"boom"}', { status: 500 }));
    }
    return new Promise((res) => setTimeout(() => res(orig(u, o)), 1500));
  };
}
"""

HAS_UG = "/[\\u0600-\\u06ff]/"


def check_ui():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE, wait_until="networkidle")
        pg.evaluate("() => localStorage.clear()")
        pg.reload(wait_until="networkidle")
        pg.evaluate(SLOW_FETCH)
        # 译文键只在维语界面出现
        pg.click('#langSwitch button[data-lang="ug"]')
        pg.wait_for_timeout(700)
        pg.click('#nav button[data-view="classic"]')
        pg.wait_for_timeout(800)
        pg.click("#btnBrowse")
        pg.wait_for_timeout(1800)

        state = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          return { hidden: b.hidden, label: b.textContent.trim(), disabled: b.disabled };
        }""")
        print("初始:", state, flush=True)
        assert not state["hidden"], "维语界面下译文键应该是可见的"
        assert state["label"] == "تەرجىمە", "初始文案不对：%r" % state["label"]

        # ① 点下去立刻看：必须已经在说"翻译中"
        dbg = pg.evaluate("""() => {
          const out = {};
          try { out.mode = eval('readerMode'); } catch (e) { out.modeErr = String(e); }
          try { out.cur = eval('readerCur ? readerCur.seq : null'); } catch (e) { out.curErr = String(e); }
          out.n = document.querySelectorAll('#readerBody .rd-c').length;
          out.seqs = [...document.querySelectorAll('#readerBody .rd-c')]
            .slice(0, 4).map(n => n.dataset.seq);
          // 直接调一次状态函数，区分"进不去 readerToggleTr"和"状态函数本身坏了"
          try {
            readerTrState('busy');
            const b = document.querySelector('#readerTr');
            out.forced = { label: b.textContent.trim(), busy: b.classList.contains('is-busy') };
            readerTrState('idle');
          } catch (e) { out.forceErr = String(e); }
          return out;
        }""")
        print("调试:", dbg, flush=True)
        # ① 点下去立刻看：必须已经在说"翻译中"
        pg.click("#readerTr")
        pg.wait_for_timeout(220)
        busy = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          return {
            label: b.textContent.trim(),
            disabled: b.disabled,
            busy: b.classList.contains('is-busy'),
            fail: b.classList.contains('is-fail'),
            ugNow: [...document.querySelectorAll('#readerBody .rd-p')]
              .filter(p => /[\\u0600-\\u06ff]/.test(p.textContent)).length,
          };
        }""")
        print("点后 220ms:", busy, flush=True)
        assert busy["busy"], "没有进入翻译中状态（缺 is-busy 类）"
        assert busy["disabled"], "翻译中按钮应该是锁定的"
        assert "…" in busy["label"] or "..." in busy["label"], \
            "翻译中文案没显示出来：%r" % busy["label"]
        assert busy["ugNow"] == 0, "还没译完就已经把正文换成维语了"
        pg.screenshot(path="_shot/tr_busy.png")

        # ② 译文回来（小牛限流，单段冷文本也可能几秒，等它自己退出 busy）
        pg.wait_for_function(
            "() => !document.querySelector('#readerTr').classList.contains('is-busy')",
            timeout=60000)
        done = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          const ps = [...document.querySelectorAll('#readerBody .rd-p')];
          const ug = ps.filter(p => /[\\u0600-\\u06ff]/.test(p.textContent));
          return {
            label: b.textContent.trim(), disabled: b.disabled,
            busy: b.classList.contains('is-busy'),
            ugCount: ug.length,
            sample: ug.length ? ug[0].textContent.slice(0, 40) : '',
            zhLeft: ps.filter(p => /[\\u4e00-\\u9fa5]/.test(p.textContent)).length,
          };
        }""")
        print("译完:", done, flush=True)
        assert done["ugCount"] == 1, "应该正好一段变成维语，实际 %d 段" % done["ugCount"]
        assert not done["busy"] and not done["disabled"], "译完后按钮没解锁"
        assert done["label"] == "ئەسلى تېكىست", "译完后按钮应显示「原文」：%r" % done["label"]
        pg.screenshot(path="_shot/tr_done.png")

        # ③ 切回原文：版式必须是重排后的结构，不是一坨 raw text
        pg.click("#readerTr")
        pg.wait_for_timeout(500)
        back = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          const ps = [...document.querySelectorAll('#readerBody .rd-p')];
          const ug = ps.filter(p => /[\\u0600-\\u06ff]/.test(p.textContent)).length;
          const rich = ps.filter(p => p.innerHTML.indexOf('<br>') >= 0
            || p.querySelector('.rd-k')).length;
          return {
            label: b.textContent.trim(), ug, rich,
            first: ps[0].innerHTML.slice(0, 60),
          };
        }""")
        print("切回原文:", {k: v for k, v in back.items() if k != "first"}, flush=True)
        assert back["ug"] == 0, "还有段落停在维语"
        assert back["label"] == "تەرجىمە", "切回原文后按钮应复原：%r" % back["label"]
        assert back["rich"] >= 25, "切回原文丢了行级排版，只剩 %d 段有结构" % back["rich"]

        # ④ 失败态：接口 500
        pg.evaluate("() => { window.__failTr = true; }")
        pg.click("#readerNext")          # 换一段，按钮跟着回到「译文」
        pg.wait_for_timeout(700)
        pg.click("#readerTr")
        pg.wait_for_timeout(900)
        fail = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          return {
            label: b.textContent.trim(), disabled: b.disabled,
            fail: b.classList.contains('is-fail'),
            border: getComputedStyle(b).borderTopColor,
          };
        }""")
        print("失败态:", fail, flush=True)
        assert fail["fail"], "失败没进 is-fail 状态"
        assert "مەغلۇب" in fail["label"], "失败文案不对：%r" % fail["label"]
        assert not fail["disabled"], "失败后按钮应该还能点（重试）"
        pg.screenshot(path="_shot/tr_fail.png")

        # 再点一次（这次放行）→ 能正常译出来，证明重试路径通
        pg.evaluate("() => { window.__failTr = false; }")
        pg.click("#readerTr")
        pg.wait_for_function(
            "() => !document.querySelector('#readerTr').classList.contains('is-busy')",
            timeout=60000)
        retry = pg.evaluate("""() => {
          const b = document.querySelector('#readerTr');
          return {
            label: b.textContent.trim(),
            ug: [...document.querySelectorAll('#readerBody .rd-p')]
              .filter(p => /[\\u0600-\\u06ff]/.test(p.textContent)).length,
          };
        }""")
        print("重试:", retry, flush=True)
        assert retry["ug"] == 1 and retry["label"] == "ئەسلى تېكىست", "重试没成功"

        # ⑤ 老会话补译：没有维语版时，切过去必须明说"正在译"，而不是干等
        legacy = pg.evaluate("""async () => {
          const id = 'legacy-diag-' + Date.now();
          chats.unshift({
            id, sec: 'med', at: Date.now(), title: '老会话',
            msgs: [{ q: '这是什么', a: '这是升级前生成的一段中文答案，没有维语版本。' }],
          });
          const old = sessionId;
          sessionId = id;
          const st = document.getElementById('status');
          const p = ensureLegacyTranslation();
          const mid = { hidden: st.hidden, text: st.textContent.trim() };
          try { await p; } catch (e) { /* 失败也有失败态，单独看 */ }
          const end = { hidden: st.hidden, text: st.textContent.trim(),
                        ug: chats[0].msgs[0].ug || '' };
          sessionId = old;
          chats.shift();
          return { mid, end };
        }""")
        print("老会话补译:", {"mid": legacy["mid"], "end": legacy["end"]}, flush=True)
        assert not legacy["mid"]["hidden"], "补译期间没有提示，用户会以为切语言失败"
        assert legacy["mid"]["text"], "补译提示文案是空的"
        assert legacy["mid"]["text"] != legacy["end"]["text"] or legacy["end"]["ug"], \
            "状态条一直没变，看不出翻译进度"
        assert legacy["end"]["ug"], "补译没写回 ug"

        # ⑥ 维语界面下答案还没译文：显示"翻译中"，绝不拿中文顶上
        pg.evaluate("""() => {
          // 先把阅读器收掉，不然它盖在问答区上面，截不到气泡
          if (typeof readerShow === 'function') readerShow(false);
          const id = 'diag-pend-' + Date.now();
          chats.unshift({
            id, c: 'med', at: Date.now(), title: '占位测试',
            msgs: [{ q: '这是什么', a: '这是升级前生成的一段中文答案，还没有维语版本。' }],
          });
          saveChats();
          renderSessions();
          openChat(id);
        }""")
        pg.wait_for_timeout(350)
        first = pg.evaluate("""() => {
          const a = document.querySelector('#msgs .msg.bot .answer');
          const tx = a ? a.textContent : '';
          return {
            cls: a ? a.className : '',
            text: tx.trim(),
            han: (tx.match(/[\\u4e00-\\u9fa5]/g) || []).length,
            dots: document.querySelectorAll('#msgs .tr-pending i').length,
          };
        }""")
        pg.screenshot(path="_shot/tr_pending_msg.png")
        print("占位态:", first, flush=True)
        assert "pending" in first["cls"], "缺译文时没进占位态：%r" % first["cls"]
        assert first["text"], "占位文案是空的"
        assert first["han"] == 0, "维语界面下拿中文顶上了正文：%r" % first["text"][:40]
        assert first["dots"] == 3, "三个跳动的点没画出来"

        after = pg.evaluate("""async () => {
          await ensureLegacyTranslation();
          await new Promise(r => setTimeout(r, 300));
          const a = document.querySelector('#msgs .msg.bot .answer');
          const out = { cls: a ? a.className : '', text: a ? a.textContent.trim() : '' };
          chats.shift();
          return out;
        }""")
        print("补译后:", after, flush=True)
        assert "pending" not in after["cls"], "译文到了还停在占位态"
        han = lambda s: sum(1 for ch in s if "\u4e00" <= ch <= "\u9fa5")
        assert not han(after["text"]), \
            "补译完成后正文还是中文：%r" % after["text"][:40]

        assert not errs, "pageerror: %s" % errs
        print("pageerror: 0", flush=True)
        b.close()


if __name__ == "__main__":
    check_ui()
    print("全部通过", flush=True)
