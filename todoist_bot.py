#!/usr/bin/env python3
"""
Telegram-бот → Todoist с умным парсингом

Форматы:
  линару срочно важно - починить сегодня 14:00
  себе важно - созвон с клиентом завтра 10:00
  линару не срочно - обновить презу
  себе - быстрая задача          (без приоритета → Без дат)
"""

import urllib.request, urllib.parse, json, time, re, os, tempfile
from datetime import datetime, timedelta

TG_TOKEN      = "8769934507:AAHLreFHCGSwBkdIF81tyCuCoeOPuuXDD5I"
TODOIST_TOKEN = "eb11bf186e4394e12f6238be55f036f33240a1b5"
TG_BASE       = f"https://api.telegram.org/bot{TG_TOKEN}"
TODOIST_BASE  = "https://api.todoist.com/api/v1"

# ── Проекты и секции ──────────────────────────────────────────────────────────
PROJECTS = {
    "себе":   "6gm573fXPwfGgV4M",   # Дашборд Артём
    "артём":  "6gm573fXPwfGgV4M",
    "линару": "6gm573qvq5rfJrv7",   # Задачи — Проджект
    "линар":  "6gm573qvq5rfJrv7",
    "проджект": "6gm573qvq5rfJrv7",
}

SECTIONS = {
    # Дашборд Артём
    "6gm573fXPwfGgV4M": {
        "срочно_важно":  "6gm57489pGJm2r7v",
        "важно":         "6gm574FF7gx4Vp2M",
        "не_срочно":     "6gm574HrqxcVmW9v",
        "без_даты":      "6gm574X3GJ7WwChv",
    },
    # Задачи — Проджект
    "6gm573qvq5rfJrv7": {
        "срочно_важно":  "6gm574frH3HJRp5f",
        "важно":         "6gm574j8rM347VF7",
        "не_срочно":     "6gm574ppwj8JX32f",
        "без_даты":      "6gm7HMPjxf8GF9Xv",
    },
}

# ── Хелперы ───────────────────────────────────────────────────────────────────
def tg_req(method, data=None):
    url = f"{TG_BASE}/{method}"
    body = json.dumps(data or {}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=15)
        return json.loads(r.read())
    except: return {}

def todoist_req(method, path, data=None):
    url = f"{TODOIST_BASE}/{path}"
    body = json.dumps(data or {}).encode() if data else None
    req = urllib.request.Request(url, body, {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {TODOIST_TOKEN}"
    })
    req.get_method = lambda: method
    try:
        r = urllib.request.urlopen(req, timeout=15)
        return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}

def send(chat_id, text):
    tg_req("sendMessage", {"chat_id": chat_id, "text": text})

# ── Распознавание голоса (Whisper) ────────────────────────────────────────────
_whisper_model = None

def get_whisper():
    global _whisper_model
    if _whisper_model is None:
        print("⏳ Загружаю модель Whisper (первый раз ~1-2 мин)...")
        import whisper
        _whisper_model = whisper.load_model("small")
        print("✅ Whisper готов!")
    return _whisper_model

def transcribe_voice(file_id):
    """Скачивает голосовое из Telegram и транскрибирует через Whisper"""
    try:
        # Получаем ссылку на файл
        info = tg_req("getFile", {"file_id": file_id})
        file_path = info.get("result", {}).get("file_path")
        if not file_path:
            return None
        file_url = f"https://api.telegram.org/file/bot{TG_TOKEN}/{file_path}"

        # Скачиваем во временный файл
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            tmp_path = tmp.name
        urllib.request.urlretrieve(file_url, tmp_path)

        # Транскрибируем
        model = get_whisper()
        result = model.transcribe(tmp_path, language="ru")
        os.unlink(tmp_path)
        return result.get("text", "").strip()
    except Exception as e:
        print(f"Ошибка транскрипции: {e}")
        return None

