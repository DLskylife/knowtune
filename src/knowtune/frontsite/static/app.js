/* 前台问答界面（2026-10-29，1.7.0：左栏 + 居中欢迎语 + 底部输入框）
   和后台那套 app.js 没有任何共享：这里是给终端用户用的，只有提问框和答案，
   没有知识库、参数、调试面板。文案按 /api/info 返回的语言走。

   1.7.0 只做了一件结构性的事：**切换语言时不让任何元素换边**。
   上一版把欢迎区、顶栏都设成 dir=rtl，一点"中文"→"维语"，徽记、按钮、
   文字全跑到另一边去；用户点完开关就找不到刚才那个按钮，这是位置变化
   带来的真实困惑，不是审美问题。现在：侧栏恒在左、语言开关恒在右上、
   输入框恒在底部居中、发送键恒在右端、用户气泡恒靠右。方向只交给
   具体文本节点（dir=auto），它只影响字形与行内顺序。

   1.6.0 修过的几处仍在：
   1. 引用 [1] 在 RTL 段落里会被双向算法重排，所以一律包成隔离元素；
      顺带做成可点的——点一下展开来源并高亮那一条。
   2. 答案里的 "1. xxx" 原来是纯文本，RTL 下序号会被挪到句末。现在行首编号
      解析成真正的 <ol>/<ul>，序号交给浏览器按书写方向排。
   3. 每个 delta 都强制滚到底部会把正在翻旧答案的用户拽回去。改成"贴底才跟随"。

   跨语言检索时后端会把维语问题译成中文再去查，译文要显示给用户：否则用户
   看到答案里冒出一段自己没问过的话，只会认为是模型在胡说。
*/

/* 构建号：和 index.html 里那份必须一致，不一致说明浏览器拿的是旧 JS，
   页面加载完会强制换一次（见 index.html 里的自检脚本）。 */
window.SITE_BUILD = "1.7.79";

/* 绝大多数调用传的是 id（"readerBody"），但阅读器要按 data-seq 找节点，
   传的是选择器串。只吃 getElementById 的话，带空格的串永远返回 null——
   而且是**静默**的：`if (!el) return` 一挡，按钮点了毫无反应；rdStep 里
   同样的写法让"窗内翻段"退化成每次整窗重取（能跑，但白请求）。
   所以：先去井号当 id 找，落空再按选择器找。 */
