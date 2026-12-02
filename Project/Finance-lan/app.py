import csv
import calendar
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import date
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree
from uuid import uuid4

from flask import Flask
from flask import abort, g
from flask import Response
from flask import jsonify
from flask import render_template
from flask import request
from flask import send_file

PROJECT_ROOT = Path(__file__).resolve().parents[2]

sys.path.append(
    str(
        PROJECT_ROOT / "Common"
    )
)

from common_config import get_service_port
from service_links import install_service_links
from common_config import get_service_title
from common_config import FINANCELAN_CONFIG_DEFAULT as DEFAULT_CONFIG
from finance_config import load_finance_config, update_finance_config
from service_auth import install_service_auth
from account_access_rules import action_allowed
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_service_started

app = Flask(__name__)
# Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
try:
    from pathlib import Path as _ThemePath
    _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
    if _theme_file.is_file():
        from runpy import run_path as _theme_run
        _theme_run(str(_theme_file))['install'](app)
except Exception as _theme_error:
    app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
# Конец подключения необязательной темы.

SERVICE_ID = "financelan"
install_service_auth(app, SERVICE_ID)
install_service_links(app)
install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)


FINANCE_RIGHTS = {
    'api_create_transaction': 'finance_edit', 'api_update_transaction': 'finance_edit',
    'api_create_loan': 'finance_edit', 'api_update_loan': 'finance_edit', 'api_add_loan_payment': 'finance_edit',
    'api_delete_transaction': 'finance_delete', 'api_delete_loan': 'finance_delete',
    'api_import': 'finance_import', 'export_json': 'finance_export', 'export_csv': 'finance_export',
}


@app.before_request
def check_finance_rights():
    if not getattr(g, 'account', None):
        return
    right = FINANCE_RIGHTS.get(request.endpoint)
    if not action_allowed(g.account, 'finance_read') or right and not action_allowed(g.account, right):
        g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'finance_permission_required'}
        if request.path.startswith('/api/'):
            return jsonify(error='Действие в FinanceLAN запрещено'), 403
        abort(404)


@app.context_processor
def finance_permission_controls():
    account = getattr(g, 'account', None) or {}
    return {'finance_rights': {key: action_allowed(account, f'finance_{key}')
                               for key in ('edit', 'delete', 'import', 'export')}}


def today_iso():

    return date.today().isoformat()


def now_text():

    return datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def load_config():
    return load_finance_config()


def update_config(callback):
    return update_finance_config(callback)


def service_port():
    return get_service_port(
        SERVICE_ID
    )


def clean_text(value, fallback=""):

    text = str(
        value or ""
    ).strip()

    if not text:
        return fallback

    return text[:160]


def sanitize_bank_text(value):

    text = clean_text(
        value,
        ""
    )

    text = re.sub(
        r"\*{2,}\d{2,}",
        "****",
        text
    )
    text = re.sub(
        r"\b\d{12,}\b",
        "****",
        text
    )
    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()

    return text


def clean_date(value):

    text = str(
        value or ""
    ).strip()

    try:
        datetime.strptime(
            text,
            "%Y-%m-%d"
        )

        return text
    except Exception:
        return today_iso()


def clean_type(value):

    text = str(
        value or ""
    ).strip().lower()

    if text in (
        "income",
        "plus",
        "+"
    ):
        return "income"

    return "expense"


def clean_amount(value):

    text = str(
        value or "0"
    ).strip().replace(
        " ",
        ""
    ).replace(
        ",",
        "."
    )

    try:
        amount = round(
            abs(
                float(
                    text
                )
            ),
            2
        )
    except Exception:
        amount = 0

    return amount


def clean_number(value, default=0):

    text = str(
        value if value is not None else default
    ).strip().replace(
        " ",
        ""
    ).replace(
        ",",
        "."
    )

    try:
        return float(
            text
        )
    except Exception:
        return float(
            default
        )


def clean_int(value, default=0, minimum=None, maximum=None):

    try:
        number = int(
            float(
                str(
                    value if value is not None else default
                ).replace(
                    ",",
                    "."
                )
            )
        )
    except Exception:
        number = int(
            default
        )

    if minimum is not None:
        number = max(
            minimum,
            number
        )

    if maximum is not None:
        number = min(
            maximum,
            number
        )

    return number


def normalize_value(value):

    return re.sub(
        r"\s+",
        " ",
        str(
            value or ""
        ).strip().lower()
    )


def import_key_for(item):

    raw = "|".join(
        [
            normalize_value(
                item.get(
                    "date"
                )
            ),
            normalize_value(
                item.get(
                    "type"
                )
            ),
            str(
                round(
                    float(
                        item.get(
                            "amount",
                            0
                        ) or 0
                    ),
                    2
                )
            ),
            normalize_value(
                item.get(
                    "title"
                )
            )
        ]
    )

    return hashlib.sha256(
        raw.encode(
            "utf-8"
        )
    ).hexdigest()


def clean_money_text(value):

    return str(
        value or ""
    ).replace(
        "\u00a0",
        " "
    ).replace(
        "\u202f",
        " "
    ).replace(
        "\u2212",
        "-"
    ).strip()


