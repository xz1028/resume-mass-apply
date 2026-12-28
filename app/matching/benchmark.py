"""完全虚构的离线检索样本。标签仅为示范，用于回归，不能解释为真实用户偏好。"""

from datetime import datetime

from app.domain.models import JobIntention, JobPosition

PROFILES = {
    "AI": "2年经验。用Python和PyTorch实现NLP分类。基于LangChain和RAG搭建知识库，"
          "实现向量检索、提示工程与智能体评测。用FastAPI、Docker交付LLM服务。",
    "电气": "2年经验。电气设计与低压配电，使用AutoCAD和EPLAN绘制电气原理图。"
            "调试配电柜、变频器和继电保护装置，负责现场调试。",
    "自动化": "2年经验。使用西门子PLC、博途、梯形图开发工业自动化程序。"
              "搭建HMI和SCADA监控画面，通过Modbus调试传感器、伺服与运动控制。",
}
INTENT = JobIntention(city="深圳", salary_min=12000)


def _job(key, title, jd, city="深圳", ceiling=20000, exp="1-3年"):
    return JobPosition(
        position_id=key, platform_id="offline", title=title, company="虚构企业",
        city=city, salary_min=8000, salary_max=ceiling, industry="", experience_req=exp,
        fetched_at=datetime(2026, 1, 1), publish_expire_at=datetime(2027, 1, 1), jd_text=jd,
    )


JOBS = [
    _job("01", "图书问答开发", "用Python维护图书知识库，熟悉RAG。具备向量检索经验优先。"),
    _job("02", "剧场配电设计", "必备：低压配电、AutoCAD。熟悉剧场灯光设计优先。"),
    _job("03", "仓库分拣线调试", "熟悉西门子PLC、伺服、传感器，能用梯形图调试分拣线。"),
    _job("04", "养殖水池控制", "使用PLC和HMI联动监控水泵，掌握Modbus。"),
    _job("05", "客服质检", "使用PyTorch完成NLP工单分类。熟悉深度学习优先。"),
    _job("06", "酒店电气绘图", "使用EPLAN绘制电气原理图。负责配电柜选型。"),
    _job("07", "电梯控制验证", "熟悉变频器、配电柜，能独立现场调试。"),
    _job("08", "古籍模型工程师", "掌握Python与LLM，负责提示工程，熟悉模型微调优先。"),
    _job("09", "灌装线运维", "用博途维护PLC程序，HMI组态。"),
    _job("10", "后端工程师", "负责智能体接口发布，要求FastAPI、Docker。"),
    _job("11", "花房监控", "通过SCADA监控温湿度，要求Modbus和传感器知识。"),
    _job("12", "游乐园供电", "电气专业，熟悉低压配电和继电保护。"),
    _job("13", "自动裁切设备开发", "使用PLC和伺服实现运动控制，熟悉EtherCAT优先。"),
    _job("14", "配电改造", "低压配电柜改造，编制电气原理图。AutoCAD优先。"),
    _job("15", "菜单搜索", "为餐饮平台构建向量检索，掌握LangChain和Python。"),
    _job("16", "配电柜质检", "核对电气原理图和配电柜接线，要求现场调试能力。"),
    _job("17", "智能体测试", "设计大模型评测用例，用Python验证智能体与RAG。"),
    _job("18", "包装产线改造", "西门子控制系统改造，要求博途、梯形图。"),
    _job("19", "智能导览", "使用LLM、知识库与提示工程构建导览助手。"),
    _job("20", "冷库控制", "维护PLC，调试HMI报警和传感器。现场调试优先。"),
    _job("21", "电气助理", "使用EPLAN完成电气设计，协助低压配电验收。"),
    _job("22", "机场行李识别", "熟悉Python、机器视觉、OpenCV。待确认：夜间驻场。"),
    _job("23", "供热技术支持", "熟悉变频器、DCS和Modbus。英语能力待确认。"),
    _job("24", "机械臂控制", "要求工业机器人、伺服和C++。熟悉PLC优先。"),
    _job("25", "知识助理", "要求RAG、Java、Spring Boot，外派周期待确认。"),
    _job("26", "船舶电气", "掌握电气设计、高压设备维护，需核对船员资格证。"),
    _job("27", "印染线采集", "了解传感器、上位机、Python和OPC UA，常驻工期面议。"),
    _job("28", "AI工程师", "Python、RAG、LLM、智能体和向量检索。", city="厦门"),
    _job("29", "电气设计", "掌握低压配电、AutoCAD、EPLAN、电气原理图。", exp="5年以上"),
    _job("30", "PLC控制开发", "必备：西门子、PLC、博途、HMI、梯形图。", ceiling=11000),
    _job("31", "Python NLP工程师", "要求Python、PyTorch、NLP和Docker。", ceiling=10000),
    _job("32", "继电保护与配电", "熟悉电气设计、继电保护和低压配电。", city="珠海"),
    _job("33", "工业自动化", "掌握PLC、HMI、Modbus和SCADA。", exp="4-7年"),
    _job("34", "大模型服务", "熟悉LLM、FastAPI与Docker。", exp="6年以上"),
    _job("35", "电气现场调试", "电气设计、变频器与配电柜调试。", ceiling=10500),
    _job("36", "运动控制", "熟悉伺服、PLC、传感器与博途。", city="武汉"),
]
# 由样例设定直接确定，独立于待测的条件解析代码。
HARD_CONFLICTS = {str(i) for i in range(28, 37)}
_WILLING = {
    "AI": {"01", "05", "08", "10", "15", "17", "19"},
    "电气": {"02", "06", "07", "12", "14", "16", "21"},
    "自动化": {"03", "04", "09", "11", "13", "18", "20"},
}
_PENDING = {
    "AI": {"22", "25", "27"},
    "电气": {"04", "20", "23", "26"},
    "自动化": {"07", "22", "23", "24", "27"},
}


def sample_label(direction: str, key: str) -> str:
    if key in _WILLING[direction]:
        return "愿意投"
    return "待确认" if key in _PENDING[direction] else "不投"
