"""Splits text into the words that the lexicon is matched on.

A word is a run of letters, a number is a run of digits (with a dot or comma
between two digits kept inside it, and "50 000" read as one number), and every
Chinese or Japanese character is a word of its own. Everything else separates
words. Used on the rule files and on unmasked text, so both are split the same
way. Offsets are code points. Linear in the length of the text.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from functools import lru_cache
from importlib.resources import files


class Token:
    """One word or number, as a code-point range of the text it came from."""

    __slots__ = ("text", "start", "end", "number", "money", "percent", "mult", "after_break", "after_pause")

    def __init__(
        self,
        text: str,
        start: int,
        end: int,
        number: bool,
        money: bool,
        percent: bool,
        mult: bool,
        after_break: bool,
        after_pause: bool,
    ) -> None:
        #: The word, with "ё" read as "е" so that both spellings match.
        self.text = text
        self.start = start
        self.end = end
        #: True for a run of digits.
        self.number = number
        #: A number with a currency sign next to it ("$300", "300 €", "500元").
        self.money = money
        #: A number followed by "%".
        self.percent = percent
        #: A number glued to "x", "х" or "×" ("x10", "10x").
        self.mult = mult
        #: A sentence break stands between this token and the one before.
        self.after_break = after_break
        #: A pause (a comma, a colon, a dash, a bracket, a quotation mark, an
        #: emoji) or a sentence break stands before this token.
        self.after_pause = after_pause

    def __repr__(self) -> str:
        return f"Token({self.text!r}, {self.start}, {self.end})"


@lru_cache(maxsize=1)
def _alnum() -> tuple[list[int], list[int], str]:
    data = json.loads(files("targa_wording").joinpath("_unicode.json").read_text(encoding="utf-8"))
    starts = [a for a, _ in data["alphanumeric"]]
    ends = [b for _, b in data["alphanumeric"]]
    return starts, ends, data["unicode_version"]


def unicode_version() -> str:
    return _alnum()[2]


def is_alphanumeric(c: str) -> bool:
    """As Rust's ``char::is_alphanumeric``: Alphabetic or Numeric, from the
    bundled table so that every Python version agrees."""
    cp = ord(c)
    if cp < 0x80:
        return c.isalnum()
    starts, ends, _ = _alnum()
    i = bisect_right(starts, cp) - 1
    return i >= 0 and cp <= ends[i]


#: Rust's ``char::is_whitespace``: the White_Space property.
WHITE_SPACE = frozenset(
    "\t\n\x0b\x0c\r \x85\xa0        "
    "        　"
)


def is_whitespace(c: str) -> bool:
    return c in WHITE_SPACE


def split_whitespace(s: str) -> list[str]:
    """As Rust's ``str::split_whitespace``."""
    out: list[str] = []
    word: list[str] = []
    for c in s:
        if c in WHITE_SPACE:
            if word:
                out.append("".join(word))
                word = []
        else:
            word.append(c)
    if word:
        out.append("".join(word))
    return out


def is_emoji(c: str) -> bool:
    """Emoji and pictographs: one word each, so that rules can name them."""
    cp = ord(c)
    return 0x1F300 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF or 0x1F000 <= cp <= 0x1F2FF


def is_han(c: str) -> bool:
    """Chinese characters, kana and the CJK compatibility block: one word each."""
    cp = ord(c)
    return (
        0x3040 <= cp <= 0x30FF  # Hiragana, Katakana
        or 0x3400 <= cp <= 0x4DBF  # CJK Extension A
        or 0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
        or 0x20000 <= cp <= 0x3134F  # CJK Extensions B to G
    )


def _is_digit(c: str) -> bool:
    return "0" <= c <= "9"


def _is_letter(c: str) -> bool:
    if c < "\x80":
        return c.isalpha()
    return not is_han(c) and not is_emoji(c) and is_alphanumeric(c)


_MARKS = (
    (0x0300, 0x036F),
    (0x0483, 0x0489),
    (0x0591, 0x05C7),
    (0x0610, 0x061A),
    (0x064B, 0x065F),
    (0x0900, 0x0DFF),
    (0x1AB0, 0x1AFF),
    (0x1DC0, 0x1DFF),
    (0x20D0, 0x20FF),
    (0xFE20, 0xFE2F),
)


