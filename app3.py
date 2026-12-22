import re
from collections import Counter
from pathlib import Path
from docx import Document
from docx.shared import Pt
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

FONT_BODY = "B Nazanin"
FONT_HEAD = "B Titr"
FONT_TABLE = "B Mitra"

PLACEHOLDER_PATTERNS = [
    r"\[ثبت مقدار\]",
    r"\[p\]",
    r"\[a-1\]",
    r"\[b-1\]",
    r"\[c-1\]",
    r"\[متناظر\]",
    r"\[df_err\]",
]

HALF_SPACE_WORDS = [
    "می‌شود", "می‌کند", "می‌دهد", "می‌گیرند", "می‌شوند",
    "تکمیل‌نشده", "ارتقایافته", "استانداردشده", "کم‌چرب",
]


def ensure_bidi(paragraph):
    pPr = paragraph._p.get_or_add_pPr()
    if pPr.find(qn("w:bidi")) is None:
        pPr.append(OxmlElement("w:bidi"))


def ensure_run_font(run, font_name, size_pt=None, is_heading=False):
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)

    chosen_font = FONT_HEAD if is_heading else font_name
    rFonts.set(qn("w:ascii"), chosen_font)
    rFonts.set(qn("w:hAnsi"), chosen_font)
    rFonts.set(qn("w:cs"), chosen_font)

    if size_pt is not None:
        run.font.size = Pt(size_pt)

    if rPr.find(qn("w:rtl")) is None:
        rPr.append(OxmlElement("w:rtl"))


def clean_persian_text(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([،؛:.!?؟])", r"\1", text)
    text = re.sub(r"([،؛:.!?؟])([^\s\d\)\]])", r"\1 \2", text)

    for word in HALF_SPACE_WORDS:
        plain = word.replace("\u200c", " ")
        text = re.sub(rf"\b{re.escape(plain)}\b", word, text)

    text = re.sub(r"\[ثبت مقدار\]", "[نیاز به داده خام آزمایشگاه]", text)
    return text


def fix_paragraph_preserving_style(paragraph, font_name, size_pt, is_heading=False, counts=None):
    ensure_bidi(paragraph)

    if not paragraph.runs:
        if paragraph.text.strip():
            cleaned = clean_persian_text(paragraph.text)
            run = paragraph.add_run(cleaned)
            ensure_run_font(run, font_name, size_pt=size_pt, is_heading=is_heading)
        return

    for run in paragraph.runs:
        raw = run.text
        if not raw:
            continue
        if counts is not None:
            for pat in PLACEHOLDER_PATTERNS:
                hits = len(re.findall(pat, raw))
                if hits:
                    counts[pat] += hits
        run.text = clean_persian_text(raw)
        ensure_run_font(run, font_name, size_pt=size_pt, is_heading=is_heading)


def audit_and_fix_standard_docx(
    docx_path: str = "Maghaleh_Mojtaba_Sakhamanesh.docx",
    out_docx: str = "Maghaleh_Mojtaba_Sakhamanesh_standard.docx",
    out_report: str = "audit_report.txt",
) -> None:
    doc = Document(docx_path)
    counts = Counter()
    collected = []

    for idx, p in enumerate(doc.paragraphs):
        if not p.text.strip():
            continue
        is_heading = (idx == 0) or p.text.strip().startswith(("چکیده", "۱.", "۲.", "۳.", "۴.", "۵.", "۶.", "جدول "))
        size_pt = 14 if idx == 0 else (12.5 if is_heading else 12)
        fix_paragraph_preserving_style(p, FONT_BODY, size_pt=size_pt, is_heading=is_heading, counts=counts)
        collected.append(p.text)

    for table in doc.tables:
        tblPr = table._tbl.tblPr
        if tblPr.find(qn("w:bidiVisual")) is None:
            tblPr.append(parse_xml(f'<w:bidiVisual {nsdecls("w")}/>'))

        for r_idx, row in enumerate(table.rows):
            for cell in row.cells:
                for p in cell.paragraphs:
                    if not p.text.strip():
                        continue
                    fix_paragraph_preserving_style(
                        p,
                        FONT_TABLE,
                        size_pt=10 if r_idx == 0 else 9.5,
                        is_heading=(r_idx == 0),
                        counts=counts,
                    )
                    collected.append(p.text)

    doc.save(out_docx)

    joined = "\n".join(collected)
    sentences = [s.strip() for s in re.split(r"[.!?؟]\s+", joined) if len(s.strip()) > 5]
    lengths = [len(s.split()) for s in sentences]
    avg_len = (sum(lengths) / len(lengths)) if lengths else 0.0

    report = [
        f"فایل ورودی: {docx_path}",
        f"فایل خروجی استاندارد: {out_docx}",
        f"میانگین طول جمله (کلمه): {avg_len:.1f}",
        "جایگاه‌های باقی‌مانده پیش از اصلاح:",
    ]
    if counts:
        for k, v in counts.items():
            report.append(f"  - {k}: {v}")
    else:
        report.append("  - موردی نبود.")

    Path(out_report).write_text("\n".join(report), encoding="utf-8")
    print(f"ذخیره شد: {out_docx} | گزارش: {out_report}")


if __name__ == "__main__":
    if Path("Maghaleh_Mojtaba_Sakhamanesh.docx").exists():
        audit_and_fix_standard_docx()
    else:
        print("فایل Maghaleh_Mojtaba_Sakhamanesh.docx در پوشه فعلی پیدا نشد.")
