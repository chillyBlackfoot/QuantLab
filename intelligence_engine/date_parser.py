import re

from datetime import date, datetime, timedelta
from calendar import monthrange


MONTHS = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12
}

NUMBERS = {
    "einem": 1,
    "ein": 1,
    "eins": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwölf": 12
}
def add_months(day, months):

    month_index = day.month - 1 + months

    year = day.year + month_index // 12
    month = month_index % 12 + 1

    valid_day = min(
        day.day,
        monthrange(year, month)[1]
    )

    return date(year, month, valid_day)


def quarter_range(year, quarter):

    start = date(
        year,
        (quarter - 1) * 3 + 1,
        1
    )

    end = add_months(start, 3) - timedelta(days=1)

    return start, end
def extract_date_references(text, published_at=None):

    references = []
    reference_date = None

    if published_at:
        try:
            reference_date = datetime.fromisoformat(
                published_at.replace("Z", "+00:00")
            ).date()
        except (ValueError, TypeError):
            pass

    def add_reference(label, start, end, kind):

        reference = {
            "text": label,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "kind": kind
        }

        if reference not in references:
            references.append(reference)

    # 1. Written dates: 11. Dezember 2026

    month_pattern = "|".join(MONTHS)

    pattern = (
        rf"\b(\d{{1,2}})\.\s*"
        rf"({month_pattern})\s+"
        rf"(20\d{{2}})\b"
    )

    for match in re.finditer(pattern, text, re.IGNORECASE):

        try:
            day = int(match.group(1))
            month = MONTHS[match.group(2).lower()]
            year = int(match.group(3))

            target = date(year, month, day)

            add_reference(
                match.group(),
                target,
                target,
                "exact_date"
            )

        except ValueError:
            continue

    # 2. Numeric dates: 11.12.2026

    pattern = r"\b(\d{1,2})\.(\d{1,2})\.(20\d{2})\b"

    for match in re.finditer(pattern, text):

        try:
            target = date(
                int(match.group(3)),
                int(match.group(2)),
                int(match.group(1))
            )

            add_reference(
                match.group(),
                target,
                target,
                "exact_date"
            )

        except ValueError:
            continue

    # 3. Quarters: Q2 2027

    pattern = r"\bQ([1-4])\s*(20\d{2})\b"

    for match in re.finditer(pattern, text, re.IGNORECASE):

        quarter = int(match.group(1))
        year = int(match.group(2))

        start, end = quarter_range(year, quarter)

        add_reference(
            match.group(),
            start,
            end,
            "quarter"
        )

    # Relative dates require a publication date

    if reference_date is None:
        return references

    # 4. Next week

    pattern = r"\b(?:nächste[nr]?|kommende[nr]?)\s+woche\b"

    for match in re.finditer(pattern, text, re.IGNORECASE):

        start = reference_date + timedelta(
            days=7 - reference_date.weekday()
        )

        end = start + timedelta(days=6)

        add_reference(
            match.group(),
            start,
            end,
            "relative_week"
        )

    # 5. Next quarter

    pattern = r"\b(?:nächstes|nächsten|kommendes|kommenden)\s+quartal\b"

    for match in re.finditer(pattern, text, re.IGNORECASE):

        current_quarter = (reference_date.month - 1) // 3 + 1

        next_quarter = current_quarter + 1
        year = reference_date.year

        if next_quarter > 4:
            next_quarter = 1
            year += 1

        start, end = quarter_range(year, next_quarter)

        add_reference(
            match.group(),
            start,
            end,
            "relative_quarter"
        )

    # 6. In three months / weeks / days

    number_pattern = "|".join(NUMBERS)

    pattern = (
        rf"\bin\s+(\d+|{number_pattern})\s+"
        rf"(monaten?|wochen?|tagen?)\b"
    )

    for match in re.finditer(pattern, text, re.IGNORECASE):

        number = match.group(1).lower()
        unit = match.group(2).lower()

        amount = (
            int(number)
            if number.isdigit()
            else NUMBERS[number]
        )

        if amount > 120:
            continue

        if unit.startswith("monat"):
            target = add_months(reference_date, amount)

        elif unit.startswith("woche"):
            target = reference_date + timedelta(weeks=amount)

        else:
            target = reference_date + timedelta(days=amount)

        add_reference(
            match.group(),
            target,
            target,
            "relative_approximate"
        )

    return references