def _is_mark(c: str) -> bool:
    """A combining mark that belongs to the letter before it (Devanagari vowel
    signs and the like)."""
    cp = ord(c)
    if cp < 0x300:
        return False
    return any(a <= cp <= b for a, b in _MARKS) and not is_alphanumeric(c)


_BREAKS = frozenset(".!?;\n\r…。！？；|")

#: Signs written next to a sum of money.
CURRENCY_SIGNS = frozenset("$€£¥₽₹₩₺₴₸₦฿₱₫₪₿￥＄元块円")

_QUIET = frozenset("'’-‐‑%/") | CURRENCY_SIGNS | WHITE_SPACE


def _thousands(text: str, at: int) -> bool:
    """Does ``text[at:]`` start with exactly three ASCII digits?"""
    if at + 3 > len(text):
        return False
    if not (_is_digit(text[at]) and _is_digit(text[at + 1]) and _is_digit(text[at + 2])):
        return False
    return not (at + 3 < len(text) and _is_digit(text[at + 3]))


@lru_cache(maxsize=1)
def _traditional() -> dict[str, str]:
    pairs = (
        "來来係系個个們们備备傭佣傳传債债價价億亿儘尽優优內内兩两冊册凍冻別别劃划劇剧動动務务勝胜勵励匯汇區区"
        "協协參参員员問问單单嗎吗嚴严圍围團团報报場场塊块墊垫壞坏夢梦媽妈學学實实審审寫写寶宝專专對对導导屬属"
        "島岛師师帳账帶带幣币幫帮幾几廣广張张後后從从愛爱態态應应懷怀戀恋戰战戲戏戶户掃扫撥拨擁拥擊击擔担據据"
        "敗败數数時时會会東东條条業业構构樂乐標标樣样機机檢检權权歡欢歷历歸归況况準准漲涨濟济灣湾為为無无熱热"
        "燈灯爭争爾尔狀状獎奖獨独獲获獻献現现瑪玛環环璽玺產产畫画異异當当療疗發发盜盗盡尽監监盤盘眾众硃朱確确"
        "碼码礎础禍祸禮礼稅税稱称穀谷穩稳窮穷竊窃競竞筆笔節节範范簡简簽签糧粮紀纪約约紅红紙纸級级細细終终組组"
        "結结絕绝絡络給给統统絲丝綁绑經经綜综綠绿維维網网緊紧線线緣缘編编練练縣县縮缩總总績绩織织繫系繼继續续"
        "罰罚罵骂罷罢羅罗習习聖圣聞闻聯联聲声職职聽听肅肃脅胁脫脱腦脑膽胆臉脸臺台與与興兴舉举舊旧艙舱艱艰莊庄"
        "華华萬万葉叶著着蓋盖藥药蘇苏蘭兰處处號号虧亏蟲虫術术衛卫衝冲裏里補补裡里製制複复襲袭見见規规視视親亲"
        "覺觉覽览觀观觸触訂订計计訊讯討讨訓训記记訪访設设許许診诊註注詐诈詞词試试話话該该詳详誇夸誌志認认語语"
        "誠诚誤误說说誰谁課课調调談谈請请論论諸诸諾诺謀谋謊谎講讲謝谢證证識识譜谱譯译議议護护讀读變变讓让讚赞"
        "豐丰豬猪貓猫貝贝負负財财貢贡貧贫貨货販贩貪贪責责貴贵買买貸贷費费貿贸賀贺資资賓宾賞赏賠赔賣卖質质賬账"
        "賴赖賺赚購购賽赛贈赠贊赞贏赢趕赶趨趋跡迹蹤踪軍军軟软較较載载輕轻輛辆輩辈輪轮輯辑輸输轉转辦办辭辞農农"
        "這这連连進进遊游運运過过達达違违遙遥遞递遠远適适遲迟選选遺遗還还邊边郵邮鄉乡鄰邻醫医釋释針针鈔钞鈴铃"
        "銀银銅铜銷销鋪铺錄录錢钱錦锦錯错錶表鍵键鍾钟鎊镑鎖锁鎮镇鏈链鏡镜鐘钟鐵铁鑽钻長长門门閃闪閉闭開开閒闲"
        "間间閣阁閱阅闆板關关陳陈陽阳隊队際际隨随險险隱隐隻只雙双雜杂雞鸡離离難难雲云電电霧雾靈灵靜静韓韩響响"
        "頁页頂顶項项順顺須须預预頓顿領领頭头頻频顆颗題题額额顏颜願愿類类顧顾顯显風风飛飞飯饭飲饮飾饰餘余館馆"
        "馬马駭骇騎骑騙骗騷骚驅驱驗验驚惊骯肮體体髮发鬆松鬥斗鬧闹魚鱼魯鲁鮮鲜鳥鸟麗丽麼么黃黄點点黨党齊齐齒齿"
        "齡龄龍龙"
    )
    return {pairs[i]: pairs[i + 1] for i in range(0, len(pairs), 2)}


