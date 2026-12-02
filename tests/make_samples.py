# -*- coding: utf-8 -*-
"""开发用：生成测试样例（全部为虚构内容）。需要 python-docx，只在开发时运行。"""
from pathlib import Path
import docx
from docx.shared import Pt

HERE = Path(__file__).resolve().parent / 'samples'
HERE.mkdir(exist_ok=True)

COMPLAINT = '''民事起诉状
原告：欧阳明月，女，汉族，1986年4月出生，公民身份号码140105198604452281，住太原市小店区坞城路123号5栋2单元301室，联系电话13912345678。
被告：晋阳示例建材有限公司，统一社会信用代码91140105MA0L12345X，住所地太原市万柏林区示范路88号，法定代表人韩立新。
诉讼请求：一、判令被告支付货款人民币386,500元；二、判令被告支付逾期付款利息（以386,500元为基数，自2025年10月1日起计算至实际付清之日止）；三、本案诉讼费用由被告承担。
事实与理由：2025年3月18日，原告与被告签订《建材买卖合同》，约定原告向被告供应建筑钢材，货款合计人民币586,500元，被告应于2025年9月30日前付清。
合同签订后，原告按约交付全部货物，由被告法定代表人韩立新签收。被告仅支付人民币200,000元，余款人民币386,500元经原告多次催要至今未付。原告收款账户：中国工商银行太原分行，账号6222 0205 1234 5678 901。
证人苏晓禾全程参与交货，可以证明上述事实。
为维护原告的合法权益，现依据《中华人民共和国民法典》等相关规定，向贵院提起诉讼，请依法判决。
此致
太原市万柏林区人民法院
具状人：欧阳明月
2025年11月6日
'''

CONTRACT = '''# 技术服务合同

甲方：并州示例信息技术有限公司
统一社会信用代码：91140100MA0K98765Y
联系人：孙丽，电话：0351-7654321，邮箱：sunli@example.com

乙方：和信示例软件有限公司
法定代表人：周建国
开户行：中国建设银行股份有限公司太原分行，账号：6217 0001 2345 6789 012

1. 乙方向甲方提供技术开发与维护服务，服务费为人民币120,000元（含税）。
2. 甲方应在收到乙方发票后30日内支付服务费。
3. 因本合同引起的争议，提交太原仲裁委员会仲裁。
'''


def make_docx(path):
    d = docx.Document()
    d.core_properties.author = '欧阳明月'
    d.core_properties.last_modified_by = '韩立新'
    d.sections[0].header.paragraphs[0].text = '晋阳示例建材有限公司买卖合同纠纷案 （2025）晋0105民初1234号'
    d.sections[0].footer.paragraphs[0].text = '书记员　赵丽丽'
    d.add_heading('民事判决书（节选）', level=1)
    p = d.add_paragraph()
    r = p.add_run('原告：'); r.bold = True
    p.add_run('欧阳')
    r2 = p.add_run('明月'); r2.font.size = Pt(12)
    p.add_run('，女，1986年4月出生，公民身份号码140105198604452281。')
    p = d.add_paragraph()
    p.add_run('被告：').bold = True
    p.add_run('晋阳示例建材有限公司，法定代表人韩立新，委托诉讼代理人李明，山西示范律师事务所律师。')
    d.add_paragraph('本院经审理认定：被告应向原告支付货款386,500元。被告王五承担连带责任。证人苏晓禾出庭作证。')
    t = d.add_table(rows=3, cols=3)
    for row, vals in zip(t.rows, [('当事人', '证件号码', '电话'), ('欧阳明月', '140105198604452281', '13912345678'), ('韩立新', '140106197901013318', '13698765432')]):
        for c, v in zip(row.cells, vals):
            c.text = v
    d.add_paragraph('审判长　陈静　　审判员　周建国')
    try:
        d.add_comment(d.paragraphs[-1].runs, text='请核对承办人员名单', author='韩立新', initials='韩')
    except Exception:
        pass
    d.save(path)


if __name__ == '__main__':
    (HERE / '起诉状.txt').write_text(COMPLAINT, encoding='utf-8')
    (HERE / '技术服务合同.md').write_text(CONTRACT, encoding='utf-8')
    make_docx(HERE / '民事判决书节选.docx')
    print('样例已生成：', ', '.join(sorted(x.name for x in HERE.iterdir())))
