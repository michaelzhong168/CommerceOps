import csv
import re
from dataclasses import asdict
from datetime import date, datetime
from hashlib import sha256
from io import StringIO
from json import dumps
from typing import Final

from app.domain.inspection import DailyPerformance, Dataset

MAX_BYTES: Final = 2 * 1024 * 1024
MAX_ROWS: Final = 3660
COLUMNS: Final = ["date", "revenue", "orders", "refunds"]
AMAZON_COLUMNS: Final = ("date", "ordered product sales", "total order items")
PRODUCT_COLUMNS: Final = {
    "asin",
    "(parent) asin",
    "(child) asin",
    "parent asin",
    "child asin",
    "sku",
}
MONEY = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,2})?")
ORDERS = re.compile(r"[0-9]{1,9}")
GROUPED_COUNT = r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})"
US_MONEY = re.compile(rf"(?:\$\s*|USD\s+)?({GROUPED_COUNT}(?:\.[0-9]{{1,2}})?)", re.IGNORECASE)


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


def amazon_positions(header: list[str]) -> tuple[int, int, int]:
    columns = [column.strip().casefold() for column in header]
    if PRODUCT_COLUMNS.intersection(columns):
        raise InvalidCSV("请选择 Seller Central 的按日销售与流量报表。")
    if not all(column in columns for column in AMAZON_COLUMNS):
        raise InvalidCSV("表头须为 date,revenue,orders,refunds。也可导入 Seller Central 按日报表。")
    if any(columns.count(column) != 1 for column in AMAZON_COLUMNS):
        raise InvalidCSV("Seller Central 报表中的日期、销售额和订单项数列须各出现一次。")
    day, sales, order_items = AMAZON_COLUMNS
    return columns.index(day), columns.index(sales), columns.index(order_items)


def parse_amazon_row(
    values: list[str], positions: tuple[int, int, int], header_length: int
) -> DailyPerformance:
    if len(values) != header_length:
        raise InvalidCSV("数据行的列数须与 Seller Central 表头一致。")
    day, revenue, order_items = (values[index].strip() for index in positions)
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
            business_date = date.fromisoformat(day)
        else:
            business_date = datetime.strptime(day, "%m/%d/%Y").date()
    except ValueError as error:
        raise InvalidCSV("Seller Central 日期须为美国月/日/四位年份或 YYYY-MM-DD。") from error
    amount = US_MONEY.fullmatch(revenue)
    if amount is None:
        raise InvalidCSV("订购商品销售额须为非负美元金额。")
    if not re.fullmatch(GROUPED_COUNT, order_items):
        raise InvalidCSV("订单项数须为最多 9 位的非负整数。")
    return DailyPerformance(
        business_date.isoformat(),
        cents(amount[1].replace(",", "")),
        orders=None,
        refund_cents=None,
        order_items=int(order_items.replace(",", "")),
    )


def read_dataset(name: str, content: bytes) -> Dataset:
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeError as error:
        raise InvalidCSV("请选择 UTF-8 编码的 CSV。") from error

    reader = csv.reader(StringIO(decoded, newline=""), strict=True)
    days: dict[str, DailyPerformance] = {}
    try:
        header = next(reader, [])
        positions = None if header == COLUMNS else amazon_positions(header)
        for values in reader:
            if not values:
                continue
            try:
                if len(days) >= MAX_ROWS:
                    raise InvalidCSV(f"最多接受 {MAX_ROWS} 天数据。")
                day = (
                    parse_amazon_row(values, positions, len(header))
                    if positions
                    else parse_row(values)
                )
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
    if positions is not None:
        digest = sha256(
            dumps([name, "amazon_sales_traffic", *map(asdict, ordered)]).encode()
        ).hexdigest()
        return Dataset(digest, name, "csv", ordered, format="amazon_sales_traffic")

    normalized = [asdict(day) for day in ordered]
    for row in normalized:
        del row["order_items"]
    digest = sha256(dumps([name, *normalized]).encode()).hexdigest()
    return Dataset(digest, name, "csv", ordered)