def simplified(c: str) -> str:
    """The simplified form of a traditional Chinese character; any other
    character as it is."""
    return _traditional().get(c, c)


def _fold(word: str) -> str:
    return word.replace("ё", "е") if "ё" in word else word


def _utf8_len(s: str) -> int:
    return len(s.encode("utf-8", "surrogatepass"))


def tokens(text: str) -> list[Token]:
    """The words and numbers of ``text``, in order."""
    out: list[Token] = []
    n = len(text)
    i = 0
    broken = False
    paused = False
    trad = _traditional()
    while i < n:
        c = text[i]
        at = i
        i += 1
        if c >= "☀" and (is_han(c) or is_emoji(c)):
            out.append(Token(trad.get(c, c), at, i, False, False, False, False, broken, broken or paused))
            broken = False
            paused = False
        elif "0" <= c <= "9":
            end = i
            while i < n:
                nxt = text[i]
                if "0" <= nxt <= "9":
                    i += 1
                    end = i
                elif (nxt == "." or nxt == ",") and i + 1 < n and "0" <= text[i + 1] <= "9":
                    i += 1
                    end = i
                elif (nxt == " " or nxt == "\xa0" or nxt == " ") and _thousands(text, i + 1):
                    i += 1
                    end = i
                else:
                    break
            # The characters next to the number, with at most one space skipped.
            before = text[at - 1] if at > 0 else None
            if (before == " " or before == "\xa0") and at > 1:
                before = text[at - 2]
            elif before == " " or before == "\xa0":
                before = None
            after = text[end] if end < n else None
            if (after == " " or after == "\xa0") and end + 1 < n:
                after = text[end + 1]
            elif after == " " or after == "\xa0":
                after = None
            glued_before = text[at - 1] if at > 0 else None
            glued_after = text[end] if end < n else None
            before2 = text[at - 2] if at > 1 else None
            after2 = text[end + 1] if end + 1 < n else None
            mult = (
                glued_before in ("x", "х", "×", "X") and (before2 is None or not is_alphanumeric(before2))
            ) or (glued_after in ("x", "х", "×", "X") and (after2 is None or not is_alphanumeric(after2)))
            money = (before is not None and before in CURRENCY_SIGNS) or (after is not None and after in CURRENCY_SIGNS)
            percent = after == "%" or after == "％"
            out.append(Token(text[at:end], at, end, True, money, percent, mult, broken, broken or paused))
            broken = False
            paused = False
        elif _is_letter(c):
            end = i
            while i < n:
                nxt = text[i]
                if _is_letter(nxt) or _is_mark(nxt):
                    i += 1
                    end = i
                else:
                    break
            # "R$", "US$", "C$": a currency sign, not a word. Rust counts the
            # length in UTF-8 bytes.
            if end < n and text[end] == "$" and _utf8_len(text[at:end]) <= 3:
                continue
            out.append(Token(_fold(text[at:end]), at, end, False, False, False, False, broken, broken or paused))
            broken = False
            paused = False
        elif c in _BREAKS:
            broken = True
        elif c not in _QUIET and not _is_mark(c):
            paused = True
    return out
