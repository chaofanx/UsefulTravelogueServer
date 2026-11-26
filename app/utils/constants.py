"""常量与映射表。"""

from datetime import date, datetime

# 分类 → 图标 映射表
CATEGORY_ICON_MAP: dict[str, str] = {
    "餐饮": "food",
    "交通": "transport",
    "住宿": "hotel",
    "娱乐": "entertainment",
    "门票": "ticket",
    "购物": "shopping",
    "其他": "other",
}

# 分类 → 记账表单展示用 emoji（前端通过 /system/categories 获取，顺序即展示顺序）
CATEGORY_EMOJI_MAP: dict[str, str] = {
    "餐饮": "🍽️",
    "交通": "🚗",
    "住宿": "🏨",
    "娱乐": "🎮",
    "门票": "🎫",
    "购物": "🛍️",
    "其他": "📦",
}

# 分类 → 图标颜色 映射表
CATEGORY_COLOR_MAP: dict[str, str] = {
    "餐饮": "#FF6B6B",
    "交通": "#38C172",
    "住宿": "#4A90D9",
    "娱乐": "#FFD93D",
    "门票": "#6C5CE7",
    "购物": "#FF9F43",
    "其他": "#A0A0A0",
}

# 成员默认头像颜色池
AVATAR_COLORS: list[str] = [
    "#38C172",
    "#FF6B6B",
    "#FFD93D",
    "#6C5CE7",
    "#4A90D9",
    "#FF9F43",
    "#54A0FF",
    "#5F27CD",
    "#01A3A4",
    "#F368E0",
]

# 中文星期映射
WEEKDAY_NAMES: dict[int, str] = {
    0: "星期一",
    1: "星期二",
    2: "星期三",
    3: "星期四",
    4: "星期五",
    5: "星期六",
    6: "星期天",
}


def get_day_of_week(date_str: str) -> str:
    """根据日期字符串计算中文星期。

    Args:
        date_str: YYYY-MM-DD 格式日期。

    Returns:
        中文星期名称（如"星期六"）。
    """
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
        return WEEKDAY_NAMES[d.weekday()]
    except (ValueError, TypeError):
        return ""


def get_icon_for_category(category: str) -> str:
    """根据分类获取图标值。"""
    return CATEGORY_ICON_MAP.get(category, "other")


def get_color_for_category(category: str) -> str:
    """根据分类获取图标颜色。"""
    return CATEGORY_COLOR_MAP.get(category, "#A0A0A0")


def get_avatar_color(index: int) -> str:
    """根据序号获取循环头像颜色。"""
    return AVATAR_COLORS[index % len(AVATAR_COLORS)]


def today_str() -> str:
    """返回今天的日期字符串 YYYY-MM-DD。"""
    return date.today().isoformat()


def now_time_str() -> str:
    """返回当前时间字符串 HH:MM。"""
    return datetime.now().strftime("%H:%M")
