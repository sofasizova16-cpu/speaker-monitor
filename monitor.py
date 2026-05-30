import requests
from bs4 import BeautifulSoup
import hashlib
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import os

# ================== Настройки Telegram ==================
# Используем только секреты GitHub, без значений по умолчанию
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_IDS = [
    os.getenv("TELEGRAM_CHAT_ID_1"),
    os.getenv("TELEGRAM_CHAT_ID_2")
]

# Проверка, чтобы секреты были заполнены
if not TELEGRAM_BOT_TOKEN or not CHAT_IDS[0] or not CHAT_IDS[1]:
    raise ValueError(
        "Секреты Telegram не заданы! "
        "Добавьте TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID_1 и TELEGRAM_CHAT_ID_2 в Secrets GitHub."
    )

# ================== Список сайтов ==================
SITES = [
    "https://znanierussia.ru/become-speaker",
    "https://mbm.mos.ru/education/speakers/want-to-be-speaker",
    "https://topspeaker.ru/",
    "https://hubspeakers.ru/",
    "https://remote-job.ru/?service=vacancy",
    "https://all-events.ru/",
    "https://expomap.ru/",
    "https://afisha.timepad.ru/moscow",
    "https://speakermarket.ru/",
    "https://leader-id.ru/",
    "https://b-forums.ru/#speaker.sponsor",
    "https://interforums.ru/",
    "https://leaders.club/",
    "https://moscowcapitalclub.com/",
    "https://delovar.ru/",
    "https://club.forbes.ru/",
    "https://wlcclub.ru/",
    "https://skolkovowomenclub.ru/",
    "https://clubfirst.ru/",
    "https://netology.ru/",
    "https://skillbox.ru/",
    "https://gb.ru/",
    "https://productstar.ru/",
    "https://openedu.ru/",
    "https://synergy.ru/",
    "https://spbu.ru/",
    "https://www.hse.ru/",
    "https://britishdesign.ru/",
    "https://sberuniversity.ru/",
    "https://bmstu.ru/",
    "https://itmo.ru/",
    "https://mguu.ru/"
]

# ================== Ключевые слова ==================
APPLICATION_KEYWORDS = [
    "спикер", "лектор", "стать спикером", "стать лектором", "подать заявку",
    "заявка на выступление", "заявка спикера", "предложить доклад",
    "предложить тему", "call for speakers", "cfp", "speaker application", "become a speaker"
]

TOPIC_KEYWORDS = [
    "финанс", "финансы", "финансовый", "финансовое мышление",
    "корпоративные финансы", "бюджет", "инвестиции", "экономика",
    "управление", "менеджмент", "управление изменениями", "стратегия",
    "бизнес", "лидерство"
]

BAD_KEYWORDS = [
    "купить", "продажа", "реклама", "скидка", "резюме", "работа", "вакансия"
]

# ================== Файл для уже отправленных ссылок ==================
SEEN_FILE = "seen_links.json"
if os.path.exists(SEEN_FILE):
    with open(SEEN_FILE, "r", encoding="utf-8") as f:
        seen_data = json.load(f)
else:
    seen_data = {}

# ================== Работа с датами ==================
months = {
    "января":1, "февраля":2, "марта":3, "апреля":4, "мая":5, "июня":6,
    "июля":7, "августа":8, "сентября":9, "октября":10, "ноября":11, "декабря":12
}

def extract_event_dates(text):
    dates = []
    # формат дд.мм.гггг
    pattern1 = re.compile(r'\b([0-3]?\d)\.([01]?\d)\.(20\d\d)\b')
    for day, month, year in pattern1.findall(text):
        try:
            dates.append(datetime(int(year), int(month), int(day)))
        except:
            continue
    # формат дд месяц гггг
    pattern2 = re.compile(r'\b([0-3]?\d)\s(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s(20\d\d)\b')
    for day, month_text, year in pattern2.findall(text):
        try:
            month = months.get(month_text.lower())
            dates.append(datetime(int(year), month, int(day)))
        except:
            continue
    return dates

def filter_future_events(item, current_date=None):
    if current_date is None:
        current_date = datetime.now()
    page_text = item.get("page_text", "")
    dates = extract_event_dates(page_text)
    future_dates = [d for d in dates if d >= current_date]
    if future_dates:
        item["nearest_date"] = min(future_dates)
        return True
    return False

# ================== Анализ страницы ==================
def analyze_page(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=8)
        resp.raise_for_status()
        text = BeautifulSoup(resp.text, "html.parser").get_text(" ", strip=True).lower()
        if any(b in text for b in BAD_KEYWORDS):
            return None
        if any(w in text for w in APPLICATION_KEYWORDS) and any(t in text for t in TOPIC_KEYWORDS):
            keywords_found = [w for w in APPLICATION_KEYWORDS if w in text]
            return {"url": url, "page_text": text, "keywords": keywords_found}
        return None
    except:
        return None

# ================== Проверка всех ссылок сайта ==================
def fetch_site_pages(site_url, max_links=20):
    results = []
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(site_url, headers=headers, timeout=8)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        links = [normalize_url(site_url, a['href']) for a in soup.find_all("a", href=True)]
        links = [l for l in links if l][:max_links]
        links.insert(0, site_url)
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {executor.submit(analyze_page, l): l for l in links}
            for fut in as_completed(futures):
                res = fut.result()
                if res:
                    results.append(res)
    except:
        pass
    return results

# ================== Отправка сообщений ==================
def send_telegram_message(text, chat_ids):
    max_len = 3500
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    parts = [text[i:i+max_len] for i in range(0, len(text), max_len)]
    for chat_id in chat_ids:
        for part in parts:
            payload = {"chat_id": chat_id, "text": part, "disable_web_page_preview": True}
            requests.post(url, json=payload, timeout=10)

# ================== Основной цикл ==================
current_date = datetime.now()
new_items = []

for site in SITES:
    print(f"Обрабатываю сайт: {site}")
    pages = fetch_site_pages(site)
    for p in pages:
        if filter_future_events(p, current_date):
            uid = hashlib.md5(p["url"].encode("utf-8")).hexdigest()
            if uid not in seen_data:
                seen_data[uid] = current_date.isoformat()
                new_items.append(p)

# Сохраняем уже отправленные ссылки
with open("seen_links.json", "w", encoding="utf-8") as f:
    json.dump(seen_data, f, ensure_ascii=False, indent=2)

# Формируем сообщение для Telegram
if not new_items:
    send_telegram_message("Сегодня новых приглашений на спикера не найдено.", CHAT_IDS)
else:
    message = f"Новые приглашения на спикера ({current_date.strftime('%d.%m.%Y')}):\n\n"
    for i, item in enumerate(new_items[:20],1):
        message += f"{i}. Требуется спикер: {item['url']}\n"
        message += f"Ключевые слова: {', '.join(item['keywords'])}\n"
        message += f"Дата мероприятия: {item['nearest_date'].strftime('%d.%m.%Y')}\n"
        message += f"Дата обнаружения: {current_date.strftime('%d.%m.%Y')}\n\n"
    send_telegram_message(message, CHAT_IDS)

print("Готово! Найдено новых страниц:", len(new_items))
