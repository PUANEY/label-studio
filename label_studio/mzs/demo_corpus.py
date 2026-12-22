"""Fictional Chinese source records and their review guide; no customer or patient identifiers."""

from dataclasses import dataclass
from xml.sax.saxutils import quoteattr


@dataclass(frozen=True)
class Sample:
    text: str
    label: str | tuple
    alternative: str = ''


@dataclass(frozen=True)
class Corpus:
    key: str
    title: str
    description: str
    labels: tuple
    samples: tuple
    submitted: int
    predicted: int
    color: str
    entities: bool = False

    def xml(self):
        control, option = ('Labels', 'Label') if self.entities else ('Choices', 'Choice')
        values = ''.join(f'<{option} value={quoteattr(label)}/>' for label in self.labels)
        return (
            f'<View><Text name="text" value="$text"/><{control} name="label" toName="text">{values}</{control}></View>'
        )

    def result(self, sample, *, prediction=False):
        if not self.entities:
            value = sample.alternative if prediction and sample.alternative else sample.label
            return [dict(id='intent', from_name='label', to_name='text', type='choices', value={'choices': [value]})]
        return [
            dict(
                id=f'entity-{index}',
                from_name='label',
                to_name='text',
                type='labels',
                value=dict(start=start, end=start + len(value), text=value, labels=[label]),
            )
            for index, (label, value) in enumerate(zip(self.labels, sample.label), start=1)
            for start in [sample.text.index(value)]
        ]


SUPPORT = Corpus(
    'support',
    '电商客服｜售后咨询意图识别',
    '标注售后聊天的首要诉求；以用户最后明确提出的行动为准，签收异常与售后补寄分开处理。',
    ('物流查询', '退款进度', '售后补寄', '订单修改', '发票咨询'),
    tuple(
        Sample(*row)
        for row in (
            ('快递显示昨天签收，但前台和值班室都没见到纸箱，麻烦查一下签收凭证。', '物流查询'),
            ('上周五仓库已经签收我的退货，原路退款什么时候到账？', '退款进度'),
            ('收纳架到了，但安装包里少两根横杆，能否补寄配件？', '售后补寄'),
            ('还没发货的话，能把收件地址从办公室换到家里吗？', '订单修改'),
            ('月末对账需要这张订单的电子发票，抬头能开公司全称吗？', '发票咨询'),
            ('查过物流了，杯子确实收到了，杯盖摔裂，最后麻烦补发一个盖子。', '售后补寄', '物流查询'),
            ('商品已经退回，我不是催快递，想确认退款是退到原银行卡还是账户余额。', '退款进度', '物流查询'),
            ('这个订单原来订了三盒，库存还没锁定的话能改成两盒吗？', '订单修改'),
            ('公司更换了统一开票抬头，已开好的电子普票能红冲重开吗？', '发票咨询'),
            ('运单已经三天停在同一个转运站，能查到预计送达时间吗？', '物流查询'),
            ('售后页面里，撤销申请和取消订单显示在同一条消息，原对话没有同步。', '订单修改'),
            ('用户仅发送了一条无法加载的截图，没有留下文字。', '物流查询'),
            ('台灯底座有裂纹但灯罩没事，我只想补寄一个底座。', '售后补寄'),
            ('看到退款记录分了两笔，其中一笔一直没有到账，能查是哪笔吗？', '退款进度'),
            ('周五上午家里没人，订单还在配货，能把送货时间改到周六吗？', '订单修改'),
            ('两笔企业订单能不能合并开一张增值税发票？', '发票咨询'),
            ('驿站取件码收到了，可店员说件不在架上，辛苦帮查下一段派送。', '物流查询'),
            ('衣架到货时外箱没坏，里面三只卡扣断了，能按数量补寄吗？', '售后补寄'),
        )
    ),
    10,
    9,
    '#1e7d77',
)