def parse_signed_amount(value):

    text = clean_money_text(
        value
    )

    if not text:
        return None

    negative = (
        "-" in text
        or text.startswith(
            "("
        )
    )

    cleaned = re.sub(
        r"[^0-9,.\-]",
        "",
        text
    )

    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(
            ".",
            ""
        ).replace(
            ",",
            "."
        )
    else:
        cleaned = cleaned.replace(
            ",",
            "."
        )

    try:
        number = abs(
            float(
                cleaned
            )
        )
    except Exception:
        return None

    if number <= 0:
        return None

    return -number if negative else number


def parse_bank_date(value):

    text = clean_money_text(
        value
    )

    if not text:
        return None

    if re.fullmatch(
        r"\d+(\.\d+)?",
        text
    ):
        try:
            ordinal = int(
                float(
                    text
                )
            )

            if 20000 <= ordinal <= 80000:
                excel_start = datetime(
                    1899,
                    12,
                    30
                ).date()

                return date.fromordinal(
                    excel_start.toordinal() + ordinal
                ).isoformat()
        except Exception:
            pass

    text = text.split()[0]

    formats = (
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d.%m.%y",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%Y.%m.%d"
    )

    for date_format in formats:
        try:
            return datetime.strptime(
                text,
                date_format
            ).date().isoformat()
        except Exception:
            pass

    return None


def decode_upload(data):

    for encoding in (
        "utf-8-sig",
        "utf-16",
        "cp1251",
        "utf-8"
    ):
        try:
            return data.decode(
                encoding
            )
        except Exception:
            pass

    return data.decode(
        "utf-8",
        errors="ignore"
    )


def csv_rows_from_bytes(data):

    text = decode_upload(
        data
    )

    sample = text[:4096]

    try:
        dialect = csv.Sniffer().sniff(
            sample,
            delimiters=";\t,"
        )
    except Exception:
        dialect = csv.excel
        dialect.delimiter = ";"

    rows = []

    for row in csv.reader(
        io.StringIO(
            text
        ),
        dialect
    ):
        rows.append(
            [
                cell.strip()
                for cell in row
            ]
        )

    return rows


def xlsx_cell_value(cell, shared_strings):

    cell_type = cell.attrib.get(
        "t"
    )

    value_node = cell.find(
        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v"
    )

    if cell_type == "inlineStr":
        text_node = cell.find(
            ".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
        )

        return text_node.text if text_node is not None else ""

    if value_node is None:
        return ""

    value = value_node.text or ""

    if cell_type == "s":
        try:
            return shared_strings[
                int(
                    value
                )
            ]
        except Exception:
            return ""

    return value


def xlsx_cell_index(cell):

    ref = cell.attrib.get(
        "r",
        ""
    )

    letters = "".join(
        char
        for char in ref
        if char.isalpha()
    ).upper()

    if not letters:
        return None

    index = 0

    for char in letters:
        index = index * 26 + (
            ord(
                char
            ) - ord(
                "A"
            ) + 1
        )

    return index - 1


