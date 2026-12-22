
import openpyxl
from rapidfuzz import fuzz
import re
import os

# =========================================
# تنظیمات
# =========================================

INPUT_FILE = "user.xlsx"
OUTPUT_FILE = "users_updated.xlsx"

SIMILARITY_THRESHOLD = 85
AMBIGUITY_MARGIN = 5

# =========================================
# بررسی و باز کردن فایل
# =========================================

if not os.path.exists(INPUT_FILE):
    print("فایل اکسل پیدا نشد:", INPUT_FILE)
    exit()

wb = openpyxl.load_workbook(INPUT_FILE)

if len(wb.sheetnames) < 2:
    print("فایل باید حداقل دو شیت داشته باشد.")
    exit()

print("شیت های موجود:", wb.sheetnames)

ws1 = wb[wb.sheetnames[0]]
ws2 = wb[wb.sheetnames[1]]

print("شیت کاربران:", ws1.title)
print("شیت اطلاعات پرسنل:", ws2.title)

# =========================================
# توابع کمکی
# =========================================

def normalize(text):

    if text is None:
        return ""

    text = str(text).strip()

    # یکسان سازی حروف فارسی و عربی
    text = text.replace("ي", "ی")
    text = text.replace("ك", "ک")

    # حذف نیم فاصله
    text = text.replace("\u200c", " ")

    # حذف فاصله های اضافی
    text = re.sub(r'\s+', ' ', text)

    return text.lower().strip()


def normalize_mobile(mobile):

    if mobile is None:
        return ""

    mobile = str(mobile).strip()

    # حذف کاراکترهای غیرعددی
    mobile = re.sub(r'\D', '', mobile)

    # تبدیل پیش شماره ایران
    if mobile.startswith("0098"):
        mobile = "0" + mobile[4:]

    elif mobile.startswith("98") and len(mobile) >= 12:
        mobile = "0" + mobile[2:]

    return mobile


# =========================================
# خواندن اطلاعات شیت دوم
# =========================================

users_sheet2 = []

for row in range(2, ws2.max_row + 1):

    first_name = normalize(ws2.cell(row, 2).value)
    last_name = normalize(ws2.cell(row, 3).value)
    mobile = normalize_mobile(ws2.cell(row, 8).value)

    if first_name and last_name and mobile:

        users_sheet2.append({
            "first_name": first_name,
            "last_name": last_name,
            "mobile": mobile,
            "row": row
        })


print("\nتعداد افراد شیت دوم:", len(users_sheet2))

# =========================================
# ایجاد شیت گزارش
# =========================================

if "گزارش تطبیق" in wb.sheetnames:
    del wb["گزارش تطبیق"]

report_ws = wb.create_sheet("گزارش تطبیق")

report_ws.append([
    "ردیف اولیه",
    "نام",
    "نام خانوادگی",
    "شماره موبایل",
    "درصد شباهت",
    "وضعیت"
])

# =========================================
# بررسی شیت اول و تکمیل موبایل
# =========================================

updated_count = 0
not_found_count = 0
ambiguous_count = 0
already_mobile_count = 0

