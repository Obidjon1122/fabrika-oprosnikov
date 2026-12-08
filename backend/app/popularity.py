"""Popularity formula — transparent and explainable.

score = 100 * (w_views * C_views + w_growth * C_growth + w_trends * C_trends),  sum(w) = 1

  C_views  = (log10(views_1d) - log10(min views)) / (log10(max views) - log10(min views))  among today's candidates
  C_growth = clamp(log2(views_1d / avg_views_prev_7d) / 3, 0, 1)        (x1 -> 0, x2 -> 0.33, x8 and more -> 1)
  C_trends = 1 if the topic matches a Google Trends 'trending now' query, else 0

Weights are adaptation parameters (popularity.w_*): they shift towards the factors of topics the
editor actually picks for generation and away from topics the editor dismisses.
"""
import math

FACTORS = ("views", "growth", "trends")
FACTOR_LABELS = {
    "views": "Просмотры за сутки",
    "growth": "Рост к среднему за 7 дней",
    "trends": "Совпадение с Google Trends",
}


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def growth_component(views_1d: int, avg_7d: float | None) -> float:
    if not avg_7d or avg_7d <= 0:
        return 0.0
    g = views_1d / avg_7d
    return clamp(math.log2(g) / 3) if g > 1 else 0.0


def views_component(views_1d: int, min_views: int, max_views: int) -> float:
    lo, hi = math.log10(max(min_views, 1)), math.log10(max(max_views, 1))
    if hi <= lo:
        return 1.0
    return clamp((math.log10(max(views_1d, 1)) - lo) / (hi - lo))


def compute_components(views_1d: int, avg_7d: float | None, min_views: int, max_views: int, trend: dict | None) -> dict:
    return {
        "views": round(views_component(views_1d, min_views, max_views), 4),
        "growth": round(growth_component(views_1d, avg_7d), 4),
        "trends": 1.0 if trend else 0.0,
    }


def normalized_weights(params: dict[str, float]) -> dict[str, float]:
    raw = {f: max(0.0, params.get(f"popularity.w_{f}", 0.0)) for f in FACTORS}
    s = sum(raw.values()) or 1.0
    return {f: raw[f] / s for f in FACTORS}


def score(components: dict, weights: dict[str, float]) -> float:
    return round(100 * sum(weights[f] * float(components.get(f, 0.0)) for f in FACTORS), 1)


def explain(views_1d: int, avg_7d: float | None, growth: float, trend: dict | None, components: dict,
            weights: dict[str, float], pageviews_date: str, estimated: bool = False) -> list[str]:
    """Human-readable reasons why the topic is considered popular (shown in the UI)."""
    out = [
        f"{views_1d:,} просмотров статьи за {pageviews_date} (Wikimedia Pageviews)".replace(",", " ")
        + f" → вклад {100 * weights['views'] * components.get('views', 0):.1f}",
    ]
    if avg_7d and estimated:
        out.append(
            f"Интерес вырос минимум в {growth:.1f} раза: в часть дней прошлой недели статьи не было в топ-1000"
            f" (меньше {avg_7d:,.0f} просмотров/день) — рост оценён снизу".replace(",", " ")
            + f" → вклад {100 * weights['growth'] * components.get('growth', 0):.1f}"
        )
    elif avg_7d:
        if growth >= 1.15:
            out.append(
                f"Интерес вырос в {growth:.1f} раза к среднему за прошлую неделю ({avg_7d:,.0f}/день)".replace(",", " ")
                + f" → вклад {100 * weights['growth'] * components.get('growth', 0):.1f}"
            )
        else:
            out.append(f"Интерес стабильный: среднее за прошлую неделю {avg_7d:,.0f}/день, роста нет".replace(",", " "))
    else:
        out.append("Нет данных о просмотрах за прошлую неделю — рост не учитывается")
    if trend:
        out.append(
            f"Совпадает с запросом «{trend.get('query')}» в Google Trends ({trend.get('traffic') or 'трафик н/д'})"
            + f" → вклад {100 * weights['trends'] * components.get('trends', 0):.1f}"
        )
    return out