def xlsx_rows_from_bytes(data):

    rows = []
    shared_strings = []

    with zipfile.ZipFile(
        io.BytesIO(
            data
        )
    ) as archive:

        try:
            shared_xml = archive.read(
                "xl/sharedStrings.xml"
            )
            shared_root = ElementTree.fromstring(
                shared_xml
            )

            for item in shared_root.findall(
                ".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"
            ):
                text = "".join(
                    node.text or ""
                    for node in item.findall(
                        ".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                    )
                )
                shared_strings.append(
                    text
                )
        except Exception:
            pass

        sheet_name = "xl/worksheets/sheet1.xml"

        if sheet_name not in archive.namelist():
            sheet_name = next(
                name
                for name in archive.namelist()
                if name.startswith(
                    "xl/worksheets/sheet"
                )
                and name.endswith(
                    ".xml"
                )
            )

        root = ElementTree.fromstring(
            archive.read(
                sheet_name
            )
        )

        for row in root.findall(
            ".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"
        ):
            values = []

            for cell in row.findall(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"
            ):
                cell_index = xlsx_cell_index(
                    cell
                )

                if cell_index is None:
                    cell_index = len(
                        values
                    )

                while len(
                    values
                ) <= cell_index:
                    values.append(
                        ""
                    )

                values[cell_index] = xlsx_cell_value(
                    cell,
                    shared_strings
                ).strip()

            rows.append(
                values
            )

    return rows


def norm_header(value):

    return normalize_value(
        value
    ).replace(
        "\ufeff",
        ""
    )


def header_has(header, words):

    normalized = norm_header(
        header
    )

    return any(
        word in normalized
        for word in words
    )


def find_column(headers, variants):

    for index, header in enumerate(
        headers
    ):
        if header_has(
            header,
            variants
        ):
            return index

    return None


def find_header_row(rows):

    date_words = (
        "\u0434\u0430\u0442\u0430",
        "date"
    )
    amount_words = (
        "\u0441\u0443\u043c\u043c",
        "amount",
        "sum"
    )

    for index, row in enumerate(
        rows[:40]
    ):
        has_date = any(
            header_has(
                cell,
                date_words
            )
            for cell in row
        )
        has_amount = any(
            header_has(
                cell,
                amount_words
            )
            for cell in row
        )

        if has_date and has_amount:
            return index

    return None


def cell(row, index):

    if index is None:
        return ""

    if index >= len(
        row
    ):
        return ""

    return row[index]


def guess_category(title, config):

    categories = config.get(
        "categories",
        []
    )
    fallback = "Прочее"

    if fallback not in categories and categories:
        fallback = categories[-1]

    text = normalize_value(
        title
    )

    mapping = [
        (
            (
                "\u0430\u043f\u0442\u0435\u043a",
                "\u0437\u0434\u043e\u0440\u043e\u0432",
                "\u043a\u043b\u0438\u043d\u0438\u043a"
            ),
            "Аптека"
        ),
        (
            (
                "\u0442\u0430\u043a\u0441",
                "taxi",
                "\u044f\u043d\u0434\u0435\u043a\u0441 go"
            ),
            "Такси"
        ),
        (
            (
                "\u0431\u0435\u043d\u0437",
                "\u0430\u0437\u0441",
                "fuel"
            ),
            "Бензин"
        ),
        (
            (
                "\u043c\u0430\u0433\u043d\u0438\u0442",
                "\u043f\u044f\u0442\u0435\u0440",
                "\u043f\u0435\u0440\u0435\u043a\u0440",
                "\u043f\u0440\u043e\u0434\u0443\u043a"
            ),
            "Продукты"
        ),
        (
            (
                "\u043e\u0437\u043e\u043d",
                "ozon",
                "wildberries",
                "\u0432\u0430\u0439\u043b\u0434"
            ),
            "Маркетплейсы"
        ),
        (
            (
                "\u0438\u043d\u0442\u0435\u0440\u043d\u0435\u0442",
                "\u0441\u0432\u044f\u0437",
                "tele2",
                "mts",
                "\u043c\u0442\u0441"
            ),
            "Связь"
        )
    ]

    for words, category in mapping:
        if category in categories and any(
            word in text
            for word in words
        ):
            return category

    return fallback


def infer_type(amount, title):

    if amount < 0:
        return "expense"

    text = normalize_value(
        title
    )

    income_words = (
        "\u0437\u0430\u0447\u0438\u0441\u043b",
        "\u043f\u043e\u043f\u043e\u043b\u043d",
        "\u043f\u0435\u0440\u0435\u0432\u043e\u0434 \u043e\u0442",
        "\u0432\u043e\u0437\u0432\u0440\u0430\u0442",
        "salary",
        "income"
    )

    if any(
        word in text
        for word in income_words
    ):
        return "income"

    return "expense"


def parse_import_rows(rows, config):

    header_index = find_header_row(
        rows
    )

    if header_index is None:
        return [], [
            "header not found"
        ]

    headers = rows[header_index]
    data_rows = rows[header_index + 1:]

    date_col = find_column(
        headers,
        (
            "\u0434\u0430\u0442\u0430",
            "date"
        )
    )
    amount_col = find_column(
        headers,
        (
            "\u0441\u0443\u043c\u043c",
            "amount",
            "sum"
        )
    )
    debit_col = find_column(
        headers,
        (
            "\u0440\u0430\u0441\u0445\u043e\u0434",
            "\u0441\u043f\u0438\u0441\u0430\u043d",
            "debit"
        )
    )
    credit_col = find_column(
        headers,
        (
            "\u0434\u043e\u0445\u043e\u0434",
            "\u0437\u0430\u0447\u0438\u0441\u043b",
            "\u043f\u0440\u0438\u0445\u043e\u0434",
            "credit"
        )
    )
    title_col = find_column(
        headers,
        (
            "\u043e\u043f\u0438\u0441",
            "\u043d\u0430\u0437\u043d\u0430\u0447",
            "\u043c\u0435\u0441\u0442\u043e",
            "\u043a\u043e\u043d\u0442\u0440\u0430\u0433",
            "description",
            "details",
            "merchant"
        )
    )
    category_col = find_column(
        headers,
        (
            "\u043a\u0430\u0442\u0435\u0433\u043e\u0440",
            "category"
        )
    )

    parsed = []
    errors = []

    for row in data_rows:
        if not any(
            cell.strip()
            for cell in row
        ):
            continue

        day = parse_bank_date(
            cell(
                row,
                date_col
            )
        )

        if day is None:
            continue

        debit = parse_signed_amount(
            cell(
                row,
                debit_col
            )
        )
        credit = parse_signed_amount(
            cell(
                row,
                credit_col
            )
        )

        amount = None
        item_type = None

        if credit:
            amount = abs(
                credit
            )
            item_type = "income"
        elif debit:
            amount = abs(
                debit
            )
            item_type = "expense"
        else:
            signed = parse_signed_amount(
                cell(
                    row,
                    amount_col
                )
            )

            if signed is None:
                continue

            amount = abs(
                signed
            )
            item_type = infer_type(
                signed,
                " ".join(
                    row
                )
            )

        title = clean_text(
            cell(
                row,
                title_col
            )
            or " ".join(
                row[:6]
            ),
            "SBER IMPORT"
        )
        title = sanitize_bank_text(
            title
        )

        imported_category = clean_text(
            cell(
                row,
                category_col
            ),
            ""
        )

        category = (
            imported_category
            if imported_category
            else guess_category(
                title,
                config
            )
        )

        item = {
            "id": uuid4().hex,
            "type": item_type,
            "amount": round(
                amount,
                2
            ),
            "category": category[:60],
            "title": title,
            "date": day,
            "created": now_text(),
            "updated": now_text(),
            "imported": True
        }

        item["import_key"] = import_key_for(
            item
        )

        parsed.append(
            item
        )

    if not parsed:
        errors.append(
            "no operations parsed"
        )

    return parsed, errors


def normalize_pdf_line(line):

    return re.sub(
        r"\s+",
        " ",
        str(
            line or ""
        )
        .replace(
            "\u00a0",
            " "
        )
        .replace(
            "\u202f",
            " "
        )
        .strip()
    )


def extract_pdf_lines(data):

    lines = []

    try:
        import pdfplumber

        with pdfplumber.open(
            io.BytesIO(
                data
            )
        ) as pdf:
            for page in pdf.pages:
                text = page.extract_text(
                    layout=True
                ) or page.extract_text() or ""

                lines.extend(
                    text.splitlines()
                )

    except Exception:
        try:
            from pypdf import PdfReader

            reader = PdfReader(
                io.BytesIO(
                    data
                )
            )

            for page in reader.pages:
                lines.extend(
                    (
                        page.extract_text() or ""
                    ).splitlines()
                )
        except Exception as error:
            raise ValueError(
                "pdf import needs pdfplumber or pypdf"
            ) from error

    return [
        normalize_pdf_line(
            line
        )
        for line in lines
        if normalize_pdf_line(
            line
        )
    ]


def is_pdf_noise(line):

    text = normalize_value(
        line
    )

    noise_words = (
        "продолжение",
        "следующей странице",
        "номер договора",
        "сбербанк",
        "страница",
        "итого",
        "дата операции",
        "остаток"
    )

    return any(
        word in text
        for word in noise_words
    )


def pdf_start_match(line):

    return re.match(
        r"^(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2})\s+(.+?)\s+([+-]?\d[\d\s]*,\d{2})\s+([+-]?\d[\d\s]*,\d{2})$",
        line
    )


def pdf_detail_match(line):

    return re.match(
        r"^\d{2}\.\d{2}\.\d{4}\s+\d+\s+(.+)$",
        line
    )


def sber_pdf_type(title, amount_text):

    if clean_money_text(
        amount_text
    ).startswith(
        "+"
    ):
        return "income"

    return infer_type(
        -1,
        title
    )


def parse_pdf_import(data, config):

    lines = extract_pdf_lines(
        data
    )

    parsed = []
    current = None

    def push_current():
        if current is None:
            return

        title = current["title"]

        if current.get(
            "detail"
        ):
            title = f"{title} | {current['detail']}"

        title = sanitize_bank_text(
            title
        )

        item = {
            "id": uuid4().hex,
            "type": current["type"],
            "amount": current["amount"],
            "category": guess_category(
                title,
                config
            ),
            "title": clean_text(
                title,
                "SBER PDF IMPORT"
            ),
            "date": current["date"],
            "created": now_text(),
            "updated": now_text(),
            "imported": True,
            "source": "sber_pdf"
        }

        item["import_key"] = import_key_for(
            item
        )

        parsed.append(
            item
        )

    for line in lines:
        if is_pdf_noise(
            line
        ):
            continue

        start = pdf_start_match(
            line
        )

        if start:
            push_current()

            day = parse_bank_date(
                start.group(
                    1
                )
            )
            amount_text = start.group(
                4
            )
            amount = parse_signed_amount(
                amount_text
            )

            if day is None or amount is None:
                current = None
                continue

            title = clean_text(
                start.group(
                    3
                ),
                "SBER PDF IMPORT"
            )
            title = sanitize_bank_text(
                title
            )

            current = {
                "date": day,
                "title": title,
                "detail": "",
                "amount": abs(
                    amount
                ),
                "type": sber_pdf_type(
                    title,
                    amount_text
                )
            }

            continue

        detail = pdf_detail_match(
            line
        )

        if detail and current is not None:
            current["detail"] = clean_text(
                detail.group(
                    1
                ),
                ""
            )
            current["detail"] = sanitize_bank_text(
                current["detail"]
            )
            continue

        if current is not None and len(
            line
        ) > 8:
            current["detail"] = clean_text(
                f"{current.get('detail', '')} {line}".strip(),
                ""
            )
            current["detail"] = sanitize_bank_text(
                current["detail"]
            )

    push_current()

    errors = []

    if not parsed:
        errors.append(
            "no operations parsed from pdf"
        )

    return parsed, errors


def transaction_payload(payload, existing=None):

    if existing is None:
        existing = {}

    item_type = clean_type(
        payload.get(
            "type",
            existing.get(
                "type",
                "expense"
            )
        )
    )

    amount = clean_amount(
        payload.get(
            "amount",
            existing.get(
                "amount",
                0
            )
        )
    )

    item = {
        **existing,
        "id": existing.get(
            "id",
            uuid4().hex
        ),
        "type": item_type,
        "amount": amount,
        "category": clean_text(
            payload.get(
                "category",
                existing.get(
                    "category",
                    "Прочее"
                )
            ),
            "Прочее"
        )[:60],
        "title": clean_text(
            payload.get(
                "title",
                existing.get(
                    "title",
                    ""
                )
            ),
            "Без названия"
        ),
        "date": clean_date(
            payload.get(
                "date",
                existing.get(
                    "date",
                    today_iso()
                )
            )
        ),
        "created": existing.get(
            "created",
            now_text()
        ),
        "updated": now_text()
    }

    item["import_key"] = existing.get(
        "import_key",
        import_key_for(
            item
        )
    )

    return item


def find_transaction(transactions, transaction_id):

    for item in transactions:
        if item.get(
            "id"
        ) == transaction_id:
            return item

    return None


def find_loan(loans, loan_id):

    for item in loans:
        if item.get(
            "id"
        ) == loan_id:
            return item

    return None


def monthly_payment(principal, annual_rate, months):

    principal = float(
        principal or 0
    )
    annual_rate = float(
        annual_rate or 0
    )
    months = int(
        months or 0
    )

    if principal <= 0 or months <= 0:
        return 0

    if annual_rate <= 0:
        return round(
            principal / months,
            2
        )

    rate = annual_rate / 100 / 12
    factor = (1 + rate) ** months

    return round(
        principal * rate * factor / (factor - 1),
        2
    )


def next_due_date(due_day):

    today = date.today()
    day = clean_int(
        due_day,
        1,
        1,
        31
    )

    def build(year, month):
        last_day = calendar.monthrange(
            year,
            month
        )[1]

        return date(
            year,
            month,
            min(
                day,
                last_day
            )
        )

    candidate = build(
        today.year,
        today.month
    )

    if candidate < today:
        month = today.month + 1
        year = today.year

        if month > 12:
            month = 1
            year += 1

        candidate = build(
            year,
            month
        )

    return candidate.isoformat()


def loan_payments(value):

    items = []

    if not isinstance(
        value,
        list
    ):
        return items

    for payment in value:
        if not isinstance(
            payment,
            dict
        ):
            continue

        amount = clean_amount(
            payment.get(
                "amount",
                0
            )
        )

        if amount <= 0:
            continue

        items.append(
            {
                **payment,
                "id": str(
                    payment.get(
                        "id",
                        uuid4().hex
                    )
                ),
                "amount": amount,
                "date": clean_date(
                    payment.get(
                        "date",
                        today_iso()
                    )
                ),
                "note": clean_text(
                    payment.get(
                        "note",
                        ""
                    ),
                    ""
                )[:160],
                "created": str(
                    payment.get(
                        "created",
                        now_text()
                    )
                )
            }
        )

    return sorted(
        items,
        key=lambda item: item.get(
            "date",
            ""
        ),
        reverse=True
    )


def loan_payload(payload, existing=None):

    if existing is None:
        existing = {}

    loan_type = str(
        payload.get(
            "type",
            existing.get(
                "type",
                "credit"
            )
        )
    ).strip().lower()

    if loan_type not in (
        "credit",
        "mortgage",
        "simple"
    ):
        loan_type = "credit"

    principal = clean_amount(
        payload.get(
            "principal",
            existing.get(
                "principal",
                0
            )
        )
    )

    remaining_raw = payload.get(
        "remaining",
        existing.get(
            "remaining",
            principal
        )
    )

    if str(
        remaining_raw or ""
    ).strip() == "":
        remaining_raw = principal

    remaining = clean_amount(
        remaining_raw
    )

    annual_rate = round(
        max(
            0,
            clean_number(
                payload.get(
                    "annual_rate",
                    existing.get(
                        "annual_rate",
                        0
                    )
                ),
                0
            )
        ),
        3
    )

    months = clean_int(
        payload.get(
            "months",
            existing.get(
                "months",
                0
            )
        ),
        0,
        0,
        1200
    )

    payment = clean_amount(
        payload.get(
            "payment",
            existing.get(
                "payment",
                0
            )
        )
    )

    if payment <= 0:
        payment = monthly_payment(
            principal,
            annual_rate,
            months
        )

    status = str(
        payload.get(
            "status",
            existing.get(
                "status",
                "active"
            )
        )
    ).strip().lower()

    if status not in (
        "active",
        "closed"
    ):
        status = "active"

    item = {
        **existing,
        "id": existing.get(
            "id",
            uuid4().hex
        ),
        "type": loan_type,
        "title": clean_text(
            payload.get(
                "title",
                existing.get(
                    "title",
                    ""
                )
            ),
            "Credit"
        )[:80],
        "principal": principal,
        "remaining": min(
            remaining,
            principal
        ) if principal > 0 else remaining,
        "annual_rate": annual_rate,
        "months": months,
        "payment": payment,
        "due_day": clean_int(
            payload.get(
                "due_day",
                existing.get(
                    "due_day",
                    1
                )
            ),
            1,
            1,
            31
        ),
        "start_date": clean_date(
            payload.get(
                "start_date",
                existing.get(
                    "start_date",
                    today_iso()
                )
            )
        ),
        "status": status,
        "payments": loan_payments(
            payload.get(
                "payments",
                existing.get(
                    "payments",
                    []
                )
            )
        ),
        "note": clean_text(
            payload.get(
                "note",
                existing.get(
                    "note",
                    ""
                )
            ),
            ""
        )[:160],
        "created": existing.get(
            "created",
            now_text()
        ),
        "updated": now_text()
    }

    item["next_due"] = next_due_date(
        item["due_day"]
    )

    if item["principal"] > 0:
        item["progress"] = round(
            max(
                0,
                min(
                    1,
                    (
                        item["principal"] - item["remaining"]
                    ) / item["principal"]
                )
            ),
            4
        )
    else:
        item["progress"] = 0

    if item["payment"] > 0 and item["remaining"] > 0:
        item["payments_left"] = int(
            -(-item["remaining"] // item["payment"])
        )
    else:
        item["payments_left"] = 0

    return item


def build_loan_summary(config):

    loans = [
        loan_payload(
            loan,
            loan
        )
        for loan in config.get(
            "loans",
            []
        )
        if isinstance(
            loan,
            dict
        )
    ]

    active = [
        loan
        for loan in loans
        if loan.get(
            "status"
        ) != "closed"
        and float(
            loan.get(
                "remaining",
                0
            ) or 0
        ) > 0
    ]

    principal = sum(
        float(
            loan.get(
                "principal",
                0
            ) or 0
        )
        for loan in active
    )
    remaining = sum(
        float(
            loan.get(
                "remaining",
                0
            ) or 0
        )
        for loan in active
    )
    payment = sum(
        float(
            loan.get(
                "payment",
                0
            ) or 0
        )
        for loan in active
    )

    next_due = ""
    if active:
        next_due = min(
            loan.get(
                "next_due",
                ""
            )
            for loan in active
        )

    paid = max(
        0,
        principal - remaining
    )

    return {
        "count": len(
            loans
        ),
        "active_count": len(
            active
        ),
        "principal": round(
            principal,
            2
        ),
        "remaining": round(
            remaining,
            2
        ),
        "paid": round(
            paid,
            2
        ),
        "payment": round(
            payment,
            2
        ),
        "next_due": next_due,
        "progress": round(
            paid / principal if principal else 0,
            4
        )
    }


def parse_day(value):

    try:
        return datetime.strptime(
            str(
                value
            ),
            "%Y-%m-%d"
        ).date()
    except Exception:
        return date.today()


def period_name(item_date):

    today = date.today()
    delta = (
        today - item_date
    ).days

    if delta == 0:
        return "today"

    if 0 <= delta <= 6:
        return "week"

    if (
        item_date.year == today.year
        and item_date.month == today.month
    ):
        return "month"

    return "all"


def add_pair(bucket, item):

    amount = float(
        item.get(
            "amount",
            0
        ) or 0
    )

    if item.get(
        "type"
    ) == "income":
        bucket["income"] += amount
    else:
        bucket["expense"] += amount

    bucket["balance"] = bucket["income"] - bucket["expense"]


def build_summary(config):

    periods = {
        "today": {
            "income": 0,
            "expense": 0,
            "balance": 0
        },
        "week": {
            "income": 0,
            "expense": 0,
            "balance": 0
        },
        "month": {
            "income": 0,
            "expense": 0,
            "balance": 0
        },
        "all": {
            "income": 0,
            "expense": 0,
            "balance": 0
        }
    }

    by_category = {}
    by_month = {}

    for item in config["transactions"]:
        add_pair(
            periods["all"],
            item
        )

        item_date = parse_day(
            item.get(
                "date"
            )
        )

        name = period_name(
            item_date
        )

        if name in (
            "today",
            "week",
            "month"
        ):
            add_pair(
                periods[name],
                item
            )

            if name == "today":
                add_pair(
                    periods["week"],
                    item
                )
                add_pair(
                    periods["month"],
                    item
                )
            elif name == "week":
                add_pair(
                    periods["month"],
                    item
                )

        month_key = f"{item_date.year}-{item_date.month:02d}"

        by_month.setdefault(
            month_key,
            {
                "date": month_key,
                "income": 0,
                "expense": 0
            }
        )

        if item.get(
            "type"
        ) == "income":
            by_month[month_key]["income"] += float(
                item.get(
                    "amount",
                    0
                ) or 0
            )
        else:
            by_month[month_key]["expense"] += float(
                item.get(
                    "amount",
                    0
                ) or 0
            )
            category = item.get(
                "category",
                "Прочее"
            )
            by_category[category] = by_category.get(
                category,
                0
            ) + float(
                item.get(
                    "amount",
                    0
                ) or 0
            )

    for bucket in periods.values():
        for key in bucket:
            bucket[key] = round(
                bucket[key],
                2
            )

    category_rows = [
        {
            "category": category,
            "amount": round(
                amount,
                2
            )
        }
        for category, amount in sorted(
            by_category.items(),
            key=lambda pair: pair[1],
            reverse=True
        )
    ]

    day_rows = [
        {
            "date": row["date"],
            "income": round(
                row["income"],
                2
            ),
            "expense": round(
                row["expense"],
                2
            )
        }
        for row in sorted(
            by_month.values(),
            key=lambda item: item["date"]
        )[-36:]
    ]

    return {
        "periods": periods,
        "by_category": category_rows,
        "by_day": day_rows,
        "transactions_count": len(
            config["transactions"]
        )
    }


def public_config(config):

    transactions = sorted(
        config["transactions"],
        key=lambda item: (
            item.get(
                "date",
                ""
            ),
            item.get(
                "created",
                ""
            )
        ),
        reverse=True
    )

    return {
        "company_name": config.get(
            "company_name",
            DEFAULT_CONFIG["company_name"]
        ),
        "currency": config.get(
            "currency",
            ""
        ),
        "categories": config.get(
            "categories",
            []
        ),
        "transactions": transactions,
        "subscriptions": config.get(
            "subscriptions",
            []
        ),
        "goals": config.get(
            "goals",
            []
        ),
        "loans": [
            loan_payload(
                loan,
                loan
            )
            for loan in config.get(
                "loans",
                []
            )
            if isinstance(
                loan,
                dict
            )
        ],
        "loan_summary": build_loan_summary(
            config
        ),
        "summary": build_summary(
            config
        )
    }


def rows_from_upload(file_name, data):

    name = normalize_value(
        file_name
    )

    if name.endswith(
        ".xlsx"
    ):
        return xlsx_rows_from_bytes(
            data
        )

    if (
        name.endswith(
            ".csv"
        )
        or name.endswith(
            ".txt"
        )
        or name.endswith(
            ".tsv"
        )
    ):
        return csv_rows_from_bytes(
            data
        )

    raise ValueError(
        "supported import formats: csv, txt, tsv, xlsx, pdf"
    )


def existing_import_keys(transactions):

    keys = set()

    for item in transactions:
        key = item.get(
            "import_key"
        )

        if not key:
            key = import_key_for(
                item
            )
            item["import_key"] = key

        keys.add(
            key
        )

    return keys


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/finans.ico"
    )


@app.route("/")
def index():

    return render_template(
        "index.html",
        page_title=get_service_title(
            SERVICE_ID,
            "БУХГАЛТЕРИЯ ИЗ ПРЕИСПОДНЕЙ"
        )
    )


@app.route("/api/finance")
def api_finance():

    config = load_config()

    return jsonify(
        public_config(
            config
        )
    )


@app.route("/api/transactions", methods=["POST"])
def api_create_transaction():

    payload = request.get_json(
        silent=True
    ) or {}

    item = transaction_payload(
        payload
    )

    if item["amount"] <= 0:
        return jsonify(
            {
                "error": "amount must be greater than zero"
            }
        ), 400

    def add_transaction(config):
        config["transactions"].append(item)
        if item["category"] not in config["categories"]:
            config["categories"].append(item["category"])

    update_config(add_transaction)

    return jsonify(
        item
    ), 201


@app.route("/api/transactions/<transaction_id>", methods=["PUT"])
def api_update_transaction(transaction_id):

    payload = request.get_json(
        silent=True
    ) or {}

    state = {"found": False, "invalid": False}

    def update_transaction(config):
        item = find_transaction(config["transactions"], transaction_id)
        if item is None:
            return
        state["found"] = True
        new_item = transaction_payload(payload, item)
        if new_item["amount"] <= 0:
            state["invalid"] = True
            return
        item.update(new_item)
        if item["category"] not in config["categories"]:
            config["categories"].append(item["category"])

    config = update_config(update_transaction)
    if not state["found"]:
        return jsonify(
            {
                "error": "transaction not found"
            }
        ), 404

    if state["invalid"]:
        return jsonify(
            {
                "error": "amount must be greater than zero"
            }
        ), 400

    item = find_transaction(config["transactions"], transaction_id)

    return jsonify(
        item
    )


@app.route("/api/transactions/<transaction_id>", methods=["DELETE"])
def api_delete_transaction(transaction_id):

    state = {"found": False}

    def delete_transaction(config):
        item = find_transaction(config["transactions"], transaction_id)
        if item is None:
            return
        state["found"] = True
        config["transactions"] = [
            transaction
            for transaction in config["transactions"]
            if transaction.get("id") != transaction_id
        ]

    update_config(delete_transaction)
    if not state["found"]:
        return jsonify(
            {
                "error": "transaction not found"
            }
        ), 404

    return jsonify(
        {
            "ok": True
        }
    )


@app.route("/api/loans", methods=["POST"])
def api_create_loan():

    payload = request.get_json(
        silent=True
    ) or {}

    item = loan_payload(
        payload
    )

    if item["principal"] <= 0:
        return jsonify(
            {
                "error": "principal must be greater than zero"
            }
        ), 400

    update_config(
        lambda config: config["loans"].append(item)
    )

    return jsonify(
        item
    ), 201


@app.route("/api/loans/<loan_id>", methods=["PUT"])
def api_update_loan(loan_id):

    payload = request.get_json(
        silent=True
    ) or {}

    state = {"found": False, "invalid": False}

    def update_loan(config):
        item = find_loan(config["loans"], loan_id)
        if item is None:
            return
        state["found"] = True
        new_item = loan_payload(payload, item)
        if new_item["principal"] <= 0:
            state["invalid"] = True
            return
        item.update(new_item)

    config = update_config(update_loan)
    if not state["found"]:
        return jsonify(
            {
                "error": "loan not found"
            }
        ), 404

    if state["invalid"]:
        return jsonify(
            {
                "error": "principal must be greater than zero"
            }
        ), 400

    item = find_loan(config["loans"], loan_id)

    return jsonify(
        item
    )


@app.route("/api/loans/<loan_id>/payments", methods=["POST"])
def api_add_loan_payment(loan_id):

    payload = request.get_json(
        silent=True
    ) or {}

    amount = clean_amount(
        payload.get(
            "amount",
            0
        )
    )

    if amount <= 0:
        return jsonify(
            {
                "error": "payment amount must be greater than zero"
            }
        ), 400

    state = {"found": False}

    def add_payment(config):
        item = find_loan(config["loans"], loan_id)
        if item is None:
            return
        state["found"] = True

        payment = {
            "id": uuid4().hex,
            "amount": amount,
            "date": clean_date(payload.get("date", today_iso())),
            "note": clean_text(payload.get("note", ""), "")[:160],
            "created": now_text()
        }
        item.setdefault("payments", [])
        item["payments"].append(payment)
        item["remaining"] = round(
            max(0, float(item.get("remaining", 0) or 0) - amount),
            2
        )
        if item["remaining"] <= 0:
            item["status"] = "closed"

        updated = loan_payload(item, item)
        item.clear()
        item.update(updated)

        transaction = transaction_payload({
            "type": "expense",
            "amount": amount,
            "category": "Кредиты",
            "title": f"Платёж по кредиту: {item.get('title', '')}",
            "date": payment["date"]
        })
        config["transactions"].append(transaction)
        if transaction["category"] not in config["categories"]:
            config["categories"].append(transaction["category"])
        state["payment_id"] = payment["id"]
        state["transaction_id"] = transaction["id"]

    config = update_config(add_payment)
    if not state["found"]:
        return jsonify(
            {
                "error": "loan not found"
            }
        ), 404

    item = find_loan(config["loans"], loan_id)
    payment = next(
        entry
        for entry in item["payments"]
        if entry["id"] == state["payment_id"]
    )
    transaction = find_transaction(
        config["transactions"],
        state["transaction_id"]
    )

    return jsonify(
        {
            "loan": item,
            "payment": payment,
            "transaction": transaction
        }
    )


@app.route("/api/loans/<loan_id>", methods=["DELETE"])
def api_delete_loan(loan_id):

    state = {"found": False}

    def delete_loan(config):
        item = find_loan(config["loans"], loan_id)
        if item is None:
            return
        state["found"] = True
        config["loans"] = [
            loan
            for loan in config["loans"]
            if loan.get("id") != loan_id
        ]

    update_config(delete_loan)
    if not state["found"]:
        return jsonify(
            {
                "error": "loan not found"
            }
        ), 404

    return jsonify(
        {
            "ok": True
        }
    )


@app.route("/api/import", methods=["POST"])
def api_import():

    uploaded = request.files.get(
        "file"
    )

    if uploaded is None:
        return jsonify(
            {
                "error": "file not found"
            }
        ), 400

    file_name = uploaded.filename or "import"
    data = uploaded.read()

    if not data:
        return jsonify(
            {
                "error": "file is empty"
            }
        ), 400

    parse_config = load_config()
    try:
        if normalize_value(file_name).endswith(".pdf"):
            parsed, errors = parse_pdf_import(data, parse_config)
        else:
            rows = rows_from_upload(file_name, data)
            parsed, errors = parse_import_rows(rows, parse_config)
    except Exception as error:
        return jsonify(
            {
                "error": str(error)
            }
        ), 400

    state = {
        "imported": 0,
        "skipped": 0,
    }

    def import_transactions(config):
        keys = existing_import_keys(config["transactions"])
        imported = 0
        skipped = 0
        for item in parsed:
            key = item.get("import_key")
            if key in keys:
                skipped += 1
                continue
            keys.add(key)
            config["transactions"].append(item)
            if item["category"] not in config["categories"]:
                config["categories"].append(item["category"])
            imported += 1

        state.update({
            "imported": imported,
            "skipped": skipped,
        })

    update_config(import_transactions)

    return jsonify(
        {
            "ok": True,
            "file": file_name,
            "parsed": len(parsed),
            "imported": state["imported"],
            "skipped_duplicates": state["skipped"],
            "errors": errors
        }
    )


@app.route("/api/export/json")
def export_json():

    config = load_config()

    return Response(
        json.dumps(
            config,
            ensure_ascii=False,
            indent=4
        ),
        mimetype="application/json",
        headers={
            "Content-Disposition": "attachment; filename=financelan.json"
        }
    )


@app.route("/api/export/csv")
def export_csv():

    config = load_config()
    output = io.StringIO()
    writer = csv.writer(
        output,
        delimiter=";"
    )

    writer.writerow(
        [
            "date",
            "type",
            "amount",
            "category",
            "title"
        ]
    )

    for item in sorted(
        config["transactions"],
        key=lambda row: row.get(
            "date",
            ""
        )
    ):
        writer.writerow(
            [
                item.get(
                    "date",
                    ""
                ),
                item.get(
                    "type",
                    ""
                ),
                item.get(
                    "amount",
                    0
                ),
                item.get(
                    "category",
                    ""
                ),
                item.get(
                    "title",
                    ""
                )
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=financelan.csv"
        }
    )


@app.errorhandler(404)
def page_not_found(error):

    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404


if __name__ == "__main__":
    port = service_port()
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