CONTRACT_PARTIES = (
    ('澄湾书店', '竹汀印务', '12800元', '2026年12月28日', '年度阅读手册印刷'),
    ('青桥剧场', '栖屿工坊', '23600元', '2027年1月12日', '舞台指示牌制作'),
    ('听雨档案馆', '见山数字', '48000元', '2027年2月6日', '馆藏照片扫描'),
    ('星汀社区服务站', '白鹭文具', '6150元', '2027年1月18日', '志愿活动物料采购'),
    ('松岚工会', '里港织造', '31700元', '2027年2月22日', '职工活动服装定制'),
    ('云浦物流园', '山棠机电', '76500元', '2027年3月15日', '入库月台照明更换'),
    ('明屿文化馆', '和栖声学', '94000元', '2027年4月9日', '小剧场吸声板供货'),
    ('清河创客中心', '插柳设备', '55500元', '2027年1月30日', '共享会议终端采购'),
    ('南垣科普室', '木桥模型社', '14300元', '2027年3月1日', '气象展项模型制作'),
    ('晓湾露营地', '归帆纺织', '29200元', '2027年4月28日', '防雨篷布采购'),
    ('回廊艺术空间', '映池照明', '36900元', '2027年2月14日', '展厅轨道灯更新'),
    ('云栈青年公寓', '石舟五金', '11800元', '2027年1月24日', '公共区储物柜修复'),
    ('砚溪图书室', '双桥木工坊', '18700元', '2027年3月26日', '儿童书架制作'),
    ('东汀工艺社', '野岸纸品', '8720元', '2027年2月17日', '成品包装盒采购'),
    ('杉海课程中心', '风帆印制', '11350元', '2027年4月12日', '课程习题册印制'),
    ('兰塘阅读会', '川原展具', '40200元', '2027年3月8日', '巡回展览便携展架采购'),
)


def contract_samples():
    templates = (
        '甲方{buyer}向乙方{vendor}采购{item}。合同含税总价为{amount}，乙方应于{deadline}前完成交付。',
        '关于{item}：由{vendor}供货，{buyer}作为采购方。最晚交付日为{deadline}，协议金额{amount}。',
        '{buyer}与{vendor}签订{item}协议，合同价{amount}。约定履约截止时间为{deadline}，验收后支付尾款。',
    )
    return tuple(
        Sample(templates[i % len(templates)].format(buyer=b, vendor=v, amount=a, deadline=d, item=what), (b, v, a, d))
        for i, (b, v, a, d, what) in enumerate(CONTRACT_PARTIES)
    )


CONTRACTS = Corpus(
    'contracts',
    '采购合同｜四项履约要素抽取',
    '抽取采购方、供应方、合同总金额和最迟交付日，不标内部结算日。',
    ('采购方', '供应方', '合同金额', '交付截止'),
    contract_samples(),
    16,
    8,
    '#4264a2',
    entities=True,
)

CLINIC = Corpus(
    'clinic',
    '社区门诊｜来访咨询分流',
    '用虚构来访用语区分预约、报告领取及便民窗口；只分流，不给出诊断建议。',
    ('门诊预约', '报告领取', '便民窗口'),
    tuple(
        Sample(*row)
        for row in (
            ('想约下周一的普通门诊，上午还有号吗？', '门诊预约'),
            ('上周做的检查有纸质结果吗，我要去哪个窗口拿？', '报告领取'),
            ('我带了医保卡但没带身份证，先在哪个柜台核验信息？', '便民窗口'),
            ('原来约的是周二，能改到周四下午吗？', '门诊预约'),
            ('检查回执上写两个工作日，手机上哪里能看到正式报告？', '报告领取'),
            ('门诊缴费小票遗失，能到院内哪个窗口补打？', '便民窗口'),
            ('线上显示没有号，工作日下午也可以现场约下次门诊吗？', '门诊预约'),
            ('昨天报告已经出具，需要加盖公章的版本要去哪里取？', '报告领取'),
            ('从西门进来，轮椅借用点离门诊大厅远吗？', '便民窗口'),
            ('家里老人行动较慢，可以为下周的复诊约一个较早时段吗？', '门诊预约'),
            ('检查时留了两张回执，下载电子报告时应该选择哪张？', '报告领取'),
            ('大厅自助机找不到收费票据打印入口，请问人工服务台几点关？', '便民窗口'),
        )
    ),
    0,
    6,
    '#b46643',
)

CORPORA = (SUPPORT, CONTRACTS, CLINIC)
