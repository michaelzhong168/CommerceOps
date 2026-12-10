import csv
import re
from dataclasses import asdict
from datetime import date
from hashlib import sha256
from io import StringIO
from json import dumps
from typing import Final

from app.domain.inspection import DailyPerformance, Dataset

MAX_BYTES: Final = 2 * 1024 * 1024
MAX_ROWS: Final = 3660
COLUMNS: Final = ["date", "revenue", "orders", "refunds"]
MONEY = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,2})?")
ORDERS = re.compile(r"[0-9]{1,9}")


class InvalidCSV(ValueError):
    pass


def cents(value: str) -> int:
    if not MONEY.fullmatch(value):
        raise InvalidCSV("金额须为非负美元数字，整数部分最多 9 位，小数最多 2 位。")
    whole, _, fractional = value.partition(".")
    return int(whole) * 100 + int(fractional.ljust(2, "0"))


def parse_row(values: list[str]) -> DailyPerformance:
    if len(values) != len(COLUMNS):
        raise InvalidCSV("每行须包含 4 列。")
    day, revenue, orders, refunds = (value.strip() for value in values)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise InvalidCSV("日期格式须为 YYYY-MM-DD。")
    try:
        date.fromisoformat(day)
    except ValueError as error:
        raise InvalidCSV("日期无效。") from error
    if not ORDERS.fullmatch(orders):
        raise InvalidCSV("订单数须为最多 9 位的非负整数。")
    return DailyPerformance(day, cents(revenue), int(orders), cents(refunds))


def read_dataset(name: str, content: bytes) -> Dataset:
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeError as error:
        raise InvalidCSV("请选择 UTF-8 编码的 CSV。") from error

    reader = csv.reader(StringIO(decoded, newline=""), strict=True)
    days: dict[str, DailyPerformance] = {}
    try:
        if next(reader, []) != COLUMNS:
            raise InvalidCSV("表头须为 date,revenue,orders,refunds。")
        for values in reader:
            if not values:
                continue
            try:
                if len(days) >= MAX_ROWS:
                    raise InvalidCSV(f"最多接受 {MAX_ROWS} 天数据。")
                day = parse_row(values)
                if day.date in days:
                    raise InvalidCSV(f"日期 {day.date} 重复。")
                days[day.date] = day
            except InvalidCSV as error:
                raise InvalidCSV(f"第 {reader.line_num} 行：{error}") from error
    except csv.Error as error:
        raise InvalidCSV(f"第 {reader.line_num} 行附近的 CSV 格式无效。") from error

    if not days:
        raise InvalidCSV("CSV 至少需要一行日经营数据。")
    ordered = tuple(days[day] for day in sorted(days))
    digest = sha256(dumps([name, *(asdict(day) for day in ordered)]).encode()).hexdigest()
    return Dataset(digest, name, "csv", ordered)
