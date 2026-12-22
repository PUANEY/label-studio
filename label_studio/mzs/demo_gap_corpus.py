"""Fictional Chinese demo corpora used to fill the approved 8082 data gaps.

All text is fictional and contains no customer, patient, phone or address data.
"""

from dataclasses import dataclass
from xml.sax.saxutils import quoteattr


@dataclass(frozen=True)
class GapSample:
    text: str
    label: str
    alternative: str = ''


@dataclass(frozen=True)
class GapDelivery:
    format: str
    label: str
    task_count: int
    days_ago: int


@dataclass(frozen=True)
class GapCorpus:
    key: str
    title: str
    description: str
    labels: tuple
    samples: tuple
    color: str
    creator_key: str
    member_keys: tuple
    created_days_ago: int
    annotated_count: int
    predicted_count: int
    draft_count: int
    skipped_count: int
    deliveries: tuple

    def xml(self):
        values = ''.join(f'<Choice value={quoteattr(label)}/>' for label in self.labels)
        return (
            '<View><Text name="text" value="$text"/>'
            f'<Choices name="label" toName="text">{values}</Choices></View>'
        )

    def result(self, sample, *, prediction=False):
        value = sample.alternative if prediction and sample.alternative else sample.label
        return [dict(id='intent', from_name='label', to_name='text', type='choices', value={'choices': [value]})]


RED = GapCorpus(
    'gap-red',
    '社区活动｜报名意图分类',
    '标注社区活动留言的首要诉求；以对方最后明确提出的动作或问题为准，'
    '不混入无关咨询。',
    ('活动咨询', '报名变更', '志愿加入', '场地问询'),
    tuple(
        GapSample(*row)
        for row in (
            ('想问一下周末的亲子读书会还有名额吗？', '活动咨询'),
            (
                '已经报名明天的手工课，临时有事能改成周日下午吗？',
                '报名变更',
                '活动咨询',
            ),
            ('你们招募志愿者吗？我每周六上午都有空。', '志愿加入'),
            ('社区活动在哪个教室？需要从哪个门进场？', '场地问询'),
            ('报名后收到短信说资料费要另交，这个是什么时候通知？', '活动咨询'),
            ('我填的联系人姓名有误，能帮忙修改吗？', '报名变更'),
            ('志愿者活动需要提前半小时到场吗？', '志愿加入'),
            ('停车场只对参加活动的车辆开放吗？', '场地问询'),
            ('亲子活动是一个大人一个孩子参加，还是可以带两个孩子？', '活动咨询'),
            ('报名后不能来了，怎么取消？', '报名变更'),
            ('我想加入活动摄影志愿队，需要面试吗？', '志愿加入'),
            ('无障碍通道是从东门进还是西门进？', '场地问询'),
        )
    ),
    '#FF4C25',
    'zhou',
    ('zhou', 'chen', 'wu', 'gu'),
    9,
    12,
    8,
    0,
    0,
    (GapDelivery('JSON', '正式标注归档', 12, 2), GapDelivery('CSV', '抽样复核清单', 6, 1)),
)

YELLOW = GapCorpus(
    'gap-yellow',
    '培训课程｜满意度反馈归类',
    '归类培训反馈的首要诉求；同一条反馈提到多个问题时，'
    '以第一句明确提出的改进点为准。',
    ('课程内容', '讲师表现', '时间安排', '服务保障'),
    tuple(
        GapSample(*row)
        for row in (
            ('课程内容很实用，案例也贴近日常工作。', '课程内容'),
            ('讲师讲得有点快，后面的练习没跟上。', '讲师表现'),
            ('课程安排在周五晚上，通勤太不方便了。', '时间安排'),
            ('教材发送太慢，开课前一天才到。', '服务保障'),
            ('案例讨论环节最好再多一些。', '课程内容'),
            ('讲师对提问回应很耐心，也会补充课外资料。', '讲师表现'),
            ('两天的课程排得太满，休息时间不够。', '时间安排'),
            ('报名后一直没收到上课链接。', '服务保障'),
            ('老师推荐的参考书很有用，但课件里的链接打不开。', '课程内容', '服务保障'),
            ('小组练习人数太多，每个人轮不到一次。', '时间安排'),
            ('客服回复很及时，发票信息也改得很快。', '服务保障'),
            ('讲师声音太小，后排听不清。', '讲师表现'),
            ('课程案例有些陈旧，希望更新今年的案例。', '课程内容'),
            ('中午只有一小时吃饭，下午的课有点赶。', '时间安排'),
            ('平台回放一直卡顿，希望优化一下。', '服务保障'),
        )
    ),
    '#ECB800',
    'xu',
    ('xu', 'tang', 'shen', 'gu'),
    6,
    9,
    5,
    2,
    2,
    (),
)

GREEN = GapCorpus(
    'gap-green',
    '门店巡检｜问题类型标注',
    '归类门店巡检记录中的首要问题类型；一条记录只选一个最影响顾客体验的类别。',
    ('环境卫生', '货架陈列', '员工服务', '设施故障'),
    tuple(
        GapSample(*row)
        for row in (
            ('三号货架的价签脱落，价格信息对不上。', '货架陈列'),
            ('生鲜区地面有点湿，容易滑倒。', '环境卫生'),
            ('顾客问促销活动时，收银员主动帮忙查了库存。', '员工服务'),
            ('二号收银台的扫码枪反应很慢。', '设施故障'),
            ('散货区包装袋堆得太高，挡住了消防通道。', '货架陈列'),
            ('饮料冰箱的门关不严，制冷声音也很大。', '设施故障'),
            ('服务台没有主动提供购物车篮。', '员工服务'),
            ('休息区桌面有饮料渍，地面也有碎屑。', '环境卫生'),
            ('端架陈列的品种太少，补货也来不及。', '货架陈列'),
            ('导购员耐心解释了退货规则，但没有替顾客查订单。', '员工服务'),
        )
    ),
    '#9AC422',
    'zhou',
    ('zhou', 'chen', 'wu'),
    3,
    0,
    4,
    0,
    0,
    (),
)

PURPLE = GapCorpus(
    'gap-purple',
    '图书馆｜借阅咨询分类',
    '区分借阅规则、续借预约、电子资源和场地活动问题；'
    '以读者最后明确询问的窗口为准。',
    ('借书规则', '续借与预约', '电子资源', '场地与活动'),
    tuple(
        GapSample(*row)
        for row in (
            ('借书证最多能借几本，期限是多久？', '借书规则'),
            ('到期的书想续借，可以在手机上操作吗？', '续借与预约'),
            ('馆内的电子期刊在家里也能登录查看吗？', '电子资源'),
            ('周末有亲子故事会吗？需要提前报名吗？', '场地与活动'),
            ('逾期费用怎么计算，能否申请减免？', '借书规则'),
            ('预约的座位临时有事，能先保留半小时吗？', '续借与预约'),
            ('电子书打不开，提示需要安装客户端。', '电子资源'),
            ('报告厅可以预约用于学校社团活动吗？', '场地与活动'),
        )
    ),
    '#CC6FBE',
    'xu',
    ('xu', 'tang', 'shen', 'gu'),
    9,
    8,
    5,
    0,
    0,
    (GapDelivery('JSON', '正式标注归档', 8, 3),),
)

GAP_CORPORA = (RED, YELLOW, GREEN, PURPLE)
