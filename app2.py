from docx import Document
from docx.shared import Pt, Cm
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

FONT_BODY = "B Nazanin"
FONT_HEAD = "B Titr"
FONT_TABLE = "B Mitra"


def set_run_rtl_font(run, font_name, size_pt, bold=False, italic=False):
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    if rPr.find(qn("w:rtl")) is None:
        rPr.append(OxmlElement("w:rtl"))


def add_rtl_paragraph(doc, text="", font_name=FONT_BODY, size_pt=12, bold=False, italic=False, space_after=6):
    p = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    pPr.append(OxmlElement("w:bidi"))
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.25
    if text:
        run = p.add_run(text)
        set_run_rtl_font(run, font_name, size_pt, bold=bold, italic=italic)
    return p


def set_table_rtl(table):
    tblPr = table._tbl.tblPr
    tblPr.append(parse_xml(f'<w:bidiVisual {nsdecls("w")}/>'))
    tblPr.append(parse_xml(f'<w:tblLayout {nsdecls("w")} w:type="fixed"/>'))
    for row in table.rows:
        for cell in row.cells:
            tcPr = cell._tc.get_or_add_tcPr()
            tcPr.append(parse_xml(f'<w:tcW {nsdecls("w")} w:w="0" w:type="auto"/>'))
            for p in cell.paragraphs:
                p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))


def add_styled_table(doc, headers, rows, col_font=FONT_TABLE):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    set_table_rtl(table)

    # Header
    for c_idx, h in enumerate(headers):
        cell = table.rows[0].cells[c_idx]
        p = cell.paragraphs[0]
        p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        run = p.add_run(h)
        set_run_rtl_font(run, col_font, 10, bold=True)

    # Rows
    for r_idx, row_data in enumerate(rows):
        for c_idx, val in enumerate(row_data):
            cell = table.rows[r_idx + 1].cells[c_idx]
            p = cell.paragraphs[0]
            p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            run = p.add_run(val)
            set_run_rtl_font(run, col_font, 9.5)
    doc.add_paragraph()


