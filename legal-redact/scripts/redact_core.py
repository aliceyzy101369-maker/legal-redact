# -*- coding: utf-8 -*-
"""律师文书脱敏与还原：核心逻辑。

全程在本机离线运行（Python 3.8 及以上），不联网、不上传云端。
识别方式为规则匹配：按诉讼角色称谓识别人名，按后缀识别单位名称，
按格式识别证件号、电话、账号、案号等；扫描件与图片调用本机离线文字识别。识别出的对象在全部文件中统一替换。
"""
import base64
import datetime
import json
import os
import re
import sys
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_engine as oe  # noqa: E402

VERSION = '1.3.0'
TOOL_NAME = '律师文书脱敏与还原'
IMAGE_EXTS = oe.IMAGE_EXTS

# 类别：键、中文名、占位符前缀、默认是否脱敏
CATEGORIES = [
    ('person', '人名', '人名', True),
    ('org', '单位名称', '单位', True),
    ('idno', '证件号码', '证件号码', True),
    ('credit', '统一社会信用代码', '信用代码', True),
    ('phone', '电话号码', '电话', True),
    ('bank', '银行账号', '账号', True),
    ('email', '电子邮箱', '邮箱', True),
    ('address', '详细地址', '地址', True),
    ('caseno', '案号', '案号', True),
    ('plate', '车牌号', '车牌', True),
    ('custom', '保密词', '保密词', True),
    ('date', '日期', '日期', False),
    ('money', '金额', '金额', False),
]
CAT_NAME = {k: n for k, n, _, _ in CATEGORIES}
CAT_PREFIX = {k: p for k, _, p, _ in CATEGORIES}
CAT_ALIAS = {}
for _k, _n, _p, _d in CATEGORIES:
    for _a in (_k, _n, _p):
        CAT_ALIAS[_a] = _k
CAT_ALIAS.update({'单位': 'org', '公司': 'org', '身份证': 'idno', '身份证号': 'idno', '电话': 'phone', '手机': 'phone',
                  '手机号': 'phone', '账号': 'bank', '银行卡': 'bank', '邮箱': 'email', '地址': 'address', '车牌': 'plate'})

# ---------- 人名识别用的词表 ----------
SINGLE_SURNAMES = set(
    '王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付傅方白邹孟熊秦邱江尹薛闫阎段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤常温康施文牛樊葛邢安齐易乔伍庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁蒲房滕屈饶解牟艾尤阳时穆农司卓古吉缪简车项连芦麦褚娄窦戚岑景党宫费卜冷晏席卫米柏宗瞿桂全佟应臧闵苟邬边卞姬师和仇栾隋商刁沙荣巫寇桑郎甄丛仲虞敖巩明佘池查麻苑迟邝封谈匡鞠惠荆乐冀郁胥南班储栗燕楚鄢劳谌奚皮粟冼蔺楼盘满闻位厉伊仝区郜海阚花权强帅屠豆朴盖练廉禹井祖漆巴丰支卿国狄平计索宣晋相初门云容敬来扈晁芮都普阙浦戈伏鹿薄邸雍辜羊乌母裘亓修邰赫杭况那宿鲜印逯隆茹诸战慕危玉银亢嵇哈湛宾戎勾茅利於呼居揭干但尉冶斯元束檀衣信展阴昝智幸奉植衡富尧闭由詹邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴郁胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓'
)
COMPOUND_SURNAMES = set('欧阳 司马 上官 诸葛 东方 皇甫 尉迟 公孙 慕容 长孙 宇文 司徒 夏侯 轩辕 令狐 钟离 闾丘 端木 西门 南宫 独孤 申屠 万俟 呼延 澹台 太史 公冶 濮阳 淳于 单于 赫连 拓跋 百里 东郭 南门 羊舌 微生 梁丘 左丘 第五 谷梁 宰父 夹谷 巫马 公良 乐正 漆雕 壤驷 亓官 司寇 子车 颛孙 段干 鲜于 闻人 东门 公羊 公西'.split())

