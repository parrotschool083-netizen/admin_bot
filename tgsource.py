"""Откуда пришёл запрос на /telegram-webhook — наблюдение, без блокировки.

Секрет вебхука опубликован в старом README (публичные репозитории), поэтому любой может прислать поддельный
апдейт. Смена секрета — решение владельца (план в отчёте). До неё бот только ПИШЕТ В ЛОГ запросы, пришедшие не из
сетей Telegram (https://core.telegram.org/bots/webhooks: 149.154.160.0/20 и 91.108.4.0/22), чтобы было видно,
пытается ли кто-то. Ничего не блокируется: правильные апдейты Telegram обрабатываются как раньше."""
import ipaddress
from typing import Iterable, List, Optional

TELEGRAM_NETS = tuple(ipaddress.ip_network(n) for n in ("149.154.160.0/20", "91.108.4.0/22"))


def is_telegram(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return False
    return any(addr in net for net in TELEGRAM_NETS)


def source_ips(forwarded_for: Optional[str], real_ip: Optional[str], peer: Optional[str]) -> List[str]:
    """Все адреса, которые прокси передал о клиенте (X-Forwarded-For целиком, X-Real-IP, адрес соединения)"""
    out: List[str] = []
    for part in (forwarded_for or "").split(","):
        if part.strip():
            out.append(part.strip())
    for x in (real_ip, peer):
        if x and x.strip() and x.strip() not in out:
            out.append(x.strip())
    return out


def from_telegram(ips: Iterable[str]) -> bool:
    """Хоть один адрес из сетей Telegram (прокси Railway дописывает реальный адрес клиента в цепочку)"""
    return any(is_telegram(ip) for ip in ips)
