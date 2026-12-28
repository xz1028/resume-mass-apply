"""Rebuild the fictional demo PDF using development dependencies."""
from pathlib import Path


def generate_demo_resume_pdf() -> bytes:
    """程序化生成虚构人物演示简历 PDF（PyMuPDF 内置 CJK 字体 china-s）。

    内容全虚构：演示姓名 + 3 段 IT 向虚构经历 + 138****0000 样式手机 +
    demo@example.com 邮箱；输出 %PDF- 魔数开头字节流。
    """
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    width = page.rect.width
    y = 60

    def write(text: str, size: int = 11, bold: bool = False, gap: int = 6) -> None:
        nonlocal y
        font = "china-s"
        page.insert_font(fontname="cjk", fontfile=None, fontbuffer=None) if False else None
        page.insert_text((50, y), text, fontname=font, fontsize=size)
        y += size + gap

    write("李演示（求职演示专用档案）", 18)
    write("手机：138****0000（演示专用，非真实联系方式）", 10)
    write("邮箱：demo@example.com（演示专用，非真实联系方式）", 10)
    y += 6
    write("求职意向：后端开发工程师 / 全栈工程师（演示数据）", 12)
    write("期望城市：深圳（演示数据）  期望薪资：20K-35K（演示数据）", 11)
    y += 8

    write("技能（演示数据）", 13)
    write("· 熟练使用 Java / Python 进行后端服务开发，熟悉 Spring 与 FastAPI 框架", 11)
    write("· 熟悉 MySQL / Redis 常用数据结构与索引优化，了解消息队列与缓存体系", 11)
    write("· 了解 Docker 容器化部署与基础 CI/CD 流程，具备良好的编码习惯", 11)
    y += 8

    write("工作经历（演示数据，全虚构）", 13)
    write("2023.06 - 至今  某互联网公司（虚构）  后端开发工程师", 11)
    write("· 负责订单服务模块的开发与维护，参与接口设计与代码评审", 11)
    write("· 使用 Python 与 SQL 完成数据导出与报表工具，提升运营效率", 11)
    write("2021.07 - 2023.05  某软件公司（虚构）  初级开发工程师", 11)
    write("· 参与企业内部管理系统开发，负责基础 CRUD 与单元测试", 11)
    write("· 协助排查线上问题，编写技术文档与操作手册", 11)
    y += 8

    write("教育背景（演示数据）", 13)
    write("2017.09 - 2021.06  某大学（虚构）  计算机科学与技术 本科", 11)
    y += 10
    write("本简历为软件演示模式自动生成的虚构档案，用于展示软件功能；", 9)
    write("其中全部信息不对应任何真实人物与企业。", 9)

    data = doc.tobytes()
    doc.close()
    return data


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "app/platforms/demo_data/resume.pdf"
    target.write_bytes(generate_demo_resume_pdf())