const $ = (sel) => {
  const s = String(sel || "");
  if (!s) return null;
  const byId = document.getElementById(s.charAt(0) === "#" ? s.slice(1) : s);
  return byId || document.querySelector(s);
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* 语言名，按**界面语言**给。界面是维语就写"ئۇيغۇرچە"，界面是中文就写"维吾尔语"。
   这跟 LANG_NAME（右上角那两颗按钮上的名字，永远用该语言自称）是两回事：
   按钮要"中文"二字，句子里的"维语"要按句子所处的语言来。 */
const LANG_LABEL = {
  ug: { ug: "ئۇيغۇرچە", zh: "خەنزۇچە", en: "ئىنگلىزچە" },
  zh: { ug: "维吾尔语", zh: "中文", en: "英语" },
  en: { ug: "Uyghur", zh: "Chinese", en: "English" },
};

const T = {
  ug: {
    searching: "ئىزدەش ۋە رەتلەش…",
    thinking: "جاۋاب يېزىلىۋاتىدۇ…",
    translated: "سوئالىڭىز خەنزۇچىغا تەرجىمە قىلىنىپ ئىزدەلدى",
    drafting: "جاۋاب تەييارلىنىۋاتىدۇ…",
    translating: "ئۇيغۇرچىغا تەرجىمە قىلىنىۋاتىدۇ…",
    // 整页语言一起换：译文没备齐时挂这条，绝不让用户看到"翻了一半"的撕裂画面。
    switching: "پۈتۈن بەت تىلى ئالماشتۇرۇلۇۋاتىدۇ…",
    notFound: "بىلىم ئامبىرىدا مۇناسىۋەتلىك ئاساس تېپىلمىدى.",
    error: "خاتالىق يۈز بەردى",
    sources: "مەنبە",
    srcCount: (n) => `${n} مەنبە`,
    stop: "توختىتىش",
    send: "ئەۋەتىش",
    copy: "كۆچۈرۈش",
    fbUp: "پايدىلىق",
    fbDown: "پايدىسىز",
    fbMarked: "رەھمەت",
    copied: "كۆچۈرۈلدى",
    took: (s) => `${s} سېكۇنت`,
    split: (r, g) => `ئىزدەش ${r} · يېزىش ${g}`,
    toBottom: "ئاستىغا",
    welHint: "تۆۋەندىكى سوئاللارنى بېسىڭ ياكى سوئالىڭىزنى يېزىڭ.",
    loopCut: "جاۋاب تەكرارلىنىپ كەتكەنلىكى ئۈچۈن ئۈزۈۋېتىلدى.",
    trFailed: "سوئالىڭىز تەرجىمە قىلىنمىدى، ئەسلى تىلدا ئىزدەلدى.",
    rawFallback: "تەرجىمە تاماملانمىدى، تۆۋەندىكىسى ئەسلى نۇسخا.",
    docs: "ھۆججەت",
    chunks: "پارچە",
    // 侧栏顶部那行规模与导航右侧的计数：数字后面必须有单位，光一个「26」
    // 会被当成消息条数或未读数。
    stat: (d, c) => `${d} ھۆججەت · ${c} پارچە`,
    docUnit: "ھۆججەت",
    pvTag: "ئىزدەش يوق",
    pvMeta: "ئالامەت توپلاش",
    // 古籍库的名字只有中文一份，维语界面直接挂四个汉字很扎眼——
    // 库名本身没带语言信息时，用界面语言的叫法顶上。
    classicName: "قەدىمكى كىتابلار ئامبىرى",
    // 原文阅读器：引用溯源与古籍浏览共用
    readerOpen: "ئەسلى تېكىست",
    readerBrowse: "قەدىمكى كىتابلارنى كۆرۈڭ",
    readerPrev: "ئالدىنقى ئابزاس",
    readerNext: "كېيىنكى ئابزاس",
    readerTr: "تەرجىمە",
    // 译文要等小牛返回（限流 5 次/秒，冷文本 2~5 秒）。按钮自己说清楚在干嘛，
    // 不然一个变灰的"تەرجىمە"跟坏了没区别。
    trBusy: "تەرجىمە قىلىنىۋاتىدۇ…",
    trFail: "تەرجىمە مەغلۇب بولدى، قايتا",
    // 气泡占位：后面会跟三个跳动的点，所以这里不要再带省略号。
    trPending: "تەرجىمە قىلىنىۋاتىدۇ",
    readerOrig: "ئەسلى تېكىست",
    readerLoading: "يۈكلەش…",
    readerDocs: "بىبلىئوگرافىيە",
    readerPage: (n) => `${n}-بەت`,
    readerAt: (n, total) => `${n} / ${total}-ئابزاس`,
    readerSub: (total) => `جەمئىي ${total} ئابزاس`,
    readerMore: (left) => `داۋاملىق ئوقۇش (يەنە ${left} ئابزاس)`,
    readerEnd: "ئاخىرىغا يەتتىڭىز.",
    // 预问诊就诊小结
    pvSumBtn: "داۋالاشنىڭ خۇلاسىسى",
    pvSumTitle: "داۋالاشنىڭ خۇلاسىسى",
    pvSumChief: "ئاساسلىق ئەرز",
    pvSumDuration: "كېسەللىك جەريانى",
    pvSumAccompany: "قوشۇمچە كېسەللىك ئالامەتلىرى",
    pvSumHistory: "ئۆتمۈش ۋە دورا",
    pvSumRed: "دەرھال داۋالاشقا ئېھتىياجلىق بولغان سىگناللار",
    pvSumDept: "تەۋسىيە قىلىنغان تارماقلار",
    pvSumUrgency: "جىددىي ۋە ئاستا",
    pvSumAdvice: "تەكلىپ",
    pvUrgEmergency: "دەرھال دوختۇرغا كۆرۈنۈڭ",
    pvUrg24: "24 سائەت ئىچىدە",
    pvUrgRoutine: "ئادەتتىكى ئامبۇلاتورىيە",
    pvSumCopy: "كۆچۈرۈش",
    pvSumAgain: "قايتا ھاسىل قىلىش",
    pvSumNeed: "كەم دېگەندە ئىككى قېتىم مەسلىھەت سوراشنى تاماملاڭ",
    pvSumBusy: "ھاسىل قىلىنىۋاتىدۇ…",
    pvSumDisclaimer: "بۇ خۇلاسە دىئالوگقا ئاساسەن مودېل تەرىپىدىن ئاپتوماتىك ھاسىل قىلىنغان بولۇپ ، پەقەت پايدىلىنىش ئۈچۈن ئىشلىتىلىدۇ ، دىئاگنوز قويمايدۇ.",
    quizBtn: "مىزاج سىناش",
    eyebrow: "ئۇيغۇر تېبابىتى · قوش تىللىق سورا-جاۋاب",
    featClassicD: "ئەسلى تېكىست ۋە نەقىل مەنبەسى",
    featQuizT: "مىزاج سىناش",
    featQuizD: "تۆت خىل مىزاج ۋە پەرھىز تەكلىپلىرى",
    featPvT: "ئالدىن مەسلىھەت",
    featPvD: "ئالامەتلەرنى خۇلاسىگە رەتلەش",
    netErr: "تور ئۇلىنىشى ئۈزۈلدى، قايتا سىناڭ.",
    srvErr: "مۇلازىمەت ۋاقىتلىق ئىشلىمەيۋاتىدۇ.",
    modelErr: "جاۋاب مۇلازىمىتى تېخى ئۇلانمىدى، سەل تۇرۇپ قايتا سىناڭ.",
    newChat: "يېڭى سۆھبەت باشلاش",
    noChats: "سۆھبەت تارىخى يوق",
    today: "بۈگۈن",
    week: "7 كۈن ئىچىدە",
    month: "30 كۈن ئىچىدە",
    older: "ئىلگىرى",
    earlier: "ئىلگىرى",
    del: "سۆھبەتنى ئۆچۈرۈش",
    delConfirm: "ئۆچۈرەمسىز؟",
    // 左侧三个板块。文案跟着界面语言走，和答案语言是两件事。
    navMed: "ئۇيغۇر تېبابىتى",
    navClassic: "قەدىمكى كىتابلار",
    navPv: "ئالدىن سوراش",
    // 顶栏大标题也跟着板块走；只换副标题会出现「维医知识问答 · 只检索古籍」。
    classicTitle: "قەدىمكى كىتاب سوراق-جاۋابى",
    pvTitle: "ئالدىن سوراش",
    histTitle: "سۆھبەتلەر",
    navEmpty: "يوق",
    classicSub: "پەقەت قەدىمكى كىتابلاردىن ئىزدەيدۇ، ھازىرقى داۋالاش ئۆلچىمىنى ئارىلاشتۇرمايدۇ",
    classicWelcome: "ياخشىمۇسىز! قەدىمكى كىتابلار ھەققىدە سوئالىڭىزنى يېزىڭ.",
    // 古籍栏的示例问题单独一套：直接把维医那三句搬过来，在古籍库里是必空的。
    classicSamples: [
      "قەدىمكى كىتابلاردا باش ئاغرىقىنى قانداق داۋالايدۇ؟",
      "قەدىمكى كىتابلاردا ئىسسىقلىقنى قانداق چۈشۈرىدۇ؟",
      "قەدىمكى كىتابلاردا يۆتەلگە نېمە ئىشلىتىلىدۇ؟",
    ],
    pvSub: "ئالامەتلەرنى تەرتىپكە سېلىپ، قايسى بۆلۈمگە كۆرۈنۈشنى ئېيتىدۇ",
    pvDisc: "بۇ ئالدىن سوراش پەقەت ئۇچۇر تەرتىپلەش ئۈچۈن، دىئاگنوز ئەمەس. ئېغىر ياكى داۋاملىق ئېغىرلىشىۋاتقان ئالامەت بولسا دەرھال دوختۇرغا كۆرۈنۈڭ.",
    pvPh: "نېمە يېرىڭىز ئاغرىيدۇ؟ مەسىلەن: قورساق ئاغرىقى",
    // 开场白和另外两个板块的欢迎语同一个来源：界面文案，写死在这里。
    // 让模型去说第一句，等于患者点进来先等一次生成 + 一次翻译，页面空着。
    pvHello: "ياخشىمۇسىز، مەن ئالدىن سوراش ياردەمچىسى. نېمە يېرىڭىز ئاغرىيدۇ؟",
    classicPh: "قەدىمكى كىتابلاردا قانداق يېزىلغان؟ مەسىلەن: قورساق سوغۇق",
    pvRestart: "قايتا باشلاش",
    pvThinking: "تەييارلىنىۋاتىدۇ…",
    pvFailed: "ئالدىن سوراش مۇلازىمىتى جاۋاب بەرمىدى، سەل تۇرۇپ قايتا سىناڭ.",
    pvEmpty: "بۇ بۆلەكتە تېخى ماتېرىيال يوق.",
    // 维语输入面板（输入框右下角那颗键盘键）
    kbBtn: "ئۇيغۇرچە كىرگۈزۈش",
    kbTitle: "ئۇيغۇرچە ھەرپ تاختىسى",
    kbTip: "لاتىنچە يازسىڭىز ئاپتوماتىك ئۇيغۇرچە بولىدۇ، ياكى ھەرپنى بېسىڭ",
    kbLatPh: "uyghurche tébabiti",
    kbInsert: "قىستۇرۇش",
    kbSpace: "بوشلۇق",
    // 资料语言 · 作答语言。不能写死"维语作答"：答案语言现在跟着右上角走，
    // 高亮中文时那句"维语作答"就是当着用户的面撒谎。
    chip: (src, dst) =>
      `${LANG_LABEL.ug[src] || src} ماتېرىيال · ${LANG_LABEL.ug[dst] || dst} جاۋاب`,
    // 这条答案不是用当前界面语言生成的：标出来，比假装它一直是中文诚实。
    stamp: (lang) => `${LANG_LABEL.ug[lang] || lang} جاۋاب`,
    // 检索证据分档：这个答案有多少来自资料，必须一眼可见
    ev: {
      high: "مەنبەگە ئاساسەن",
      mid: "مەنبە ئاساس قىلىندى",
      low: "مەنبە يېتەرسىز · ئادەتتىكى بىلىم",
      none: "مەنبە ئىشلىتىلمىدى",
    },
  },
  zh: {
    searching: "正在检索与精排…",
    thinking: "正在生成答案…",
    translated: "你的问题已译为中文后检索",
    drafting: "正在组织答案…",
    translating: "正在译为维吾尔语…",
    switching: "正在整体切换语言…",
    notFound: "知识库中没有找到足够的依据。",
    error: "出错了",
    sources: "来源",
    srcCount: (n) => `依据 ${n} 处资料`,
    stop: "停止",
    send: "发送",
    copy: "复制",
    fbUp: "有用",
    fbDown: "没用",
    fbMarked: "已记录",
    copied: "已复制",
    took: (s) => `用时 ${s} 秒`,
    split: (r, g) => `检索 ${r} · 生成 ${g}`,
    toBottom: "回到底部",
    welHint: "点击下方示例，或直接输入你的问题。",
    loopCut: "答案出现重复，已在此截断。",
    trFailed: "问题没能译成中文，本次按原文检索。",
    rawFallback: "翻译未完成，以下是原文（未译成目标语言）。",
    docs: "篇文档",
    chunks: "个片段",
    stat: (d, c) => `${d} 篇文档 · ${c} 个片段`,
    docUnit: "篇",
    pvTag: "不检索",
    pvMeta: "症状采集 · 不检索资料",
    classicName: "古籍知识库",
    // 原文阅读器：引用溯源与古籍浏览共用
    readerOpen: "原文",
    readerBrowse: "浏览古籍",
    readerPrev: "上一段",
    readerNext: "下一段",
    readerTr: "译文",
    // 译文要等小牛返回（限流 5 次/秒，冷文本 2~5 秒）。按钮自己说清楚在干嘛，
    // 不然一个变灰的"译文"跟坏了没区别。
    trBusy: "翻译中…",
    trFail: "翻译失败，重试",
    trPending: "翻译中",
    readerOrig: "原文",
    readerLoading: "加载中…",
    readerDocs: "书目",
    readerPage: (n) => `第 ${n} 页`,
    readerAt: (n, total) => `第 ${n} / ${total} 段`,
    readerSub: (total) => `共 ${total} 段`,
    readerMore: (left) => `继续往下读（还有 ${left} 段）`,
    readerEnd: "已经读到末尾。",
    // 预问诊就诊小结
    pvSumBtn: "就诊小结",
    pvSumTitle: "就诊小结",
    pvSumChief: "主诉",
    pvSumDuration: "病程",
    pvSumAccompany: "伴随症状",
    pvSumHistory: "既往与用药",
    pvSumRed: "需要立即就医的信号",
    pvSumDept: "建议科室",
    pvSumUrgency: "急缓",
    pvSumAdvice: "建议",
    pvUrgEmergency: "立即就医",
    pvUrg24: "24 小时内",
    pvUrgRoutine: "普通门诊",
    pvSumCopy: "复制",
    pvSumAgain: "重新生成",
    pvSumNeed: "至少完成两轮问诊",
    pvSumBusy: "生成中…",
    pvSumDisclaimer: "本小结由模型根据对话自动生成，仅供参考，不构成诊断。",
    quizBtn: "体质自测",
    eyebrow: "维吾尔医药 · 双语知识问答",
    featClassicD: "查原典、看引文出处",
    featQuizT: "体质自测",
    featQuizD: "四体液倾向与调养建议",
    featPvT: "预问诊",
    featPvD: "把症状整理成就诊小结",
    netErr: "网络连接中断，请重试。",
    srvErr: "服务暂时不可用。",
    modelErr: "答案服务还没连上，稍后再试。",
    newChat: "开启新对话",
    noChats: "还没有对话",
    today: "今天",
    week: "7 天内",
    month: "30 天内",
    older: "更早",
    earlier: "更早",
    del: "删除这条对话",
    delConfirm: "确认删除",
    navMed: "维医问答",
    navClassic: "古籍问答",
    navPv: "预问诊",
    classicTitle: "古籍知识问答",
    pvTitle: "预问诊",
    histTitle: "对话",
    navEmpty: "未导入",
    classicSub: "只检索古籍，不混入现代诊疗规范",
    classicWelcome: "你好！请输入关于古籍的问题。",
    classicSamples: [
      "古籍里头疼怎么治？",
      "古籍里发热怎么处理？",
      "古籍里咳嗽用什么药？",
    ],
    pvSub: "先整理症状，再给出就诊科室建议",
    pvDisc: "预问诊只做信息整理，不构成诊断。出现剧烈或持续加重的症状，请立即就医或拨打 120。",
    pvPh: "描述一下哪里不舒服，例如：肚子疼",
    pvHello: "您好，我是预问诊助手，哪里不舒服呢？",
    classicPh: "问古籍里怎么讲，例如：腹中虚冷",
    pvRestart: "重新开始",
    pvThinking: "正在整理…",
    pvFailed: "预问诊服务没有响应，稍后再试。",
    pvEmpty: "这一栏还没有资料，请先在后台导入文档。",
    // 维语输入面板（输入框右下角那颗键盘键）
    kbBtn: "维语输入",
    kbTitle: "维吾尔语输入",
    kbTip: "会拼音就会用：敲 uyghurche 得到 ئۇيغۇرچە；也可以直接点字母",
    kbLatPh: "uyghurche tébabiti",
    kbInsert: "插入",
    kbSpace: "空格",
    chip: (src, dst) =>
      `${LANG_LABEL.zh[src] || src}资料 · ${LANG_LABEL.zh[dst] || dst}作答`,
    stamp: (lang) => `${LANG_LABEL.zh[lang] || lang}作答`,
    ev: { high: "依据资料", mid: "资料为主", low: "资料不足 · 含通用知识",
      none: "未引用资料" },
  },
  en: {
    searching: "Searching & reranking…", thinking: "Writing answer…",
    translated: "Your question was translated before search",
    drafting: "Organizing the answer…", translating: "Translating into Uyghur…",
    switching: "Switching the whole page language…",
    notFound: "Not enough evidence in the knowledge base.",
    error: "Error", sources: "Sources", srcCount: (n) => `${n} sources`,
    stop: "Stop", send: "Send", copy: "Copy", copied: "Copied",
    fbUp: "Helpful", fbDown: "Not useful", fbMarked: "Thanks",
    took: (s) => `${s}s`, split: (r, g) => `retrieve ${r} · generate ${g}`, toBottom: "Latest",
    welHint: "Pick a sample below, or type your own question.",
    docs: "docs", chunks: "chunks",
    stat: (d, c) => `${d} docs · ${c} chunks`,
    docUnit: "docs",
    pvTag: "no search",
    pvMeta: "Symptom intake",
    kbBtn: "Uyghur input",
    kbTitle: "Uyghur keyboard",
    kbTip: "Type Latin — uyghurche becomes ئۇيغۇرچە — or tap the letters",
    kbLatPh: "uyghurche tébabiti",
    kbInsert: "Insert",
    kbSpace: "space",
    classicName: "Classic texts",
    // Original-text reader (citation trace + classic browsing)
    readerOpen: "Original",
    readerBrowse: "Browse classics",
    readerPrev: "Previous",
    readerNext: "Next",
    readerTr: "Translation",
    trBusy: "Translating…",
    trFail: "Retry translation",
    trPending: "Translating",
    readerOrig: "Original",
    readerLoading: "Loading…",
    readerDocs: "Contents",
    readerPage: (n) => `p.${n}`,
    readerAt: (n, total) => `${n} / ${total}`,
    readerSub: (total) => `${total} passages`,
    readerMore: (left) => `Keep reading (${left} left)`,
    readerEnd: "End of the text.",
    // Previsit visit summary
    pvSumBtn: "Visit summary",
    pvSumTitle: "Visit summary",
    pvSumChief: "Chief complaint",
    pvSumDuration: "Duration",
    pvSumAccompany: "Accompanying symptoms",
    pvSumHistory: "History & medication",
    pvSumRed: "Seek care immediately",
    pvSumDept: "Suggested department",
    pvSumUrgency: "Urgency",
    pvSumAdvice: "Advice",
    pvUrgEmergency: "Emergency now",
    pvUrg24: "Within 24h",
    pvUrgRoutine: "Routine visit",
    pvSumCopy: "Copy",
    pvSumAgain: "Regenerate",
    pvSumNeed: "Complete at least two turns first",
    pvSumBusy: "Generating…",
    pvSumDisclaimer: "Generated by a model from the conversation; for reference only, not a diagnosis.",
    quizBtn: "Temperament quiz",
    eyebrow: "Uyghur medicine · Bilingual Q&A",
    featClassicD: "Read originals, trace citations",
    featQuizT: "Temperament quiz",
    featQuizD: "Four humours & regimen tips",
    featPvT: "Pre-consultation",
    featPvD: "Turn symptoms into a visit summary",
    netErr: "Connection lost. Please retry.",
    srvErr: "Service temporarily unavailable.",
    modelErr: "The answer service is not connected yet. Please retry shortly.",
    newChat: "New chat", noChats: "No conversations yet",
    today: "Today", week: "Last 7 days", month: "Last 30 days", older: "Earlier",
    earlier: "Earlier",
    del: "Delete this chat", delConfirm: "Delete",
    navMed: "Uyghur medicine", navClassic: "Classics", navPv: "Pre-visit",
    classicTitle: "Classics Q&A", pvTitle: "Pre-visit",
    histTitle: "Chats", navEmpty: "none",
    classicSub: "Classical texts only — no modern guidelines",
    classicWelcome: "Hi! Ask about the classics.",
    classicSamples: [
      "How do the classics treat headache?",
      "How do the classics handle fever?",
      "What do the classics use for cough?",
    ],
    pvSub: "Collect symptoms, then suggest a department",
    pvDisc: "Pre-visit only organizes information; it is not a diagnosis. "
      + "For severe or worsening symptoms, seek care or call emergency services now.",
    pvPh: "Where does it hurt? e.g. stomach ache",
    pvHello: "Hello, I'm the pre-visit assistant. What's bothering you?",
    pvRestart: "Start over", pvThinking: "Preparing…",
    classicPh: "What do the classics say? e.g. cold in the abdomen",
    pvFailed: "The pre-visit service is not responding. Please retry.",
    pvEmpty: "No documents in this section yet.",
    chip: (src, dst) =>
      `${LANG_LABEL.en[src] || src} sources · answer in ${LANG_LABEL.en[dst] || dst}`,
    stamp: (lang) => `answered in ${LANG_LABEL.en[lang] || lang}`,
    ev: { high: "From sources", mid: "Mostly from sources", low: "Sources thin · general knowledge",
      none: "No sources used" },
    loopCut: "Answer was cut short because it started repeating.",
    trFailed: "Your question could not be translated; it was searched as-is.",
    rawFallback: "Translation did not finish; the text below is the original.",
  },
};

let info = null;
let t = T.ug;
let busy = false;
let ctrl = null;
let history = [];                 // 这次会话发给后端的上下文（最近 6 条）
let uiLang = "ug";                // 当前界面语言（info.lang 或 info.alt.lang）
let altMode = false;              // true = 当前在用另一套语言（中文）
let follow = true;                // 滚动跟随：只有本来就贴底时才跟着走
let activeAnswer = null;          // 正在流式的那个 .answer，停止时靠它收光标

/* 当前板块。
   med / classic 是同一套问答、只是检索范围不同（维医语料 vs 古籍）；
   pv 是预问诊，走 /previsit 那条链路，但**界面还是这一个**：同一个聊天区、
   同一种气泡、同一个输入框。换板块只换内容与顶栏文案，不换页面——
   以前点"预问诊"会跳到另一个前端，整套配色、字体、交互全变，像开了另一个
   系统；现在它只是左边第三栏。 */
const VIEW_KEY = "knowtune.site.view";
let view = localStorage.getItem(VIEW_KEY) || "med";
if (!["med", "classic", "pv"].includes(view)) view = "med";
// 板块标记挂在 body 上，给样式和排障一个"现在在哪一栏"的抓手（配色全站统一绿）。
document.body.dataset.view = view;

/* 预问诊的会话状态。sid 为空 = 还没开工。
   没有"已结束"这个状态：壳子里就是一场对话，模型说到哪儿算哪儿，
   想重开就点侧栏那颗「+」。
   这里**没有语言字段**：作答语言每次都取当前 uiLang（和 /api/ask 一样），
   会话只记每句话自己的语言。预问诊不再维护第二套语言状态。 */
/* pv.gen 是"这一场问诊的代号"。开诊/「+」重开都会 ++，谁回来的响应代号对不上
   就丢掉——否则被顶掉的那次开场白会在几秒后落地，画进刚重开的新会话里。 */
let pv = { sid: null, busy: false, turns: [], gen: 0 };
// 小结数据提前声明：boot() 在同步阶段就会调 pvReset，那里要清它。
let pvSumData = null;

/* 预问诊的会话 id 和就诊小结都存在本地：刷新页面不该把一场正在进行的
   问诊清空，也不该让刚生成的小结一关就没。后端 /session/{sid} 有完整
   流水存档，所以这里只记 id，正文回后端取，避免 localStorage 存两份。 */
const PV_SID_KEY = "knowtune.site.pv.sid";
const PV_SUM_KEY = "knowtune.site.pv.summary";
const PV_SUM_SID_KEY = "knowtune.site.pv.summary.sid";

function pvLoadSid() {
  try { return localStorage.getItem(PV_SID_KEY) || null; } catch { return null; }
}
function pvSaveSid(sid) {
  try {
    if (sid) localStorage.setItem(PV_SID_KEY, sid);
    else localStorage.removeItem(PV_SID_KEY);
  } catch { /* 隐私模式：仍能用，只是刷新后回不到这一场 */ }
}
function pvLoadSum(sid) {
  try {
    if (!sid || localStorage.getItem(PV_SUM_SID_KEY) !== sid) return null;
    const s = JSON.parse(localStorage.getItem(PV_SUM_KEY) || "null");
    return s && typeof s === "object" ? s : null;
  } catch { return null; }
}
function pvSaveSum(sid, summary) {
  try {
    if (!sid || !summary) return;
    localStorage.setItem(PV_SUM_SID_KEY, sid);
    localStorage.setItem(PV_SUM_KEY, JSON.stringify(summary));
  } catch { /* 配额满：小结只在内存里，关掉重开需重新生成 */ }
}
function pvClearSum() {
  try {
    localStorage.removeItem(PV_SUM_KEY);
    localStorage.removeItem(PV_SUM_SID_KEY);
  } catch { /* 忽略 */ }
}

const LANG_NAME = { ug: "ئۇيغۇرچە", zh: "中文", en: "English" };

/* ------------------------------------------------------------ 会话存档

   只存在本机（localStorage），不碰后端。目的就两个：
   1. 侧栏要有东西列——空白侧栏比没有侧栏更难看；
   2. 刷新页面不该把刚问过的对话全丢掉。
   每条答案正文截到 12000 字：一份几十条记录的存档不该把 localStorage
   配额吃满，而 12000 字已经远超一屏能读的量。 */
const CHAT_KEY = "knowtune.site.chats";
/* 老键：全站一个"当前会话"。在只有一个板块的年代够用，两个板块并排之后就
   不够了——它不知道自己在哪一栏，切过去还是那一段对话。留着只为把老存档
   认回来（那时候的对话都是维医的）。 */
const SESSION_KEY = "knowtune.site.session";
/* 新键：每个板块各记各的当前会话，形如 {"med":"s-xxx","classic":"s-yyy"}。 */
const SESSION_BY_VIEW = "knowtune.site.sessions";
const MAX_CHATS = 30;
const MAX_ANSWER = 12000;

let chats = loadChats();
// 启动时由 bindSession(view) 赋值，切板块时重置为空会话：没有"全站当前会话"这回事了。
let sessionId = null;

function loadChats() {
  try {
    const raw = JSON.parse(localStorage.getItem(CHAT_KEY) || "[]");
    if (!Array.isArray(raw)) return [];
    // 空壳记录（问了没答完就关页面）不占位置
    return raw.filter((c) => c && c.id && Array.isArray(c.msgs) && c.msgs.length).slice(0, MAX_CHATS);
  } catch {
    return [];
  }
}

function saveChats() {
  try {
    const slim = chats.slice(0, MAX_CHATS).map((c) => ({
      // c: 这条对话属于哪一栏（med / classic）。老存档没有这个字段，
      // 读的时候按 med 处理——它们确实都是维医问答时代留下的。
      id: c.id, title: c.title, at: c.at, c: c.c || "med",
      // 会话级译文必须一起存：消息用 {...m} 全保留，曾经漏掉这两格，
      // 结果标题当场翻成维语、一刷新就退回中文。
      tu: c.tu || "", tzh: c.tzh || "",
      msgs: c.msgs.map((m) => ({ ...m, a: String(m.a || "").slice(0, MAX_ANSWER) })),
    }));
    localStorage.setItem(CHAT_KEY, JSON.stringify(slim));
  } catch {
    /* 配额满 / 隐私模式禁写：功能降级成"只有当前这一轮"，不该因此报错 */
  }
}

function currentChat() {
  return chats.find((c) => c.id === sessionId) || null;
}

function ensureChat(title) {
  const sec = view === "pv" ? "med" : view;
  let c = currentChat();
  // 当前会话属于别的板块就不要往里续写：那会把一句古籍提问记进维医那段
  // 对话里，两边都变脏。正常路径上 bindSession 已经保证了，这里是兜底。
  if (c && sectionOf(c) !== sec) {
    sessionId = freshId();
    saveSessId(sec, sessionId);
    c = null;
  }
  if (!c) {
    c = { id: sessionId, title: "", at: Date.now(), c: sec, msgs: [] };
    chats.unshift(c);
  }
  if (!c.title && title) c.title = title.replace(/\s+/g, " ").slice(0, 40);
  c.at = Date.now();
  saveChats();
  return c;
}

/* ------------------------------------------------------------ 会话切换 */

function freshId() {
  return "s-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
}

/* ------------------------------------------------------------ 每栏各自的当前会话

   以前只有一个 SESSION_KEY。两个板块并排之后这个设计就漏了：在维医里问完
   一段，点古籍问答，正文区原样还是那一段维医对话，而侧栏列的是古籍对话——
   图上看着像"切了但没变"。根因不是渲染没刷新，是"当前会话"根本没有栏目概念。

   现在按栏目存：{"med": "s-...", "classic": "s-..."}。切过去就绑到这一栏
   自己的那段对话；没有就开一段空的（首屏显示欢迎语、示例问题），绝不把
   另一栏的对话搬过来。 */

function sessMap() {
  try {
    const m = JSON.parse(localStorage.getItem(SESSION_BY_VIEW) || "{}");
    return m && typeof m === "object" ? m : {};
  } catch {
    return {};
  }
}

function saveSessId(sec, id) {
  const m = sessMap();
  if (id) m[sec] = id; else delete m[sec];
  try {
    localStorage.setItem(SESSION_BY_VIEW, JSON.stringify(m));
    // 老键只维护维医那一段：老版本没有栏目概念，读到古籍的 id 会把正文区
    // 领到一条不存在的对话上。留着它是给"回滚一版"用的，不是给现在用的。
    if (id && sec === "med") localStorage.setItem(SESSION_KEY, id);
  } catch {
    /* 隐私模式禁写：这一段仍能用，只是刷新后回到上一段已有对话 */
  }
}

function sectionOf(chat) {
  return (chat && chat.c) || "med";
}

/* 把当前会话切到 sec 这一栏。预问诊不占问答会话（它有自己的 pv.sid），
   所以进去时原样不动——看完病回来还接原来那段问诊记录。 */
function bindSession(sec) {
  if (sec === "pv") return;
  const map = sessMap();
  let id = map[sec];
  const inSection = (cid) => chats.some((c) => c.id === cid && sectionOf(c) === sec);
  if (!id || !inSection(id)) {
    // 这一栏最近用过的那段对话；都没有就开一段空的
    const mine = chats.filter((c) => sectionOf(c) === sec).sort((a, b) => b.at - a.at);
    id = mine.length ? mine[0].id : null;
  }
  if (!id && sec === "med") {
    // 老存档只有一个全局 id，那会儿还没有古籍栏——它确实属于维医
    const old = localStorage.getItem(SESSION_KEY);
    if (old && inSection(old)) id = old;
  }
  sessionId = id || freshId();
  saveSessId(sec, sessionId);
  history = [];
}

function newSession() {
  if (busy) stop();
  sessionId = freshId();
  saveSessId(view, sessionId);
  history = [];
  renderChat();
  renderSessions();
  focusInput();
  closeSide();
}

function openChat(id) {
  if (id === sessionId) { closeSide(); return; }
  if (busy) stop();
  sessionId = id;
  // 侧栏只列当前栏的对话，但保险起见按对话自己的归属写回，别写到别的栏里
  saveSessId(sectionOf(chats.find((c) => c.id === id)), id);
  history = [];
  renderChat();
  renderSessions();
  closeSide();
  // 维语界面下打开一份老会话：它可能压根没有维语版，正文会停在"翻译中"。
  // 这里立即补译一次（命中服务端缓存就是毫秒级），否则只能等 75 秒超时。
  if (uiLang === "ug") ensureLegacyTranslation();
}

/* 1.7.3：会话历史可以删。
   列表项从单个 <button> 变成「标题 + 删除」两件套：<button> 里再塞 <button> 是
   非法结构，浏览器会把内层踢出去，所以外面套一层 .sess-row 定位。
   删除要两步：历史只存在本机，删掉没有回收站，误点一下丢整段对话的代价太大。 */
const ICON_TRASH = `<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"`
  + ` fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">`
  + `<path d="M3 4.5h10M6.5 4.5V3.2h3v1.3M4.6 4.5l.6 8.2h5.6l.6-8.2"/></svg>`;

let delTimer = null;

function sessRow(c) {
  const on = c.id === sessionId ? " on" : "";
  const label = esc(titleText(c) || t.newChat);
  return `<div class="sess-row${on}" data-id="${esc(c.id)}">`
    + `<button type="button" class="sess" data-id="${esc(c.id)}" dir="auto">${label}</button>`
    + `<button type="button" class="sess-del" data-del="${esc(c.id)}" tabindex="-1"`
    + ` aria-label="${esc(t.del)}" title="${esc(t.del)}">${ICON_TRASH}</button></div>`;
}

function renderSessions() {
  const box = $("sideScroll");
  if (!info) return;
  // 预问诊没有可列的对话历史：它的会话在后端 SQLite 里，界面只知道当前这场。
  // 列「还没有对话」更糟——那不是"没有"，是"这里本来就不列"。
  if (view === "pv") {
    box.innerHTML = "";
    return;
  }
  // 列表只列**当前这一栏**的对话：维医问答里出现一条"《本草纲目》说……"的
  // 古籍对话，点进去会把人带到另一个检索范围里，而侧栏上看不出区别。
  const mine = chats.filter((c) => (c.c || "med") === view);
  if (!mine.length) {
    box.innerHTML = `<p class="side-empty">${esc(t.noChats)}</p>`;
    return;
  }
  // 按"多久以前"分组，而不是"是不是今天"：用户记得的是"上周问过"，
  // 不是"那天是不是今天"。三档和参考界面一致，多出的旧对话落进「更早」。
  const DAY = 86400000;
  const groups = [[t.week || t.today, []], [t.month || t.earlier, []], [t.older || t.earlier, []]];
  mine.forEach((c) => {
    const age = Date.now() - (c.at || 0);
    groups[age < 7 * DAY ? 0 : age < 30 * DAY ? 1 : 2][1].push(c);
  });
  box.innerHTML = groups.filter((g) => g[1].length).map(([name, list]) =>
    `<p class="side-group">${esc(name)}</p>` + list.map(sessRow).join("")).join("");
}

/* 第一次点：这一行进入待确认态；第二次点同一个按钮才真删。
   四秒不动就退回原样，免得"红色按钮一直挂着"，最后被随手点掉。 */
function armDelete(btn) {
  const row = btn.closest(".sess-row");
  if (!row) return;
  if (row.classList.contains("ask")) { deleteChat(btn.dataset.del); return; }
  document.querySelectorAll(".sess-row.ask").forEach(disarmDelete);
  row.classList.add("ask");
  btn.innerHTML = `<span>${esc(t.delConfirm)}</span>`;
  btn.title = t.delConfirm;
  delTimer = setTimeout(() => disarmDelete(row), 4000);
}

function disarmDelete(row) {
  if (delTimer) { clearTimeout(delTimer); delTimer = null; }
  if (!row || !row.isConnected) return;
  row.classList.remove("ask");
  const b = row.querySelector(".sess-del");
  if (!b) return;
  b.innerHTML = ICON_TRASH;
  b.title = t.del;
  b.setAttribute("aria-label", t.del);
}

/* 删掉一条。删的是当前正在看的那条时，落回一个干净的新对话——
   把用户丢在一条已经不存在的会话里，下一句都不知道写去哪儿。 */
function deleteChat(id) {
  const i = chats.findIndex((c) => c.id === id);
  if (i < 0) return;
  if (delTimer) { clearTimeout(delTimer); delTimer = null; }
  const wasCurrent = id === sessionId;
  // 删之前先记住归属：删完这条就不在数组里了，没处再问它属于哪一栏
  const sec = sectionOf(chats[i]);
  chats.splice(i, 1);
  saveChats();
  if (wasCurrent) {
    if (busy) stop();
    sessionId = freshId();
    saveSessId(sec, sessionId);
    history = [];
    renderChat();
  }
  renderSessions();
}


function renderChat() {
  const box = $("msgs");
  box.innerHTML = "";
  activeAnswer = null;
  const chat = currentChat();
  const msgs = (chat && chat.msgs) || [];
  history = [];
  msgs.forEach((m) => {
    const u = document.createElement("div");
    u.className = "msg user";
    u.dir = "auto";
    u.textContent = questionText(m);
    u._rec = m;                       // 补译回来靠它重画这一条
    box.appendChild(u);
    box.appendChild(botCard(m));
    // 发给模型的历史永远用提问原文：切语言只换屏幕上的字，不改检索语义。
    history.push({ role: "user", content: m.q },
                 { role: "assistant", content: m.a || "" });
  });
  const empty = !msgs.length;
  $("welcome").hidden = !empty;
  $("main").classList.toggle("empty", empty);
  $("chat").classList.toggle("empty", empty);
  follow = true;
  syncToBottom();
  if (empty) $("chat").scrollTop = 0;
  // 维语界面下打开一份老会话（升级前生成、没有译文）时才补译一次。
  // 新会话的译文在提问收尾就随 localized 落盘了，这里空转。
  if (uiLang === "ug") ensureLegacyTranslation();
}

/* 切语言 / 补译回来时重画用户气泡。正文由 repaintBots 管，气泡走这里：
   两条都是"同一句话换文本"，但 DOM 结构不同，硬塞一个循环里只会漏一处。 */
function repaintUsers() {
  document.querySelectorAll("#msgs .msg.user").forEach((u) => {
    const rec = u._rec;
    if (rec) u.textContent = questionText(rec);
  });
}

/* ------------------------------------------------------------ 启动 */

/* 界面语言：用户上次手动选的 > 浏览器语言 > 站点主语言。
   站点主语言配的是 ug（维医馆的设备大多给维族患者用），但中文电脑第一次
   打开就是满屏维吾尔语——连"哪里能点"都看不出来，这不是本地化，是把人
   挡在门外。中文浏览器第一次进来给中文，之后按用户自己选的那套记住。 */
const LANG_KEY = "knowtune.uiLang";

function pickLang(info) {
  const valid = [info.lang, info.alt && info.alt.lang].filter(Boolean);
  const saved = localStorage.getItem(LANG_KEY);
  if (saved && valid.includes(saved)) return saved;
  const nav = String(navigator.language || "").toLowerCase();
  const want = nav.startsWith("zh") ? "zh" : (nav.startsWith("en") ? "en" : "");
  return valid.includes(want) ? want : info.lang;
}

/* 服务刚起来那 40–50 秒在预热嵌入模型，这期间 /api/info 连不上。
   以前这里直接摊一个"服务未就绪"的双语错误页、然后停在那儿不动——用户看到
   的就是"根本用不了"。现在自己等着：先重试，再自动刷新，直到服务就绪。 */
async function fetchInfo(tries = 8, gap = 2500) {
  let last = null;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch("/api/info", { cache: "no-store" });
      if (r.ok) return await r.json();
      last = new Error("HTTP " + r.status);
    } catch (err) {
      last = err;
    }
    if (i < tries - 1) await new Promise((ok) => setTimeout(ok, gap));
  }
  throw last || new Error("unknown");
}

function bootFail(err) {
  const zh = String(navigator.language || "").toLowerCase().startsWith("zh");
  const n = Number(sessionStorage.getItem("knowtune.boot.tries") || "0") + 1;
  sessionStorage.setItem("knowtune.boot.tries", String(n));
  document.body.innerHTML = '<div class="fatal">'
    + (zh ? "<p>服务正在启动，请稍候…</p>"
          : "<p>مۇلازىمەت تەييارلىنىۋاتىدۇ، ساقلاپ تۇرۇڭ…</p>")
    + '<p class="sub">' + (zh ? "第 " + n + " 次重试" : "قايتا سىناش " + n)
    + " · " + esc(err && err.message ? err.message : err) + "</p></div>";
  if (n <= 10) setTimeout(() => location.replace(location.pathname), 4000);
}

/* 首屏等待遮罩。服务刚启动时 /api/info 要重试几轮，这期间不能让用户
   对着一张白屏——白屏和"坏了"在他眼里是同一件事。 */
function showBootMask() {
  const zh = String(navigator.language || "").toLowerCase().startsWith("zh");
  const el = document.createElement("div");
  el.className = "bootmask";
  el.textContent = zh ? "正在连接服务…" : "مۇلازىمەت بىلەن ئۇلىنىۋاتىدۇ…";
  document.body.appendChild(el);
  return el;
}

