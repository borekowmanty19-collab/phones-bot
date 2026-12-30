"""Оценка шанса сторговаться. Это эвристика по тексту и истории объявления, не гарантия."""
import re, time

NO_HAGGLE = re.compile(r"без\s+торг|торг\s+(не|нет)|торга\s+нет|не\s+торгу|окончательн\w*\s+цен|последн\w+\s+цен|fix(ed)?\s*price", re.I)
HAGGLE = re.compile(r"торг(\s+(есть|возможен|уместен|при\s+осмотре))?|торгуем|договорн|уступ(лю|ка)|сниж(у|ение)|обсуд", re.I)
URGENT = re.compile(r"срочн|быстр\w+\s+продаж|уезжа|нужны\s+деньги|нужны\s+срочно|переезд", re.I)
EXCHANGE = re.compile(r"обмен|trade", re.I)

def haggle_score(text, price_usd, median_usd, first_seen, prev_price=None, price=None, now=None):
    """-> (score 0..100, [причины], процент первоначального предложения)"""
    now = now or time.time()
    text = text or ""
    score, why = 25, []                     # базовый уровень: чуть-чуть торгуются почти везде
    if NO_HAGGLE.search(text):
        score -= 35; why.append("в тексте «без торга»")
    elif HAGGLE.search(text):
        score += 30; why.append("в тексте указан торг")
    if URGENT.search(text):
        score += 20; why.append("продают срочно")
    if EXCHANGE.search(text):
        score += 5; why.append("готовы к обмену")
    days = (now - first_seen) / 86400 if first_seen else 0
    if days >= 14:
        score += 25; why.append(f"висит уже {int(days)} дн.")
    elif days >= 7:
        score += 15; why.append(f"висит {int(days)} дн.")
    elif days >= 3:
        score += 5
    if prev_price and price and price < prev_price:
        score += 10; why.append("цену уже снижали")
    if median_usd and price_usd:
        over = price_usd / median_usd - 1
        if over > 0.10:
            score += 20; why.append(f"дороже рынка на {over:.0%}")
        elif over > 0.03:
            score += 10; why.append("чуть дороже рынка")
        elif over < -0.15:
            score -= 15; why.append("уже сильно ниже рынка")
    score = max(0, min(100, score))
    pct = 0.12 if score >= 65 else 0.08 if score >= 45 else 0.05 if score >= 25 else 0.02
    return score, why, pct

def level(score):
    return "высокий" if score >= 65 else "средний" if score >= 45 else "низкий"