ROLES = sorted(set('''
原告 被告 第三人 上诉人 被上诉人 原审原告 原审被告 原审第三人 申请人 被申请人 再审申请人 申诉人 被申诉人
犯罪嫌疑人 被告人 被害人 自诉人 附带民事诉讼原告人 附带民事诉讼被告人 证人 鉴定人 翻译人员 被执行人 申请执行人 案外人
辩护人 代理人 诉讼代理人 委托诉讼代理人 委托代理人 法定代理人 指定代理人 法定代表人 负责人 主要负责人 实际控制人 股东 监护人
审判长 审判员 人民陪审员 陪审员 书记员 法官助理 执行员 检察员 检察官 公诉人 仲裁员 首席仲裁员 调解员 承办人 经办人
当事人 甲方 乙方 丙方 丁方 借款人 出借人 贷款人 保证人 担保人 抵押人 出质人 债权人 债务人 联系人 收款人 付款人 签收人 收件人
具状人 投保人 被保险人 受益人 买受人 出卖人 买方 卖方 出租人 承租人 发包人 承包人 委托人 受托人 转让人 受让人 合伙人 员工 职工
劳动者 用人单位法定代表人 驾驶人 车主 户主 配偶 丈夫 妻子 之妻 之夫 父亲 母亲 之子 之女 儿子 女儿 律师 公证员 见证人 记录人
'''.split()), key=len, reverse=True)

FUNC_CHARS = set('的与和向于在是系为将已对及等称并或也就都把让给跟从之其该此均按应签约支付提申请认表求起诉辩述交收返偿担未不曾经因以自无有拒欠院庭案审罪告判裁')
NOT_NAMES = set('公司 方面 方式 高度 明确 全部 应当 平时 时间 国家 文件 安全 成立 常年 本院 本庭 本人 双方 对方 上述 其他 法院'.split())
VERB_BIGRAMS = set('''承担 签收 签字 签名 签订 签署 支付 出具 多次 共同 拖欠 归还 偿还 提供 主张 辩称 认为 表示 委托 同意 出资 持有 占有
收到 驾驶 借款 应当 未能 拒绝 已经 曾经 作为 担任 出生 身份 住所 现住 户籍 男性 女性 名下 本人 个人 先生 女士 律师 法官 系该 证实
证明 陈述 供述 辩解 承认 否认 到庭 出庭 缺席 申请 请求 起诉 上诉 诉称 述称 答辩 发表 提交 送达 签发 负责 经营 实际 等人 一方 双方'''.split())
# 单位名称前常混进来的字词。只收很少用作单位名称开头的单字（“和、同、本、并”等常见字号开头不收）
NOISE_PREFIX = sorted(set(ROLES) | set('由 向 经 被 对 将 于 的 该 其 各 此 我 贵 即 把 让 给 跟 从 系 是 在 月 日 年 称 上述 即由 共同 委托 约定 签订 支付 一审 二审 再审 开户行 开户银行 开户名 户名 账户名称 收款单位 付款单位'.split()), key=len, reverse=True)
NOISE_MID = sorted(set(ROLES) | set('签订 约定 委托 支付 向被 与被 与原 和被 和原 系被 系原 诉称 认为 要求 请求 判令'.split()), key=len, reverse=True)

CJK = '\u4e00-\u9fa5'
ORG_SUFFIX = r'(?:股份有限公司|有限责任公司|有限公司|分公司|公司|集团|合伙企业(?:（有限合伙）|\(有限合伙\))?|律师事务所|会计师事务所|税务师事务所|商行|经营部|门市部|工作室|合作社|分行|支行)'
ORG_RE = re.compile(r'[' + CJK + r'A-Za-z（）()]{2,40}?' + ORG_SUFFIX)