(async function boot() {
  const mask = showBootMask();
  try {
    info = await fetchInfo();
  } catch (err) {
    bootFail(err);
    return;
  }
  sessionStorage.removeItem("knowtune.boot.tries");
  uiLang = pickLang(info);
  altMode = uiLang !== info.lang;
  t = T[uiLang] || T.ug;
  // 页面骨架恒为 LTR：切换语言只换文本方向，不换任何元素的位置。
  document.documentElement.dir = "ltr";
  applyChrome();
  if (mask) mask.remove();

  // 切换按钮绑在容器上：内部按钮每次重画都会被换掉，绑在按钮上就得每次重绑。
  $("langSwitch").onclick = (e) => {
    const b = e.target.closest("[data-lang]");
    if (!b) return;
    setLangMode(b.dataset.lang === altLang());
  };

  $("samples").onclick = (e) => {
    const b = e.target.closest(".chip");
    if (!b) return;
    const txt = b.querySelector(".txt");
    $("q").value = (txt ? txt.textContent : b.textContent).trim();
    autosize();
    syncSend();
    send();
  };

  $("sideScroll").onclick = (e) => {
    const del = e.target.closest("[data-del]");
    if (del) {
      e.stopPropagation();
      armDelete(del);
      return;
    }
    const b = e.target.closest(".sess");
    if (!b) return;
    document.querySelectorAll(".sess-row.ask").forEach(disarmDelete);
    openChat(b.dataset.id);
  };

  $("nav").onclick = (e) => {
    const b = e.target.closest("[data-view]");
    if (!b) return;
    switchView(b.dataset.view);
  };

  // 结论卡已经随判断层一起删了：预问诊现在就一条对话流水，没有可点的按钮。

  $("btnSide").onclick = () => openSide(true);
  $("scrim").onclick = () => closeSide();

  // 上次停在的板块可能已经被站点关掉（或名字改了）：落到第一个开着的板块，
  // 否则首屏是一片空白，而用户并不知道是自己上次点过的那个入口没了。
  if (!navOn(view)) view = firstNavKey();
  document.body.dataset.view = view;
  // 首屏也要按栏目绑会话：否则刷新后落在古籍栏，正文还是维医那段。
  bindSession(view);
  // 首屏按上次所在的板块进入。直接调 switchView 会走一遍"切板块"的收尾动作
  // （关抽屉、重新聚焦），刷新页面时那些动作都不需要，所以这里分开走。
  renderNav();
  applyViewCopy();
  if (view === "pv") {
    $("welcome").hidden = true;
    $("main").classList.remove("empty");
    $("chat").classList.remove("empty");
    enterPv();
  } else if (!sessionId) {
    newSession();
  } else {
    renderSessions();
    renderChat();
  }
})();

/* 自动聚焦只在有鼠标的桌面端做：手机上 focus 会立刻弹出键盘，
   用户还没想好问什么，屏幕下半截就先被键盘吃掉。 */
function focusInput() {
  if (!matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  $("q").focus();
}

/* ------------------------------------------------------------ 侧栏（窄屏抽屉） */

function openSide(on) {
  $("side").classList.toggle("open", on);
  $("scrim").hidden = !on;
}

function closeSide() {
  openSide(false);
}

/* ------------------------------------------------------------ 输入 */

function autosize() {
  const el = $("q");
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 176) + "px";
}

function syncSend() {
  // 生成中按钮必须可点：它此刻是"停止"，不是"发送"。原来写成
  // disabled = busy || !有内容，结果一进入生成按钮就锁死，显示着"停止"
  // 却点不动，用户唯一的出路是等它自己跑完——白等几十秒。
  $("btnSend").disabled = busy ? false : !$("q").value.trim();
  $("btnSend").classList.toggle("stopping", busy);
  $("sendLabel").textContent = busy ? t.stop : t.send;
  $("btnSend").title = busy ? t.stop : t.send;
}

$("q").addEventListener("input", () => { autosize(); syncSend(); });
$("q").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
/* ------------------------------------------------------------ 首屏封面

   封面只回答"这一栏能干什么"，不重复已经摆在明面上的入口：
     med     体质自测 / 预问诊（都是临床侧，留在本栏）
     classic 不挂卡——左侧「浏览古籍」就是入口
     pv      有开场气泡，不挂卡
   以前三张卡写死在同一块欢迎区里：在古籍栏看到的是「预问诊」，点「古籍
   溯源」又被甩去另一个库——封面和栏目对不上，用户分不清自己在哪。拆开后
   只留真正需要说明的板块。 */

const FEAT_ICONS = {
  // 心形：体质自测
  quiz: `<svg viewBox="0 0 24 24"><path d="M12 20s-7-4.4-7-9.5A3.5 3.5 0 0 1 12 7a3.5 3.5 0 0 1 7 3.5C19 15.6 12 20 12 20Z"/></svg>`,
  // 对话：预问诊
  pv: `<svg viewBox="0 0 24 24"><path d="M4.5 6.5h15v9h-8l-4 3v-3h-3Z"/><path d="M8 10h8M8 12.8h5"/></svg>`,
};

/* 书目名带着导入时的文件尾巴（`本草纲目-古籍典藏-luckclub.pdf`）。目录与
   阅读器标题直接甩这串后缀等于没读书名，统一在这里削掉。 */
function bookTitle(s) {
  return String(s || "")
    .replace(/\.pdf$/i, "")
    .replace(/[-_ ]*古籍典藏[-_ ]*[\w-]*$/i, "")
    .trim();
}

function featCard(kind, icon, title, desc, attrs) {
  return `<button class="feat-card" type="button" data-feat="${kind}"${attrs || ""}>`
    + `<span class="feat-ico" aria-hidden="true">${icon}</span>`
    + `<span class="feat-body" dir="auto"><b>${esc(title || "")}</b>`
    + `<small>${esc(desc || "")}</small></span></button>`;
}

function renderFeat(force) {
  const box = $("feat");
  if (!box) return;
  // 板块和界面语言都没变就不重画：applyLang 与 applyViewCopy 都会调到这里。
  const stamp = view + "|" + uiLang;
  if (!force && box.dataset.stamp === stamp) return;
  box.dataset.stamp = stamp;

  // 只给维医栏挂卡。古籍栏的入口已经摆在左侧（浏览古籍），预问诊有开场气泡；
  // 封面再把同一个入口画一遍，只是多一层要点的地方。
  if (view !== "med") {
    box.hidden = true;
    box.innerHTML = "";
    box.classList.remove("is-duo");
    return;
  }
  box.hidden = false;
  // 两张卡不是三张：三栏网格会空出一格，看着像少了一张。
  box.classList.add("is-duo");
  box.innerHTML = featCard("quiz", FEAT_ICONS.quiz, t.featQuizT, t.featQuizD)
    + featCard("pv", FEAT_ICONS.pv, t.featPvT, t.featPvD);
}

$("feat").addEventListener("click", (e) => {
  const btn = e.target.closest(".feat-card");
  if (!btn) return;
  const kind = btn.dataset.feat;
  if (kind === "quiz") openQuiz();
  else if (kind === "pv") switchView("pv");
});

$("btnNewChat").onclick = () => (view === "pv" ? pvReset() : newSession());
$("btnSend").onclick = () => (busy ? stop() : send());

/* --------------------------------------------------------- 原文阅读器

   两处入口共用一块面板：
   1) 点引用条目 → 定位到被引用的那一段；
   2) 古籍板块左侧「浏览古籍」→ 接着上次读的地方，从整本正文读起。

   古籍按「整本连载」取：一次 30 段连续渲染，滚到底续下一窗。原来是
   「一段一取」（`/api/cite`），1120 段的库要点上千次「下一段」，一屏只有
   几行字——这不是阅读，这是校对。也不整本一次取回：整本 JSON 475~912 KB
   （OCR 文本里塞满空格），手机端光下载就要几秒，只为了读第 3 页。
   维医库的引用仍走单段模式：那儿只需要看被引用的那一句，外加前后邻段。 */

let readerCur = null;            // 定位中的那段（译文按钮、位置显示都看它）
let readerDocs = null;           // 古籍书目（懒加载一次）
let readerBook = null;           // { id, title, total, loadedTo, loading }
let readerMode = "";             // "book" | "single"
const readerTrCache = new Map(); // 片段 id → 译文
const RD_WIN = 30;               // 一窗多少段
const RD_POS_KEY = "kw.rd.pos";  // 每本书读到第几段

function readerShow(on) {
  const box = $("reader");
  if (!box) return;
  box.hidden = !on;
  document.body.classList.toggle("reader-open", on);
  if (!on) rdSavePos();
}

function rdPosMap() {
  try {
    const m = JSON.parse(localStorage.getItem(RD_POS_KEY) || "{}");
    return m && typeof m === "object" ? m : {};
  } catch (err) {
    return {};                  // 隐私模式下 localStorage 会直接抛
  }
}

function rdSavedPos(docId) {
  return Number(rdPosMap()[String(docId)] || 0) || 0;
}

function rdSavePos() {
  if (readerMode !== "book" || !readerBook || !readerCur) return;
  try {
    const m = rdPosMap();
    m[String(readerBook.id)] = Number(readerCur.seq) || 0;
    const keys = Object.keys(m);
    // 只留最近 12 本，别让这个键无限长下去
    while (keys.length > 12) delete m[keys.shift()];
    localStorage.setItem(RD_POS_KEY, JSON.stringify(m));
  } catch (err) { /* 写不进去就算了，位置记忆不是主功能 */ }
}

async function loadReaderDocs() {
  if (readerDocs) return readerDocs;
  try {
    const r = await fetch("/api/classic/docs", { cache: "no-store" });
    if (!r.ok) return null;
    readerDocs = await r.json();
  } catch (err) {
    console.warn("[reader] docs", err);
    return null;
  }
  const sel = $("readerDoc");
  if (sel) {
    sel.innerHTML = (readerDocs || [])
      .map((d) => `<option value="${esc(d.id)}">${esc(bookTitle(d.title))}</option>`)
      .join("");
  }
  return readerDocs;
}

/* 一窗：/api/classic/doc/<id>?start=<seq>&count=30。start 是 seq，不是下标。 */
async function rdWindow(docId, start) {
  const r = await fetch(
    `/api/classic/doc/${docId}?start=${Math.max(0, Number(start) || 0)}&count=${RD_WIN}`,
    { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

/* 段内换行怎么处理：这批古籍是从排印本 OCR 来的，chunk 里的 \n 有两种——
   PDF 按行宽截断的"版式换行"，和真正的标题行（`第 1 章`、`目录`、书名）。
   一律保留，读起来是"一短行一段"的诗集排版；一律合并，标题又会被揉进正文
   变成"《伤寒杂病论》中医·共 30 章节…"这一坨。
   所以按行长短分：去空格后不到 20 字的当版式行，各占一行；够长的当正文，
   相邻的接回去。凑不出完美的分法，但比两个极端都强。 */
function rdFlow(text) {
  const out = [];
  String(text || "").replace(/\r/g, "").split("\n").forEach((line) => {
    const s = line.trim();
    if (!s) return;
    // 「》- 古籍典藏」这种行是上一段被切断后掉下来的右书名号残尾，留着只会
    // 让人以为书还没开始。行首是收尾符号且内容很短的，直接丢掉。
    if (/^[》」』】）)]/.test(s) && s.replace(/\s+/g, "").length < 12) return;
    const short = s.replace(/\s+/g, "").length < 20;
    const prev = out.length ? out[out.length - 1] : "";
    const prevLong = prev && prev.replace(/\s+/g, "").length >= 20;
    if (!short && prevLong) out[out.length - 1] = prev + s;
    else out.push(s);
  });
  return out;
}

/* 一段正文的排版结果：短行单独成行并加重，长行接回上一行，行间用 <br>。
   切回原文时必须走这里重建，而不能 textContent = 原始文本 —— 原始文本里的
   \n 配上 .rd-p 已经不再是 pre-wrap，塞回去就成了一坨没有版式的字。 */
function rdBodyHtml(text) {
  return rdFlow(text).map((s) => {
    const plain = s.replace(/\s+/g, "");
    const head = plain.length < 24 && !/[。，；！？、）)」』】]/.test(plain);
    return head ? `<b class="rd-k">${esc(s)}</b>` : esc(s);
  }).join("<br>");
}

function rdChunkHtml(c) {
  return `<section class="rd-c" data-seq="${c.seq}" data-cid="${c.id}">`
    + `<p class="rd-p">${rdBodyHtml(c.text)}</p></section>`;
}

/* 正文末尾那块「继续往下读」：把剩余段数写出来，用户才知道值不值得往下翻。
   直接由 rdRenderWindow 重画末尾，比留一个常驻按钮再切换显隐省事。 */
function rdTailHtml() {
  if (readerMode !== "book" || !readerBook) return "";
  const left = readerBook.total - (readerBook.loadedTo + 1);
  if (left <= 0) {
    return `<p class="rd-end">${esc(t.readerEnd || "")}</p>`;
  }
  const label = t.readerMore ? t.readerMore(left) : `继续往下读（还有 ${left} 段）`;
  return `<div class="rd-tail"><button class="reader-btn rd-more" type="button"`
    + ` data-rd-more="1">${esc(label)}</button></div>`;
}

function rdPaint(chunks) {
  $("readerBody").innerHTML = chunks.map(rdChunkHtml).join("") + rdTailHtml();
}

/* 切语言时阅读器可能正开着：位置文案、翻段按钮、续读按钮都是按当时的语言
   拼成的字符串，不会自己变。正文不动——古汉语不跟着界面翻译。 */
function rdRelabel() {
  const box = $("reader");
  if (!box || box.hidden) return;
  $("readerPrev").textContent = t.readerPrev;
  $("readerNext").textContent = t.readerNext;
  // 按钮文案跟着"当前这段看的是原文还是译文"走，不能一律写回「译文」：
  // 正看着译文时写「译文」，用户点一下等于又译一遍。
  const curP = readerCur
    ? $(`#readerBody .rd-c[data-seq="${readerCur.seq}"] .rd-p`) : null;
  readerTrState(curP && curP.dataset.tr === "1" ? "on" : "idle");
  if (readerCur) $("readerPos").textContent = rdPosText(readerCur.seq);
  const tail = $("readerBody").querySelector(".rd-tail, .rd-end");
  if (tail) tail.outerHTML = rdTailHtml();
}

function rdSetBar(seq) {
  const bar = $("readerBar");
  const fill = $("readerBarFill");
  if (!bar || !fill) return;
  const on = readerMode === "book" && readerBook && readerBook.total > 0;
  bar.hidden = !on;
  if (!on) return;
  const pct = Math.min(100, ((Number(seq) + 1) / readerBook.total) * 100);
  fill.style.width = pct.toFixed(2) + "%";
}

function rdPosText(seq) {
  const n = Number(seq) + 1;
  if (readerMode === "book" && readerBook) {
    return t.readerAt ? t.readerAt(n, readerBook.total) : `${n} / ${readerBook.total}`;
  }
  return String(n);
}

/* 跳到某一段：按 seq 找第一个不小于它的节点。引用命中的那一段要闪一下，
   否则用户看到的是"面板打开了、正文却像从中间某句开始"。 */
function rdGoto(seq, hitCid) {
  const box = $("readerBody");
  const nodes = [...box.querySelectorAll(".rd-c")];
  if (!nodes.length) return;
  const target = hitCid
    ? nodes.find((n) => Number(n.dataset.cid) === Number(hitCid))
    : null;
  const node = target
    || nodes.find((n) => Number(n.dataset.seq) >= Number(seq))
    || nodes[nodes.length - 1];
  box.scrollTop = Math.max(0, node.offsetTop - 10);
  if (target) {
    target.classList.add("rd-hit");
    setTimeout(() => target.classList.remove("rd-hit"), 1800);
  }
  rdSyncNow();
}

let rdRaf = 0;

function rdSync() {
  if (rdRaf) return;
  rdRaf = requestAnimationFrame(rdSyncNow);
}

function rdSyncNow() {
  rdRaf = 0;
  if (readerMode !== "book") return;
  const box = $("readerBody");
  const nodes = box.querySelectorAll(".rd-c");
  if (!nodes.length) return;
  let cur = nodes[0];
  for (let i = 0; i < nodes.length; i += 1) {
    if (nodes[i].offsetTop - box.scrollTop <= 28) cur = nodes[i];
    else break;
  }
  const seq = Number(cur.dataset.seq);
  if (readerCur && readerCur.seq === seq) return;
  const p = cur.querySelector(".rd-p");
  readerCur = {
    id: Number(cur.dataset.cid), seq,
    // 这一段正显示译文时 textContent 是译文，原文在 dataset.orig 里。
    text: p ? (p.dataset.orig || p.textContent) : "",
  };
  // 滚到别的段，译文按钮要跟着这一段的实际状态走，否则上一段的「原文」
  // 会留在按钮上，点一下把这一段当"退回原文"处理。
  readerTrState(p && p.dataset.tr === "1" ? "on" : "idle");
  $("readerPos").textContent = rdPosText(seq);
  rdSetBar(seq);
  rdSavePos();
}

async function openBook(docId, seq, hitCid) {
  readerMode = "book";
  // 清掉上一本书的定位：rdSyncNow 靠"seq 变了"才写位置文案，不清就会
  // 沿用旧值——切到维语重开时，位置那行还是中文。
  readerCur = null;
  readerShow(true);
  $("readerBody").innerHTML = `<p class="rd-load">${esc(t.readerLoading || "…")}</p>`;
  $("readerTr").hidden = uiLang !== "ug";
  readerTrState("idle");
  $("readerPrev").textContent = t.readerPrev;
  $("readerNext").textContent = t.readerNext;
  $("readerPrev").disabled = false;
  $("readerNext").disabled = false;
  // 方向按正文内容定，不按界面语言：维语界面下读中文古籍，套 rtl 会把
  // 句号、问号甩到行首（"? 问：治法如何"），中文也整段右对齐。auto 让
  // 浏览器看首字符——中文段走 LTR，维语译文段自动 RTL。
  $("readerBody").dir = "auto";
  const docs = await loadReaderDocs();
  if (docs && docs.length) {
    $("readerDoc").hidden = false;
    $("readerDoc").value = String(docId);
  } else {
    $("readerDoc").hidden = true;
  }
  // 前面留 6 段上下文：只给命中的那一句，等于把书撕成一页；上次读到第
  // 200 段也一样，重开时不能只剩一段孤零零的字。
  const start = Math.max(0, (Number(seq) || 0) - 6);
  try {
    const d = await rdWindow(docId, start);
    readerBook = {
      id: d.id, title: d.title, total: Number(d.total) || 0,
      loadedTo: d.chunks.length ? Number(d.chunks[d.chunks.length - 1].seq) : start,
      loading: false,
    };
    $("readerTitle").textContent = bookTitle(d.title);
    $("readerSub").textContent = t.readerSub
      ? t.readerSub(readerBook.total) : `${readerBook.total} 段`;
    rdPaint(d.chunks);
    const seek = Number.isFinite(Number(seq)) && Number(seq) > 0 ? Number(seq) : start;
    rdGoto(seek, hitCid);
  } catch (err) {
    $("readerBody").innerHTML = `<p class="rd-load">${esc(t.netErr || "…")}</p>`;
    console.warn("[reader] book", err);
  }
}

async function rdMore() {
  if (readerMode !== "book" || !readerBook || readerBook.loading) return;
  const from = readerBook.loadedTo + 1;
  if (from >= readerBook.total) return;
  readerBook.loading = true;
  const btn = $("readerBody").querySelector("[data-rd-more]");
  if (btn) btn.disabled = true;
  try {
    const d = await rdWindow(readerBook.id, from);
    if (!d.chunks || !d.chunks.length) {
      readerBook.loadedTo = readerBook.total - 1;
    } else {
      const tail = $("readerBody").querySelector(".rd-tail, .rd-end");
      const html = d.chunks.map(rdChunkHtml).join("");
      if (tail) tail.insertAdjacentHTML("beforebegin", html);
      else $("readerBody").insertAdjacentHTML("beforeend", html);
      readerBook.loadedTo = Number(d.chunks[d.chunks.length - 1].seq);
      if (tail) tail.outerHTML = rdTailHtml();
      // 续完把视野移到新内容开头：否则用户还停在旧窗口末尾，得自己往下滚，
      // 会以为"点了没反应"。
      rdGoto(Number(d.chunks[0].seq));
    }
  } catch (err) {
    console.warn("[reader] more", err);
    if (btn) btn.disabled = false;
  } finally {
    readerBook.loading = false;
  }
}

/* 单段模式：维医库的引用走这里，行为和原来一致（前后邻段 id 由 /api/cite 给）。 */
function openSingle(d) {
  readerMode = "single";
  readerBook = null;
  readerCur = d;
  readerShow(true);
  const body = $("readerBody");
  body.dataset.tr = "0";
  $("readerBar").hidden = true;
  $("readerTitle").textContent = bookTitle(d.title);
  $("readerSub").textContent = [d.heading_path,
    d.page_no ? t.readerPage(d.page_no) : ""].filter(Boolean).join(" · ");
  body.textContent = d.text || "";
  body.dir = "auto";            // 同上：中文原文不跟着维语界面走 RTL
  // 上一段留下的译文标记必须清掉：body 是同一个节点，不清的话点「译文」
  // 会走"退回原文"分支，把上一段的原文盖到这一段上。
  delete body.dataset.tr;
  delete body.dataset.orig;
  body.removeAttribute("lang");   // 上一段是译文的话，别把维语字号带给这一段中文
  $("readerTr").hidden = uiLang !== "ug";
  readerTrState("idle");
  $("readerPrev").textContent = t.readerPrev;
  $("readerNext").textContent = t.readerNext;
  $("readerPrev").disabled = !d.prev;
  $("readerNext").disabled = !d.next;
  $("readerPos").textContent = String(d.seq + 1);
  $("readerDoc").hidden = true;
}

/* 点引用进来：先问这一句属于哪本书。属于古籍库就走整本连载（带上下文），
   否则按单段展示——维医库的引用没必要把整篇指南拉下来。 */
async function openReader(chunkId) {
  if (!chunkId) return;
  try {
    const r = await fetch(`/api/cite/${chunkId}`, { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    const docs = await loadReaderDocs();
    if (docs && docs.some((x) => Number(x.id) === Number(d.doc_id))) {
      return openBook(d.doc_id, d.seq, d.id);
    }
    return openSingle(d);
  } catch (err) {
    readerShow(true);
    $("readerBody").textContent = t.netErr || "…";
    console.warn("[reader]", err);
  }
}

async function openClassicBrowser() {
  const docs = await loadReaderDocs();
  const first = (docs || []).find((d) => d.first_chunk);
  if (!first) return;
  // 接着上次读：读《本草纲目》读到第 120 段，关掉回来还在第 120 段。
  openBook(first.id, rdSavedPos(first.id) || 0);
}

function rdStep(dir) {
  if (!readerCur) return;
  const cur = Number(readerCur.seq) || 0;
  if (dir > 0) {
    if (!readerBook || cur + 1 >= readerBook.total) return;
    const has = $(`#readerBody .rd-c[data-seq="${cur + 1}"]`);
    if (has) rdGoto(cur + 1);
    else rdMore().then(() => rdGoto(cur + 1));
  } else {
    if (cur <= 0) return;
    const has = $(`#readerBody .rd-c[data-seq="${cur - 1}"]`);
    if (has) rdGoto(cur - 1);
    else openBook(readerBook.id, Math.max(0, cur - RD_WIN), cur - 1);
  }
}

/* 译文按钮的任何一次点击都要当场给出反应。

   译文不是本地渲染，要经小牛中转（QPS 5，冷文本 2~5 秒）。以前这里只是
   disabled + opacity .4，按钮还是写着「译文」——在用户眼里就是"点了没反应"，
   于是再点三次。失败更糟：`if (!tr) return` 直接吞掉，按钮恢复原样，
   用户根本不知道是真的失败了还是自己没点到。

   所以按钮自己报三态：译文 → 翻译中…（转圈、锁定）→ 原文 / 翻译失败，重试。
   失败态仍可点，点一下就是重试。 */
function readerTrState(mode) {            // "idle" | "busy" | "fail" | "on"
  const b = $("readerTr");
  if (!b) return;
  b.classList.toggle("is-busy", mode === "busy");
  b.classList.toggle("is-fail", mode === "fail");
  b.disabled = mode === "busy";
  b.textContent = mode === "busy" ? t.trBusy
    : mode === "fail" ? t.trFail
      : mode === "on" ? t.readerOrig
        : t.readerTr;
}

async function readerAskTr(text) {
  const r = await fetch("/api/answer/localize", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ texts: [text] }),
  });
  if (!r.ok) throw new Error("HTTP " + r.status);
  const d = await r.json();
  return (d.translations || [""])[0] || "";
}

