# -*- coding: utf-8 -*-
"""重排后的页脚统一：章节名 + 页码。"""
import re
from pathlib import Path

D = Path("KnowTune项目功能介绍/slides_new")
MAP = {
    "02": ("01 系统概览", "02"),
    "04": ("01 系统概览", "04"),
    "05": ("01 系统概览", "05"),
    "07": ("02 后台能力", "07"),
    "08": ("02 后台能力", "08"),
    "09": ("02 后台能力", "09"),
    "11": ("03 前台板块", "11"),
    "12": ("03 前台板块", "12"),
    "13": ("03 前台板块", "13"),
    "14": ("03 前台板块", "14"),
    "15": ("04 现状与计划", "15"),
    "16": ("04 现状与计划", "16"),
    "17": ("04 现状与计划", "17"),
}

for no, (chapter, page) in MAP.items():
    p = D / f"{no}.slide"
    s = p.read_text(encoding="utf-8")
    s2 = re.sub(r">0\d [^<]{0,12}　\|　KnowTune · 第三次项目汇报<",
                f">{chapter}　|　KnowTune · 第三次项目汇报<", s)
    repl = "fontFamily: 'Arial' }}>" + page + "</Text>"
    s2 = re.sub(r"fontFamily: 'Arial' \}\}>(\d\d)</Text>", repl, s2)
    if s2 != s:
        p.write_text(s2, encoding="utf-8")
    print(no, "->", chapter, page, "ok" if s2 != s else "nochange")