PATTERNS = [  # 按优先级排列：前面的先占位，重叠的后者丢弃
    ('caseno', re.compile(r'[（(](?:19|20)\d{2}[）)][' + CJK + r']{1,4}\d{0,6}[' + CJK + r']{1,6}\d{1,6}号(?:之[一二三四五六七八九十\d]+)?')),
    ('credit', re.compile(r'(?:统一社会信用代码|信用代码)[:：\s]*([0-9A-HJ-NPQRTUWXY]{18})')),
    ('credit', re.compile(r'(?<![0-9A-Za-z])(?=[0-9A-Z]*[A-HJ-NPQRTUWXY])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Za-z])')),
    ('idno', re.compile(r'(?<![0-9A-Za-z])[1-9]\d{16}[0-9Xx](?![0-9A-Za-z])')),
    ('idno', re.compile(r'(?:护照(?:号码|号)?|港澳通行证(?:号码|号)?|军官证(?:号码|号)?)[:：\s]*([A-Za-z0-9]{6,12})')),
    ('bank', re.compile(r'(?:账号|帐号|卡号|账户|帐户|银行账户|开户账号)[:：\s]*((?:\d[ \u3000-]?){8,28}\d)')),
    ('bank', re.compile(r'(?<!\d)(?:\d{4}[ \u3000]){3,4}\d{1,7}(?!\d)')),
    ('bank', re.compile(r'(?<![0-9A-Za-z])(?:62|4\d|5[1-5])\d{14,17}(?![0-9A-Za-z])')),
    ('phone', re.compile(r'(?<![0-9])(?:\+?86[- ]?)?1[3-9]\d{9}(?![0-9])')),
    ('phone', re.compile(r'(?<![0-9])0\d{2,3}-\d{7,8}(?:-\d{1,5})?(?![0-9])')),
    ('phone', re.compile(r'(?:电话|联系电话|座机|传真)[:：\s]*(\d{7,8})(?!\d)')),
    ('email', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')),
    ('plate', re.compile(r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳](?![A-Za-z0-9])')),
    ('address', re.compile(r'(?:送达地址|联系地址|经营地址|营业地址|注册地址|通讯地址|户籍地址|经常居住地|住所地|住址|地址|户籍地|现住址|现住|居住于|住)[:：\s]*([' + CJK + r'A-Za-z0-9\-—（）()#号]{4,60})')),
    ('date', re.compile(r'(?:19|20)\d{2}年\d{1,2}月(?:\d{1,2}日)?')),
    ('date', re.compile(r'(?<!\d)(?:19|20)\d{2}[-./](?:0?[1-9]|1[0-2])[-./](?:0?[1-9]|[12]\d|3[01])(?!\d)')),
    ('date', re.compile(r'[〇零一二三四五六七八九]{4}年[一二三四五六七八九十]{1,3}月(?:[一二三四五六七八九十]{1,3}日)?')),
    ('money', re.compile(r'[￥¥]\s?\d[\d,]*(?:\.\d+)?(?:元|万元)?')),
    ('money', re.compile(r'(?<![\d.])\d{1,3}(?:,\d{3})+(?:\.\d+)?\s?(?:元|万元|亿元)')),
    ('money', re.compile(r'(?<![\d.,])\d+(?:\.\d+)?\s?(?:万元|亿元|元)')),
    ('money', re.compile(r'[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]{2,}元(?:[零壹贰叁肆伍陆柒捌玖]角)?(?:[零壹贰叁肆伍陆柒捌玖]分)?整?')),
]
ADDRESS_DETAIL = re.compile(r'[路街道巷弄号室栋幢单元楼村组院]|小区|大厦|广场|花园|公寓|社区|家园|苑')
ROLE_RE = re.compile('(?:' + '|'.join(map(re.escape, ROLES)) + r')(?:[（(][^）)\n]{1,12}[）)])?[:：]?[ \u3000\t]*')
PH_RE = re.compile(r'[【\[]([' + CJK + r']{1,6})(\d{1,4})[】\]]')


def _strip_org(s):
    """去掉单位名称前面混进来的称谓、连词等；不像单位名称的返回 None。"""
    def split_suffix(x):
        m = re.search(ORG_SUFFIX + '$', x)
        return (x[:m.start()], x[m.start():]) if m else (x, '')
    body, _ = split_suffix(s)
    cut = 0
    for w in NOISE_MID:
        i = body.rfind(w)
        if i >= 0 and i + len(w) > cut:
            cut = i + len(w)
    for ch in '与和及、或':  # “本公司与贵公司”：连词前面已经是一个单位名称时才截断
        i = body.rfind(ch)
        if i >= cut and re.search(ORG_SUFFIX, body[:i]):
            cut = i + 1
    s = s[cut:]
    changed = True
    while changed:
        changed = False
        for w in NOISE_PREFIX:
            if s.startswith(w) and len(s) > len(w):
                s = s[len(w):]
                changed = True
                break
    core, _ = split_suffix(s)
    core_clean = re.sub(r'[（）()]', '', core)
    if len(core_clean) < 2 or set(core_clean) <= set('某×Ｘ*＊') or re.search(ORG_SUFFIX, core_clean):
        return None
    return s


ROLE2 = {r[:2] for r in ROLES}


def _name_at(text, i):
    """在 text[i:] 处尝试读出一个人名，返回人名或 None。"""
    two = text[i:i + 2]
    if two in COMPOUND_SURNAMES:
        cands, slen = [4, 3], 2
    elif text[i:i + 1] in SINGLE_SURNAMES:
        cands, slen = [3, 2], 1
    else:
        return None
    for n in cands:
        name = text[i:i + n]
        if len(name) < n or not re.fullmatch('[' + CJK + ']+', name):
            continue
        given = name[slen:]
        if set(given) <= set('某甲乙丙丁×'):
            return None
        if name in NOT_NAMES or name[:2] in NOT_NAMES:
            continue
        if text[i + slen:i + slen + 2] in NOT_NAMES:  # 如“向本院”“向法院”
            return None
        if any(c in FUNC_CHARS for c in given):
            continue
        # 名字里混进了称谓（如“向原告”），不是人名
        if any(text[k:k + 2] in ROLE2 for k in range(i + 1, i + n)):
            continue
        # 较长的候选：最后一个字与下一个字组成常见动词（如“王五承担”），改用较短候选
        if n == cands[0] and text[i + n - 1:i + n + 1] in VERB_BIGRAMS:
            continue
        return name
    return None


def find_spans(text, enabled):
    """返回 [(start, end, 类别, 原文)]，已去掉重叠。"""
    spans = []
    for cat, rx in PATTERNS:
        if cat not in enabled:
            continue
        for m in rx.finditer(text):
            if m.groups():
                s, e = m.span(1)
            else:
                s, e = m.span()
            val = text[s:e]
            if cat == 'address':
                val = re.split(r'[，。；;,\n]', val)[0]
                e = s + len(val)
                if not ADDRESS_DETAIL.search(val):
                    continue
            if cat == 'bank':
                digits = re.sub(r'\D', '', val)
                if len(digits) < 8:
                    continue
            spans.append((s, e, cat, val))
    if 'org' in enabled:
        for m in ORG_RE.finditer(text):
            raw = m.group(0)
            org = _strip_org(raw)
            if org:
                s = m.start() + raw.rfind(org)
                spans.append((s, s + len(org), 'org', org))
    if 'person' in enabled:
        for m in ROLE_RE.finditer(text):
            i = m.end()
            while True:
                name = _name_at(text, i)
                if not name:
                    break
                spans.append((i, i + len(name), 'person', name))
                j = i + len(name)
                if text[j:j + 1] == '、' and _name_at(text, j + 1):
                    i = j + 1  # 并列的多个人名：“被告：张三、李四”
                    continue
                break
    order = {k: n for n, (k, _, _, _) in enumerate(CATEGORIES)}
    prio = {'caseno': 0, 'credit': 1, 'idno': 2, 'bank': 3, 'phone': 4, 'email': 5, 'plate': 6, 'address': 7,
            'org': 8, 'person': 9, 'custom': 10, 'money': 11, 'date': 12}
    spans.sort(key=lambda x: (prio.get(x[2], 99), x[0], -(x[1] - x[0])))
    taken, out = [], []
    for sp in spans:
        if any(not (sp[1] <= a or sp[0] >= b) for a, b in taken):
            continue
        taken.append((sp[0], sp[1]))
        out.append(sp)
    out.sort(key=lambda x: (x[0], order.get(x[2], 99)))
    return out


# ---------- 对照表 ----------
class Mapping:
    def __init__(self):
        self.entries = []          # [{'placeholder','category','text'}]
        self.by_text = {}          # 原文 -> 占位符
        self.counters = {}
        self.meta = {}             # 案件名称、交给 AI 的文件夹名等

    @classmethod
    def load(cls, path):
        m = cls()
        p = Path(path)
        if p.exists():
            data = json.loads(p.read_text(encoding='utf-8'))
            m.meta = data.get('meta', {})
            for e in data.get('entries', []):
                m._add_entry(e['placeholder'], e['category'], e['text'])
        return m

    def _add_entry(self, ph, catname, text):
        self.entries.append({'placeholder': ph, 'category': catname, 'text': text})
        self.by_text[text] = ph
        mm = PH_RE.fullmatch(ph)
        if mm:
            self.counters[mm.group(1)] = max(self.counters.get(mm.group(1), 0), int(mm.group(2)))

    def placeholder_for(self, cat, text):
        if text in self.by_text:
            return self.by_text[text]
        prefix = CAT_PREFIX[cat]
        n = self.counters.get(prefix, 0) + 1
        ph = '【%s%d】' % (prefix, n)
        self._add_entry(ph, CAT_NAME[cat], text)
        return ph

    def save(self, path):
        data = {
            'tool': TOOL_NAME, 'version': VERSION,
            'created': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'note': '本文件含原文，只保存在本机。切勿发给 AI 或他人。还原时使用。',
            'meta': self.meta,
            'entries': self.entries,
        }
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

    def by_placeholder(self):
        return {e['placeholder']: e['text'] for e in self.entries}


def mkd(path):
    """建文件夹。有的智能体沙箱在文件夹已存在时仍会报错，这里统一兜住。"""
    path = Path(path)
    if path.is_dir():
        return
    for q in reversed([path, *path.parents]):
        if q.is_dir():
            continue
        try:
            os.mkdir(q)
        except FileExistsError:
            if not q.is_dir():
                raise


def read_terms(path):
    """读词库：每行一个词；可写成“类别:词”，如“人名:张三”。# 开头为注释。"""
    items = []
    if not path:
        return items
    for line in read_text_file(path).splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        cat = 'custom'
        m = re.match(r'^([^:：]{1,8})[:：](.+)$', line)
        if m and m.group(1).strip() in CAT_ALIAS:
            cat, line = CAT_ALIAS[m.group(1).strip()], m.group(2).strip()
        if line:
            items.append((cat, line))
    return items


def build_entities(texts, enabled, terms=(), keep=()):
    """在全部文本中识别对象，返回 {原文: 类别}。"""
    found = {}
    keep = set(keep)
    for t in texts:
        for s, e, cat, val in find_spans(t, enabled):
            val = val.strip()
            if len(val) < 2 or val in keep or (cat == 'org' and any(k in val for k in keep)):
                continue
            found.setdefault(val, cat)
    for cat, val in terms:
        if val not in keep:
            found[val] = cat if cat in CAT_NAME else 'custom'
    return found


def make_replacer(entities, mapping):
    if not entities:
        return lambda s: (s, 0)
    keys = sorted(entities, key=len, reverse=True)
    rx = re.compile('|'.join(re.escape(k) for k in keys))

    def rep(s):
        cnt = [0]

        def f(m):
            cnt[0] += 1
            return mapping.placeholder_for(entities[m.group(0)], m.group(0))
        return rx.sub(f, s), cnt[0]
    return rep


# ---------- Word（.docx）文本节点处理 ----------
DOCX_PARTS = re.compile(r'^word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$')
TOKEN_RE = re.compile(r'<w:p(?:\s[^>]*)?/>|<w:p(?:\s[^>]*)?>|</w:p>|<w:(t|delText)((?:\s[^>]*)?)>([^<]*)</w:\1>')


def _xml_unescape(s):
    return s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&')


def _xml_escape(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def docx_paragraphs(xml):
    """按段落切分文本节点。返回 [[(节点序号, 文本), ...], ...] 以及节点列表。"""
    nodes, paras, stack, pid = [], {}, [], 0
    order = []
    for m in TOKEN_RE.finditer(xml):
        tok = m.group(0)
        if m.group(1):
            idx = len(nodes)
            nodes.append(m)
            key = stack[-1] if stack else -1
            if key not in paras:
                paras[key] = []
                order.append(key)
            paras[key].append((idx, _xml_unescape(m.group(3))))
        elif tok.startswith('</w:p'):
            if stack:
                stack.pop()
        elif tok.endswith('/>'):
            continue
        else:
            pid += 1
            stack.append(pid)
    return [paras[k] for k in order], nodes


def _replace_in_segments(segs, spans):
    """segs: 各文本节点的文字；spans: [(start, end, 替换文字)]（基于拼接后的位置）。"""
    out = []
    pos = 0
    spans = sorted(spans)
    for seg in segs:
        buf = []
        for ch_i, ch in enumerate(seg):
            g = pos + ch_i
            hit = None
            for a, b, rep in spans:
                if a <= g < b:
                    hit = (a, b, rep)
                    break
            if hit is None:
                buf.append(ch)
            elif g == hit[0]:
                buf.append(hit[2])
        out.append(''.join(buf))
        pos += len(seg)
    return out


def transform_docx_xml(xml, fn_spans):
    """fn_spans(段落文字) -> [(start, end, 替换文字)]。返回 (新 xml, 替换处数)。"""
    paras, nodes = docx_paragraphs(xml)
    new_text = {}
    total = 0
    for para in paras:
        segs = [t for _, t in para]
        joined = ''.join(segs)
        spans = fn_spans(joined)
        if not spans:
            continue
        total += len(spans)
        for (idx, _), ns in zip(para, _replace_in_segments(segs, spans)):
            new_text[idx] = ns
    if not new_text:
        return xml, 0
    parts, last = [], 0
    for idx, m in enumerate(nodes):
        if idx not in new_text:
            continue
        tag, attrs = m.group(1), m.group(2)
        if 'xml:space' not in attrs:
            attrs = attrs + ' xml:space="preserve"'
        parts.append(xml[last:m.start()])
        parts.append('<w:%s%s>%s</w:%s>' % (tag, attrs, _xml_escape(new_text[idx]), tag))
        last = m.end()
    parts.append(xml[last:])
    return ''.join(parts), total


def docx_texts(path):
    texts = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if DOCX_PARTS.match(name):
                xml = z.read(name).decode('utf-8')
                paras, _ = docx_paragraphs(xml)
                texts.append('\n'.join(''.join(t for _, t in p) for p in paras))
    return texts


def literal_spans_fn(entities_or_map, mapping=None):
    """生成“段落文字 -> 替换区间”的函数。脱敏时传 (实体字典, 对照表)；还原时传 (占位符字典)。"""
    if mapping is not None:
        ents = entities_or_map
        if not ents:
            return lambda s: []
        rx = re.compile('|'.join(re.escape(k) for k in sorted(ents, key=len, reverse=True)))
        return lambda s: [(m.start(), m.end(), mapping.placeholder_for(ents[m.group(0)], m.group(0))) for m in rx.finditer(s)]
    back = entities_or_map
    return lambda s: [(m.start(), m.end(), back[_norm_ph(m)]) for m in PH_RE.finditer(s) if _norm_ph(m) in back]


def _norm_ph(m):
    return '【%s%s】' % (m.group(1), m.group(2))


def _blank_png():
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    ihdr = struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(b'\x00\xff\xff\xff')) + chunk(b'IEND', b'')


# 1×1 白色图片，用来替换 Word 内嵌图片（保持文件结构完整，版面位置不变）
_B64 = {
    'jpeg': '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3+iiigD//2Q==',
    'gif': 'R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==',
    'bmp': 'Qk06AAAAAAAAADYAAAAoAAAAAQAAAAEAAAABABgAAAAAAAQAAADEDgAAxA4AAAAAAAAAAAAA////AA==',
    'tiff': 'SUkqAAgAAAAKAAABBAABAAAAAQAAAAEBBAABAAAAAQAAAAIBAwADAAAAhgAAAAMBAwABAAAAAQAAAAYBAwABAAAAAgAAABEBBAABAAAAjAAAABUBAwABAAAAAwAAABYBBAABAAAAAQAAABcBBAABAAAAAwAAABwBAwABAAAAAQAAAAAAAAAIAAgACAD///8=',
}
BLANK_IMAGES = {'.png': _blank_png()}
for _ext, _key in (('.jpg', 'jpeg'), ('.jpeg', 'jpeg'), ('.jpe', 'jpeg'), ('.gif', 'gif'), ('.bmp', 'bmp'), ('.tif', 'tiff'), ('.tiff', 'tiff')):
    BLANK_IMAGES[_ext] = base64.b64decode(_B64[_key])

MEDIA_RE = re.compile(r'^word/media/[^/]+$')
AUTHOR_RE = re.compile(r'\b(w:author|w15:author|w15:userId|w:initials)="[^"]*"')


def rewrite_docx(src, dst, fn_spans, clear_meta=True, blank_images=False):
    """改写 Word 文件中的文字。返回 (替换处数, 情况说明字典)。"""
    total = 0
    info = {'images_blanked': 0, 'images_left': 0, 'images_kept': 0, 'embeddings': 0, 'charts': 0}
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            data = zin.read(name)
            if DOCX_PARTS.match(name):
                xml = data.decode('utf-8')
                xml, n = transform_docx_xml(xml, fn_spans)
                total += n
                data = xml.encode('utf-8')
            if MEDIA_RE.match(name):
                ext = Path(name).suffix.lower()
                if blank_images and ext in BLANK_IMAGES:
                    data = BLANK_IMAGES[ext]
                    info['images_blanked'] += 1
                elif blank_images:
                    info['images_left'] += 1
                else:
                    info['images_kept'] += 1
            elif name.startswith('word/embeddings/'):
                info['embeddings'] += 1
            elif name.startswith('word/charts/chart') or name.startswith('word/diagrams/data'):
                info['charts'] += 1
            if clear_meta:
                if name.startswith('word/') and name.endswith('.xml'):
                    xml = data.decode('utf-8')
                    xml = AUTHOR_RE.sub(lambda m: '%s="%s"' % (m.group(1), '审' if m.group(1) == 'w:initials' else '审阅者'), xml)
                    data = xml.encode('utf-8')
                elif name == 'docProps/core.xml':
                    xml = data.decode('utf-8')
                    for tag in ('dc:creator', 'cp:lastModifiedBy', 'dc:title', 'dc:subject', 'cp:keywords', 'dc:description', 'cp:category'):
                        xml = re.sub(r'<%s>[^<]*</%s>' % (tag, tag), '<%s></%s>' % (tag, tag), xml)
                    data = xml.encode('utf-8')
                elif name == 'docProps/app.xml':
                    xml = data.decode('utf-8')
                    xml = re.sub(r'<Company>[^<]*</Company>', '<Company></Company>', xml)
                    xml = re.sub(r'<Manager>[^<]*</Manager>', '<Manager></Manager>', xml)
                    data = xml.encode('utf-8')
                elif name == 'docProps/custom.xml':
                    xml = data.decode('utf-8')
                    xml = re.sub(r'(<vt:(?:lpwstr|lpstr|bstr)>)[^<]*(</vt:(?:lpwstr|lpstr|bstr)>)', r'\1\2', xml)
                    data = xml.encode('utf-8')
            zout.writestr(item, data)
    return total, info


def apply_names(name, replacer):
    """文件名、文件夹名也要脱敏。"""
    new, _ = replacer(name)
    return re.sub(r'[\\/:*?"<>|]', '_', new)


def restore_name(name, back):
    return PH_RE.sub(lambda m: back.get(_norm_ph(m), m.group(0)), name)


# ---------- 读取各种格式的文字 ----------
def read_text_file(path):
    raw = Path(path).read_bytes()
    for enc in ('utf-8-sig', 'gb18030', 'utf-16'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError('无法识别文件编码')


_CJK = '\u3400-\u9fff\uf900-\ufaff'
_END = '。！？；：）】」』”'


def tidy_pdf_text(t):
    """PDF 或扫描识别提取的文字按版面断行，还会在汉字和数字之间插空格，导致地址、名称被拆开、识别不到。
    这里把同一段里的断行接上，去掉汉字两侧多余的空格。输出本来就是纯文本，不影响排版。"""
    t = t.replace('\r', '')
    t = re.sub(r'[ \t\u3000]+', ' ', t)
    # 汉字与汉字、数字之间被插入的空格（数字与数字之间的空格保留，如银行账号分组）
    t = re.sub(r'(?<=[%s])[ ](?=[%s0-9A-Za-z（(])' % (_CJK, _CJK), '', t)
    t = re.sub(r'(?<=[0-9A-Za-z）)])[ ](?=[%s])' % _CJK, '', t)
    # 行尾不是句末标点、下一行也不是新的条目时，把两行接起来
    lines = t.split('\n')
    out = []
    for line in lines:
        line = line.strip()
        if out and out[-1] and line and out[-1][-1] not in _END and len(out[-1]) > 6 \
                and not re.match(r'^[0-9〇一二三四五六七八九零]{4}年', line) \
                and not re.match(r'^([一二三四五六七八九十]+[、．.]|[（(][一二三四五六七八九十0-9]+[）)]|[0-9]+[、．.]|第[一二三四五六七八九十百0-9]+[条章节])', line) \
                and not re.match(r'^[^，。：；]{1,12}[:：]', line):
            # 银行卡号等四位分组数字跨行时保留中间空格
            if re.search(r' \d{4}$', out[-1]) and re.match(r'^\d{3,4}(?:\s|$)', line):
                out[-1] += ' ' + line
            else:
                out[-1] += line
        else:
            out.append(line)
    return '\n'.join(out)


def _pdf_reader():
    try:
        from pypdf import PdfReader  # 电脑上已装的优先
        return PdfReader
    except ImportError:
        pass
    vendor = str(Path(__file__).resolve().parent / 'vendor')  # 技能随附的 pypdf（BSD 许可）
    if vendor not in sys.path:
        sys.path.append(vendor)
    try:
        from pypdf import PdfReader
        return PdfReader
    except Exception:
        return None


def _ret_pdf(text, err, ocr_pages, with_stats):
    return (text, err, ocr_pages) if with_stats else (text, err)


def read_pdf(path, with_stats=False):
    """读取 PDF 文字：电子页直接提取，扫描页自动调用本机离线文字识别。"""
    PdfReader = _pdf_reader()
    if PdfReader is None:
        return _ret_pdf(None, '处理 PDF 需要 Python 3.9 或以上版本，或先把 PDF 另存为 Word 文件再处理。', 0, with_stats)
    try:
        reader = PdfReader(str(path))
        if getattr(reader, 'is_encrypted', False):
            try:
                reader.decrypt('')
            except Exception:
                return _ret_pdf(None, '这份 PDF 设置了密码，请先解除密码再处理。', 0, with_stats)
    except Exception:
        return _ret_pdf(None, '这份 PDF 无法打开，可能已损坏。可以先另存为 Word 再处理。', 0, with_stats)

    pages = [tidy_pdf_text(p.extract_text() or '') for p in reader.pages]
    scan_indices = [i for i, pt in enumerate(pages) if len(re.sub(r'\s', '', pt)) < 25]
    ocr_done = 0
    if scan_indices:
        ocr_map, ocr_err = oe.ocr_pdf_pages(path, scan_indices)
        if ocr_err:
            if len(scan_indices) == len(pages):
                return _ret_pdf(None, ocr_err, 0, with_stats)
        else:
            for pi in scan_indices:
                ocr_txt = tidy_pdf_text(ocr_map.get(pi, ''))
                if len(re.sub(r'\s', '', ocr_txt)) > len(re.sub(r'\s', '', pages[pi])):
                    pages[pi] = ocr_txt
                    ocr_done += 1

    text = '\n\n'.join(pages)
    if not re.sub(r'\s', '', text):
        return _ret_pdf(None, '这份 PDF 里没有识别出文字（可能是空白页或清晰度过低）。', 0, with_stats)
    return _ret_pdf(text, None, ocr_done, with_stats)


def read_image(path):
    """本机离线识别单张图片证据中的文字。"""
    t, err = oe.ocr_image_file(path)
    if err:
        return None, err
    cleaned = tidy_pdf_text(t)
    if not re.sub(r'\s', '', cleaned):
        return None, '这张图片里没有识别出文字'
    return cleaned, None


def docx_image_texts(path):
    """提取并本机离线识别 Word 内嵌图片中的文字。返回 [(序号, 清洗后文字), ...]。"""
    staged = []
    with zipfile.ZipFile(path) as z:
        for item in z.infolist():
            if not MEDIA_RE.match(item.filename):
                continue
            ext = Path(item.filename).suffix.lower()
            if ext not in IMAGE_EXTS:
                continue
            data = z.read(item.filename)
            if not data or data == BLANK_IMAGES.get(ext):
                continue
            staged.append((Path(item.filename).name, ext, data))
    if not staged:
        return []
    out = []
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        temp_paths = []
        for idx, (_, ext, data) in enumerate(staged, 1):
            tp = str((td_path / ('img_%03d%s' % (idx, ext))).resolve())
            Path(tp).write_bytes(data)
            temp_paths.append((idx, tp))
        batch_res, err = oe.ocr_images_batch([tp for _, tp in temp_paths])
        if err:
            return []
        for idx, tp in temp_paths:
            raw = batch_res.get(tp)
            if raw:
                cleaned = tidy_pdf_text(raw)
                if len(re.sub(r'\s', '', cleaned)) >= 2:
                    out.append((idx, cleaned))
    return out


SUPPORTED = {'.txt', '.md', '.markdown', '.docx', '.pdf', '.csv'} | IMAGE_EXTS