for row in range(2, ws1.max_row + 1):

    first_name = normalize(ws1.cell(row, 3).value)
    last_name = normalize(ws1.cell(row, 4).value)

    current_mobile = ws1.cell(row, 7).value

    # بررسی شماره موبایل موجود
    if current_mobile is not None and str(current_mobile).strip():

        already_mobile_count += 1
        continue

    # بررسی خالی نبودن نام
    if not first_name or not last_name:
        continue

    matches = []

    # مقایسه با شیت دوم
    for user in users_sheet2:

        first_score = fuzz.ratio(
            first_name,
            user["first_name"]
        )

        last_score = fuzz.ratio(
            last_name,
            user["last_name"]
        )

        total_score = (first_score + last_score) / 2

        if total_score >= SIMILARITY_THRESHOLD:

            matches.append({
                "mobile": user["mobile"],
                "score": total_score,
                "name": user["first_name"],
                "last_name": user["last_name"],
                "source_row": user["row"]
            })

    # مرتب سازی نتایج بر اساس شباهت
    matches.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    # =====================================
    # نتیجه تطبیق
    # =====================================

    if not matches:

        not_found_count += 1

        report_ws.append([
            row,
            first_name,
            last_name,
            "",
            0,
            "پیدا نشد"
        ])

        print(f"پیدا نشد: {first_name} {last_name}")

    else:

        best = matches[0]

        # بررسی ابهام در تطبیق
        ambiguous = False

        for other in matches[1:]:

            if best["score"] - other["score"] <= AMBIGUITY_MARGIN:

                ambiguous = True
                break

        if ambiguous:

            ambiguous_count += 1

            report_ws.append([
                row,
                first_name,
                last_name,
                best["mobile"],
                round(best["score"], 2),
                "نیازمند بررسی دستی"
            ])

            print(
                f"تطبیق مبهم: {first_name} {last_name}"
            )

        else:

            # ثبت شماره موبایل
            cell = ws1.cell(row, 7)

            cell.value = best["mobile"]
            cell.number_format = "@"

            updated_count += 1

            report_ws.append([
                row,
                first_name,
                last_name,
                best["mobile"],
                round(best["score"], 2),
                "شماره ثبت شد"
            ])

            print(
                f"ثبت شد: {first_name} {last_name} "
                f"-> {best['mobile']} "
                f"({best['score']:.1f}%)"
            )


# =========================================
# مرتب سازی کاربران بدون موبایل در ابتدا
# =========================================

print("\nشروع مرتب سازی کاربران...")

# ذخیره اطلاعات کامل هر ردیف
rows_data = []

for row in range(2, ws1.max_row + 1):

    row_data = [
        ws1.cell(row, col).value
        for col in range(1, ws1.max_column + 1)
    ]

    mobile = row_data[6]

    has_mobile = (
        mobile is not None
        and str(mobile).strip() != ""
    )

    rows_data.append({
        "has_mobile": has_mobile,
        "data": row_data
    })


# افراد بدون موبایل در ابتدای لیست
# ترتیب افراد در هر گروه حفظ می شود
rows_data.sort(
    key=lambda x: x["has_mobile"]
)


# پاک کردن اطلاعات قبلی ردیف ها
for row in range(2, ws1.max_row + 1):

    for col in range(1, ws1.max_column + 1):

        ws1.cell(row, col).value = None


# نوشتن مجدد اطلاعات با ترتیب جدید
for row_index, item in enumerate(rows_data, start=2):

    for col_index, value in enumerate(
        item["data"],
        start=1
    ):

        cell = ws1.cell(row_index, col_index)
        cell.value = value

        # ستون موبایل به صورت متن
        if col_index == 7 and value is not None:
            cell.number_format = "@"


# =========================================
# ذخیره فایل خروجی
# =========================================

wb.save(OUTPUT_FILE)

# =========================================
# گزارش نهایی
# =========================================

without_mobile = sum(
    1 for item in rows_data
    if not item["has_mobile"]
)

with_mobile = sum(
    1 for item in rows_data
    if item["has_mobile"]
)

print("\n")
print("=" * 45)
print("             گزارش نهایی")
print("=" * 45)

print("شماره های جدید ثبت شده:", updated_count)
print("افراد پیدا نشده:", not_found_count)
print("موارد نیازمند بررسی دستی:", ambiguous_count)
print("افراد دارای شماره:", with_mobile)
print("افراد بدون شماره:", without_mobile)

print("-" * 45)

print("مرتب سازی انجام شد.")
print("افراد بدون موبایل در ابتدای شیت قرار گرفتند.")

print("-" * 45)

print("فایل خروجی:")
print(os.path.abspath(OUTPUT_FILE))

print("\nعملیات با موفقیت پایان یافت.")
