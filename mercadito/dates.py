import calendar


def add_months(date, months):
    """Adds `months` calendar months to `date`, clamping the day to the
    target month's length (e.g. Jan 31 + 1 month -> Feb 28/29, never Mar
    3). Mirrors calendario/recurrence.py's _add_months — kept separate
    since that one is private to recurrence calculations, and this one is
    a general helper for Anuncio.fecha_vencimiento (MV3-c, MV3-d)."""
    month_index = date.month - 1 + months
    year = date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(date.day, calendar.monthrange(year, month)[1])
    return date.replace(year=year, month=month, day=day)