def build_docx(output_path="Maghaleh_Mojtaba_Sakhamanesh.docx"):
    doc = Document()

    # Margins
    for section in doc.sections:
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)

    # Title & Author
    add_rtl_paragraph(
        doc,
        "بررسی اثر زمان افزودن آب انار (Punica granatum L.) و سطوح اینولین بر ویژگی‌های فیزیکوشیمیایی، بافتی، بقای پروبیوتیک و زیست‌دسترسی آنتی‌اکسیدانی ماست کم‌چرب سین‌بیوتیک",
        font_name=FONT_HEAD, size_pt=15, bold=True, space_after=8
    )
    add_rtl_paragraph(doc, "تهیه‌کننده / نویسنده: مجتبی سخامنش", bold=True, space_after=2)
    add_rtl_paragraph(doc, "وابستگی سازمانی: [نام دانشگاه یا مؤسسه پژوهشی] | ایمیل: [ایمیل نویسنده]", size_pt=10.5, space_after=12)

    # Abstract
    add_rtl_paragraph(doc, "چکیده", font_name=FONT_HEAD, size_pt=13, bold=True)
    add_rtl_paragraph(
        doc,
        "ماست کم‌چرب حاوی ترکیبات فراسودمند به دلیل کاهش فاز چربی اغلب با افت استحکام شبکه پروتئینی، افزایش آب‌اندازی و کاهش پذیرش حسی روبه‌رو می‌شود. این مقاله چارچوب ارتقایافته‌ای برای تولید ماست کم‌چرب سین‌بیوتیک مبتنی بر اینولین و آب انار (Punica granatum L.) ارائه می‌دهد که علاوه بر شاخص‌های کلاسیک، اثر زمان افزودن آب انار (پیش از تخمیر در برابر پس از تخمیر)، بقای پروبیوتیک و زیست‌دسترسی آنتی‌اکسیدانی را در دمای ۴ درجه سانتی‌گراد ارزیابی می‌کند."
    )
    add_rtl_paragraph(doc, "واژگان کلیدی: ماست کم‌چرب، آب انار، اینولین، ماست سین‌بیوتیک، بافت‌سنجی، زیست‌دسترسی.", italic=True, size_pt=11)

    # Sections
    sections_content = [
        ("۱. مقدمه",
         "کاهش چربی در محصولات لبنی تخمیری شبکه ژلی کازئین را تضعیف می‌کند. اینولین با تشکیل شبکه کمکی و نگهداری آب بخشی از این نقص را جبران می‌نماید. آب انار سرشار از پلی‌فنول‌ها و آنتوسیانین‌هاست و برهم‌کنش آن با پروتئین‌های شیر می‌تواند بر رنگ، بافت و فعالیت آغازگرها اثر بگذارد."),
        ("۲. مواد و روش‌ها",
         "تیمارها شامل سطوح اینولین ([۰، ۲ و ۴٪]) و آب انار استانداردشده ([۳، ۵ و ۷٪]) در دو راهبرد پیش و پس از تخمیر با نگهداری در ۴ درجه سانتی‌گراد هستند. آزمون‌ها شامل pH، اسیدیته، آب‌اندازی، WHC، رنگ‌سنجی (L*, a*, b*)، بافت‌سنجی TPA، شمارش پروبیوتیک (log CFU/g)، ظرفیت آنتی‌اکسیدانی و آزمون هدونیک ۹ نقطه‌ای با تحلیل واریانس فاکتوریل (p < 0.05) است."),
        ("۳. ساختار نتایج و بحث (جایگاه داده‌های واقعی)",
         "جدول‌های زیر برای جایگزینی داده‌های خام آزمایشگاهی (بدون عدد ساختگی) طراحی شده‌اند؛ در صورت معنی‌داری برهم‌کنش‌ها، گزارش برش ساده یا حروف‌گذاری ترکیبی الزامی است.")
    ]
    for title, body in sections_content:
        add_rtl_paragraph(doc, title, font_name=FONT_HEAD, size_pt=13, bold=True)
        add_rtl_paragraph(doc, body)

    # Table 1: Lab placeholders
    add_styled_table(
        doc,
        ["شاخص", "کنترل", "تیمار بهینه", "روند نگهداری", "محور بحث"],
        [
            ["pH و اسیدیته", "[ثبت مقدار]", "[ثبت مقدار]", "کاهش pH / افزایش اسیدیته", "پس‌تخمیر و قندهای آب انار"],
            ["آب‌اندازی و WHC", "[ثبت مقدار]", "[ثبت مقدار]", "وابسته به غلظت", "توازن شبکه اینولین و پروتئین"],
            ["بافت و ویسکوزیته", "[ثبت مقدار]", "[ثبت مقدار]", "تغییر تدریجی ژل", "برهم‌کنش کازئین–پلی‌فنول"],
            ["آنتوسیانین / DPPH", "[ثبت مقدار]", "[ثبت مقدار]", "افت تدریجی", "اکسایش و کمپلکس پروتئینی"],
            ["شمارش پروبیوتیک", "[ثبت مقدار]", "[ثبت مقدار]", "پایش آستانه زیستی", "اثر پری‌بیوتیکی اینولین"],
            ["پذیرش حسی", "[ثبت مقدار]", "[ثبت مقدار]", "وابسته به تعادل طعم", "ترشی میوه و بافت خامه‌ای"],
        ]
    )

    # ANOVA Tables
    add_rtl_paragraph(doc, "جدول ۱-الف: ساختار ANOVA شاخص‌های فیزیکوشیمیایی و میکروبی", bold=True, size_pt=11)
    add_styled_table(
        doc,
        ["منبع تغییرات", "df", "pH", "اسیدیته", "آب‌اندازی", "WHC", "پروبیوتیک"],
        [
            ["اینولین (I)", "[a-1]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["آب انار / زمان (P)", "[b-1]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["زمان نگهداری (T)", "[c-1]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["I × P / I × T / P × T", "[متناظر]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["I × P × T", "[متناظر]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["خطا (Error)", "[df_err]", "MS_err", "MS_err", "MS_err", "MS_err", "MS_err"],
        ]
    )

    add_rtl_paragraph(doc, "جدول ۱-ب: ساختار ANOVA رنگ‌سنجی، بافت‌سنجی و آنتی‌اکسیدان", bold=True, size_pt=11)
    add_styled_table(
        doc,
        ["منبع تغییرات", "df", "L*", "a*", "b*", "سفتی", "DPPH / فنول"],
        [
            ["اصلی (I, P, T)", "[متناظر]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["دوطرفه و سه‌طرفه", "[متناظر]", "[p]", "[p]", "[p]", "[p]", "[p]"],
            ["خطا (Error)", "[df_err]", "MS_err", "MS_err", "MS_err", "MS_err", "MS_err"],
        ]
    )

    # Figure Captions
    add_rtl_paragraph(doc, "۴. کپشن نمودارها", font_name=FONT_HEAD, size_pt=13, bold=True)
    add_rtl_paragraph(doc, "شکل ۱: تغییرات شاخص‌های L*، a* و b* در تیمارهای ماست کم‌چرب حاوی اینولین و آب انار در دو راهبرد پیش و پس از تخمیر طی نگهداری در ۴ درجه سانتی‌گراد (میانگین ± انحراف معیار، p < 0.05).", size_pt=10.5)
    add_rtl_paragraph(doc, "شکل ۲: اثر غلظت اینولین و زمان افزودن آب انار بر سفتی، چسبندگی و انسجام ژل (TPA) در طول نگهداری سرد.", size_pt=10.5)
    add_rtl_paragraph(doc, "شکل ۳: همبستگی روند افت رنگ (a*) و شاخص‌های بافتی با پایداری پلی‌فنول‌ها و بقای پروبیوتیک.", size_pt=10.5)

    # Conclusion & References
    add_rtl_paragraph(doc, "۵. نتیجه‌گیری", font_name=FONT_HEAD, size_pt=13, bold=True)
    add_rtl_paragraph(doc, "تثبیت فرمولاسیون نهایی ماست کم‌چرب سین‌بیوتیک منوط به جایگزینی داده‌های واقعی آزمایشگاهی و تأیید آماری در بخش نتایج است.")

    add_rtl_paragraph(doc, "۶. منابع", font_name=FONT_HEAD, size_pt=13, bold=True)
    add_rtl_paragraph(doc, "1. Keshvarzad, M., Mojani Qomi, M. S., & Soltani, M. (2023). The effect of using pomegranate juice (Punica granatum L.) on physicochemical, textural and sensory properties of low-fat yoghurt manufactured with inulin. Journal of Food Research (University of Tabriz), 33(2), 1–13.", size_pt=10.5)
    add_rtl_paragraph(doc, "2. Kip, P., Meyer, D., & Jellema, R. H. (2006). Inulins improve sensoric and textural properties of low-fat yoghurts. International Dairy Journal, 16(9), 1098–1103.", size_pt=10.5)

    doc.save(output_path)
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    build_docx()