async function readerToggleTr() {
  if (!readerCur) return;
  const book = readerMode === "book";
  // 整窗翻译没有意义（一次 30 段），书模式只译正在看的那一段。
  const el = book
    ? $(`#readerBody .rd-c[data-seq="${readerCur.seq}"] .rd-p`)
    : $("readerBody");
  if (!el) return;

  if (el.dataset.tr === "1") {          // 正在看译文 → 退回原文
    // 书模式的原文是行级重排后的 <br> 结构，不能拿 raw text 塞回去。
    const orig = el.dataset.orig || readerCur.text || "";
    if (book) el.innerHTML = rdBodyHtml(orig);
    else el.textContent = orig;
    el.dataset.tr = "0";
    delete el.dataset.orig;
    el.removeAttribute("lang");     // 退回原文：字号跟着回落，别用维语基准读中文
    readerTrState("idle");
    return;
  }

  let tr = readerTrCache.get(readerCur.id);
  if (!tr) {
    readerTrState("busy");
    try {
      tr = await readerAskTr(readerCur.text || "");
      if (tr) readerTrCache.set(readerCur.id, tr);
    } catch (err) {
      console.warn("[reader] translate", err);
    }
    if (!tr) { readerTrState("fail"); return; }
  }
  // 原文先备份：切到译文后 textContent 已经是译文，滚动同步会拿它当
  // readerCur.text，再点一次「原文」就把译文原样塞回去了。
  if (!el.dataset.orig) el.dataset.orig = readerCur.text || "";
  if (book) el.innerHTML = esc(tr).replace(/\r?\n/g, "<br>");
  else el.textContent = tr;
  el.dataset.tr = "1";
  // 译文段落自带语言标记：中文古籍 14.5px 的基准拿来排维吾尔文，字面只有
  // 一半高；CSS 按 .rd-p[lang=ug] 放大到 18px，中文那半边不受影响。
  el.lang = "ug";
  readerTrState("on");
}

if ($("readerClose")) {
  $("readerClose").onclick = () => readerShow(false);
  $("reader").addEventListener("click", (ev) => {
    if (ev.target.dataset && ev.target.dataset.readerClose !== undefined) {
      readerShow(false);
    }
  });
  $("readerPrev").onclick = () => (readerMode === "book"
    ? rdStep(-1)
    : (readerCur && readerCur.prev && openReader(readerCur.prev)));
  $("readerNext").onclick = () => (readerMode === "book"
    ? rdStep(1)
    : (readerCur && readerCur.next && openReader(readerCur.next)));
  $("readerTr").onclick = readerToggleTr;
  // 「继续往下读」在正文流里，事件挂容器上：重画窗口时按钮会被换掉。
  $("readerBody").addEventListener("click", (ev) => {
    if (ev.target.closest("[data-rd-more]")) rdMore();
  });
  $("readerBody").addEventListener("scroll", rdSync, { passive: true });
  $("readerDoc").onchange = () => {
    const d = (readerDocs || []).find((x) => String(x.id) === $("readerDoc").value);
    if (!d) return;
    openBook(d.id, rdSavedPos(d.id) || 0);
  };
  $("btnBrowse").onclick = () => openClassicBrowser();
  document.addEventListener("keydown", (ev) => {
    if ($("reader").hidden) return;
    if (ev.key === "Escape") { readerShow(false); return; }
    if (readerMode !== "book") return;
    // 焦点在输入框/下拉里时不抢方向键——那是光标移动。
    const tag = (ev.target && ev.target.tagName) || "";
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    if (ev.key === "ArrowRight" || ev.key === "PageDown") { ev.preventDefault(); rdStep(1); }
    if (ev.key === "ArrowLeft" || ev.key === "PageUp") { ev.preventDefault(); rdStep(-1); }
  });
}

/* --------------------------------------------------------- 维语输入

   为什么要有这个：中文 Windows 上**没有**维吾尔语键盘（阿拉伯字母要另装
   语言包，装完还得记一套跟英文完全不同的键位），手机端用户可能连阿拉伯
   字母怎么打都不知道。结果就是这个系统的实际使用者——维族患者——打开页面
   只能点示例。所以给两条不用装任何东西的路：

   1) 拉丁转写（ULY）。会打拼音就会用：uyghurche → ئۇيغۇرچە。
      ULY 是维吾尔语的官方拉丁转写，规则近似"一个字母一个音"，
      这里按最长匹配做音译，词首元音自动补 ئ（hamza 座）。
   2) 字母表。8×4 一格一个字母，点一下插到光标处。触屏和"完全不想学拉丁
      转写"的人用这条。

   两条路都只往输入框里写字符，不碰请求链路：写完照常回车发送。 */

/* ULY → 阿拉伯字母。双字母先匹配（ng 是一个字母 ڭ，不是 ن+گ）。 */
const ULY_MAP = {
  ch: "چ", sh: "ش", gh: "غ", zh: "ژ", ng: "ڭ", kh: "خ",
  a: "ا", e: "ە", i: "ى", o: "و", u: "ۇ", ö: "ۆ", ü: "ۈ", é: "ې", ë: "ې",
  b: "ب", p: "پ", t: "ت", j: "ج", x: "خ", d: "د", r: "ر", z: "ز",
  s: "س", f: "ف", q: "ق", k: "ك", g: "گ", l: "ل", m: "م", n: "ن",
  h: "ھ", w: "ۋ", y: "ي", "'": "ئ",
};
const ULY_VOWELS = new Set(["ا", "ە", "ى", "و", "ۇ", "ۆ", "ۈ", "ې"]);
const isWordChar = (c) => /[\p{L}\p{N}']/u.test(c);

function ulyToUg(src) {
  const s = String(src || "").toLowerCase();
  let out = "";
  let atWord = true;          // 光标是否在词首（决定要不要补 hamza 座）
  for (let i = 0; i < s.length;) {
    const pair = s.slice(i, i + 2);
    const hit = ULY_MAP[pair];
    const ch = hit || ULY_MAP[s[i]];
    if (!ch) {
      out += s[i];            // 空格、标点、数字原样带过去
      atWord = !isWordChar(s[i]);
      i += 1;
      continue;
    }
    i += hit ? 2 : 1;
    // 词首元音必须站在 ئ 上：ana → ئانا。写成 انا 是拼错的词。
    if (atWord && ULY_VOWELS.has(ch)) out += "ئ";
    out += ch;
    atWord = false;
  }
  return out;
}

const KB_KEYS = [
  "ا", "ە", "ب", "پ", "ت", "ج", "چ", "خ",
  "د", "ر", "ز", "ژ", "س", "ش", "غ", "ف",
  "ق", "ك", "گ", "ڭ", "ل", "م", "ن", "ھ",
  "و", "ۇ", "ۆ", "ۈ", "ۋ", "ې", "ى", "ي",
];

/* 插到光标处（不是拼到末尾）：用户可能回头改中间某个词。 */
function insertAtCaret(text) {
  const el = $("q");
  const start = el.selectionStart == null ? el.value.length : el.selectionStart;
  const end = el.selectionEnd == null ? start : el.selectionEnd;
  el.value = el.value.slice(0, start) + text + el.value.slice(end);
  const pos = start + text.length;
  el.focus();
  try { el.setSelectionRange(pos, pos); } catch (e) { /* 老浏览器不支持就算了 */ }
  autosize();
  syncSend();
}

function kbRender() {
  $("kbTitle").textContent = t.kbTitle || "";
  $("kbTip").textContent = t.kbTip || "";
  $("kbBtnLabel").textContent = t.kbBtn || "";
  $("btnKb").title = t.kbTitle || "";
  $("kbLat").placeholder = t.kbLatPh || "";
  $("kbIns").textContent = t.kbInsert || "";
  $("kbSpace").textContent = t.kbSpace || "";
  const keys = $("kbKeys");
  keys.innerHTML = KB_KEYS.map((ch) =>
    `<button class="kb-key" type="button">${esc(ch)}</button>`).join("");
  keys.querySelectorAll(".kb-key").forEach((btn) => {
    btn.onclick = () => insertAtCaret(btn.textContent);
  });
}

function kbPreview() {
  const ug = ulyToUg($("kbLat").value.trim());
  $("kbPrev").textContent = ug;
  $("kbIns").disabled = !ug;
  return ug;
}

function kbCommit() {
  const ug = kbPreview();
  if (!ug) return;
  insertAtCaret(ug);
  $("kbLat").value = "";
  kbPreview();
  $("kbLat").focus();
}

function kbOpen(on) {
  const open = on == null ? $("kb").hidden : Boolean(on);
  $("kb").hidden = !open;
  $("btnKb").classList.toggle("on", open);
  $("btnKb").setAttribute("aria-expanded", open ? "true" : "false");
  if (open) {
    // 界面是维语时，用户多半真的要打字，直接把光标放进拉丁输入框；
    // 中文界面下打开这个面板通常是"帮别人输"，同样给焦点更省事。
    kbPreview();
    $("kbLat").focus();
  }
}

$("btnKb").onclick = () => kbOpen();
$("kbClose").onclick = () => kbOpen(false);
$("kbIns").onclick = kbCommit;
$("kbLat").addEventListener("input", kbPreview);
$("kbLat").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); kbCommit(); }
});
$("kbDel").onclick = () => {
  const el = $("q");
  const start = el.selectionStart == null ? el.value.length : el.selectionStart;
  const end = el.selectionEnd == null ? start : el.selectionEnd;
  if (start === end) {
    if (start === 0) return;
    el.value = el.value.slice(0, start - 1) + el.value.slice(start);
    el.focus();
    try { el.setSelectionRange(start - 1, start - 1); } catch (e) { /* 同上 */ }
  } else {
    el.value = el.value.slice(0, start) + el.value.slice(end);
    el.focus();
    try { el.setSelectionRange(start, start); } catch (e) { /* 同上 */ }
  }
  autosize();
  syncSend();
};
/* 空格键（面板底部那颗）：data-ins 里就一个空格，交给同一条插入逻辑 */
$("kb").querySelectorAll("[data-ins]").forEach((btn) => {
  if (btn.id === "kbDel") return;
  btn.addEventListener("click", () => insertAtCaret(btn.dataset.ins));
});


/* Esc：先生成中则停止；否则收起侧栏抽屉 */
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (busy) { e.preventDefault(); stop(); return; }
  // 维语输入面板开着时，Esc 先收面板——它盖在输入框上方，是最上面那层。
  if (!$("kb").hidden) { kbOpen(false); return; }
  closeSide();
});

function stop() {
  if (ctrl) ctrl.abort();
  busy = false;
  ctrl = null;
  if (activeAnswer) activeAnswer.classList.remove("streaming");
  activeAnswer = null;
  $("status").hidden = true;
  syncSend();
}

/* ------------------------------------------------------------ 渲染 */

function bubble(role) {
  const el = document.createElement("div");
  el.className = "msg " + role;
  // dir=auto：用户问维语就是 RTL、问中文就是 LTR，答案同理——
  // 比写死一个方向在双语场景下都正确。注意它只加在**文本块**上，
  // 不加在容器上：容器带 dir 会让 flex 子元素整体换边。
  el.dir = "auto";
  $("msgs").appendChild(el);
  scrollToBottom();
  return el;
}

/* 行向内：先整体转义（任何模型输出都不可能注入标签），再认三种记号。
   [1] 变成可点的小牌，并用 bdi 语义（display:inline-flex + isolate）隔离方向。

   1.7.13：连着的三条以上【连续】编号（[1][2][3][4][5]）合成一枚区间牌「1–5」。
   一句话结尾挂五枚小方块，读者第一眼看到的是"五个按钮"而不是"这段有五条依据"；
   合成一枚之后既安静又能点——点它高亮这五条对应的全部来源行（见 data-ns）。
   编号不连续（[1][3][7]）时不合：那说明依据分散，硬写成一个区间是撒谎。 */
const CITE_RUN = /(?:\[\d{1,3}\][ \t]*){3,}/g;

function citeChip(ns) {
  const label = `${ns[0]}–${ns[ns.length - 1]}`;
  return `<button type="button" class="cite range" data-n="${ns[0]}" `
    + `data-ns="${ns.join(",")}" title="${esc(t.sources)} ${label}">${label}</button>`;
}

function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(CITE_RUN, (run) => {
      const ns = [...run.matchAll(/\[(\d+)\]/g)].map((m) => parseInt(m[1], 10));
      for (let i = 1; i < ns.length; i++) {
        if (ns[i] !== ns[i - 1] + 1) return run;   // 不连续：交回下面逐枚渲染
      }
      return citeChip(ns);
    })
    .replace(/\[(\d+)\]/g, (m, n) =>
      `<button type="button" class="cite" data-n="${n}" title="${esc(t.sources)} ${n}">${n}</button>`);
}

/* 1.7.2：引用牌不能单独被挤到下一行行首。
   中文正文里汉字之间处处可断行，而牌是原子 inline 盒——行尾差几像素放不下时，
   浏览器会把它整个人推到下一行，于是出现"①。"独占一行行首，读者会当成新的
   序号，整句话读断了。先试过在牌前塞 word joiner(U+2060)，实测 Blink 在 CJK
   之间照断不误（420–736px 扫 14 个宽度，掉行次数 14 → 14，毫无变化）。
   真正管用的是把"它注释的那段文字 + 牌"包进 white-space:nowrap 的 span。

   切点得挑，不能一刀切最后一个字符：
   - 中文没有词边界，汉字之间也不连写 → 取最后 1 个汉字（连同其后的空格）。
   - 维吾尔语/英文有空格分词，且阿拉伯字母**跨文本节点不连写**，切在词中间会把
     "ئوخشايدۇ" 劈成孤立字形 → 只能在空格处切，整词跟着牌一起下移。
   在 DOM 上做而不是拼字符串，是为了不把 &amp; 这类转义实体从中间切开。 */
const CJK_TAIL = /[\u3000-\u303f\u3400-\u9fff\uff01-\uff60\u2018\u2019\u201c\u201d\u2026\u2014]/;

function bindCites(root) {
  root.querySelectorAll(".cite").forEach((c) => {
    const prev = c.previousSibling;
    // 连着的两枚牌（"[2][4]"）里，第二枚的前兄弟是刚包好的 .nb（或第一枚牌），
    // 并进同一个不可断片段——否则它自己还是孤立原子，照样能被挤到行首。
    if (prev && prev.nodeType === 1) {
      const holder = prev.classList && prev.classList.contains("cite") ? prev.parentNode : prev;
      if (holder && holder.classList && holder.classList.contains("nb")) {
        holder.appendChild(c);
        return;
      }
    }
    if (!prev || prev.nodeType !== 3 || !prev.textContent) return;
    const txt = prev.textContent;
    // 尾部空白先剥掉：牌前面常有个空格（"word [1]"），它不该被算进那个词
    let end = txt.length;
    while (end > 0 && /\s/.test(txt[end - 1])) end--;
    if (end === 0) return;                       // 前面全是空白，没什么可绑定
    const body = txt.slice(0, end);
    const ch = Array.from(body).pop();
    let cut;
    if (CJK_TAIL.test(ch)) {
      // 中文：标点也得算进来。答案是"…四种赫里提”[1]"，只绑一个右引号的话，
      // 行首会变成 "”①"，同样难看。所以从尾部跨过标点，再带上一个字。
      let k = body.length;
      while (k > 0 && !/[\u3400-\u9fff]/.test(body[k - 1])) k--;
      if (k > 0) {
        const last = Array.from(body.slice(0, k)).pop();
        k -= last.length;
      }
      if (body.length - k > 12) k = body.length - ch.length;  // 一长串标点就退回只取 1 字
      cut = k;
    } else if (end < txt.length) {
      const word = body.split(/\s+/).pop();      // 空格分词：取最后一个词
      if (!word || word.length > 24) return;     // 超长串整段 nowrap 会撑破行
      cut = body.length - word.length;
    } else {
      return;                                    // 紧贴西文又没有空格：不切，宁可不绑
    }
    const tail = prev.splitText(cut);
    const wrap = document.createElement("span");
    wrap.className = "nb";
    tail.parentNode.insertBefore(wrap, tail);
    wrap.appendChild(tail);
    wrap.appendChild(c);
  });
}

/* 「具体操作步骤如下：将当归、生姜……」——模型习惯把引导句和它带的内容挤在一段里，
   于是整段读起来像一口气说不完的长句，读者找不到"这一段在讲哪一步"。
   这里把引导句切成独立的一行并加粗（CSS：.md .lead），内容另起一段。

   只在两种位置切：段首，或前一句已经收尾（。！？；）。句末和引导句之间常夹着
   上一句的引用牌（「……的情况。[4] 具体操作步骤如下：」），所以两句之间允许跨过
   若干 [n]。
   下面这些情形一律不切——切了反而更乱：
     - 引导句太长（>26 字）或中途带逗号顿号：那本来就是个句子，不是标题；
     - 冒号后面没内容（模型还在出字 / 就是句末）；
     - 「问：」「答：」这类一字引导：它们属于对话录，独立成行会像换了个说话人。 */
const LEAD_SPLIT = /(^|[。！？；!?;]|\.(?!\d))(?:[ \t]*\[\d+\])*[ \t]*([^。！？；，、,;!?【】（）()]{3,48})[：:](?=[ \t]*[^\s])/g;

/* 整行就是一句引导（「注意事项：」下面直接接列表）。这种行没有"后面的内容"，
   靠不了 LEAD_SPLIT（它要求冒号后还有字），单独认一次。 */
const LEAD_LINE = /^\s*([^。！？；，、,;!?【】（）()]{3,48})[：:]\s*$/;

/* 汉字引导句 26 字封顶（再长就是一句话）；维吾尔语/英文按字符算，词长得多。 */
function leadTooLong(s) {
  const cjk = (s.match(/[\u3400-\u9fff]/g) || []).length;
  return Boolean(cjk) && Array.from(s).length > 26;
}

function splitLeads(line) {
  const parts = [];
  let last = 0;
  let m;
  LEAD_SPLIT.lastIndex = 0;
  while ((m = LEAD_SPLIT.exec(line))) {
    // m[0] 以冒号结尾，往前推 引导句长度 + 冒号 就是引导句起点；
    // 它前面的句末标点和引用牌都算上一段。
    if (leadTooLong(m[2])) continue;
    const start = m.index + m[0].length - m[2].length - 1;
    if (start > last) parts.push({ lead: false, s: line.slice(last, start) });
    parts.push({ lead: true, s: line.slice(start, m.index + m[0].length).trimEnd() });
    last = m.index + m[0].length;
  }
  if (!parts.length) return null;
  if (last < line.length) parts.push({ lead: false, s: line.slice(last) });
  return parts;
}

/* 块级轻量 Markdown：只认编号列表、无序列表、#### 小标题、空行分段。
   为什么非做不可：答案是维语，行首的 "1." 在 RTL 段落里会被双向算法摆到
   句末，读起来像"序号写在句子后面"。解析成 <ol> 后序号由浏览器按书写方向
   摆到正确的一侧，且缩进对齐。 */