# ── Парсинг сообщения ─────────────────────────────────────────────────────────
def parse(text):
    original = text.strip()
    t = original.lower()
    result = {"who": None, "section": "без_даты", "priority": 1, "task": None, "due": None}

    # 1. Кому — ищем в любом месте
    for key in sorted(PROJECTS.keys(), key=len, reverse=True):
        if key in t:
            result["who"] = key
            t = re.sub(re.escape(key), "", t, count=1)
            break

    if not result["who"]:
        return None, "Не понял кому задача. Напиши: себе / линару / проджект"

    # 2. Дата/время — ищем до удаления других слов
    MONTHS = {
        "января":1,"февраля":2,"марта":3,"апреля":4,"мая":5,"июня":6,
        "июля":7,"августа":8,"сентября":9,"октября":10,"ноября":11,"декабря":12
    }
    now = datetime.now()

    # Формат "3 июня", "15 октября 14:00", "3 июня 10-30"
    m = re.search(r"(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+(\d{1,2}[:\-]\d{2}))?", t)
    if m:
        day_num = int(m.group(1))
        month_num = MONTHS[m.group(2)]
        time_str = m.group(3)
        year = now.year if (month_num > now.month or (month_num == now.month and day_num >= now.day)) else now.year + 1
        if time_str:
            h, mn = map(int, re.split(r"[:\-]", time_str))
            result["due"] = datetime(year, month_num, day_num, h, mn).strftime("%Y-%m-%dT%H:%M:%S")
        else:
            result["due"] = datetime(year, month_num, day_num).strftime("%Y-%m-%d")
        t = t[:m.start()] + t[m.end():]
    else:
        # Форматы: "сегодня 14:00", "14:00 сегодня", "завтра 10-00", "10-00 завтра", "сегодня", "завтра"
        m = re.search(r"(\d{1,2}[:\-]\d{2})\s+(сегодня|завтра)|(сегодня|завтра)\s+(\d{1,2}[:\-]\d{2})|(сегодня|завтра)", t)
        if m:
            if m.group(1):
                time_str = m.group(1)
                day = m.group(2)
            elif m.group(3):
                day = m.group(3)
                time_str = m.group(4)
            else:
                day = m.group(5)
                time_str = None
            base = now if day == "сегодня" else now + timedelta(days=1)
            if time_str:
                h, mn = map(int, re.split(r"[:\-]", time_str))
                result["due"] = base.replace(hour=h, minute=mn, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%S")
            else:
                result["due"] = base.strftime("%Y-%m-%d")
            t = t[:m.start()] + t[m.end():]

    # 3. Приоритет
    has_ne_srochno = bool(re.search(r"не\s*срочно|несрочно", t))
    has_ne_vazhno  = bool(re.search(r"не\s*важно|неважно", t))
    t_clean = re.sub(r"не\s*срочно|несрочно|не\s*важно|неважно", "", t)
    has_srochno = bool(re.search(r"\bсрочно\b", t_clean))
    has_vazhno  = bool(re.search(r"\bважно\b", t_clean))

    if has_srochno and has_vazhno:
        result["section"]  = "срочно_важно"
        result["priority"] = 4  # красный флаг
    elif has_vazhno and has_ne_srochno:
        # "важно но не срочно" → важно (Q2)
        result["section"]  = "важно"
        result["priority"] = 3
    elif has_vazhno:
        result["section"]  = "важно"
        result["priority"] = 3  # жёлтый флаг
    elif has_ne_srochno or has_ne_vazhno:
        # "не срочно", "не важно", "не срочно не важно"
        result["section"]  = "не_срочно"
        result["priority"] = 2
    else:
        result["section"]  = "без_даты"
        result["priority"] = 1

    # Убираем ключевые слова
    t = re.sub(r"не\s*срочно|несрочно|не\s*важно|неважно", "", t)
    t = re.sub(r"\bсрочно\b|\bважно\b", "", t)
    t = re.sub(r"\bно\b", "", t)

    # 4. Убираем мусор: "и", дефисы, лишние пробелы
    t = re.sub(r"\s+и\s+|\s+и$|^и\s+", " ", t)
    t = re.sub(r"[-–—]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()

    # Восстанавливаем оригинальный регистр: ищем слова из t в original
    if t:
        pattern = re.compile(re.escape(t), re.IGNORECASE)
        m2 = pattern.search(original)
        result["task"] = m2.group(0) if m2 else t
    else:
        result["task"] = ""

    if not result["task"]:
        return None, "Не нашёл текст задачи. Пример: линару срочно важно - починить сегодня 14:00"

    return result, None

# ── День недели → дата ───────────────────────────────────────────────────────
WEEKDAYS_RU = {
    "понедельник": 0, "вторник": 1, "среду": 2, "среда": 2,
    "четверг": 3, "пятницу": 4, "пятница": 4,
    "субботу": 5, "суббота": 5, "воскресенье": 6, "воскресенье": 6,
}

def next_weekday(target_wd):
    now = datetime.now()
    days_ahead = (target_wd - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return (now + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

def extract_due_from_item(text):
    """Вытаскивает дату из текста задачи, возвращает (due, text_без_даты)"""
    t = text.lower()

    # Дни недели: "в понедельник", "в среду"
    m = re.search(r"\bв\s+(" + "|".join(WEEKDAYS_RU.keys()) + r")\b", t)
    if m:
        wd = WEEKDAYS_RU[m.group(1)]
        due = next_weekday(wd)
        clean = text[:m.start()] + text[m.end():]
        return due, re.sub(r"\s+", " ", clean).strip()

    # "3 июня", "15 мая" и т.д.
    MONTHS = {"января":1,"февраля":2,"марта":3,"апреля":4,"мая":5,"июня":6,
              "июля":7,"августа":8,"сентября":9,"октября":10,"ноября":11,"декабря":12}
    m = re.search(r"(\d{1,2})\s+(" + "|".join(MONTHS.keys()) + r")", t)
    if m:
        now = datetime.now()
        d, mo = int(m.group(1)), MONTHS[m.group(2)]
        year = now.year if (mo > now.month or (mo == now.month and d >= now.day)) else now.year + 1
        due = datetime(year, mo, d).strftime("%Y-%m-%d")
        clean = text[:m.start()] + text[m.end():]
        return due, re.sub(r"\s+", " ", clean).strip()

    # сегодня / завтра
    m = re.search(r"\b(сегодня|завтра)\b", t)
    if m:
        base = datetime.now() if m.group(1) == "сегодня" else datetime.now() + timedelta(days=1)
        due = base.strftime("%Y-%m-%d")
        clean = text[:m.start()] + text[m.end():]
        return due, re.sub(r"\s+", " ", clean).strip()

    return None, text

# ── Пакетный парсер списка задач ──────────────────────────────────────────────
def is_bulk(text):
    """Определяет что сообщение — это список задач"""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    list_lines = sum(1 for l in lines if re.match(r"^[\d\-\*•][\)\.\s]", l))
    return list_lines >= 2

def detect_section(line):
    """Определяет секцию по заголовку. Возвращает (section, priority) или None."""
    t = line.lower().strip(" :-")
    has_ne_srochno = bool(re.search(r"\bне\s*срочно\b|несрочно", t))
    has_ne_vazhno  = bool(re.search(r"\bне\s*важно\b", t))
    has_srochno    = bool(re.search(r"\bсрочно\b", t)) and not has_ne_srochno
    has_vazhno     = bool(re.search(r"\bважно\b", t)) and not has_ne_vazhno

    # "Не срочно не важно" / "не срочно" — строка НАЧИНАЕТСЯ с "не"
    if t.startswith("не") and (has_ne_srochno or has_ne_vazhno):
        return "не_срочно", 2

    # "Важно но не срочно" — есть важно И не срочно
    if has_vazhno and has_ne_srochno:
        return "важно", 3

    # "Срочно и важно"
    if has_srochno and has_vazhno:
        return "срочно_важно", 4

    # Просто "важно"
    if has_vazhno:
        return "важно", 3

    # Просто "не срочно"
    if has_ne_srochno:
        return "не_срочно", 2

    return None

WHO_HEADERS = {
    "себе": "себе", "артём": "себе", "арtem": "себе",
    "линар": "линар", "линару": "линар", "проджект": "линар",
}

def parse_bulk(text):
    """Парсит список задач, возвращает [(who, section, priority, task, due), ...]"""
    lines = text.strip().splitlines()
    results = []

    current_who = None
    current_section = "без_даты"
    current_priority = 1

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        low = stripped.lower()

        # Проверяем заголовок WHO (Себе / Линар)
        who_found = None
        for key, val in WHO_HEADERS.items():
            if re.match(r"^" + key + r"[\s:]*$", low):
                who_found = val
                break
        if who_found:
            current_who = who_found
            current_section = "без_даты"
            current_priority = 1
            continue

        # Проверяем заголовок секции (только если строка не начинается с маркера задачи)
        if not re.match(r"^[\d\-\*•]", stripped):
            sec_result = detect_section(stripped)
            if sec_result:
                current_section, current_priority = sec_result
                continue

        # Это строка-задача?
        m = re.match(r"^[\d]+[)\.\s]+(.+)$", stripped)
        if not m:
            m = re.match(r"^[\-\*•]\s*(.+)$", stripped)
        if not m:
            # Просто текст без маркера — тоже добавляем если есть current_who
            task_text = stripped
        else:
            task_text = m.group(1).strip()

        if not task_text or not current_who:
            continue

        due, task_clean = extract_due_from_item(task_text)
        # Пропускаем пустые строки и маркеры без текста (типа "1)")
        if not task_clean or len(task_clean.strip()) < 2:
            continue

        results.append({
            "who": current_who,
            "section": current_section,
            "priority": current_priority,
            "task": task_clean,
            "due": due,
        })

    return results

# ── Создание задачи ───────────────────────────────────────────────────────────
def create_task(parsed):
    project_id = PROJECTS[parsed["who"]]
    section_id = SECTIONS[project_id][parsed["section"]]

    data = {
        "content":    parsed["task"],
        "project_id": project_id,
        "section_id": section_id,
        "priority":   parsed["priority"],
    }
    if parsed["due"]:
        if "T" in parsed["due"]:
            data["due_datetime"] = parsed["due"]
        else:
            data["due_date"] = parsed["due"]

    return todoist_req("POST", "tasks", data)

# ── Главный цикл ──────────────────────────────────────────────────────────────
HELP = """👋 Привет! Пиши задачи так:

<кому> <приоритет> - <задача> <когда>

Примеры:
  себе срочно важно - позвонить клиенту сегодня 14:00
  линару важно - написать сценарий завтра
  себе не срочно - обновить шаблон
  линару - быстрая задача

Кому: себе / линару / проджект
Приоритет: срочно важно / важно / не срочно / (пусто = без даты)
Когда: сегодня / завтра / сегодня 14:00 / завтра 10:30"""

print("🤖 Бот запущен. Ctrl+C чтобы остановить.")
offset = 0

while True:
    try:
        updates = tg_req("getUpdates", {"offset": offset, "timeout": 30})
        for upd in updates.get("result", []):
            offset = upd["update_id"] + 1
            msg     = upd.get("message", {})
            chat_id = msg.get("chat", {}).get("id")
            text    = msg.get("text", "")

            if not chat_id:
                continue

            # Голосовое сообщение
            voice = msg.get("voice") or msg.get("audio")
            if voice and not text:
                send(chat_id, "🎙 Распознаю голосовое...")
                text = transcribe_voice(voice.get("file_id"))
                if not text:
                    send(chat_id, "⚠️ Не удалось распознать голос. Попробуй ещё раз.")
                    continue
                send(chat_id, f"📝 Распознал: «{text}»")

            if not text:
                continue

            if text in ("/start", "/help"):
                send(chat_id, HELP)
                continue

            section_names = {
                "срочно_важно": "🔴 Срочно + Важно",
                "важно":        "🟡 Важно",
                "не_срочно":    "🟢 Не срочно",
                "без_даты":     "📭 Без дат",
            }

            # Пакетный режим
            if is_bulk(text):
                items = parse_bulk(text)
                if not items:
                    send(chat_id, "⚠️ Не смог разобрать список. Проверь формат.")
                    continue
                send(chat_id, f"📋 Создаю {len(items)} задач...")
                ok, fail = 0, 0
                report = []
                for p in items:
                    t = create_task(p)
                    if t.get("id"):
                        ok += 1
                        due_s = f" [{p['due']}]" if p['due'] else ""
                        report.append(f"✅ {section_names[p['section']]} — {p['task']}{due_s}")
                    else:
                        fail += 1
                        report.append(f"❌ {p['task']}")
                    time.sleep(0.2)
                summary = f"✅ Создано: {ok}" + (f", ❌ Ошибок: {fail}" if fail else "")
                send(chat_id, summary + "\n\n" + "\n".join(report))
                continue

            # Одиночная задача
            parsed, err = parse(text)
            if err:
                send(chat_id, f"⚠️ {err}\n\nНапиши /help")
                continue

            task = create_task(parsed)
            if task.get("id"):
                who_label = "твой дашборд" if parsed["who"] in ("себе", "артём") else "Линар (Проджект)"
                sec_label = section_names[parsed["section"]]
                due_label = f"\n⏰ {parsed['due']}" if parsed["due"] else ""
                send(chat_id, f"✅ Задача создана!\n\n📌 {task['content']}\n📂 {who_label}\n🗂 {sec_label}{due_label}")
            else:
                send(chat_id, f"⚠️ Ошибка Todoist: {task}")

    except KeyboardInterrupt:
        print("\nБот остановлен.")
        break
    except Exception as e:
        print(f"Ошибка: {e}")
        time.sleep(5)