function renderRich(text) {
  const lines = String(text ?? "")
    // 写坏的引用记号（[n1] / [1n]）先还原：旧存档和中文原稿里都可能带着它，
    // 不还原就是页面上凭空多出一段方括号字面量，点不动、也数不进来源。
    .replace(/\[[nN](\d{1,2})\]/g, "[$1]").replace(/\[(\d{1,2})[nN]\]/g, "[$1]")
    .replace(/\r/g, "").split("\n");
  const out = [];
  let para = [];
  let list = null;

  const flushPara = () => {
    if (para.length) {
      out.push(`<p>${para.map(inline).join("<br>")}</p>`);
      para = [];
    }
  };
  const flushList = () => {
    if (list) {
      // 首条不是 1 时用 start 保住模型原本的编号（"3. 4. 5." 不能被改写成 1.2.3.）
      const attr = list.start > 1 ? ` start="${list.start}"` : "";
      out.push(`<${list.tag}${attr}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`);
      list = null;
    }
  };

  for (const raw of lines) {
    // 行首的方向控制符要先摘掉再做块级判断：翻译模型经常在维语行首塞一个
    // RLM（U+200F），于是 "^### " 匹配不上，整行退化成正文——屏幕上就是
    // 三个井号原样显示、小标题也不加粗。这些字符对行首没有语义，摘掉安全。
    const line = raw.replace(/\s+$/, "")
      .replace(/^[\u200e\u200f\u061c\u202a-\u202e\ufeff]+/, "");
    if (!line.trim()) {
      flushPara();
      // 空行**不关闭**列表。模型几乎都按"每条一段"排版，一遇空行就 flush，
      // 一条三点答案会变成三个各自从 1 开始的 <ol>——满屏"1. 1. 1."。
      // 真正的列表结束由后面遇到非列表行时的那次 flushList() 判定。
      continue;
    }

    const head = /^(#{1,4})\s+(.*)$/.exec(line);
    if (head) {
      flushPara(); flushList();
      // 3 级及以内走 h3、4 级走 h4：两者字号一样，语义上分开，
      // 屏幕阅读器按层级跳读时不会把"分节"和"小节"混成一级。
      const tag = head[1].length >= 4 ? "h4" : "h3";
      out.push(`<${tag}>${inline(head[2])}</${tag}>`);
      continue;
    }

    // 行首编号：1. / 1) / １．都算。中文资料里也常见"（1）"，一并认。
    const ol = /^\s*(?:[（(]?(\d{1,2})[)）.]\s*)(.+)$/.exec(line);
    const ul = /^\s*[-*•·]\s+(.+)$/.exec(line);
    if (ol || ul) {
      flushPara();
      const tag = ol ? "ol" : "ul";
      if (!list || list.tag !== tag) {
        flushList();
        list = { tag, items: [], start: ol ? parseInt(ol[1], 10) || 1 : 1 };
      }
      list.items.push(ol ? ol[2] : ul[1]);
      continue;
    }

    flushList();
    const onlyLead = LEAD_LINE.exec(line);
    if (onlyLead && !leadTooLong(onlyLead[1])) {
      flushPara();
      out.push(`<p class="lead">${inline(onlyLead[1])}：</p>`);
      continue;
    }
    // 引导句独立成行：命中就把它自己发出去，剩下的内容仍然回到 para，
    // 让紧随其后的行照常接在这段后面（不会被拆成一堆碎段）。
    const leads = splitLeads(line);
    if (leads) {
      for (const p of leads) {
        if (p.lead) {
          flushPara();
          out.push(`<p class="lead">${inline(p.s)}</p>`);
        } else if (p.s.trim()) {
          flushPara();
          para.push(p.s);
        }
      }
      continue;
    }
    para.push(line);
  }
  flushPara(); flushList();
  return `<div class="md">${out.join("")}</div>`;
}

/* 同一篇文档可能被切进好几条引用（[2][3][4] 全是《宫颈肿指南》），逐条列出来
   的来源面板又长又显得"怎么都是同一篇"。这里按文档归组：一篇一行，行首把
   它贡献的编号并排摆出来，预览取排位最前的那一段。编号本身不动——正文里的
   [n] 仍按 chunk 槽位编号，点击定位靠 data-ns 匹配整组。 */
function groupCitations(citations) {
  const byDoc = new Map();
  for (const c of citations || []) {
    const key = c.doc_title || "";
    let g = byDoc.get(key);
    if (!g) { g = { doc_title: key, items: [], ns: [] }; byDoc.set(key, g); }
    g.items.push(c);
    g.ns.push(c.n);
  }
  return [...byDoc.values()];
}

/* 文档标题取的是文件名，于是出处行读作「普通感冒（现代医学参考）.md」——
   `.md` / `.pdf` 是给文件系统看的，患者看来源不需要。这里只去扩展名，
   不改数据：分组仍按原始 doc_title，标题里同名不同格式的两份也不会被合并。 */
function displayTitle(t) {
  return (t || "").replace(/\.(md|markdown|pdf|docx?|xlsx?|pptx?|txt|csv)$/i, "");
}

/* Markdown 文档的 H1 会进 heading_path 的第一段，于是出处行读作
   「普通感冒（现代医学参考） · 普通感冒（现代医学参考） > 普通感冒的症状」——
   同一个名字在一行里出现两次。标题已经盖住的那一段就不必再报，只留小节名。
   PDF 抽出来的 heading_path 一般不含文档标题，走 else 原样返回。 */
function trimHeading(docTitle, path) {
  if (!path) return "";
  if (!docTitle) return path;
  if (path === docTitle) return "";
  for (const sep of [" > ", " › ", " / "]) {
    if (path.startsWith(docTitle + sep)) return path.slice(docTitle.length + sep.length);
  }
  return path;
}

/* 来源面板三处文字（文档标题 / 小节路径 / 预览原文）也是界面文字的一部分：
   切到维语就要换维语，不能让一整段中文原文赖在"来源"里——这正是
   "所有文字不能整体牵动吗"里最扎眼的一块。译文存在每条 citation 的
   _u_* 字段上，和正文 / 问题 / 标题进同一个语言包一次翻译、一次落地。
   分组仍按**原文** doc_title（译文可能把同名文档译出细微差别，按译文分组
   会把一篇拆成两行），只是显示取译文。 */
function citText(c, field) {
  // 预览统一截到 600 字：和译文 / 预热缓存同一截断口径，译文刚好盖住显示的
  // 全部内容，不会出现"前半维语、后半中文"。原文模式下也截同一长度，
  // 保证两种语言看到的是同一段内容的两种文本。
  const raw = c[field] || "";
  const v = field === "preview" ? String(raw).slice(0, 600) : raw;
  if (uiLang === "ug") {
    const u = c["_u_" + field];
    if (u) return u;
  }
  return v;
}

function sourcesBar(citations, rec) {
  if (!citations || !citations.length) return null;
  const det = document.createElement("details");
  det.className = "srcs";
  // 引用预览已随语言包预翻（后端 _build_localized_pack 把 preview 一并打包）。
  // 这里只做兜底：预译超时或失败的那几条，展开时补一次，翻过进缓存。
  det.addEventListener("toggle", () => {
    if (!det.open || uiLang !== "ug") return;
    const bot = det.closest(".msg.bot");
    ensureCitPreview(det, (bot && bot._rec) || rec);
  });
  const groups = groupCitations(citations);
  const items = groups.map((g) => {
    const first = g.items[0];
    const title = displayTitle(citText(first, "doc_title"));
    const head = [title, first.page_no ? `${first.page_no}` : "",
      trimHeading(title, citText(first, "heading_path"))]
      .filter(Boolean).join(" · ");
    const ns = g.ns.map((n) => `<span class="n">${esc(n)}</span>`).join("");
    return `<li class="src-item" data-n="${esc(g.ns[0])}" data-ns="${esc(g.ns.join(","))}"
        data-chunk="${esc(first.chunk_id)}" title="${esc(t.readerOpen)}">
        <div class="src-ns">${ns}</div>
        <div class="src-body">
          <div class="src-head" dir="auto">${esc(head)}</div>
          <div class="src-prev" dir="auto">${esc(citText(first, "preview"))}</div>
        </div>
      </li>`;
  }).join("");
  det.innerHTML = `<summary>${esc(t.srcCount(groups.length))}<span class="caret"></span></summary>
    <ul>${items}</ul>`;
  // 点任一条引用 → 打开原文阅读器，直接定位到那段并高亮。
  det.addEventListener("click", (ev) => {
    const li = ev.target.closest(".src-item");
    if (!li || li.dataset.chunk === undefined) return;
    ev.preventDefault();
    openReader(Number(li.dataset.chunk));
  });
  return det;
}

/* 预览的兜底补译（只在维语界面且该条确实缺译文时触发）。
   主路径是提问收尾随语言包预翻；这里只处理预译超时 / 失败漏下的那几条，
   保证"展开来源永远是维语"这条底线，不让任何一条停在中文。 */
async function ensureCitPreview(det, rec) {
  if (!rec || !rec.cit || det.dataset.loc) return;
  const need = [];
  rec.cit.forEach((c, i) => {
    if (c.preview && !c._u_preview) {
      need.push({ i, text: String(c.preview).slice(0, 600) });
    }
  });
  if (!need.length) return;
  det.dataset.loc = "1";
  try {
    const r = await fetch("/api/answer/localize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ texts: need.map((x) => x.text) }),
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    (d.translations || []).forEach((v, k) => {
      if (v) rec.cit[need[k].i]._u_preview = v;
    });
    saveChats();
    const fresh = sourcesBar(rec.cit, rec);
    if (fresh) {
      fresh.open = true;
      det.replaceWith(fresh);
    }
  } catch (err) {
    // 翻不出来就维持中文预览，不打断阅读；下次展开会再试。
    console.warn("[cit-localize]", err);
  } finally {
    delete det.dataset.loc;
  }
}

/* 每条回答存两份文本，渲染时按当前语言挑一份：
     bot.dataset.main  —— 模型原样输出（维吾尔语）
     bot.dataset.draft —— 中文原稿（只有两段式回答才有）
   以前是"切换时把当前 innerHTML 快照一份，再塞原稿"，只要流还没结束，
   后续 delta 就会把原稿冲掉——用户点了按钮却看到内容还在滚维语，等于没切。 */
/* 译文的兜底闹钟。

   维语界面下，没译文就摆"翻译中"是对的；但后端整轮翻译的 deadline 是
   60 秒，万一它也翻不出来，气泡就会永远停在"翻译中"——那比显示中文更糟，
   用户连内容都看不到。所以给到 75 秒，到点仍没有维语版本就退回原文，
   并在 paintAnswer 里补上 .alt（中文字体）。 */
function armTrTimeout(bot) {
  if (bot._trTimer) { clearTimeout(bot._trTimer); bot._trTimer = 0; }
  delete bot.dataset.trTimeout;
  if (uiLang !== "ug" || bot.dataset.ug) return;
  bot._trTimer = setTimeout(() => {
    bot._trTimer = 0;
    if (bot.dataset.ug || uiLang !== "ug") return;
    bot.dataset.trTimeout = "1";
    const el = bot.querySelector(".answer");
    if (el) paintAnswer(bot, el);
  }, 75000);
}

function paintAnswer(bot, el) {
  const draft = bot.dataset.draft || "";
  const main = bot.dataset.main || "";
  const ug = bot.dataset.ug || "";
  // 中文界面拿中文原稿，维语界面优先拿维语译文——同一句话换文本，不重问模型。
  // 以前无条件 ug 优先，且 useAlt 只看 draft：中文直答没有 draft，于是
  // 「中文提问 → 切维语补译 → 切回中文」正文被维语顶掉，连 .alt 中文字体
  // 都不给，中文侧整个坏掉。这里按界面语言挑，而不是按有没有 draft 挑。
  const zhUI = uiLang !== "ug";
  const zhText = draft || main;
  // 维语界面要的是维语。这条还没拿到译文就拿中文顶上，用户分不清是
  // "还没译完"还是"切语言根本没生效"——这正是要修的那一眼。改成摆一个
  // 翻译中占位，译文一到（localized 事件 / 老会话补译）自然重画成正文。
  // 两个例外：① 正在流式生成，正文一段段出来，藏起来等于把过程也藏了；
  //          ② 等超时了仍没译出（dataset.trTimeout），退回原文并挂语言标记，
  //             宁可让他看懂中文，也不要永远转圈。
  const live = el.classList.contains("streaming");
  const timedOut = bot.dataset.trTimeout === "1" && !ug;
  if (!zhUI && !ug && !live && !timedOut) {
    el.classList.remove("alt");
    el.classList.add("pending");
    el.innerHTML = `<span class="tr-pending">${esc(t.trPending || "")}`
      + `<i></i><i></i><i></i></span>`;
    return;
  }
  el.classList.remove("pending");
  const text = zhUI ? (zhText || ug) : (ug || main || draft);
  // 超时回退时正文是中文，得用中文字体（.alt），否则拿维语字族渲染汉字。
  el.classList.toggle("alt", (zhUI || timedOut) && !!zhText);
  el.innerHTML = renderRich(text);
  bindCites(el);
  // 证据徽标也是文案，跟着一起换
  const badge = bot.querySelector(".ev-badge");
  if (badge && bot.dataset.ev) {
    badge.textContent = (t.ev && t.ev[bot.dataset.ev]) || bot.dataset.ev;
  }
}

function registerDraft(bot, el) {
  // 中文草稿到了 / 中文原稿随 done 一起到：立刻按当前语言重画一次。
  paintAnswer(bot, el);
}

/* 把一条已完成（或从存档恢复）的回答补齐成完整卡片：
   证据徽标 → 正文 → 来源 → 耗时/复制。流式结束时和从存档重建时走同一条路，
   两边长相不一样才是最常见的"看着像 bug"的来源。 */
function decorateBot(bot, el, rec) {
  bot._rec = rec;                       // 切语言时按它把徽标/来源/耗时重新上字
  bot.dataset.main = rec.a || "";
  // 头像改造后 bot 是 [avatar, bot-main] 两列，徽标/来源/脚注都归入 bot-main，
  // 不再直接挂在 bot 上——否则它们会被 flex 排到头像旁边。
  const host = el.parentElement || bot;
  if (rec.d) bot.dataset.draft = rec.d;
  // 同一句话的维语版本（提问收尾时备好，存回本地会话）
  const wantUg = (rec.d && rec.dug) ? rec.dug : rec.ug;
  if (wantUg) bot.dataset.ug = wantUg;
  if (rec.ev) bot.dataset.ev = rec.ev;

  if (!rec.a) {
    // 拒答 / 空答案：给一句人话，别留个空气泡
    el.className = "answer muted";
    el.textContent = t.notFound;
    return;
  }

  if (rec.ev) {
    const badge = document.createElement("div");
    badge.className = "ev-badge " + rec.ev;
    badge.textContent = (t.ev && t.ev[rec.ev]) || rec.ev;
    host.insertBefore(badge, el);
  }
  armTrTimeout(bot);
  paintAnswer(bot, el);

  const srcs = sourcesBar(rec.cit || [], rec);
  if (srcs) host.appendChild(srcs);

  if (rec.loop) {
    const w = document.createElement("div");
    w.className = "loop-warn";
    w.textContent = t.loopCut;
    host.appendChild(w);
  }

  // 翻译没成要有痕迹。没有这一行，"答案是一段看不懂的中文"和"模型就这样答"
  // 在界面上长得一样，只能靠猜。答案没译比问题没译更严重，优先显示。
  const trWarn = rec.tra ? t.rawFallback : (rec.trq ? t.trFailed : "");
  if (trWarn) {
    const w = document.createElement("div");
    w.className = "loop-warn tr-warn";
    w.textContent = trWarn;
    host.appendChild(w);
  }

  // 底部一行：耗时在左、复制在右。耗时短于 1 秒的不显示——"0.4 秒"
  // 除了让人怀疑计时器坏了，没有别的信息量。
  const foot = document.createElement("div");
  foot.className = "foot";
  const secs = (rec.ms || 0) / 1000;
  // 总分之外再给一次拆分：检索慢和生成慢是两回事，用户看到的"卡"到底卡在哪
  // 一段，只有这两个数能回答。任一为 0（直答、全程命中缓存）就不显示拆分。
  const tm = rec.tm || {};
  const retrMs = tm.retrieve_ms != null
    ? tm.retrieve_ms
    : (tm.dense_ms || 0) + (tm.sparse_ms || 0) + (tm.fusion_ms || 0) + (tm.rerank_ms || 0);
  const genMs = tm.gen_ms || 0;
  // 阈值只用来排除"没有这一段"的情况（直答模式检索为 0），不能拿来当
  // "够不够快"的门槛：检索 60ms 也是真实发生的一段，藏掉它反而让人以为
  // 那部分时间是凭空多出来的。
  // 毫秒级的段直接报毫秒：写成 "检索 0.0s" 看着像坏的，而它恰恰说明检索没问题。
  const span = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`);
  const splitTxt = (secs >= 1 && retrMs > 0 && genMs > 200)
    ? ` · ${esc(t.split(span(retrMs), span(genMs)))}`
    : "";
  // 语言标记只在"不是当前界面语言"时出现：同一语言时它是噪音，
  // 不同语言时它是唯一能让用户明白"为什么这段我看不懂"的线索。
  const stamp = (rec.al && rec.al !== uiLang)
    ? `<span class="alang">${esc(t.stamp(rec.al))}</span>` : "";
  // 反馈键只在有 message_id 时出现：没落库的答案（会话没建成）点了也无处
  // 可记，给一个按不动的按钮比不给更糟。已经标过的那条保持置灰 + 显示"已记录"，
  // 否则切语言、翻历史再回来，用户会以为自己的反馈丢了。
  const fbv = rec.fbv || "";
  const fb = rec.mid
    ? `<button type="button" class="fb" data-fb="up"${fbv ? " disabled" : ""}>`
      + esc(fbv === "up" ? t.fbMarked : t.fbUp) + `</button>`
      + `<button type="button" class="fb" data-fb="down"${fbv ? " disabled" : ""}>`
      + esc(fbv === "down" ? t.fbMarked : t.fbDown) + `</button>`
    : "";
  foot.innerHTML = `<span class="took">${secs >= 1 ? esc(t.took(secs.toFixed(1))) : ""}${splitTxt}</span>`
    + stamp
    + `<span class="spacer"></span>`
    + fb
    + `<button type="button" class="copy">${esc(t.copy)}</button>`;
  host.appendChild(foot);

  if (rec.mid) {
    foot.querySelectorAll("[data-fb]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (btn.disabled) return;
        try {
          const r = await fetch("/api/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              message_id: rec.mid,
              verdict: btn.dataset.fb,
              comment: "",
            }),
          });
          if (!r.ok) throw new Error(String(r.status));
          rec.fbv = btn.dataset.fb;   // 记在 rec 上：切语言重绘时要保持已标记
          foot.querySelectorAll("[data-fb]").forEach((b) => (b.disabled = true));
          btn.textContent = t.fbMarked;
        } catch (_) {
          // 失败不置灰、不改字，让人能再点一次。前台弹窗解释失败会打断阅读，
          // 把原因挂在 title 上，鼠标停一下就看得见。
          btn.title = t.netErr;
        }
      });
    });
  }

  if (rec.d) registerDraft(bot, el);
}

/* 助手头像：小圆徽，图标随板块走（维医=药草、古籍=书、预问诊=对话+十字），
   颜色走 --acc（也是用户气泡、导航选中态那一套），同一板块里视觉同源。 */
const BOT_ICONS = {
  med: '<svg viewBox="0 0 24 24"><path d="M4 20C4 11 9 6 20 4c-1 11-6 16-16 16z"/><path d="M4 20c4-6 8-10 14-14"/></svg>',
  classic: '<svg viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5v14z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/></svg>',
  pv: '<svg viewBox="0 0 24 24"><path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.6 0-3.2-.4-4.5-1.2L3 20l1.2-5A8.5 8.5 0 1 1 21 11.5z"/><path d="M12 8.5v6M9 11.5h6"/></svg>',
};
function botAvatar() {
  const a = document.createElement("div");
  a.className = "avatar";
  a.setAttribute("aria-hidden", "true");
  a.innerHTML = BOT_ICONS[view] || BOT_ICONS.med;
  return a;
}

/* 助手消息的两列骨架：左头像、右内容列。流式、成品、预问诊三条路共用，
   保证同一条回答在"正在出字"和"出完了"两个状态下左缘不跳。 */
function botRow() {
  const bot = document.createElement("div");
  bot.className = "msg bot";
  bot.appendChild(botAvatar());
  const main = document.createElement("div");
  main.className = "bot-main";
  bot.appendChild(main);
  return { bot, main };
}

function botCard(rec) {
  const { bot, main } = botRow();
  const el = document.createElement("div");
  el.className = "answer";
  el.dir = "auto";
  main.appendChild(el);
  decorateBot(bot, el, rec);
  return bot;
}

/* 切语言时把一条答案里"不是正文"的文案也换掉：证据徽标、来源胶囊的计数、
   耗时、复制键、截断提示。正文由 paintAnswer 负责；这些漏了就会出现
   "正文已经是中文、按钮还写着 ئەۋەتىش"的拼接感。 */
function relabelBot(bot) {
  const rec = bot._rec;
  const badge = bot.querySelector(".ev-badge");
  if (badge && rec && rec.ev) badge.textContent = (t.ev && t.ev[rec.ev]) || rec.ev;

  const muted = bot.querySelector(".answer.muted");
  if (muted && rec && !rec.a) muted.textContent = t.notFound;

  const err = bot.querySelector(".answer.err");
  if (err && bot.dataset.raw) {
    const f = friendly(bot.dataset.raw);
    err.textContent = f.msg;
    if (f.detail) err.title = f.detail;
  }

  // 来源面板整体重绘：文档标题 / 小节路径 / 预览原文都要跟着语言换。
  // 只改 summary 的数字不够——那三处才是用户真正读到的中文。
  const oldSrcs = bot.querySelector(".srcs");
  if (oldSrcs && rec && rec.cit && rec.cit.length) {
    const wasOpen = oldSrcs.open;
    const fresh = sourcesBar(rec.cit, rec);
    if (fresh) {
      fresh.open = wasOpen;
      oldSrcs.replaceWith(fresh);
    }
  }

  const lw = bot.querySelector(".loop-warn:not(.tr-warn)");
  if (lw) lw.textContent = t.loopCut;

  // 切语言时这条提示也要跟着换语言，否则中文界面上会挂一句维语警告
  const tw = bot.querySelector(".tr-warn");
  if (tw) tw.textContent = (bot._rec && bot._rec.tra) ? t.rawFallback : t.trFailed;

  const took = bot.querySelector(".took");
  if (took && rec) {
    const secs = (rec.ms || 0) / 1000;
    took.textContent = secs >= 1 ? t.took(secs.toFixed(1)) : "";
  }

  // 语言标记：只在**这条确实没有当前语言版本**时才挂。
  // 有补译（rec.ug）或中文原稿（rec.d）就说明同一句话已经能双边显示，
  // 挂着"中文作答"反而是在说谎——和预问诊那边的标记规则逐字对齐。
  const foot = bot.querySelector(".foot");
  if (foot && rec) {
    let tag = foot.querySelector(".alang");
    const have = uiLang !== "ug"
      ? (rec.al === "zh" || !!rec.d)
      : (rec.al === "ug" || !!rec.ug);
    const need = rec.al && rec.al !== uiLang && !have;
    if (need) {
      if (!tag) {
        tag = document.createElement("span");
        tag.className = "alang";
        foot.insertBefore(tag, foot.querySelector(".spacer"));
      }
      tag.textContent = t.stamp(rec.al);
    } else if (tag) {
      tag.remove();
    }
  }

  const cp = bot.querySelector(".copy");
  if (cp && !cp.classList.contains("done")) cp.textContent = t.copy;

  // 反馈键的措辞也要跟着界面语言走。只有被选中的那个显示"已记录"，
  // 另一个保持原文案但仍是置灰态。
  const fbv = (rec && rec.fbv) || "";
  foot?.querySelectorAll("[data-fb]").forEach((b) => {
    b.textContent = (fbv && b.dataset.fb === fbv)
      ? t.fbMarked
      : (b.dataset.fb === "up" ? t.fbUp : t.fbDown);
  });
}

/* 当前该用哪套文案：切到备选语言就用 alt，否则用站点主语言那份 */
function copy() {
  return (altMode && info && info.alt) ? info.alt : (info || {});
}

function dirOf(l) {
  return l === "ug" ? "rtl" : "ltr";
}

function placeholderFor(l) {
  if (l === "ug") return "سوئالىڭىزنى يېزىڭ…";
  if (l === "en") return "Type your question…";
  return "输入你的问题…";
}

function applyChrome() {
  const c = copy();
  document.documentElement.lang = uiLang;   // 顺带换字体：CSS 按 [lang] 给字体栈
  $("siteTitle").textContent = c.title || info.kb_name;
  $("siteSub").textContent = c.subtitle || "";
  document.title = c.title || info.kb_name;
  // 侧栏顶部（库名 + 规模）由 renderSideHead 统一管：它要跟着板块换库，
  // 不能在这里按全站合计写死。
  $("welText").textContent = c.welcome || "";
  $("welEyebrow").textContent = t.eyebrow || "";
  $("welHint").textContent = t.welHint || "";
  renderFeat();
  $("disclaimer").textContent = c.disclaimer || "";
  $("toBottomLabel").textContent = t.toBottom || "";
  // 资料语言取知识库真实语种，作答语言取当前界面语言——这两者都可能不是"中文/维语"，
  // 写死一句"中文资料 · 维语作答"在中文界面下就是自相矛盾。
  $("toolChip").textContent = t.chip(info.kb_lang || "zh", uiLang);
  $("toolChip").dir = "auto";
  $("q").placeholder = placeholderFor(uiLang);
  // 输入框的书写方向跟界面语言走：维语界面里占位符与光标就该在右侧开始。
  // 不能用 dir=auto——输入框为空时 auto 会退回父级 ltr，维语占位符被甩到左边。
  $("q").dir = dirOf(uiLang);
  $("btnNewChat").title = t.newChat;
  $("newChatLabel").textContent = t.newChat;
  $("histTitle").textContent = t.histTitle;
  syncSend();
  renderLangSwitch();
  renderNav();
  applyViewCopy();
  renderSamples();
  // 维语输入面板的文案（含那颗键盘键上的标签）也归这里管：它随界面语言变，
  // 且必须在**打开之前**就是对的——否则第一次看到的是个光秃秃的图标。
  kbRender();
}

/* 示例问题。维医栏用站点自己配的那三句（本来就是照着这个库写的）；
   古籍栏用另一套——点一下就是"古籍里没有四种体液"，示例的意义是让人
   看到这里能问什么。 */
function renderSamples() {
  const box = $("samples");
  const c = copy();
  const samples = view === "classic" ? (t.classicSamples || []) : (c.samples || []);
  box.innerHTML = samples.map((s) =>
    `<button class="chip" type="button" dir="auto"><span class="txt">${esc(s)}</span></button>`).join("");
}

/* ------------------------------------------------------------ 板块

   三个入口：维医问答 / 古籍问答 / 预问诊。
   前两个是"检索范围"的差别，第三个是另一条链路，但对用户来说它们是平级的
   三个栏目——所以长相、位置、选中态必须一致，切过去也不换页面。 */

const NAV_ICONS = {
  // 问诊：对话气泡 + 十字
  med: `<svg viewBox="0 0 24 24" aria-hidden="true">`
    + `<path d="M20 12.5c0 3.6-3.6 6.5-8 6.5-1 0-2-.15-2.9-.42L4 20l1.1-3.2`
    + `C4.4 15.7 4 14.1 4 12.5 4 8.9 7.6 6 12 6s8 2.9 8 6.5Z"/>`
    + `<path d="M12 9.2v3.6M10.2 11h3.6"/></svg>`,
  // 古籍：翻开的书
  classic: `<svg viewBox="0 0 24 24" aria-hidden="true">`
    + `<path d="M12 6.6C10.4 5.5 8.4 5 6 5H4v13h2c2.4 0 4.4.5 6 1.6`
    + ` 1.6-1.1 3.6-1.6 6-1.6h2V5h-2c-2.4 0-4.4.5-6 1.6Z"/>`
    + `<path d="M12 6.6V19.6"/></svg>`,
  // 预问诊：病历夹 + 脉搏
  pv: `<svg viewBox="0 0 24 24" aria-hidden="true">`
    + `<path d="M9 4h6M12 4v3M6 8h12v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2Z"/>`
    + `<path d="M8 14h2l1.2-2 1.6 4 1.3-2H16"/></svg>`,
};

const NAV_ORDER = ["med", "classic", "pv"];

/* 板块开不开、叫什么，都由站点配置（/api/info 的 corpora.*.enabled/name）说。
   老后端没有这两个字段 → 当"开"、当"没起名"，界面和以前一模一样。 */
function navSection(key) {
  return ((info && info.corpora && info.corpora[key]) || {});
}

function navOn(key) {
  return navSection(key).enabled !== false;
}

function firstNavKey() {
  return NAV_ORDER.find(navOn) || "med";
}

/* 站点给板块起的名字。名字是界面文字：后台存的名字只有中文一份，维语界面
   里挂几个汉字比没配还扎眼——所以带汉字的名字只在中文界面认，别的界面退回
   内置译名。站点真配了维语名字时照旧优先。 */
function sectionName(key) {
  const name = String(navSection(key).name || "").trim();
  if (name && !(uiLang !== "zh" && /[\u3400-\u9fff]/.test(name))) return name;
  return "";
}

function navLabel(key) {
  return sectionName(key)
    || (key === "classic" ? t.navClassic : key === "pv" ? t.navPv : t.navMed);
}

function renderNav() {
  const box = $("nav");
  if (!box || !info) return;
  const corp = info.corpora || {};
  // 关掉的板块不画出来。留一个灰着的入口比没有更糟：用户点进去发现是空的，
  // 只会以为系统坏了。
  box.innerHTML = NAV_ORDER.filter(navOn).map((key) => {
    const on = key === view ? " on" : "";
    // 预问诊没有"多少篇资料"，它读的是另一套知识库；这里不编一个数字给
    // 它，右侧留空比给一个假数诚实。
    const info_ = key === "pv" ? null : (corp[key] || {});
    const empty = info_ && !info_.available;
    // 数字带单位（26 篇 / 5 篇）。预问诊不读知识库，给它一个"症状采集"的
    // 说明标签，比右边空一格更像"这里本来就不同"，也不至于被看成漏了数据。
    const meta = !info_
      ? `<span class="ni-meta is-tag">${esc(t.pvTag || "")}</span>`
      : `<span class="ni-meta">${esc(empty ? t.navEmpty : `${info_.docs} ${t.docUnit}`)}</span>`;
    return `<button type="button" class="nav-item${on}${empty ? " is-empty" : ""}"`
      + ` data-view="${key}">${NAV_ICONS[key]}`
      + `<span class="ni-label">${esc(navLabel(key))}</span>${meta}</button>`;
  }).join("");
}

/* 顶栏副标题、输入框占位符、免责声明都跟着板块走。
   三个栏目共用一套骨架，如果这三处还留着"基于知识库检索"那句，用户在古籍
   问答里就会以为古籍也能按现代规范回答。 */
/* 侧栏顶部那块：库名 + 这个库的规模。
   三栏并排之后，名字和数字必须说同一件事——切到古籍问答时报的是古籍库的
   名字，下面那行也只能报古籍库的 5 篇 / 1120 片段，不能还挂着两个库的
   合计（以前就是这样：名字换了、数字没换）。
   预问诊不读知识库，这里如实写"不检索资料"，而不是挂着主库篇数装作它也查。 */
function renderSideHead() {
  const c = copy();
  const name = $("sideName");
  const meta = $("sideMeta");
  if (!name || !meta || !info) return;
  name.dir = "auto";
  // 「浏览古籍」只在古籍栏、且古籍库里确实有资料时出现。这段必须放在下面
  // pv 的早退之前：以前它跟在 meta 之后，从古籍栏切到预问诊会直接 return，
  // 按钮就留在侧栏上——而它指向古籍库，点一下把人从预问诊拽走。
  const browse = $("btnBrowse");
  if (browse) {
    const cls = (info.corpora && info.corpora.classic) || {};
    const on = view === "classic" && !!cls.available;
    browse.hidden = !on;
    if (on) {
      browse.textContent = t.readerBrowse || "";
      browse.title = t.readerBrowse || "";
    }
  }
  if (view === "pv") {
    // 名字跟着板块走，不能还挂库名：副标题换成了「症状采集」、标题仍是
    // 「维医知识问答」，用户只会以为切换没生效。
    name.textContent = navLabel("pv");
    meta.textContent = t.pvMeta || "";
    return;
  }
  const cur = (info.corpora && info.corpora[view]) || {};
  // 维医这一栏用站点配的显示名（维语界面写维语、中文界面写中文）；古籍是
  // 独立库，名字只有库表里那一份。库名里带着汉字、界面又不是中文时，用
  // 界面语言的叫法顶上——否则整个维语侧栏里孤零零挂四个汉字。
  const kbName = view === "med"
    ? (c.kb_name || cur.kb_name || info.kb_name || "")
    : (cur.kb_name || c.kb_name || info.kb_name || "");
  const secName = sectionName(view);
  name.textContent = secName || ((view === "classic" && uiLang !== "zh"
    && /[\u3400-\u9fff]/.test(kbName))
    ? (t.classicName || kbName) : kbName);
  // 这一栏没有资料时别报「0 篇文档」：名字可能还挂着主库（古籍没独立建库
  // 的兜底模式下就是主库名），配 0 篇会读成"主库空了"。跟导航一致说"未导入"。
  if (cur.available === false) {
    meta.textContent = t.navEmpty || "";
    return;
  }
  // 老后端没有 corpora.*.chunks 时退回全站合计，至少不会显示成 0。
  const docs = Number.isFinite(cur.docs) ? cur.docs : (info.docs || 0);
  const chunks = Number.isFinite(cur.chunks) ? cur.chunks : (info.chunks || 0);
  meta.textContent = t.stat(docs, chunks);
  // 预问诊小结按钮：只有预问诊板卡、并且已经开场时才出现。
  const sumBtn = $("btnPvSum");
  if (sumBtn) {
    const onPv = view === "pv" && !!pv.sid;
    sumBtn.hidden = !onPv;
    if (onPv) {
      sumBtn.textContent = t.pvSumBtn || "";
      sumBtn.title = (pv.turns || []).length >= 2 ? (t.pvSumBtn || "") : (t.pvSumNeed || "");
    }
  }
  // 体质自测：维医板块的入口；切走时把面板收起来。
  const quizBtn = $("btnQuiz");
  if (quizBtn) {
    const onMed = view === "med";
    quizBtn.hidden = !onMed;
    if (onMed) {
      quizBtn.textContent = t.quizBtn || "";
      quizBtn.title = t.quizBtn || "";
    }
  }
  if (view !== "med" && $("quiz")) quizShow(false);
  if (view !== "pv" && $("pvSum")) pvSumShow(false);
}

function applyViewCopy() {
  const c = copy();
  const pvOn = view === "pv";
  renderSideHead();
  // 欢迎语也按板块换：它是主页最显眼的一行，古籍栏挂着「请输入关于维医的问题」
  // 等于切了没换。维医栏仍用站点自己配的那句，古籍栏用界面语言的固定文案。
  $("welText").textContent = view === "classic"
    ? (t.classicWelcome || c.welcome || "") : (c.welcome || "");
  // 顶栏大标题也按板块换：副标题换了、标题还挂「维医知识问答」，等于在古籍
  // 问答页上写着这是维医——用户扫一眼标题就以为没切过去。维医栏仍用站点
  // 自己在提示词配置里写的那句。
  const title = pvOn ? (sectionName("pv") || t.pvTitle || t.navPv)
    : view === "classic" ? (t.classicTitle || t.navClassic)
    : (c.title || info.kb_name || "");
  $("siteTitle").textContent = title;
  // 浏览器标签页同理：开两个窗口对照时，标题是唯一能区分它们的线索。
  document.title = title;
  if (pvOn) {
    $("siteSub").textContent = t.pvSub || "";
    $("q").placeholder = t.pvPh || "";
    $("disclaimer").textContent = t.pvDisc || "";
  } else {
    $("siteSub").textContent =
      view === "classic" ? (t.classicSub || c.subtitle || "") : (c.subtitle || "");
    $("q").placeholder = view === "classic"
      ? (t.classicPh || placeholderFor(uiLang)) : placeholderFor(uiLang);
    $("disclaimer").textContent = c.disclaimer || "";
  }
  // "中文资料 · 维语作答"讲的是知识库检索那条链路，预问诊不沾边，藏掉。
  // 预问诊不读知识库，那颗「资料·作答语言」胶囊在这里没有话可说。用
  // display:none 而不是 visibility:hidden——后者留着宽度，"维语输入"会被
  // 推到输入框中间，左边空出一大块，看着像错位。
  $("toolChip").style.display = pvOn ? "none" : "";
  // 预问诊不列历史（它的会话不在本地存档里），但侧栏不能空着：
  // 那一行标题改成「重新开始」，旁边的 + 就是开一场新对话。
  $("sideHist").hidden = false;
  $("histTitle").textContent = pvOn ? (t.pvRestart || "") : t.histTitle;
  $("btnNewChat").title = pvOn ? (t.pvRestart || "") : t.newChat;
  $("newChatLabel").textContent = pvOn ? (t.pvRestart || "") : t.newChat;
  $("pvMsgs").hidden = !pvOn;
  $("msgs").hidden = pvOn;
  // 首屏封面也跟着板块换：维医栏两张功能卡，古籍栏直接把书目铺出来。
  // 提示语同理——古籍栏不说"查原典、看引文出处"，用户就不知道那些书卡是
  // 能点进去读原文的，只会当成装饰。
  $("welHint").textContent = view === "classic"
    ? (t.featClassicD || t.welHint || "") : (t.welHint || "");
  renderFeat();
}

function switchView(key) {
  // 目标是关掉的板块（老链接、老缓存里的 data-view）就落到第一个开着的板块。
  if (!NAV_ORDER.includes(key) || !navOn(key)) key = firstNavKey();
  const changed = key !== view;
  if (busy) stop();
  view = key;
  document.body.dataset.view = key;
  localStorage.setItem(VIEW_KEY, key);
  // 切板块回主页：每次点进来看到的是这一栏自己的欢迎语 + 空输入框，
  // 不再直接接上上次那段对话。只换内存里的 sessionId，不写 SESSION_BY_VIEW：
  // 旧会话仍在存档里，侧栏点一下就能续，刷新页面也还是 bindSession 接回
  // 上次那段，不会把用户丢在一个没有来由的空白页上。
  sessionId = freshId();
  history = [];
  renderNav();
  applyViewCopy();
  renderSamples();
  if (key === "pv") {
    $("welcome").hidden = true;
    $("main").classList.remove("empty");
    $("chat").classList.remove("empty");
    // 预问诊不列历史，但上一栏的列表还在 DOM 里：不清掉，切过去会看到
    // 维医那段对话的标题挂在"重新开始"下面，像是串库。
    renderSessions();
    enterPv(changed);
  } else {
    renderChat();
    renderSessions();
    focusInput();
  }
  closeSide();
}

/* ------------------------------------------------------------ 预问诊

   后端就一层壳：一段系统提示词 + 模型本身（/previsit/api/start|reply）。
   前端也只是把它画成和知识库问答一样的气泡——没有槽位进度、没有分诊结论、
   没有病历卡。患者说什么，模型接什么；想重开就点侧栏那颗「+」。

   为什么不是 iframe：iframe 里那套页面有自己的配色、字体、按钮圆角，塞进
   来一眼就能看出是"另一个系统"。用户要的是合在一起，那就只能在这边重画。 */

const PV_ROOT = "previsit";

async function pvPost(path, body) {
  const r = await fetch(`${PV_ROOT}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

/* 开一场新的预问诊：清掉流水，画上那句固定问候。

   这一步**不碰网络**。问候语是界面文案（t.pvHello），和另外两个板块的欢迎语
   一样写在 T 里，点开就有、切语言立刻跟着变。以前是进页面就 POST /start、
   让模型现说第一句，再翻译一遍——患者看到的是一个空白页加"正在准备…"，
   而那句话本来就是固定的。 */
function pvReset(keepLocal) {
  pv.gen++;                      // 这一场的代号：在途的旧响应一律作废
  const savedSid = pv.sid || pvLoadSid();
  pv.sid = null;
  // 刷新恢复时只清内存、留本地存档；用户主动点「重新开始」才真的清掉。
  if (!keepLocal) { pvSaveSid(null); pvClearSum(); }
  pvSumData = null;
  pv.busy = false;
  pv.turns = [];
  $("pvMsgs").innerHTML = "";
  $("pvMsgs").appendChild(pvGreetEl());
  $("status").hidden = true;
  busy = false;
  syncSend();
  scrollToBottom();
  pvSyncSumBtn();
  if ($("pvSum")) pvSumShow(false);
}

/* 刷新后接回上次那场问诊。后端有完整流水，这里只拿存下来的 sid 去取；
   取不到（会话过期、后端重启）就安静地开一场新的，不给用户报错。 */
async function pvRestore(savedSid) {
  const sid = savedSid || pvLoadSid();
  if (!sid || $("pvMsgs").children.length > 1) return;
  try {
    const d = await pvGet("/api/previsit/session/" + encodeURIComponent(sid));
    if (d && d.session_id && (d.turns || []).length) {
      pv.sid = d.session_id;
      pv.turns = d.turns || [];
      pvSaveSid(pv.sid);
      pvRender(d);
      const cached = pvLoadSum(pv.sid);
      if (cached && cached.__lang === uiLang
          && cached.__turns === (pv.turns || []).length) {
        pvSumData = cached;
        pvSumPaint();
      }
    }
  } catch {
    // 会话过期或后端重启：存档已经没用了，清掉，免得每次刷新都白取一次。
    pvSaveSid(null);
  }
}

function pvGet(path) {
  return fetch(PV_ROOT + path, { headers: { "Accept": "application/json" } })
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
}

function enterPv() {
  // 已经有会话（切走又切回来）就保持原样，不重开——重开等于把刚说过的
  // 症状全丢了，而用户只是想回来看一眼。语言不参与这个判断了：切语言只是
  // 重画气泡（和另外两个板块一致），会话本身不动。
  if ($("pvMsgs").children.length) { pvLocalize(); scrollToBottom(); return; }
  // 首屏这一步是刷新恢复，不是用户主动重开：清内存但保留本地存档。
  const saved = pvLoadSid();
  pvReset(true);
  if (saved) pvRestore(saved);   // 有存档就异步接回，没存档就停在新对话
}

/* 患者的这一句先上屏：等后端那几秒里输入框已经清空，不给回显的话
   用户会以为这句没发出去，接着再打一遍。 */
function pvUserEl(text) {
  const u = document.createElement("div");
  u.className = "msg user";
  u.dir = "auto";
  u.dataset.main = text;
  u.dataset.int = "";
  u.textContent = text;
  return u;
}

/* 固定问候气泡。内容和机器人回复长得一样，只是文本来自界面文案，
   换语言时由 pvRepaint 重新取一次 t.pvHello。 */
function pvGreetEl() {
  const el = document.createElement("div");
  el.className = "msg bot pv-greet";
  el.appendChild(botAvatar());
  const main = document.createElement("div");
  main.className = "bot-main";
  const a = document.createElement("div");
  a.className = "answer";
  a.dir = "auto";
  main.appendChild(a);
  el.appendChild(main);
  pvRepaint(el);
  return el;
}

/* 患者说出第一句时才真正开诊：这句话本身就是主诉，/start 一次到位
   （建会话 → 记下主诉 → 让模型接着问），不用先空开一场。 */
async function pvStart(complaint) {
  const gen = ++pv.gen;          // 这一场的代号；被「+」顶掉的那次响应不许上屏
  pv.busy = true;
  pv.sid = null;
  const box = $("pvMsgs");
  box.innerHTML = "";
  box.appendChild(pvGreetEl());  // 问候始终在第一条，不随后端流水走
  if (complaint) box.appendChild(pvUserEl(complaint));
  // 首句也要把输入框清掉：这句已经上屏了，留着会让患者以为没发出去又按一次。
  $("q").value = "";
  autosize();
  scrollToBottom();
  busy = true;
  syncSend();
  $("status").hidden = false;
  $("status").textContent = t.pvThinking;
  try {
    // 作答语言 = 当前界面语言，每次请求现取。和 /api/ask 完全一样：
    // 那边也是每次请求算一个 answer_lang，不把语言存进会话。
    const d = await pvPost("/api/previsit/start", { complaint: complaint || "", ui_lang: uiLang });
    if (gen === pv.gen) pvApply(d);
  } catch (err) {
    if (gen === pv.gen) pvFail(err);
  } finally {
    if (gen === pv.gen) {
      pv.busy = false;
      busy = false;
      $("status").hidden = true;
      syncSend();
      focusInput();
    }
  }
}

async function pvSend(text) {
  if (!text || pv.busy) return;
  // 还没开诊（首屏 start 还没回来、或者失败了）：这句话本身就是主诉。
  if (!pv.sid) return pvStart(text);

  const gen = pv.gen;
  pv.busy = true;
  busy = true;
  syncSend();
  $("q").value = "";
  autosize();
  $("pvMsgs").appendChild(pvUserEl(text));
  $("status").hidden = false;
  $("status").textContent = t.pvThinking;
  scrollToBottom();

  try {
    const d = await pvPost("/api/previsit/reply", { session_id: pv.sid, message: text, ui_lang: uiLang });
    if (gen === pv.gen) pvApply(d);
  } catch (err) {
    if (gen === pv.gen) pvFail(err);
  } finally {
    if (gen === pv.gen) {
      pv.busy = false;
      busy = false;
      $("status").hidden = true;
      syncSend();
    }
  }
}

function pvApply(d) {
  if (!d) return;
  if (d.session_id) { pv.sid = d.session_id; pvSaveSid(pv.sid); }
  pv.turns = d.turns || [];
  pvRender(d);
  // 话题变了，旧小结不再对应这段对话，本地那份也一起作废。
  if (pvSumData && pvSumData.__turns !== pv.turns.length) {
    pvSumData = null;
    pvClearSum();
  }
}

/* 切到维语时，把还缺维语版本的那几条交给后端翻译（翻一次就写库，下次切换
   直接读）。这就是"参照维医问答的方式做翻译"落在预问诊里的那一步：
   同一句话译过去，而不是换个语言让模型重新回答一遍——那样每次内容都不一样。
   期间照常显示中文原文 + 语言标记，不拦输入、不转圈。 */
async function pvLocalize() {
  if (!pv.sid || uiLang !== "ug" || pv.busy) return;
  const need = [...$("pvMsgs").querySelectorAll(".msg.bot")].some((el) =>
    !el.classList.contains("pv-greet") && !el.dataset.ug);
  if (!need) return;
  const gen = pv.gen;
  // 翻译要一会儿，明确告诉用户"正在译"，而不是让他盯着一句中文发呆。
  $("status").hidden = false;
  $("status").textContent = t.translating;
  try {
    const d = await pvPost("/api/previsit/localize",
      { session_id: pv.sid, ui_lang: uiLang });
    if (gen === pv.gen) pvApply(d);
  } catch (err) {
    console.warn("[previsit] localize", err);   // 翻不出来就维持原文 + 标记
  } finally {
    $("status").hidden = true;
  }
}

/* 预问诊气泡和问答板块（paintAnswer）用同一套：每条存两份文本，
     dataset.main —— 后端给的正文（当次生成时的语言）
     dataset.int  —— 中文原稿（后端 content_int，永远有）
     dataset.ug   —— 维吾尔语版本（后端 content_ug，可能还没有）
   渲染时按当前界面语言挑一份，切语言只重画、不重开会话。
   缺目标语言版本时先显示原文 + 语言标记，同时 pvLocalize() 让后端翻译补齐。 */
function pvText(el) {
  const main = el.dataset.main || "";
  // 患者自己说的话、以及那句固定问候：本来就跟界面语言一致，不做挑选。
  if (el.classList.contains("user") || el.classList.contains("pv-greet")) return main;
  if (uiLang === "ug") return el.dataset.ug || main;
  return el.dataset.int || main;
}

/* 这行字是什么语言。按脚本判，不依赖后端字段：旧库里没有 lang 列，
   而"这行字我认不认得"看字本身最准。 */
function textLang(s) {
  if (/[\u0600-\u06ff]/.test(s || "")) return "ug";
  if (/[\u4e00-\u9fff]/.test(s || "")) return "zh";
  return "";
}

function pvRepaint(el) {
  // 固定问候不是后端流水里的一条，正文每次从界面文案现取——切语言就跟着换，
  // 也不会被挂"另一种语言"的徽标（它和当前界面语言永远一致）。
  if (el.classList.contains("pv-greet")) {
    el.dataset.main = t.pvHello || "";
    el.dataset.int = "";
    el.dataset.translated = "1";
  }
  const text = pvText(el);
  const a = el.querySelector(".answer");
  if (a) a.innerHTML = renderRich(text); else el.textContent = text;
  const host = el.querySelector(".bot-main") || el;
  // 有目标语言版本就不打标记；没有才按正文实际语言标出来。
  // 患者自己说的话不打标记——那是他自己写的。
  const has = el.classList.contains("user") || el.classList.contains("pv-greet")
    || (uiLang === "ug" ? !!el.dataset.ug : !!el.dataset.int);
  const lv = has ? "" : textLang(text);
  let tag = host.querySelector(".alang");
  if (lv && lv !== uiLang) {
    if (!tag) {
      tag = document.createElement("span");
      tag.className = "alang";
      host.appendChild(tag);
    }
    tag.textContent = t.stamp(lv);
  } else if (tag) {
    tag.remove();
  }
  // 翻译没完成时正文是原文，得让用户知道为什么，而不是自己猜"为什么看不懂"。
  let warn = host.querySelector(".pv-warn");
  if (el.dataset.translated === "0") {
    if (!warn) {
      warn = document.createElement("div");
      warn.className = "loop-warn tr-warn pv-warn";
      host.appendChild(warn);
    }
    warn.textContent = t.rawFallback;
  } else if (warn) {
    warn.remove();
  }
}

function pvRender(d) {
  const box = $("pvMsgs");
  box.innerHTML = "";
  // 固定问候永远是第一条，但它不在后端流水里（后端只记患者真说过的话
  // 和模型对此的回答），所以每次重画都要补回来。
  box.appendChild(pvGreetEl());
  (d.turns || []).forEach((turn) => {
    const el = document.createElement("div");
    el.dataset.main = turn.content || "";
    el.dataset.int = turn.content_int || "";
    el.dataset.ug = turn.content_ug || (turn.lang === "ug" ? (turn.content || "") : "");
    el.dataset.translated = turn.translated === false ? "0" : "1";
    if (turn.role === "user") {
      el.className = "msg user";
      el.dir = "auto";
    } else {
      el.className = "msg bot";
      el.appendChild(botAvatar());
      const main = document.createElement("div");
      main.className = "bot-main";
      const a = document.createElement("div");
      a.className = "answer";
      a.dir = "auto";
      main.appendChild(a);
      el.appendChild(main);
    }
    pvRepaint(el);      // 复用答案渲染：分点、加粗都按同一套规则走
    box.appendChild(el);
  });
  follow = true;
  scrollToBottom();
  pvSyncSumBtn();
}

/* --------------------------------------------------------- 就诊小结

   预问诊的产物，不是聊天流水的一部分：生成一次、可复制带走，关掉不丢。
   字段由后端约束（chief/duration/…/urgency），前端只负责画和翻译。 */

function pvSumShow(on) {
  const box = $("pvSum");
  if (!box) return;
  box.hidden = !on;
}

function pvSyncSumBtn() {
  const btn = $("btnPvSum");
  if (!btn) return;
  const on = view === "pv" && !!pv.sid;
  btn.hidden = !on;
  if (on) {
    btn.textContent = t.pvSumBtn || "";
    btn.title = (pv.turns || []).length >= 2 ? (t.pvSumBtn || "") : (t.pvSumNeed || "");
  }
}

function pvSumPaint() {
  const s = pvSumData || {};
  const body = $("pvSumBody");
  body.innerHTML = "";
  // 急症/红旗先给一条横幅：这类信息不能只在一行里换个颜色。
  if (s.urgency === "emergency" || (s.red_flags && s.red_flags.length)) {
    const alarm = document.createElement("div");
    alarm.className = "pv-sum-alert";
    const why = (s.red_flags || []).filter(Boolean).join("；");
    alarm.textContent = `${t.pvUrgEmergency}${why ? "：" + why : ""}`;
    body.appendChild(alarm);
  }
  const add = (label, value, cls) => {
    const empty = !value || (Array.isArray(value) && !value.length);
    if (empty) return;
    const row = document.createElement("div");
    row.className = "pv-sum-row" + (cls ? " " + cls : "");
    const k = document.createElement("div");
    k.className = "pv-sum-k";
    k.textContent = label;
    const v = document.createElement("div");
    v.className = "pv-sum-v";
    v.dir = "auto";
    v.textContent = Array.isArray(value) ? value.join("；") : String(value);
    row.append(k, v);
    body.appendChild(row);
  };
  add(t.pvSumChief, s.chief);
  add(t.pvSumDuration, s.duration);
  add(t.pvSumAccompany, s.accompanying);
  add(t.pvSumHistory, s.history);
  if (s.red_flags && s.red_flags.length) {
    const warn = document.createElement("div");
    warn.className = "pv-sum-warn";
    warn.textContent = `${t.pvSumRed}：${s.red_flags.join("；")}`;
    body.appendChild(warn);
  }
  add(t.pvSumDept, s.dept);
  const urgLabel = s.urgency === "emergency" ? t.pvUrgEmergency
    : s.urgency === "24h" ? t.pvUrg24 : t.pvUrgRoutine;
  add(t.pvSumUrgency, urgLabel, "pv-sum-urg is-" + (s.urgency || "routine"));
  add(t.pvSumAdvice, s.advice);
  const foot = document.createElement("p");
  foot.className = "pv-sum-foot";
  foot.textContent = t.pvSumDisclaimer || "";
  body.appendChild(foot);
  $("pvSumCopy").disabled = false;
}

/* 点「就诊小结」先看本地有没有这一场的小结。有就直接画——生成一份要十几秒，
   关掉面板再点一次不该让人再等一遍。只有「重新生成」才真的打模型。 */
function pvSumOpen() {
  if (!pv.sid) return;
  const cached = pvLoadSum(pv.sid);
  // 小结是按生成时的界面语言写的；换语言后缓存不能用，重新生成一份。
  if (cached && cached.__lang === uiLang && cached.__turns === (pv.turns || []).length) {
    pvSumData = cached;
    pvSumShow(true);
    pvSumPaint();
    return;
  }
  pvSumGenerate();
}

async function pvSumGenerate() {
  if (!pv.sid) return;
  pvSumShow(true);
  pvSumData = null;
  $("pvSumTitle").textContent = t.pvSumTitle || "";
  $("pvSumSub").textContent = "";
  $("pvSumBody").textContent = t.pvSumBusy || "…";
  $("pvSumCopy").textContent = t.pvSumCopy || "";
  $("pvSumAgain").textContent = t.pvSumAgain || "";
  $("pvSumCopy").disabled = true;
  try {
    const d = await pvPost("/api/previsit/summary",
      { session_id: pv.sid, ui_lang: uiLang });
    pvSumData = d.summary || {};
    // 记下生成时的对话轮数：之后又聊了几轮，旧小结就自动作废。
    pvSumData.__turns = (pv.turns || []).length;
    pvSumData.__lang = uiLang;
    pvSaveSum(pv.sid, pvSumData);
    pvSumPaint();
  } catch (err) {
    $("pvSumBody").textContent = t.srvErr || "…";
    console.warn("[previsit] summary", err);
  }
}

function pvSumCopyText() {
  const s = pvSumData || {};
  const lines = [t.pvSumTitle];
  const push = (k, v) => {
    if (!v || (Array.isArray(v) && !v.length)) return;
    lines.push(`${k}：${Array.isArray(v) ? v.join("；") : v}`);
  };
  push(t.pvSumChief, s.chief);
  push(t.pvSumDuration, s.duration);
  push(t.pvSumAccompany, s.accompanying);
  push(t.pvSumHistory, s.history);
  push(t.pvSumRed, s.red_flags);
  push(t.pvSumDept, s.dept);
  push(t.pvSumUrgency, s.urgency === "emergency" ? t.pvUrgEmergency
    : s.urgency === "24h" ? t.pvUrg24 : t.pvUrgRoutine);
  push(t.pvSumAdvice, s.advice);
  return lines.join("\n");
}

if ($("btnPvSum")) {
  $("btnPvSum").onclick = pvSumOpen;
  $("pvSumClose").onclick = () => pvSumShow(false);
  $("pvSum").addEventListener("click", (ev) => {
    if (ev.target.dataset && ev.target.dataset.pvsumClose !== undefined) {
      pvSumShow(false);
    }
  });
  $("pvSumAgain").onclick = () => { pvClearSum(); pvSumGenerate(); };
  $("pvSumCopy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(pvSumCopyText());
      $("pvSumCopy").textContent = t.copied || "";
      setTimeout(() => { $("pvSumCopy").textContent = t.pvSumCopy || ""; }, 1500);
    } catch (err) {
      console.warn("[previsit] copy", err);
    }
  };
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !$("pvSum").hidden) pvSumShow(false);
  });
}

/* --------------------------------------------------------- 体质自测

   8 题四选一，每个选项对应一种体液（次序固定：胆液质/血液质/黏液质/黑胆质），
   选完按计数给倾向。题库与维语文案在 /quiz.json，前端只计分和渲染——
   内容改版不用动代码，也不把 8 段文案塞进这一屏的逻辑里。 */

let quizData = null;
let quizPicked = {};
let quizTop = 0;

function quizShow(on) {
  const box = $("quiz");
  if (!box) return;
  box.hidden = !on;
}

function qLang(obj) {
  return (obj && (obj[uiLang] || obj.zh)) || "";
}

async function openQuiz() {
  quizShow(true);
  $("quizSub").textContent = "";
  $("quizBody").textContent = "…";
  try {
    if (!quizData) {
      const r = await fetch("/quiz.json", { cache: "no-store" });
      if (!r.ok) throw new Error("HTTP " + r.status);
      quizData = await r.json();
    }
    quizIntro();
  } catch (err) {
    $("quizBody").textContent = t.srvErr || "…";
    console.warn("[quiz]", err);
  }
}

function quizIntro() {
  const c = quizData.chrome;
  $("quizTitle").textContent = qLang(c.title);
  $("quizSub").textContent = "";
  $("quizBody").innerHTML = "";
  const p = document.createElement("p");
  p.className = "quiz-intro";
  p.textContent = qLang(c.intro);
  $("quizBody").appendChild(p);
  $("quizMain").hidden = false;
  $("quizMain").textContent = qLang(c.start);
  $("quizMain").onclick = quizStart;
  $("quizAgain").hidden = true;
}

function quizStart() {
  const c = quizData.chrome;
  quizPicked = {};
  $("quizSub").textContent = "";
  $("quizBody").innerHTML = "";
  quizData.questions.forEach((q, i) => {
    const block = document.createElement("div");
    block.className = "quiz-q";
    const h = document.createElement("p");
    h.className = "quiz-qt";
    h.textContent = `${i + 1}. ${qLang(q.q)}`;
    block.appendChild(h);
    q.opts.forEach((opt, j) => {
      const lab = document.createElement("label");
      lab.className = "quiz-opt";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = `quiz-q${i}`;
      input.value = String(j);
      input.onchange = () => { quizPicked[i] = j; };
      const span = document.createElement("span");
      span.textContent = qLang(opt);
      lab.append(input, span);
      block.appendChild(lab);
    });
    $("quizBody").appendChild(block);
  });
  $("quizMain").textContent = qLang(c.submit);
  $("quizMain").onclick = quizResult;
  $("quizAgain").hidden = true;
}

function quizResult() {
  const c = quizData.chrome;
  if (Object.keys(quizPicked).length < quizData.questions.length) {
    $("quizSub").textContent = qLang(c.need);
    return;
  }
  const counts = quizData.types.map(() => 0);
  Object.values(quizPicked).forEach((j) => { counts[j] += 1; });
  quizTop = counts.indexOf(Math.max(...counts));
  $("quizSub").textContent = "";
  $("quizBody").innerHTML = "";

  const res = document.createElement("div");
  res.className = "quiz-result";
  const title = document.createElement("p");
  title.className = "quiz-rt";
  title.textContent = `${qLang(c.result)}：${qLang(quizData.types[quizTop].name)}`;
  res.appendChild(title);

  const total = quizData.questions.length;
  quizData.types.forEach((ty, i) => {
    const row = document.createElement("div");
    row.className = "quiz-bar" + (i === quizTop ? " is-top" : "");
    const k = document.createElement("span");
    k.className = "quiz-bar-k";
    k.textContent = qLang(ty.name);
    const track = document.createElement("span");
    track.className = "quiz-bar-v";
    const fill = document.createElement("i");
    fill.style.width = `${Math.round((counts[i] / total) * 100)}%`;
    track.appendChild(fill);
    const n = document.createElement("span");
    n.className = "quiz-bar-n";
    n.textContent = String(counts[i]);
    row.append(k, track, n);
    res.appendChild(row);
  });

  const ah = document.createElement("p");
  ah.className = "quiz-ah";
  ah.textContent = qLang(c.advice);
  res.appendChild(ah);
  const ul = document.createElement("ul");
  ul.className = "quiz-advice";
  quizData.types[quizTop].advice.forEach((a) => {
    const li = document.createElement("li");
    li.textContent = qLang(a);
    ul.appendChild(li);
  });
  res.appendChild(ul);
  const dis = document.createElement("p");
  dis.className = "quiz-dis";
  dis.textContent = qLang(c.disclaimer);
  res.appendChild(dis);

  $("quizBody").appendChild(res);
  $("quizMain").textContent = qLang(c.ask);
  $("quizMain").onclick = quizAsk;
  $("quizAgain").hidden = false;
  $("quizAgain").textContent = qLang(c.again);
  $("quizAgain").onclick = quizStart;
}

function quizAsk() {
  const ty = quizData.types[quizTop];
  const text = qLang(ty.ask);
  quizShow(false);
  if (view !== "med") switchView("med");
  $("q").value = text;
  autosize();
  syncSend();
  focusInput();
}

if ($("btnQuiz")) {
  $("btnQuiz").onclick = openQuiz;
  $("quizClose").onclick = () => quizShow(false);
  $("quiz").addEventListener("click", (ev) => {
    if (ev.target.dataset && ev.target.dataset.quizClose !== undefined) {
      quizShow(false);
    }
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !$("quiz").hidden) quizShow(false);
  });
}

function pvFail(err) {
  const el = document.createElement("div");
  el.className = "msg bot";
  el.appendChild(botAvatar());
  const main = document.createElement("div");
  main.className = "bot-main";
  const a = document.createElement("div");
  a.className = "answer err";
  a.dir = "auto";
  // 只显示本地化的那句话。以前尾巴上挂着「（HTTP 503）」——维语界面上给患者
  // 看一个英文状态码，等于把运维细节端到看不懂它的人面前。状态码进控制台。
  console.warn("[previsit]", err);
  a.textContent = t.pvFailed;
  main.appendChild(a);
  el.appendChild(main);
  $("pvMsgs").appendChild(el);
  scrollToBottom();
}



function altLang() {
  return (info && info.alt && info.alt.lang) || "zh";
}

/* 语言切换做成两颗并排的按钮，当前语言高亮。
   以前是一颗按钮、文字写"点了会变成的那种语言"——用户看到"中文"两个字，
   分不清这是现在的语言还是要切去的语言，这是最基本的信息缺失。 */
function renderLangSwitch() {
  const box = $("langSwitch");
  if (!box || !info) return;
  box.innerHTML = [info.lang, altLang()].map((code) =>
    `<button type="button" data-lang="${esc(code)}"`
    + ` class="${code === uiLang ? "on" : ""}"`
    + ` title="${esc(LANG_NAME[code] || code)}">`
    + `${esc(LANG_NAME[code] || code)}</button>`).join("");
}

/* 正文主体是不是中文。按字符数判，不按 al 标记判：历史记录里躺着一批
   al=ug 但正文中文的存量数据（翻译失败时旧代码照抄了 meta 里的目标语言），
   只认标记就会整条漏掉——用户在老会话里看到的中文就是这么来的。 */
function saysChinese(text) {
  const s = String(text || "");
  const han = (s.match(/[\u3400-\u9fff]/g) || []).length;
  const uy = (s.match(/[\u0600-\u06ff]/g) || []).length;
  return han > 20 && han > uy * 2;
}
/* 短文本（"肚子疼"才三个字）不能用 saysChinese 的 20 字门槛：
   问题气泡和历史标题都是短句，只要有维语字母、且比汉字多，就算已是维语。 */
function saysUyghur(text) {
  const s = String(text || "");
  const han = (s.match(/[\u3400-\u9fff]/g) || []).length;
  const uy = (s.match(/[\u0600-\u06ff]/g) || []).length;
  return uy > 0 && uy > han;
}
/* 用户问题与会话标题也要按界面语言挑文本，和答案走同一条约定：
   同一句话换文本，不重问模型。中文提问补译出 qu / tu；维语提问时后端
   会把检索用的中文词回传（qd.used），存成 qzh / tzh 给中文界面用。 */
function questionText(m) {
  return uiLang === "ug" ? (m.qu || m.q) : (m.qzh || m.q);
}
function titleText(c) {
  const raw = c.title || "";
  return uiLang === "ug" ? (c.tu || raw) : (c.tzh || raw);
}

/* ------------------------------------------------------------ 老会话兜底
   新版在提问收尾就把译文写好落盘，切语言纯渲染。但升级前生成的老会话没有
   译文，仍会显示中文。这里做一件事：切到维语时若发现老会话缺译文，打一次
   请求把译文补齐落盘（服务端缓存已命中则毫秒返回），此后同样是纯渲染。
   和旧架构的区别：它只在打开老会话时跑一次，不参与每次切语言、没有 busy
   状态机、没有重试循环、没有看门狗——切语言主路径永远不碰网络。 */
const legacyDone = new Set();
const legacyFailAt = {};
async function ensureLegacyTranslation() {
  if (uiLang !== 'ug') return;
  const chat = currentChat();
  if (!chat || !chat.msgs || !chat.msgs.length) return;
  const key = chat.id || chat.at;
  if (legacyDone.has(key)) return;
  // 失败不永久判死：过一会儿再切回来可以重试。15 秒内的往返切换不重复打请求，
  // 也不会出现"失败一次，这份会话永远半屏中文"。
  if (Date.now() - (legacyFailAt[key] || 0) < 15000) return;
  const texts = [], slots = [];
  chat.msgs.forEach((m) => {
    if (m.a && !m.ug) { texts.push(m.a); slots.push((v) => { m.ug = v; }); }
    // 和 paintAnswer 对齐：中文界面显示的是草稿，维语界面该拿草稿的译文。
    if (m.d && !m.dug && m.d !== m.a) {
      texts.push(m.d); slots.push((v) => { m.dug = v; });
    }
    if (m.q && !m.qu) { texts.push(m.q); slots.push((v) => { m.qu = v; }); }
  });
  if (chat.title && !chat.tu) {
    texts.push(chat.title); slots.push((v) => { chat.tu = v; });
  }
  chat.msgs.forEach((m) => (m.cit || []).forEach((x) => {
    ['doc_title', 'heading_path', 'preview'].forEach((f) => {
      const raw = x[f];
      if (!raw || x['_u_' + f]) return;
      const v = f === 'preview' ? String(raw).slice(0, 600) : raw;
      texts.push(v); slots.push((out) => { x['_u_' + f] = out; });
    });
  }));
  if (!texts.length) { legacyDone.add(key); return; }
  // 补译要经小牛（限流 5 次/秒），几十条就是好几秒。切了语言却一直还是中文，
  // 用户只会认为"切换没生效"，于是反复点。这里明说正在译——和预问诊
  // pvLocalize 用同一行提示，全站只有一种"翻译中"的说法。
  // 正在生成时不抢 status：那一行正显示 drafting / translating。
  const quiet = busy;
  const busyText = t.translating;
  if (!quiet) { $("status").hidden = false; $("status").textContent = busyText; }
  try {
    const res = await fetch('/api/answer/localize', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ texts: texts.slice(0, 64) }),
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const d = await res.json();
    const outs = d.translations || [];
    let ok = 0;
    outs.forEach((v, i) => { if (v && slots[i]) { slots[i](v); ok++; } });
    if (!ok) throw new Error('无译文返回');
    saveChats();
    if (uiLang === 'ug') repaintAll();
    legacyDone.add(key);
  } catch (e) {
    // 失败不能静默：用户看到的仍是一片中文，以为是切语言失败。明确说一句，
    // 2.6 秒后自己收掉（15 秒后再切回来会自动重试）。
    legacyFailAt[key] = Date.now();
    if (!quiet) {
      const failText = t.trFail;
      $("status").hidden = false;
      $("status").textContent = failText;
      setTimeout(() => {
        // 只关自己写的那行，别把别人正在显示的生成状态一起关掉。
        if ($("status").textContent === failText) $("status").hidden = true;
      }, 2600);
    }
  } finally {
    // 成功路径收掉"正在译"；失败路径上面已经把文案换掉，这里不会误关。
    if (!quiet && $("status").textContent === busyText) $("status").hidden = true;
  }
}


/* 整页一次重画：正文 + 来源 + 用户气泡 + 侧栏标题，缺一不可。
   切语言、补译落地都走这一条，绝不逐条刷。 */
function repaintAll() {
  repaintBots();
  repaintUsers();
  renderSessions();
}

/* 按当前语言重画所有已完成的答案（切语言、补译回来都走这一条） */
function repaintBots() {
  document.querySelectorAll("#msgs .msg.bot").forEach((bot) => {
    // bot._rec 就是会话记录里的那个对象：补译写回 m.ug 后这里必须同步到
    // dataset，否则 paintAnswer 还是拿旧 main 画，用户看到"译好了却没换"。
    const rec = bot._rec;
    if (rec) {
      // 有中文草稿时屏幕上显示的是草稿，维语侧就该换成草稿的译文；
      // 直接拿 rec.ug 会译成另一段文字，用户看到"切了语言但内容对不上"。
      const wantUg = (bot.dataset.draft && rec.dug) ? rec.dug : rec.ug;
      if (wantUg) bot.dataset.ug = wantUg;
    }
    const el = bot.querySelector(".answer");
    if (el && !el.classList.contains("err")) {
      armTrTimeout(bot);       // 先清旧闹钟/旧超时标记，再按当前状态重画
      paintAnswer(bot, el);
      relabelBot(bot);
    }
  });
}

function setLangMode(on) {
  if (on === altMode) return;
  altMode = on;
  uiLang = on ? altLang() : info.lang;
  // 记住这次的选择：下次打开别再按浏览器语言猜一遍。
  try { localStorage.setItem(LANG_KEY, uiLang); } catch (e) { /* 隐私模式忽略 */ }
  t = T[uiLang] || T[info.lang];
  applyChrome();          // 内含 renderLangSwitch：高亮跟着走
  rdRelabel();            // 阅读器开着时，位置与按钮文案跟着换语言
  // 小结是"按当时语言生成的一份文本"，切语言后不混着显示，关掉重开。
  if ($("pvSum")) pvSumShow(false);
  // 切语言就是纯渲染：译文在提问收尾时由后端 localized 事件一次备好、
  // 已写进本地会话记录，这里只是从 rec 里换一份文本重画，零网络零等待。
  // 老会话（升级前生成的、没有译文）见下方 legacy 兜底，不影响这条主路。
  repaintAll();
  ensureLegacyTranslation();
  // 预问诊气泡也按新语言重挑一份文本重画。**不重开会话、不清空、不重发请求**
  // ——和上面那个答案区的循环是同一件事。以前这里是"换语言就 pv.gen++ 重开
  // 一场"，那等于给预问诊单开一套语言系统：界面切个语言，患者的病史全没了。
  document.querySelectorAll("#pvMsgs .msg").forEach(pvRepaint);
  // 切到维语时，缺维语版本的气泡交给后端翻译补齐（异步，不挡输入）。
  if (view === "pv") pvLocalize();
  scrollToBottom(true);
}

/* ------------------------------------------------------------ 滚动 */

function atBottom() {
  const el = $("chat");
  return el.scrollHeight - el.scrollTop - el.clientHeight < 72;
}

function syncToBottom() {
  $("toBottom").hidden = follow;
}

function scrollToBottom(force = false) {
  if (force) follow = true;
  if (!follow) return;
  const el = $("chat");
  // 不用 smooth：流式期间每帧都触发，平滑动画会互相打断，看着像卡顿
  el.scrollTop = el.scrollHeight;
  syncToBottom();
}

$("chat").addEventListener("scroll", () => {
  const now = atBottom();
  if (now !== follow) { follow = now; syncToBottom(); }
}, { passive: true });

$("toBottom").onclick = () => {
  follow = true;
  syncToBottom();
  $("chat").scrollTo({ top: $("chat").scrollHeight, behavior: "smooth" });
};

/* ------------------------------------------------------------ 引用与复制 */

document.addEventListener("click", (e) => {
  const btn = e.target.closest(".cite");
  if (btn) {
    const bot = btn.closest(".msg.bot");
    const det = bot && bot.querySelector(".srcs");
    if (!det) return;
    det.open = true;
    // 区间牌（1–5）带 data-ns：它代表不止一条依据，五条来源行都得亮起来。
    // 单牌只有 data-n，走同一条路（want 里就一个数）。
    const want = String(btn.dataset.ns || btn.dataset.n || "").split(",")
      .map((x) => x.trim()).filter(Boolean);
    const hit = [];
    det.querySelectorAll(".src-item").forEach((it) => {
      const ns = (it.dataset.ns || it.dataset.n || "").split(",").map((x) => x.trim());
      if (ns.some((n) => want.includes(n))) hit.push(it);
    });
    if (!hit.length) return;
    hit[0].scrollIntoView({ block: "nearest", behavior: "smooth" });
    hit.forEach((item) => {
      item.classList.remove("flash");
      void item.offsetWidth;        // 强制回流，同一元素连点也能重播动画
      item.classList.add("flash");
    });
    setTimeout(() => hit.forEach((item) => item.classList.remove("flash")), 1600);
    return;
  }

  const cp = e.target.closest(".copy");
  if (cp) {
    const bot = cp.closest(".msg.bot");
    const ans = bot && bot.querySelector(".answer");
    const text = (ans && ans.innerText) || "";
    if (!text) return;
    copyText(text).then((ok) => {
      if (!ok) return;
      const old = cp.textContent;
      cp.textContent = t.copied;
      cp.classList.add("done");
      setTimeout(() => { cp.textContent = old; cp.classList.remove("done"); }, 1600);
    });
  }
});

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // 非安全上下文（局域网 http）拿不到 clipboard API，退回选中复制
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.cssText = "position:fixed;left:-9999px;top:0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

/* ------------------------------------------------------------ 提问 */

/* 把后端抛上来的异常文本变成用户能读的一句话。
   "RuntimeError: 连接被拒绝" 对终端用户毫无意义，但完全吞掉又会让
   运维无从定位——所以短提示 + 完整原因放 title。 */
function friendly(err) {
  const raw = String((err && err.message) || err || "");
  if (!raw) return { msg: t.error, detail: "" };
  if (/LLM\s*返回\s*\d{3}|HTTP\s*\d{3}/.test(raw)) return { msg: t.srvErr, detail: raw };
  if (/连接失败|ConnectError|10061|Connection/i.test(raw)) return { msg: t.modelErr, detail: raw };
  if (/Failed to fetch|NetworkError|load failed/i.test(raw)) return { msg: t.netErr, detail: raw };
  return { msg: t.error, detail: raw };
}

/* 挂一条错误气泡：短的给用户，完整的给鼠标悬停 */
function errorBubble(bot, raw) {
  const f = friendly(raw);
  bot.dataset.raw = String(raw || "");
  // 失败配色只挂在内容列上：头像留在左边，不要跟着变成一整块砖橙。
  const main = bot.querySelector(".bot-main") || bot;
  main.classList.add("failed");
  main.innerHTML = `<div class="answer err" dir="auto"></div>`;
  const el = main.querySelector(".answer");
  el.textContent = f.msg;
  if (f.detail) el.title = f.detail;
}

async function send() {
  const q = $("q").value.trim();
  if (!q || busy) return;
  // 预问诊走另一条链路：同一个输入框、同一颗发送键，只是请求打到 /previsit。
  if (view === "pv") return pvSend(q);
  const chat = ensureChat(q);
  $("welcome").hidden = true;
  $("main").classList.remove("empty");
  $("chat").classList.remove("empty");
  busy = true;
  ctrl = new AbortController();
  syncSend();
  $("q").value = "";
  autosize();
  follow = true;                 // 自己刚发的问题，一定跟到底
  syncToBottom();
  renderSessions();

  const user = bubble("user");
  user.textContent = q;
  const { bot, main } = botRow();
  // 注意：bot 行不能带 dir=auto——徽标是维语文本时整行会被解析成 RTL，
  // flex 一翻，头像就跑到右边去了。方向只由 answer 等文本块自己的 dir=auto 决定。
  $("msgs").appendChild(bot);
  main.innerHTML = `<div class="answer streaming" dir="auto"></div>`;
  const answerEl = main.querySelector(".answer");
  activeAnswer = answerEl;
  const metaEl = document.createElement("div");
  metaEl.className = "thinking";
  metaEl.textContent = t.searching;
  main.appendChild(metaEl);
  scrollToBottom();

  const started = Date.now();
  // 阶段文案带秒表。检索（含 CPU 精排）以前是静默的 3 秒，同一个"正在检索…"
  // 一直挂着，用户分不清"它卡住了"和"它在算"——秒表是这两者唯一的分界线。
  let statusTick = null;
  let statusAt = Date.now();
  let statusLabel = "";
  const showStatus = (s) => {
    if (s !== statusLabel) {
      statusLabel = s;
      statusAt = Date.now();
    }
    // 重绘必须读 statusLabel 这个外部变量，不能读参数 s：定时器只创建一次，
    // 早先写成 `${s}` 时，闭包一直握着一开始那句"正在检索…"，后面无论切到
    // 哪个阶段都会在 200ms 内被覆写回去——秒表照走，文案永远停在第一步。
    const paint = () => {
      const el = (Date.now() - statusAt) / 1000;
      $("status").textContent = el >= 0.5
        ? `${statusLabel} ${el.toFixed(1)}s` : statusLabel;
    };
    $("status").hidden = false;
    paint();
    if (!statusTick) statusTick = setInterval(paint, 200);
  };
  const stopStatus = () => {
    if (statusTick) clearInterval(statusTick);
    statusTick = null;
    $("status").hidden = true;
  };
  showStatus(t.searching);

  let acc = "";
  let finalCit = [];
  // done 之后译文还在 SSE 里陆续到达。这几项必须留在闭包里：按"末条消息"
  // 去找会把译文串到用户趁翻译期间发的下一句上；旧流 finally 也不该去停
  // 新一轮的状态灯（那会把正在生成的下一问误标成已结束）。
  let settledRec = null;
  let usedDraft = false;

  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: q,
        session_id: sessionId,
        history: history.slice(-6),
        // 答案语言 = 右上角高亮的语言。把界面语言随请求发下去，
        // 后端才不会按"它猜的提问语种"作答（猜错一次就是满屏错语言）。
        ui_lang: uiLang,
        // 检索范围：med = 维医语料，classic = 古籍。不传就是整库——
        // 这里必须传，否则顾客在"古籍问答"里问一句，拿回的可能是临床指南。
        corpus: view,
      }),
      signal: ctrl.signal,
    });
    if (!res.ok) throw new Error("HTTP " + res.status);

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const raw = buf.slice(0, i);
        buf = buf.slice(i + 2);
        handle(raw);
      }
    }
  } catch (err) {
    if (err.name !== "AbortError") errorBubble(bot, err);
  } finally {
    // done 里已经收过尾。localized 可能还要几十秒才到；这段时间用户能发下一句，
    // 旧流的 finally 若照常跑，会把新一轮的锁和状态灯一并清掉——表现就是
    // "下一问还在生成，按钮已经能点、状态已经消失"。只在没收到 done 时兜底。
    if (!settledRec) {
      busy = false;
      ctrl = null;
      stopStatus();
      syncSend();
    }
    const st = bot.querySelector(".answer.streaming");
    if (st) st.classList.remove("streaming");
    if (activeAnswer === answerEl) activeAnswer = null;
  }

  function handle(raw) {
    const ev = parseEvent(raw);
    if (!ev) return;
    if (ev.event === "progress") {
      // 服务端在同步检索前 / 检索完各推一条阶段；用本地化文案，不收服务端 label。
      const stg = (ev.data || {}).stage;
      const label = stg === "retrieving" ? t.searching : t.thinking;
      showStatus(label);
      metaEl.textContent = label;
      return;
    }
    if (ev.event === "query") {
      const qd = ev.data || {};
      if (qd.translated) {
        // 维语状态 + 中文检索词拼在一句话里会被双向算法重排成乱序（"倒着的"）。
        // 中文检索词用 <bdi dir="ltr"> 单独隔离，位置就钉死了。
        metaEl.innerHTML = `${esc(t.translated)}`
          + ` <bdi dir="ltr" class="q-zh">${esc(qd.used || "")}</bdi>`;
        showStatus(t.translated);
        bot.dataset.q = qd.used;
        // 维语提问的中文检索词也留一份：切到中文界面时用它显示问题，
        // 同一句话换文本，检索仍按原文走。
        bot.dataset.qzh = qd.used || "";
      } else if (qd.src && qd.dst && qd.src !== qd.dst) {
        // 该翻却没翻：模型报错、译文被判废、或两次都被判废。以前这里什么
        // 都不写，用户只看到"答案答非所问"，完全不知道检索用的是维语原文。
        metaEl.textContent = t.trFailed;
        bot.dataset.trFail = "1";
      }
      return;
    }
    if (ev.event === "stage") {
      const st = ev.data || {};
      showStatus(st.stage === "translating" ? t.translating : t.drafting);
      metaEl.textContent = st.stage === "translating" ? t.translating : t.drafting;
      // 中文草稿在译文开始流式之前就已完整生成。中文界面下直接上屏，
      // 不让用户盯着一段维吾尔语干等十几秒。
      if (st.stage === "translating" && st.draft) {
        bot.dataset.draft = st.draft;
        registerDraft(bot, answerEl);
      }
      return;
    }
    if (ev.event === "meta") {
      finalCit = (ev.data && ev.data.citations) || [];
      // 这一问的答案是用哪种语言写的。记在气泡上而不是 rec 里，
      // 是因为流式期间就会切语言，收尾时得知道"这条当时是按谁答的"。
      bot.dataset.alang = (ev.data && ev.data.answer_lang) || uiLang;
      showStatus(t.thinking);
      metaEl.textContent = t.thinking;
      return;
    }
    if (ev.event === "delta") {
      acc += ev.data.text || "";
      // 主文进度记在 dataset 上：切到中文后模型继续吐维语也不会把原稿冲掉，
      // 切回来能立刻还原到最新进度，而不是点击那一刻的快照。
      bot.dataset.main = acc;
      paintAnswer(bot, answerEl);
      metaEl.textContent = t.thinking;
      scrollToBottom();
      return;
    }
    if (ev.event === "error") {
      errorBubble(bot, ev.data && ev.data.message);
      return;
    }
    if (ev.event === "done") {
      const d = ev.data || {};
      // 后端做了确定性的收尾清理（剪掉「总之/综上所述」总结段与检索报告句）。
      // 流式期间那几个字已经上屏，这里必须同步掉，否则当场看到的和刷新后
      // 从历史里读到的不一样。
      if (typeof d.answer === "string" && d.answer && d.answer !== acc) {
        acc = d.answer;
        bot.dataset.main = acc;
        paintAnswer(bot, answerEl);
      }
      // 两段式翻译可能只成了一部分，甚至四招全落空退回中文原稿；直接模式下
      // 模型也可能没听话吐中文。两种情况 meta 里的 answer_lang 都还写着目标
      // 语言（维语），照抄就变成「维语作答」的戳挂在一屏中文上，而补译链按
      // al=zh 筛选时会跳过这条——这就是"界面切了维语、答案还是中文"的根因。
      const han = (acc.match(/[\u3400-\u9fff]/g) || []).length;
      const uy = (acc.match(/[\u0600-\u06ff]/g) || []).length;
      const wrongLang = bot.dataset.alang === "ug" && han > 20 && han > uy * 2;
      // answer_translated=false 也可能是「部分段落没译出」：那时正文主体已经
      // 是维语，整条换回中文再去补译只会让用户看一遍「维语→中文→维语」的
      // 闪烁，还白等一轮翻译。只有正文主体确实是中文时才走补译链。
      const trBad = wrongLang || (d.answer_translated === false && han >= uy);
      if (trBad && typeof d.draft === "string" && d.draft.trim()) {
        // 半中半维的正文没法整段补译；换回完整中文原稿，让补译链翻一份干净源。
        acc = d.draft;
        bot.dataset.main = acc;
        paintAnswer(bot, answerEl);
      }
      const st = bot.querySelector(".answer.streaming");
      if (st) st.classList.remove("streaming");
      metaEl.remove();
      // 记下最终显示的是正文还是草稿：后面 localized 到达时要据此挑译文。
      usedDraft = trBad;
      const rec = {
        q,
        // 维语提问时后端回传的中文检索词；中文界面用它显示同一个问题。
        qzh: bot.dataset.qzh || "",
        a: acc,
        d: d.draft || bot.dataset.draft || "",
        ev: d.evidence || "",
        cit: d.citations || finalCit,
        ms: Date.now() - started,
        // 检索 / 生成各花多少。以前只有一个总时长，用户看到 8 秒没法判断
        // 该怪检索还是该怪模型——而这两件事的处置方式完全不同。
        tm: d.timings_ms || null,
        loop: !!d.loop_truncated,
        // 两种"翻译没成"分开记：问题没译（检索按原文，召回可能不准）和
        // 答案没译（正文是看不懂的中文）严重程度不同，提示语也不同。
        trq: bot.dataset.trFail === "1",
        tra: d.answer_translated === false,
        // 这条答案实际用的语言。切到另一种界面语言时，正文不会被本地"翻译"，
        // 与其让用户对着一段看不懂的文字，不如在底下写清楚它是什么语言。
        al: trBad ? "zh" : (bot.dataset.alang || uiLang),
        // assistant 消息 id：反馈按它关联。前端不再需要别的信息，
        // 但少了它，这条答案就永远标注不上（也就等于白写了库）。
        mid: d.message_id || null,
      };
      decorateBot(bot, answerEl, rec);
      if (acc.trim()) {
        chat.msgs.push(rec);
        settledRec = rec;             // localized 只认这一条，不按"末条消息"猜
        user._rec = rec;              // 补译 / 切语言后重画这一条问题气泡
        if (rec.qzh && chat.title && !chat.tzh) chat.tzh = rec.qzh;
        saveChats();
        renderSessions();
        history.push({ role: "user", content: q },
                     { role: "assistant", content: acc });
      }
      scrollToBottom();
      // 答案已经落盘——立刻解除输入锁。后面的 localized 译文是后台事件，
      // 不该让用户为了等翻译（最长 60 秒）连下一句都发不出去。
      stopStatus();
      busy = false;
      ctrl = null;
      syncSend();
    }
    if (ev.event === "localized") {
      // 后端在提问收尾把这一轮所有中文一次翻好推过来。收到即写进本地记录：
      // 之后切语言就是从 rec 里换文本渲染，零网络、零等待。
      const L = ev.data || {};
      const rec = settledRec;
      if (!rec) return;   // done 没到 / 这条没落盘，宁可丢弃也不串到下一句
      let changed = false;
      // 维语界面按 paintAnswer 的口径显示：有草稿就用草稿译文，否则用正文译文。
      const ugText = (usedDraft && L.dug) ? L.dug : L.ug;
      if (ugText && !rec.ug) { rec.ug = ugText; changed = true; }
      if (L.dug && !rec.dug) { rec.dug = L.dug; changed = true; }
      if (L.qu && !rec.qu) { rec.qu = L.qu; changed = true; }
      if (L.tu && chat.title && !chat.tu) { chat.tu = L.tu; changed = true; }
      Object.entries(L.cit || {}).forEach(([gi, fields]) => {
        const c = (rec.cit || [])[Number(String(gi).replace(/^cit/, ""))];
        if (!c) return;
        Object.entries(fields).forEach(([f, v]) => {
          const key = "_u_" + f;
          if (v && !c[key]) { c[key] = v; changed = true; }
        });
      });
      if (changed) {
        saveChats();
        if (uiLang === "ug") repaintAll();
      }
    }
  }
}

function parseEvent(raw) {
  let event = "message";
  const dataLines = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event: ")) event = line.slice(7).trim();
    else if (line.startsWith("data: ")) dataLines.push(line.slice(6));
  }
  if (!dataLines.length) return null;
  const joined = dataLines.join("\n");
  try {
    return { event, data: JSON.parse(joined) };
  } catch {
    return { event, data: joined };
  }
}
