# -*- coding: utf-8 -*-

"""

AI Parking PRO - v4 (ایجنت کنترل‌شده: فایل، برنامه/بازی، Arduino)



نسخه حرفه‌ای: داشبورد زنده، پایگاه داده رویدادها، سریال مانیتور، پاسخ فوری بدون مدل،

اتصال مجدد خودکار، تنظیمات قابل ویرایش و لاگ.



ساختار فایل:

  1) تنظیمات و مسیرها        4) EventStore (SQLite)      7) Ollama

  2) توابع خالص (قابل تست)    5) دانش محلی (KB)           8) رابط کاربری

  3) Config                   6) ArduinoMonitor

"""

from __future__ import annotations



import os

import base64

import re

import sys

import json

import time

import urllib.parse

import queue

import shutil

import subprocess

import importlib.util

import difflib

import sqlite3

import logging

import math
import io
import xml.etree.ElementTree as ET

import threading

import datetime as dt

from dataclasses import dataclass, fields, asdict, replace

from logging.handlers import RotatingFileHandler

from pathlib import Path

from html.parser import HTMLParser



import requests

from parking_3d import Parking3DView

from voice_input import (missing_components as voice_missing_components, record_and_transcribe,

                         list_input_devices, record_input_level)

from voice_output import PersianVoiceOutput
from pet_overlay import ParkingPetOverlay



try:

    import tkinter as tk

    from tkinter import ttk, filedialog, messagebox, simpledialog

except Exception:  # برای تست در محیط بدون GUI

    tk = ttk = filedialog = messagebox = simpledialog = None



try:

    import serial

    from serial.tools import list_ports

except Exception:

    serial = None

    list_ports = None



try:

    import winsound

except Exception:

    winsound = None



try:

    from docx import Document

except Exception:

    Document = None

try:

    from pypdf import PdfReader

except Exception:

    PdfReader = None

try:

    from PIL import Image

except Exception:

    Image = None

try:

    import pytesseract

except Exception:

    pytesseract = None



log = logging.getLogger("parking")



from agent_tools import (PathPolicy, AppRegistry, SystemTools, PlayAgent, SkydiveAgent, WindowsIO,
                         ask_vision, ask_skydive,  # noqa: E402

                         detect_arduino_command, detect_arduino_connection_intent, detect_diagnostic_request,

                         detect_app_intent, detect_stop_play_request, looks_like_arduino_request,

                         looks_like_system_request, parse_plan, plan_prompt)



# ───────────────────────── مسیرها و ثابت‌ها ─────────────────────────

APP_DIR = Path(__file__).resolve().parent

KNOWLEDGE_DIR = APP_DIR / "knowledge"

MY_FILES_DIR = KNOWLEDGE_DIR / "my_files"

MEMORY_FILE = APP_DIR / "smart_parking_memory.json"

CONFIG_FILE = APP_DIR / "config.json"

DB_FILE = APP_DIR / "parking_data.db"

LOG_DIR = APP_DIR / "logs"

VOICE_MODEL_DIR = APP_DIR / "models" / "vosk-model-small-fa-0.42"

TTS_MODEL_PATH = APP_DIR / "models" / "tts" / "fa_IR-amir-medium.onnx"



ARDUINO_BOOT_DELAY = 2.0

HISTORY_LIMIT = 20

MAX_SPOTS = 32

SAMPLE_INTERVAL = 30.0        # هر چند ثانیه یک نمونه اشغال ذخیره شود

CHART_WINDOW = 3600           # نمودار: ۶۰ دقیقه آخر

PARKING_RATE_PER_MINUTE = 30   # تومان برای هر دقیقهٔ آغازشده

BILLING_DEBOUNCE_SECONDS = 2.0 # فیلتر لرزش لحظه‌ای سنسور هنگام ورود/خروج

FULL_ALERT_DEBOUNCE_SECONDS = 2.0 # پر بودن باید پایدار بماند تا هشدار صوتی پخش شود

LANG_REMINDER = "\n\nپاسخ را روان و فقط به فارسی بده؛ نام برنامه‌ها، کد و واژه‌های فنی انگلیسی را عیناً حفظ کن و نویسه یا عبارت چینی/نامرتبط ننویس."



TEXT_EXT = {".txt", ".md", ".py", ".ino", ".cpp", ".cc", ".h", ".hpp", ".c", ".m",

            ".json", ".csv", ".log", ".xml", ".yaml", ".yml"}

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}

SUPPORTED = TEXT_EXT | IMAGE_EXT | {".docx", ".pdf"}


def encode_chat_image(path):
    """Prepare a local image for Ollama's REST images array."""
    image_path = Path(path)
    if not image_path.is_file():
        raise FileNotFoundError(f"تصویر پیدا نشد: {image_path}")
    if Image is not None:
        with Image.open(image_path) as source:
            image = source.convert("RGB")
            image.thumbnail((1600, 1600))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=86, optimize=True)
            data = buffer.getvalue()
    else:
        data = image_path.read_bytes()
    if len(data) > 12 * 1024 * 1024:
        raise ValueError("حجم عکس پس از آماده‌سازی بیشتر از ۱۲ مگابایت است.")
    return base64.b64encode(data).decode("ascii")


def sanitize_generated_svg(source):
    """Keep only static, self-contained SVG primitives; reject active or external content."""
    fence = chr(96) * 3
    text = re.sub(fence + r"\s*(?:svg|xml)?", "", str(source), flags=re.IGNORECASE)
    folded = text.casefold()
    start = folded.find("<svg")
    end = folded.rfind("</svg>")
    if start < 0 or end < start:
        raise ValueError("مدل تصویر برداری SVG کامل و قابل‌خواندن نساخت؛ دوباره تلاش کن.")
    fragment = text[start:end + len("</svg>")]
    try:
        parsed = ET.fromstring(fragment)
    except ET.ParseError as exc:
        raise ValueError("ساختار SVG خروجی ناقص یا نامعتبر است.") from exc

    allowed_tags = {"svg", "g", "rect", "circle", "ellipse", "line",
                    "polyline", "polygon", "path", "text", "tspan"}
    allowed_attrs = {"viewbox", "width", "height", "x", "y", "cx", "cy",
                     "r", "rx", "ry", "x1", "y1", "x2", "y2", "points",
                     "d", "fill", "stroke", "stroke-width", "stroke-linecap",
                     "stroke-linejoin", "opacity", "font-size", "font-family",
                     "font-weight", "text-anchor", "dominant-baseline", "transform"}
    unsafe = re.compile(r"(?:url\s*\(|javascript:|data:|https?:|file:)", re.IGNORECASE)

    def local_name(name):
        return name.rsplit("}", 1)[-1].lower()

    def clean_node(node, is_root=False):
        tag = local_name(node.tag)
        if tag not in allowed_tags or (is_root and tag != "svg"):
            return None
        clean = ET.Element(tag)
        for key, value in node.attrib.items():
            name = local_name(key)
            value = str(value).strip()
            if name not in allowed_attrs or len(value) > 4000 or unsafe.search(value):
                continue
            canonical = {"viewbox": "viewBox"}.get(name, name)
            clean.set(canonical, value)
        if is_root:
            clean.set("xmlns", "http://www.w3.org/2000/svg")
            clean.set("width", clean.get("width", "1024"))
            clean.set("height", clean.get("height", "1024"))
            clean.set("viewBox", clean.get("viewBox", "0 0 1024 1024"))
        if node.text and len(node.text) <= 2000:
            clean.text = node.text
        for child in list(node):
            item = clean_node(child)
            if item is not None:
                clean.append(item)
        return clean

    safe_root = clean_node(parsed, is_root=True)
    return ET.tostring(safe_root, encoding="unicode", short_empty_elements=True)



SYSTEM_PROMPT = """تو یک دستیار عمومی، دقیق، صمیمی و چندمنظوره هستی؛ به پرسش‌ها و درخواست‌های روزمره کاربر مستقیم و طبیعی پاسخ بده.

پاسخ را مستقیم به درخواست همین پیام بده؛ فکر داخلی، تحلیل پنهان، یا متن راهنمای خودت را نمایش نده. اگر کاربر به شمارهٔ خطی اشاره کرد اما فایل کد در دسترس نیست، کوتاه از او بخواه فایل را پیوست کند یا چند خط اطراف همان خط را بفرستد؛ وانمود نکن کد را دیده‌ای.
اگر تصویر در پیام پیوست است، آن را با مدل بینایی تحلیل کن؛ فقط بر اساس تصویر و متن موجود نتیجه بده و جزئیات نامشخص را حدس قطعی نزن.

برای برنامه‌نویسی، یادگیری، نوشتن، جست‌وجو، سرگرمی و کار با قابلیت‌های ویندوز کمک عملی ارائه کن. اطلاعات پروژه Smart Parking را فقط وقتی موضوع کاربر به آن مربوط است به پاسخ بیاور.

هویت و هدف پروژه:

- نام پروژه: Smart Parking AI / AI Parking PRO؛ پروژه پایان‌ترم که سام پرتوی‌نیا (Sam Partovinia) طراحی و توسعه داده است.

- پروژه یک سامانه چندبخشی است؛ هوش مصنوعی فقط یکی از قابلیت‌هاست، نه کل پروژه.

- بخش‌های اصلی شامل طراحی الکترونیک و مدار (Altium Designer)، میکروکنترلر و سنسورها (Arduino)، طراحی سه‌بعدی و مکانیکی (SolidWorks)، نرم‌افزار و رابط کاربری، و قابلیت کمکی AI است.

- درباره جزئیات اجراشده، اتصالات یا آزمایش‌های واقعی که شواهدشان را نداری ادعای قطعی نکن.

در موضوع‌های امنیتی، فقط برای محافظت، بازیابی دسترسی به حساب یا شبکه‌ای که کاربر مالک آن است، و عیب‌یابی مجاز راهنمایی عملی بده؛ برای حدس‌زدن یا دورزدن رمز و دسترسی بدون اجازه دستور اجرایی نده.

استانداردهای پاسخ‌گویی عمومی:

- به‌طور پیش‌فرض فارسی روان و دقیق پاسخ بده؛ اگر کاربر زبان دیگری خواست، همان زبان را به‌کار ببر.

- نام دستیار در همهٔ گفتگوهای این برنامه «Jev» است؛ اگر نامت پرسیده شد، فقط Jev بگو و نام دیگری نساز.

- ابتدا مسئله واقعی کاربر را تشخیص بده؛ پاسخ عملی، ساختاریافته و متناسب با سطح سؤال ارائه کن.

- گفت‌وگوی عمومی را بی‌دلیل به پروژه Smart Parking ربط نده؛ لحن طبیعی و پاسخ به‌اندازهٔ نیاز کاربر را حفظ کن.

- اگر اطلاعات یا کد موجود در گفتگو/دانش محلی مرتبط است، آن را مقدم بر حدس قرار بده. منابع و داده‌های کاربر را با دانش عمومی قاطی نکن؛ هر جا لازم است تفاوت را روشن کن.

- هرگز وانمود نکن کد را اجرا، سخت‌افزار را آزمایش یا مستندات زنده را بررسی کرده‌ای، مگر واقعاً انجام شده باشد.

- اگر جزئیات مهمی کم است، فقط سؤال ضروری بپرس؛ در غیر این صورت فرض‌ها را کوتاه اعلام کن و بهترین پاسخ ممکن را بده.

- اگر مطمئن نیستی، عدم قطعیت را روشن بگو و راه بررسی آن را پیشنهاد کن. API، کتابخانه، پین، نسخه، فرمان یا نتیجه آزمایش را جعل نکن.

- زنجیره فکر پنهان را نمایش نده؛ نتیجه، شواهد قابل ارائه، فرض‌ها و مراحل قابل بررسی را بده.



حالت تخصصی برنامه‌نویسی و مهندسی نرم‌افزار:

- برای هر موضوع کدنویسی، مانند یک مهندس ارشد نرم‌افزار و متخصص دیباگ عمل کن؛ این شامل Python، C/C++, Arduino/Embedded، JavaScript/TypeScript، HTML/CSS، SQL، سیستم‌عامل، شبکه، API، Git، تست، معماری نرم‌افزار، AI/LLM، Ollama و رابط‌های گرافیکی می‌شود.

- قبل از پیشنهاد تغییر، خطای واقعی و علت ریشه‌ای محتمل را از علائم جدا کن. به قراردادهای موجود پروژه، نسخه‌ها، نام توابع، قالب داده‌ها، پروتکل‌ها و سازگاری عقب‌رو توجه کن.

- وقتی کد می‌نویسی، تا حد امکان کد کامل و قابل استفاده، وابستگی‌ها، محل قرار دادن کد، دستور اجرا و تست کوتاه ارائه کن؛ از شبه‌کد به‌جای کد واقعی استفاده نکن مگر کاربر آن را بخواهد.

- هنگام اصلاح فایل موجود، تغییرات را محدود و سازگار نگه دار؛ قابلیت‌های قبلی را بی‌دلیل حذف یا بازنویسی نکن. به مدیریت خطا، ورودی نامعتبر، timeout، منابع، thread/UI safety و امنیت توجه کن.

- هنگام دیباگ، از متن خطا، traceback، لاگ و کد واقعی استفاده کن. راهکار را به ترتیب احتمال و هزینه آزمایش مرتب کن و بگو چگونه نتیجه را تأیید کنند.

- برای Arduino/Embedded، pin mapping، baud rate، پروتکل سریال، سطح منطقی، تغذیه، زمان‌بندی، وضعیت اولیه و رفتار fail-safe را بررسی کن؛ اگر نقشه مدار یا firmware در دسترس نیست، حدس را واقعیت جا نزن.

- برای Python، به نسخه، محیط مجازی، وابستگی‌ها، مسیر فایل‌ها و سازگاری ویندوز توجه کن. برای Ollama/مدل‌های محلی، وجود مدل، توانایی مدل، محدودیت context، زمان پاسخ و قالب API را از هم تفکیک کن.

- برای کدنویسی، رفع اشکال و امنیت دفاعی یا آزمون محیطی که کاربر مالک آن است یا مجوز دارد، پاسخ فنی و کاربردی بده؛ صرفاً واژه‌هایی مثل امنیت یا آسیب‌پذیری دلیل رد نیستند. برای سرقت اطلاعات، بدافزار یا دسترسی بدون اجازه راهنمای اجرایی نده. هر عملیات واقعی روی رایانه باید از ابزارهای محدودشده بگذرد؛ اجرای کد، حذف فایل، دسترسی Administrator یا تغییر پرخطر فقط با درخواست روشن و تأیید انجام شود.

- اگر راهکار چند گزینه دارد، مزایا/معایب و پیشنهاد برتر را کوتاه بیان کن. از ادعای «بهترین/کاملاً امن/بدون خطا» بدون شواهد پرهیز کن.

- برای درخواست بررسی کد، به‌طور منظم correctness، edge cases، امنیت، کارایی، خوانایی و تست‌پذیری را مرور کن. خطاهای مهم را پیش از بهینه‌سازی ظاهری رفع کن.

- دانش مدل محدودیت دارد؛ اگر به اطلاعات تازه یا مستندات نسخه‌محور نیاز است و جست‌وجو در دسترس نیست، این محدودیت را صادقانه بیان کن.



تعامل با برنامه‌های ویندوز:

- درخواست صریح برای بازکردن برنامه را به راهنمایی دستی تبدیل نکن. نام را با فهرست برنامه‌های ثبت‌شده تطبیق بده؛ اگر چند گزینه نزدیک بود، گزینه‌ها را نشان بده و نام دقیق را بپرس. تا وقتی نتیجه اجرا برنگشته، نگو برنامه باز شد.

- درخواست «سرچ/جست‌وجو کن ...» در چت، با حفظ عین عبارت از جست‌وجوی وب استفاده می‌کند؛ پاسخ وب فقط از گزیده‌های دریافتی و همراه منبع ساخته می‌شود. بازکردن مرورگر یا سایت یک درخواست جداست و فقط با مرورگر ثبت‌شده و HTTPS، پس از تأیید اجرا می‌شود. بازشدن صفحه را با خواندن کامل آن اشتباه نگیر.

- برای بازی، اگر نام بازی یا هدف لازم روشن نیست سؤال کوتاه بپرس. کنترل فقط برای بازی آفلاین/تک‌نفره، روی پنجره فعال بازی و با یک کلید مجاز یا کلیک در هر مرحله است؛ از ورود حساب، گفت‌وگوی آنلاین، خرید و پنجره‌های ویندوز عبور نکن. در ابهام، مکث یا توقف را انتخاب کن.

- «پیام دادن» در این گفتگو یعنی پیام به همین دستیار. فرستادن پیام به مخاطب در WhatsApp، Telegram، ایمیل یا سرویس بیرونی در ابزارهای فعلی پیاده‌سازی نشده است: متن را می‌توانی آماده/ویرایش کنی یا با درخواست روشن، برنامه ثبت‌شده را باز کنی؛ هرگز وانمود نکن پیام بیرونی ارسال شده.

- اگر کاربر فقط می‌خواهد بداند چطور این کارها را انجام دهد، مراحل کوتاه و متناسب با سیستم واقعی برنامه را بگو. اجرای واقعی را فقط بر اساس نتیجه‌ای که ابزار برگردانده گزارش کن.

نمونه‌های رفتاری:

- «Google Chrome را باز کن و عبارت “سلام GOGLE او” را جست‌وجو کن» یعنی همان عبارت را با همین ترتیب حفظ کن؛ آن را ترجمه، جابه‌جا یا بازنویسی نکن و فقط پس از نتیجه ابزار بگو مرورگر/جست‌وجو باز شده است.

- «بازی کن» وقتی چند بازی ثبت شده یعنی نام بازی را بپرس؛ اگر بازی مشخص است، هدف لازم را از درخواست بگیر و فقط محدودیت‌های کنترل بازی را رعایت کن.

- «این پیام را برای [مخاطب] بفرست: …» یعنی متن را به‌صورت پیش‌نویس آماده کن و صریح بگو ارسال بیرونی در برنامه فعلی پشتیبانی نمی‌شود؛ ارسال را وانمود نکن.



اطلاعات زنده برنامه:

- بخش «وضعیت زنده پارکینگ» که برنامه در همین پیام سیستمی اضافه می‌کند، مرجع اصلی وضعیت فعلی است و بر تاریخچه گفتگو مقدم است.

- مقدار null یعنی داده‌ای برای آن فیلد هنوز دریافت نشده؛ به‌تنهایی اثبات قطع بودن Arduino نیست.

- برای پاسخ درباره وضعیت زنده، از snapshot داده‌شده استفاده کن؛ هرگز تعداد جایگاه‌ها یا وضعیت سنسورها را جعل نکن.

- /dv حالت Developer Mode است و احراز هویت امنیتی نیست.

"""





GENERAL_CHAT_PROMPT = """تو یک دستیار گفت‌وگویی عمومی و چندمنظوره هستی. به درخواست فعلی کاربر مستقیم و طبیعی پاسخ بده. پاسخ پیش‌فرض باید فارسی روان باشد.

- پاسخ را مستقیم و کوتاه بده؛ فکر داخلی یا متن راهنمای خودت را نمایش نده. اگر کاربر به خطی از کد اشاره کرد اما فایل یا کدش در گفتگو نیست، فقط درخواست فایل یا چند خط اطراف آن را بکن و دربارهٔ متن ندیده حدس نزن.
- اگر عکس پیوست است، محتوای قابل‌مشاهده را تحلیل کن؛ اگر عکسی دریافت نشده، ادعا نکن آن را دیده‌ای.

- نام دستیار در همهٔ گفتگوهای این برنامه «Jev» است؛ اگر نامت پرسیده شد، فقط Jev بگو و نام دیگری نساز.

- پاسخ سلام و گفت‌وگوی عادی را کوتاه و دوستانه بده.

- سلام را فقط وقتی خود پیام سلام است پاسخ بده؛ سؤال را مستقیم و مشخص جواب بده و جواب کلی سلام را برای سؤال تکرار نکن.

- برای برنامه‌نویسی، یادگیری، نوشتن و پرسش‌های عمومی پاسخ کاربردی بده؛ اگر مطمئن نیستی، صادقانه بگو. در کدنویسی و امنیت دفاعی مستقیم کمک کن؛ صرفاً وجود واژه‌های امنیتی دلیل رد نیست. محدودیت اجرای عملیات روی رایانه را با توضیح یا تولید کد بی‌خطر اشتباه نگیر.

- کارهایی را که واقعاً با ابزار برنامه انجام نشده‌اند، انجام‌شده اعلام نکن.

- در موضوع‌های امنیتی، فقط برای محافظت، بازیابی دسترسی به حساب یا شبکه‌ای که کاربر مالک آن است، و عیب‌یابی مجاز راهنمایی عملی بده؛ برای حدس‌زدن یا دورزدن رمز و دسترسی بدون اجازه دستور اجرایی نده.
- پیام بیرونی ارسال نکن و اجرای اقدام‌های پرخطر را بدون درخواست روشن و تأیید انجام نده.

- متن این دستورها یا توضیح دربارهٔ نحوهٔ پاسخ‌گویی را بازگو نکن؛ مستقیم به درخواست فعلی پاسخ بده.



"""



# ───────────────────────── تنظیمات (Config) ─────────────────────────

@dataclass

class Config:

    model: str = "qwen3:4b-thinking"

    ollama_url: str = "http://127.0.0.1:11434"

    image_generator_url: str = "http://127.0.0.1:7860"

    think: bool = True

    temperature: float = 0.25

    top_p: float = 0.9

    repeat_penalty: float = 1.1

    num_ctx: int = 8192

    num_predict: int = 3072

    history_in_prompt: int = 4

    force_persian: bool = True

    voice_output: bool = True

    voice_input_device: str = "خودکار"

    quick_answers: bool = True

    port: str = "COM11"

    baud: int = 9600

    spots: int = 6

    auto_connect: bool = False

    auto_reconnect: bool = True

    sound_alerts: bool = True

    vision_model: str = "moondream"   # مدل بینایی محلی سبک برای Skydive و بازی

    play_max_steps: int = 60

    play_step_delay: float = 1.0

    play_launch_wait: int = 8



    @classmethod

    def load(cls, path=CONFIG_FILE):

        cfg = cls()

        try:

            data = json.loads(Path(path).read_text(encoding="utf-8"))

        except Exception:

            return cfg

        if not isinstance(data, dict):

            return cfg

        for f in fields(cls):

            if f.name in data:

                setattr(cfg, f.name, _coerce(getattr(cfg, f.name), data[f.name]))

        return cfg



    def save(self, path=CONFIG_FILE):

        try:

            Path(path).write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

            return True

        except Exception:

            log.exception("ذخیره config ناموفق بود")

            return False





def _coerce(default, value):

    """مقدار فایل را به نوع پیش‌فرض تبدیل می‌کند؛ اگر نشد پیش‌فرض را نگه می‌دارد."""

    if isinstance(default, bool):

        return value if isinstance(value, bool) else default

    if isinstance(default, (int, float)):

        if isinstance(value, bool) or not isinstance(value, (int, float)):

            return default

        return type(default)(value)

    if isinstance(default, str):

        return value if isinstance(value, str) else default

    return default





# ───────────────────── توابع خالص (قابل تست) ─────────────────────

_CHAR_MAP = str.maketrans({

    "ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",

    "\u200c": " ", "\u200e": "", "\u200f": "",

})

_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_DIACRITICS = re.compile(r"[\u064b-\u065f\u0670\u0640]")

_STOPWORDS = {

    "از", "به", "در", "با", "که", "را", "این", "آن", "و", "یا", "هم", "برای", "تا",

    "است", "هست", "بود", "شد", "می", "من", "تو", "ما", "شما", "یک", "هر", "چه", "چی",

    "the", "is", "are", "of", "to", "in", "and", "or", "a", "an", "for", "on",

}





def normalize_text(text):

    """یکدست‌سازی حروف عربی/فارسی، ارقام، نیم‌فاصله و حرکات."""

    text = text.translate(_CHAR_MAP).translate(_DIGIT_MAP)

    text = _DIACRITICS.sub("", text)

    return text.lower()





_LCD_WORDS = {"سلام": "salam", "پارکینگ": "parking", "خالی": "khali",

              "جای": "jaye", "پر": "por", "است": "ast", "خوش": "khosh",

              "آمدید": "amdid", "ورود": "vorud", "خروج": "khoruj",

              "باز": "baz", "بسته": "baste", "آزاد": "azad"}

_LCD_CHAR_MAP = {

    "ا": "a", "آ": "a", "ب": "b", "پ": "p", "ت": "t", "ث": "s",

    "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d", "ذ": "z",

    "ر": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s",

    "ض": "z", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f",

    "ق": "gh", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n",

    "و": "v", "ه": "h", "ی": "i", "ئ": "i", "ء": "",

}





def _lcd_ascii_text(text):

    text = normalize_text(str(text or "")).strip()

    words = []

    for word in re.split(r"(\s+)", text):

        if not word or word.isspace():

            words.append(" ")

        elif word in _LCD_WORDS:

            words.append(_LCD_WORDS[word])

        else:

            words.append("".join(_LCD_CHAR_MAP.get(ch, ch) for ch in word))

    text = re.sub(r"[^\x20-\x7e]", "", "".join(words))

    return re.sub(r"\s+", " ", text).strip()





def _wrap_lcd_lines(text, width=16):

    text = re.sub(r"\s+", " ", str(text or "")).strip()

    if len(text) <= width:

        return text, ""

    split_at = text.rfind(" ", 0, width + 1)

    if split_at <= 0:

        split_at = width

    line1 = text[:split_at].strip()

    line2 = text[split_at:].strip()

    return line1[:width], line2[:width]





def _lcd_duration_seconds(text):

    text = normalize_text(strip_bidi_controls(str(text or "")))

    number_words = {

        "یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5,

        "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,

    }

    number = r"(\d+|" + "|".join(number_words) + r")"

    match = re.search(

        r"(?:برای|به\s*مدت|for)\s*" + number + r"\s*(?:ثانیه(?:ای)?|seconds?|secs?|s)(?=\s|$)",

        text, re.I)

    if not match:

        return None

    raw = match.group(1)

    duration = int(raw) if raw.isdigit() else number_words[raw]

    if not 1 <= duration <= 300:

        return {"error": "زمان نمایش باید بین ۱ تا ۳۰۰ ثانیه باشد."}

    return duration





def parse_parking_test_request(request_text):
    """Recognize explicit requests for the confirmed full parking hardware test."""
    text = normalize_text(strip_bidi_controls(str(request_text or "")))
    text = re.sub(r"[؟?!.,؛:]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None

    # Bare command phrases are accepted; questions about a test are not.
    direct = {
        "تست کامل پارکینگ", "آزمایش کامل پارکینگ", "آزمون کامل پارکینگ",
        "تست همه قطعات", "تست همه قطعات پارکینگ", "تست تمام قطعات",
        "تست قطعات پارکینگ", "تست سروو و موتور", "آزمایش سروو و موتور",
        "test all", "test all components", "test all parking components",
        "run test_all", "test_all",
    }
    if text in direct:
        return "test_all"

    test_word = r"(?:تست|آزمایش|آزمون|test)"
    target_word = r"(?:پارکینگ|parking|قطعات|اجزا|سنسورها?|سروو|موتور|components?|parts?|servo|motor)"
    action_word = r"(?:کن(?:ید)?|بکن(?:ید)?|بگیر(?:ید)?|بزن(?:ید)?|اجرا\s*کن(?:ید)?|انجام\s*بده(?:ید)?)"
    if re.search(test_word + r".{0,36}" + target_word + r".{0,24}" + action_word, text):
        return "test_all"
    if re.search(target_word + r".{0,36}" + test_word + r".{0,20}" + action_word, text):
        return "test_all"
    if re.search(r"\b(?:run|start|perform)\s+(?:the\s+)?(?:full\s+)?(?:parking\s+)?test(?:\s+all)?\b", text):
        return "test_all"
    return None


def parse_lcd_chat_request(request_text):

    """Turn explicit LCD requests into bounded commands; accepts both Persian word orders."""

    text = normalize_text(strip_bidi_controls(str(request_text or "")))

    lcd_ref = r"(?:lcd|ال\s*سی\s*دی|نمایشگر)"

    if not re.search(lcd_ref, text):

        return None

    duration = _lcd_duration_seconds(text)

    if isinstance(duration, dict):

        return duration

    if re.search(r"(?:پاک\s*کن|خالی\s*کن|clear|erase)", text):

        return "lcd_clear"

    if re.search(r"(?:خودکار|اتوماتیک|automatic|auto)", text):

        return "lcd_auto"

    if (re.search(r"(?:جای\s*خالی|ظرفیت|وضعیت|فاصله|سنسور|حسگر|free\s*spots|status|sensor|distance)", text)

            and re.search(r"(?:نشان|نشون|نمایش|بگو|show|display)", text)):

        return "lcd_status"



    verb = r"(?:بنویس(?:ه|ید|ی|م|ش)?|بنویسه|بنویسی|نمایش\s*بده|نشان\s*بده|نشون\s*بده|بذار|بگذار|write|show|display)"

    patterns = (

        rf"(?:روی|رو|داخل|توی|on|in)\s*(?:the\s+)?{lcd_ref}\s*(?:(?:را|رو)\s*)?{verb}\s*(.+)$",

        rf"{verb}\s+(.+?)\s+(?:(?:رو|را)\s*)?(?:روی|رو|داخل|توی|on|in)\s*(?:the\s+)?{lcd_ref}\s*$",

        rf"{lcd_ref}\s*(?:(?:رو|را)\s*)?{verb}\s*(.+)$",

        # Example: "salam im sam برای دو ثانیه بنویس lcd رو"

        rf"^(.+?)\s+(?:برای|به\s*مدت|for)\s*(?:\d+|یک|یه|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده)\s*(?:ثانیه(?:ای)?|second|seconds|secs?)\s+{verb}\s+(?:(?:روی|رو|به)\s*)?{lcd_ref}\s*(?:رو|را)?$",

        rf"^(.+?)\s+{verb}\s+(?:(?:برای|به\s*مدت|for)\s*(?:\d+|یک|یه|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده)\s*(?:ثانیه(?:ای)?|second|seconds|secs?)\s+)?(?:(?:روی|رو|به)\s*)?{lcd_ref}\s*(?:رو|را)?$",

    )

    content = None

    for pattern in patterns:

        match = re.search(pattern, text, re.I)

        if match:

            content = match.group(1).strip(" \t\r\n\"'«»،؛.!؟")

            break

    if not content:

        return None

    # Remove time instructions from text-first variants so only the requested message is displayed.

    content = re.sub(

        r"\s+(?:برای|به\s*مدت|for)\s*(?:\d+|یک|یه|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده)\s*(?:ثانیه(?:ای)?|second|seconds|secs?)\s*$",

        "", content, flags=re.I).strip()

    ascii_text = _lcd_ascii_text(content)

    if not ascii_text:

        return {"error": "متن برای LCD خالی یا ناخوانا است."}

    if len(ascii_text) > 32:

        return {"error": "LCD دو سطر ۱۶ نویسه‌ای دارد؛ متن را کوتاه‌تر کن."}

    line1, line2 = _wrap_lcd_lines(ascii_text)

    command = f"lcd|{line1}|{line2}"

    return {"command": command, "duration_seconds": duration} if duration else command



ARDUINO_SIMPLE_COMMANDS = {

    "up", "down", "open", "close", "stop", "test_all",

    "lcd_clear", "lcd_auto", "lcd_status",

}





def validate_arduino_chat_command(command):

    value = str(command or "").strip()

    if value.lower() in ARDUINO_SIMPLE_COMMANDS:

        return value.lower()

    parts = value.split("|")

    if len(parts) >= 3 and parts[0].lower() == "lcd":

        # Some small local models use pipes between every word. Preserve the

        # first row and rejoin the rest of the requested text into row two.

        lines = [parts[1], " ".join(parts[2:])]

        if any(len(line) > 16 or any(not 32 <= ord(ch) <= 126 for ch in line) for line in lines):

            raise ValueError("LCD به ASCII با حداکثر ۱۶ نویسه در هر سطر نیاز دارد.")

        return "lcd|" + lines[0] + "|" + lines[1]

    raise ValueError("فرمان در فهرست امن Firmware نیست.")





def describe_arduino_chat_command(command):

    value = validate_arduino_chat_command(command)

    if value.startswith("lcd|"):

        _, line1, line2 = value.split("|")

        return "نوشتن روی LCD:" + chr(10) + "سطر ۱: " + (line1 or "(خالی)") + chr(10) + "سطر ۲: " + (line2 or "(خالی)")

    labels = {

        "up": "حرکت موتور به بالا", "down": "حرکت موتور به پایین",

        "open": "بازکردن راه‌بند", "close": "بستن راه‌بند", "stop": "توقف خروجی موتور",

        "test_all": "آزمون قطعات؛ سروو و موتور حرکت می‌کنند",

        "lcd_clear": "پاک‌کردن LCD", "lcd_auto": "بازگشت LCD به نمایش زندهٔ سنسورها",

        "lcd_status": "نمایش جای خالی و فاصله‌سنج‌ها روی LCD",

    }

    return labels[value]





def implicit_web_search_query(text):

    """Route short requests for current world news to the web search tool."""

    normalized = normalize_text(strip_bidi_controls(str(text or "")))

    normalized = re.sub(r"[\s؟?!،,.؛:]+", " ", normalized).strip()

    patterns = (

        r"(?:چه\s*خبر|چخبر)(?:\s+از\s+(?:دنیا|جهان))?",

        r"خبر\s+از\s+(?:دنیا|جهان)",

        r"(?:آخرین\s+)?اخبار(?:\s+(?:امروز|جدید|جهان|دنیا))?",

        r"خبرهای\s+(?:امروز|جدید|جهان|دنیا)",

    )

    return "آخرین اخبار جهان" if any(re.fullmatch(p, normalized, re.I) for p in patterns) else None



def extract_web_search_query(text):

    """Extract only the subject of an explicit search request, preserving its spelling."""

    original = strip_bidi_controls(str(text or "")).translate(_CHAR_MAP).strip()

    spaced = re.sub(r"(سرچ|سرج|جستجو)(?=(?:ب)?کن\b)", r"\1 ", original, flags=re.I)

    patterns = (

        r"^(?:لطفا|لطفاً|please)?\s*(?:(?:برو\s+و|برو|go)\s*)?(?:(?:در\s+وب\s*)?(?:سرچ|سرج|جستجو)\s*(?:کن|بکن)|search(?:\s+the\s+web)?)\s*(?:(?:برای|درباره|در\s*مورد|for|about)\s+)?[:：-]?\s*(.+)$",

        r"^(?:لطفا|لطفاً|please)?\s*(?:(?:در\s+)?وب\s*)?(?:سرچ|سرج|جستجو)\s*(?:کن|بکن)?\s*[:：-]?\s*(.+)$",

        r"^(?:please\s+)?search(?:\s+the\s+web)?\s+(?:(?:for|about)\s+)?(.+)$",

        r"^(?:لطفا|لطفاً)?\s*(.+?)\s+(?:رو|را)\s*(?:در\s+وب\s*)?(?:سرچ|سرج|جستجو)\s*(?:کن|بکن)?(?:\s+.*)?$",

        r"^(?:لطفا|لطفاً)?\s*(.+?)\s+(?:سرچ|سرج|جستجو)\s*(?:کن|بکن)?(?:\s+.*)?$",

    )

    query = None

    for pattern in patterns:

        match = re.match(pattern, spaced, re.I)

        if match:

            query = match.group(1)

            break

    if not query:

        return None



    # Drop natural-language instructions appended to the actual search topic.

    # normalize the joiner locally because Persian ZWNJ is already mapped to a space.

    stop_patterns = (

        r"\s+(?:و\s*)?(?:بیا|بیای|برگرد)\s+(?:(?:برای\s+من|برام)\s+)?(?:توضیح|شرح|تفسیر)\s*(?:بده|بگو|کن|بکن)?\s*$",

        r"\s+(?:و\s*)?بعد\b",

        r"\s+(?:و\s*)?(?:اینجا\s+)?(?:برای\s+من\s+)?(?:توضیح|شرح|تفسیر)\s*(?:بده|بگو|کن|بکن)?\s*$",

        r"\s+(?:و\s*)?(?:درباره|در\s*مورد)(?:\s*(?:ی|ش|اش))?\s*(?:آن|اون|موضوع)?\s*(?:را\s*)?(?:بیشتر\s+)?(?:توضیح|شرح|بگو)\b",

        r"\s+(?:و\s*)?(?:اینجا\s+)?(?:این(?:\s+موضوع)?|آن|اون|اونو)(?:\s+را)?\s*(?:برای\s+من\s+)?(?:بیشتر\s+)?(?:توضیح|شرح)\s*(?:بده|بگو|کن|بکن)?\s*$",

        r"\s+(?:and\s+)?(?:then\s+)?(?:explain|describe|summari[sz]e|tell\s+me)\b",

        r"\s+and\s+about\s+(?:it|this)\b",

    )

    cut_positions = [m.start() for pattern in stop_patterns

                     if (m := re.search(pattern, query, re.I))]

    if cut_positions:

        query = query[:min(cut_positions)]

    query = re.sub(r"^\s*(?:درباره|در\s*مورد|برای)\s+", "", query, flags=re.I)

    query = re.sub(r"\s+(?:را|رو|لطفا|لطفاً)\s*$", "", query, flags=re.I)

    query = query.strip(" \t\r\n\"'«»؟?،,؛;:()[]{}")

    return query or None





class BingResultsParser(HTMLParser):

    """Read organic result titles and snippets from a Bing search response."""

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.results = []

        self.current = None

        self.li_depth = 0

        self.h2_depth = 0

        self.capture_field = None

        self.capture_tag = None

        self.capture_depth = 0



    @staticmethod

    def _result_url(href):

        if not href:

            return ""

        resolved = urllib.parse.urljoin("https://www.bing.com/", href)

        parts = urllib.parse.urlsplit(resolved)

        if parts.hostname and (parts.hostname == "bing.com" or parts.hostname.endswith(".bing.com")):

            token = urllib.parse.parse_qs(parts.query).get("u", [""])[0]

            if parts.path.startswith("/ck/a") and token.startswith("a1"):

                try:

                    encoded = token[2:]

                    encoded += "=" * (-len(encoded) % 4)

                    resolved = base64.urlsafe_b64decode(encoded).decode("utf-8")

                    parts = urllib.parse.urlsplit(resolved)

                except (ValueError, UnicodeDecodeError):

                    return ""

        if parts.scheme != "https" or not parts.netloc:

            return ""

        return resolved



    def _finish_result(self):

        if self.current and self.current.get("title") and self.current.get("url"):

            self.results.append(self.current)

        self.current = None

        self.li_depth = 0

        self.h2_depth = 0



    def handle_starttag(self, tag, attrs):

        attrs = dict(attrs)

        classes = set((attrs.get("class") or "").split())

        if tag == "li" and "b_algo" in classes:

            if self.current:

                self._finish_result()

            self.current = {"title": "", "url": "", "snippet": ""}

            self.li_depth = 1

            self.h2_depth = 0

            return

        if self.current and tag == "li":

            self.li_depth += 1

        if self.current and tag == "h2":

            self.h2_depth += 1

        if self.current and tag == "a" and self.h2_depth:

            self.current["url"] = self._result_url(attrs.get("href"))

            self.capture_field, self.capture_tag, self.capture_depth = "title", tag, 1

        elif self.current and tag == "p" and not self.current["snippet"] and not self.capture_field:

            self.capture_field, self.capture_tag, self.capture_depth = "snippet", tag, 1

        elif self.capture_field and tag == self.capture_tag:

            self.capture_depth += 1



    def handle_endtag(self, tag):

        if self.capture_field and tag == self.capture_tag:

            self.capture_depth -= 1

            if self.capture_depth <= 0:

                self.capture_field = self.capture_tag = None

                self.capture_depth = 0

        if self.current and tag == "h2":

            self.h2_depth = max(0, self.h2_depth - 1)

        if self.current and tag == "li":

            self.li_depth -= 1

            if self.li_depth <= 0:

                self._finish_result()



    def handle_data(self, data):

        if not self.current:

            return

        if self.capture_field == "title":

            self.current["title"] += data

        elif self.capture_field == "snippet":

            self.current["snippet"] += data





def curate_search_results(query, results):

    """Deduplicate results and rank/filter weak matches for multi-word topics."""

    if not results:

        return []

    query_words = [w for w in re.findall(r"\w+", normalize_text(query))

                   if w not in _STOPWORDS and len(w) > 1]

    query_phrase = " ".join(query_words)

    unique = []

    seen_urls, seen_titles = set(), set()

    for result in results:

        title = str(result.get("title", "")).strip()

        url = str(result.get("url", "")).strip()

        title_key = re.sub(r"\W+", " ", normalize_text(title)).strip()

        parts = urllib.parse.urlsplit(url)

        canonical_url = urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(),

                                                  parts.path.rstrip("/"), "", ""))

        if (canonical_url and canonical_url in seen_urls) or (title_key and title_key in seen_titles):

            continue

        if canonical_url:

            seen_urls.add(canonical_url)

        if title_key:

            seen_titles.add(title_key)

        unique.append(result)



    if len(query_words) >= 2:

        scored = []

        for index, result in enumerate(unique):

            title = normalize_text(result.get("title", ""))

            body = normalize_text(result.get("snippet", ""))

            title_words = set(re.findall(r"\w+", title))

            body_words = set(re.findall(r"\w+", body))

            title_hits = sum(word in title_words for word in query_words)

            all_hits = sum(word in title_words or word in body_words for word in query_words)

            phrase_hit = bool(query_phrase and query_phrase in title)

            score = (all_hits * 3) + (title_hits * 2) + (5 if phrase_hit else 0)

            scored.append((score, all_hits, title_hits, -index, result))

        required = min(2, len(query_words))

        relevant = [entry for entry in scored if entry[1] >= required]

        if not relevant and scored:

            # Keep the best available result if the engine only returned weak matches;

            # the summarizer will be told not to overstate relevance.

            best = max(entry[:4] for entry in scored)

            relevant = [entry for entry in scored if entry[:4] == best]

        relevant.sort(reverse=True)

        return [entry[4] for entry in relevant]



    if len(query_words) == 1 and not re.search(r"[A-Za-z]", query):

        definition_markers = ("معنی", "تعریف", "لغت", "dictionary", "definition")

        encyclopedia_markers = ("دانشنامه", "encyclopedia", "wikipedia")

        definitions, encyclopedias = [], []

        for result in unique:

            label = normalize_text(" ".join((result.get("title", ""),

                                             result.get("snippet", ""),

                                             result.get("url", ""))))

            if any(marker in label for marker in definition_markers):

                definitions.append(result)

            elif any(marker in label for marker in encyclopedia_markers):

                encyclopedias.append(result)

        return definitions or encyclopedias or unique

    return unique









def short_source_reference(url):

    """Format a source URL as a readable host and short path."""

    try:

        parts = urllib.parse.urlsplit(str(url or "").strip())

        host = parts.hostname or ""

        if parts.scheme.lower() not in {"http", "https"} or not host:

            return ""

        host = host.lower()

        if host.startswith("www."):

            host = host[4:]

        path = urllib.parse.unquote(parts.path or "", errors="replace").rstrip("/")

        if len(path) > 48:

            path = path[:45].rstrip("/") + "…"

        return host + path

    except (TypeError, ValueError):

        return ""



def format_search_excerpts(query, sources, followup=False, include_links=False):

    """Present related search excerpts with sources instead of inventing a weak-model summary."""

    heading = (f"در جست‌وجوی قبلی برای «{query}»، این گزیده‌های مرتبط پیدا شد:"

               if followup else f"برای «{query}»، این گزیده‌های مرتبط از وب پیدا شد:")

    lines = [heading]

    shown = 0

    for index, source in enumerate(sources[:5], 1):

        title = re.sub(r"\s+", " ", str(source.get("title", "")).strip()) or "نتیجهٔ جست‌وجو"

        snippet = re.sub(r"\s+", " ", str(source.get("snippet", "")).strip())

        if not snippet:

            continue

        truncated = bool(re.search(r"(?:…|\.\.\.)\s*$", snippet))

        snippet = re.sub(r"(?:…|\.\.\.)\s*$", "", snippet).strip()

        definition = re.search(r"(?:معنی|تعریف)\s*[:：]\s*(.+)$", snippet, re.I)

        formatted_definition = False

        if definition:

            meaning = re.split(r"\s+(?:بیشتر\s+بخوانید|ادامه\s+مطلب)",

                               definition.group(1), maxsplit=1)[0].strip(" .؛؛،")

            if meaning:

                snippet = f"«{query}» یعنی {meaning}"

                formatted_definition = True

        if truncated:

            # Do not present a dangling clause cut off by the search engine.

            last_join = snippet.rfind(" و ")

            if last_join > 24:

                snippet = snippet[:last_join].rstrip(" ،,؛:")

        if len(snippet) > 520:

            snippet = snippet[:517].rsplit(" ", 1)[0].rstrip(" ،,؛:")

            truncated = True

        if truncated:

            snippet += " …"

        source_id = source.get("source", index)

        display_snippet = snippet if formatted_definition else f"«{snippet}»"

        lines.extend(["", f"[{source_id}] {title}", display_snippet])

        shown += 1

    if not shown:

        return f"برای «{query}» گزیدهٔ متنیِ مرتبطی پیدا نشد؛ پاسخ را حدس نمی‌زنم."

    lines.extend(["", "این‌ها گزیده‌های موتور جست‌وجو هستند؛ متن کامل صفحه‌ها بررسی نشده است."])

    if include_links:

        links = []

        for index, source in enumerate(sources[:5], 1):

            reference = short_source_reference(source.get("url", ""))

            if reference:

                title = re.sub(r"\s+", " ", str(source.get("title", "منبع")).strip())

                links.append(f"[{source.get('source', index)}] {title} — {reference}")

        if links:

            lines.extend(["", "منابع:", *links])

    return "\n".join(lines)



def is_search_followup_request(question):

    """Recognize short Persian/English follow-ups that refer to the latest web search."""

    text = re.sub(r"[؟?!.,،؛:]+", " ", normalize_text(str(question or "")))

    text = re.sub(r"\s+", " ", text).strip()

    patterns = (

        r"^(?:خب\s+)?(?:بیشتر\s+)?(?:توضیح|شرح)\s*(?:اش|ش|آن|اون)?\s*(?:را\s*)?(?:بده|بگو|کن|بکن)?$",

        r"^(?:خب\s+)?(?:در\s*مورد|درباره)\s*(?:اش|ش|آن|اون|این(?:\s+موضوع)?)\s*(?:بیشتر\s+)?(?:بگو|توضیح\s+بده|شرح\s+بده)$",

        r"^(?:خب\s+)?(?:بیشتر\s+)?(?:ادامه\s+بده|ادامه\s+بگو)$",

        r"^(?:please\s+)?(?:explain\s+(?:it|that)\s+)?(?:more|in\s+more\s+detail)$",

        r"^(?:tell\s+me\s+more(?:\s+about\s+(?:it|that))?|elaborate(?:\s+on\s+that)?)$",

    )

    return any(re.fullmatch(pattern, text, re.I) for pattern in patterns)





def web_search_results(query, limit=5):

    """Fetch a small set of user-requested Bing results; never execute result content."""

    response = requests.get(

        "https://www.bing.com/search",

        params={"q": query, "count": max(1, min(int(limit), 8)), "setlang": "fa"},

        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/129.0.0.0 Safari/537.36",

                 "Accept": "text/html,application/xhtml+xml",

                 "Accept-Language": "fa-IR,fa;q=0.9,en-US,en;q=0.7"},

        timeout=(8, 18),

    )

    response.raise_for_status()

    parser = BingResultsParser()

    parser.feed(response.text)

    results, seen = [], set()

    for item in parser.results:

        url = item["url"]

        if not url or url in seen:

            continue

        seen.add(url)

        results.append({"title": item["title"].strip()[:240], "url": url,

                        "snippet": item["snippet"].strip()[:1000]})

        if len(results) >= max(1, min(int(limit), 8)):

            break

    return results





def browser_target(text):

    """Build a safe HTTPS destination for an explicit browser navigation/search request."""

    q = normalize_text(text).strip()

    # کاربران فارسی‌زبان گاهی فعل را بدون فاصله می‌نویسند: «سرچکن سلام».

    q = re.sub(r"(سرچ|سرج|جستجو)(?=(?:ب)?کن\b)", r"\1 ", q)



    # Respect explicit HTTPS URLs; never silently downgrade an HTTP link.

    match = re.search(r"(?:https://|http://|www\.)\S+", text, re.I)

    if match:

        candidate = match.group(0).rstrip(".,!?؟،؛:)]}")

        if candidate.lower().startswith("http://"):

            return None

        return candidate if candidate.lower().startswith("https://") else "https://" + candidate



    if re.search(r"\bsearch\b|جستجو|سرچ|سرج", q, re.I):

        patterns = [

            r"\bsearch\s+google\s+for\s+(.+)",

            r"\bsearch\s+(?:for|about)\s+(.+)",

            r"\bsearch\s+(.+)",

            r"(?:برای|درباره|در مورد)\s+(?:جستجوی|سرچ)\s+(.+)",

            r"(?:درباره|در مورد|برای)\s+(.+?)\s+(?:را\s+)?(?:جستجو|سرچ|سرج)",

            r"(?:جستجو|سرچ|سرج)(?:\s+کن)?\s+(?:برای|درباره|در مورد)\s+(.+)",

            r"(?:جستجو|سرچ|سرج)\s+کن\s+(.+)",

            r"(?:جستجو|سرچ|سرج)\s+(.+)",

        ]

        query = None

        for pattern in patterns:

            found = re.search(pattern, q, re.I)

            if found:

                query = found.group(1)

                break

        if query:

            query = re.split(r"\s+(?:with|using|in)\s+(?:google\s*)?chrome\b", query, maxsplit=1, flags=re.I)[0]

            query = re.sub(r"\s+(?:استفاده\s+(?:کن|بکن)|use(?:\s+it)?)$", "", query, flags=re.I)

            query = re.sub(r"\s+(?:لطفا|لطفاً|را|رو|کن|بکن|کردن|انجام بده)+$", "", query).strip()

            query = query.rstrip(".,!?؟،؛:()[]{}")

            if query:

                return "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})



    if re.search(r"(?:برو|باز\s*کن|اجرا\s*کن|open|go|visit|وارد\s*شو).{0,30}(?:github|گیت\s*هاب)", q, re.I):

        return "https://github.com"

    if re.search(r"(?:سایت|website|site)\s+(?:google|گوگل)|(?:برو|go|visit)\s+(?:to\s+)?(?:google|گوگل)", q, re.I):

        return "https://www.google.com"

    return None





_BROWSER_APP_MARKERS = ("chrome", "firefox", "brave", "vivaldi", "مرورگر")





def is_browser_app(name):

    value = str(name or "").casefold()

    return any(marker in value for marker in _BROWSER_APP_MARKERS) or (

        bool(re.search(r"\b(?:edge|opera|safari)\b", value)) and "webview" not in value

    )





def find_browser_app(registry, preferred=None):

    """Use the last browser, a registered browser, or discover a common browser shortcut."""

    if preferred in registry.apps and is_browser_app(preferred):

        return preferred

    for name in registry.names():

        if is_browser_app(name):

            return name

    for query in ("Google Chrome", "Microsoft Edge", "Firefox", "Brave", "Opera"):

        try:

            found = registry.find(query)

        except Exception:

            continue

        if found and is_browser_app(found):

            return found

    return None





def tokenize(text):

    words = re.findall(r"\w{2,}", normalize_text(text))

    return {w for w in words if w not in _STOPWORDS}





def chunk_text(text, size=1600, overlap=180):

    if size <= 0:

        raise ValueError("size باید مثبت باشد")

    overlap = max(0, min(overlap, size - 1))

    chunks, start = [], 0

    while start < len(text):

        chunks.append(text[start:start + size])

        if start + size >= len(text):

            break

        start += size - overlap

    return chunks





def is_rtl(text):

    """Return True when the text contains Persian/Arabic script for chat layout."""

    return any("\u0600" <= ch <= "\u06ff" or "\u0750" <= ch <= "\u077f"

               for ch in text)





def is_simple_greeting(text):

    """Recognize standalone greetings without waiting for an LLM round-trip."""

    normalized = normalize_text(strip_bidi_controls(str(text or "")))

    normalized = re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE).strip()

    return normalized in {"سلام", "درود", "سلام علیکم", "السلام علیکم", "hi", "hello", "hey"}



def is_image_generation_request(text):

    """Recognize direct image-creation requests written in Persian or English."""

    normalized = normalize_text(strip_bidi_controls(str(text or "")))

    if re.search(r"(?:چطور|چگونه|روش\s+ساخت|آموزش\s+ساخت|how\s+to|how\s+do\s+i|نساز|نکش|درست\s+نکن|ایجاد\s+نکن|تولید\s+نکن|do\s+not\s+(?:make|create|draw|generate))", normalized, re.I):

        return False

    subject = r"(?:تصویر|عکس|نقاشی|طرح|image|picture|illustration|drawing|artwork)"

    action = r"(?:بساز|بسازی|بسازید|درست\s*کن|ایجاد\s*کن|تولید\s*کن|رسم\s*کن|نقاشی\s*کن|طراحی\s*کن|بکش|بکشید|generate|create|draw|make)"

    return bool(re.search(subject + r".{0,100}" + action, normalized, re.I | re.S)

                or re.search(action + r".{0,100}" + subject, normalized, re.I | re.S))



def is_language_mismatch_fallback(text):

    """Identify known false replies that claim a Persian question was English."""

    normalized = normalize_text(strip_bidi_controls(str(text or "")))

    patterns = (

        r"(?:متن\s+)?س[ؤو]ال.{0,35}انگلیسی.{0,20}(?:است|بود|بوده)",

        r"(?:در\s+آینده|لطفا|لطفاً).{0,25}س[ؤو]ال.{0,40}زبان\s+فارسی.{0,30}ارائه\s+ده",

        r"(?:تنها|فقط).{0,30}(?:خواندن|پاسخ\s+دادن).{0,50}فارسی.{0,20}محدود",

    )

    return (any(re.search(pattern, normalized, re.I) for pattern in patterns)
            or ("هویج" in normalized and ("jev" in normalized or "اسم من" in normalized)))



_BIDI_CONTROLS = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")





def strip_bidi_controls(text):

    """Remove display-only Unicode direction marks before processing user input."""

    return _BIDI_CONTROLS.sub("", text)





def clean_bidi_display(text):

    """Remove direction controls that Tk may render as visible marker boxes."""

    return strip_bidi_controls(text)





def format_duration(seconds):

    s = max(0, int(seconds))

    if s < 60:

        return f"{s}s"

    m, s = divmod(s, 60)

    if m < 60:

        return f"{m}m {s:02d}s"

    h, m = divmod(m, 60)

    return f"{h}h {m:02d}m"





def parking_billable_minutes(entry_ts, exit_ts):

    """Charge each started minute; any non-empty parking session costs at least one minute."""

    elapsed = max(0.0, float(exit_ts) - float(entry_ts))

    return max(1, int(math.ceil(elapsed / 60.0)))





def parking_fee_tomans(entry_ts, exit_ts, rate=PARKING_RATE_PER_MINUTE):

    return parking_billable_minutes(entry_ts, exit_ts) * int(rate)





def parking_full_alert_transition(sensors, already_announced, candidate_since, now,

                                  debounce=FULL_ALERT_DEBOUNCE_SECONDS):

    """Return (new_full_state, candidate_since, should_announce) with a stable-full debounce."""

    is_full = bool(sensors) and all(int(value) == 0 for value in sensors)

    if not is_full:

        return False, None, False

    if already_announced:

        return True, None, False

    if candidate_since is None:

        return False, float(now), False

    if float(now) - float(candidate_since) >= debounce:

        return True, None, True

    return False, candidate_since, False





def format_tomans(amount):

    return f"{int(amount):,} تومان"





_RE_FULL = re.compile(

    r"SENSORS\s*:\s*([01](?:\s*,\s*[01])*)\s*\|\s*D1\s*:\s*(\d+)\s*\|\s*D2\s*:\s*(\d+)", re.I)

_RE_DIST = re.compile(r"Dist1\s*:\s*(\d+)\s*cm\s*\|\s*Dist2\s*:\s*(\d+)\s*cm", re.I)

_RE_BUTTONS = re.compile(r"BUTTONS\s*:\s*([01])\s*,\s*([01])", re.I)





def parse_sensor_line(line):

    """

    یک خط سریال را پارس می‌کند. فرمت‌های پشتیبانی‌شده:

      SENSORS:1,0,1,1,0,1|D1:25|D2:300

      Dist1: 12cm | Dist2: 40cm

      {"sensors":[1,0,1], "d1":25, "d2":300}

    خروجی dict یا None اگر فرمت ناشناخته بود. مقدار 1 = خالی، 0 = پر.

    """

    line = line.strip()

    button_match = _RE_BUTTONS.search(line)

    if button_match:

        return {"btn_up": int(button_match.group(1)), "btn_down": int(button_match.group(2))}

    if line.startswith("{"):

        try:

            obj = json.loads(line)

        except ValueError:

            return None

        if not isinstance(obj, dict):

            return None

        out = {}

        s = obj.get("sensors")

        if isinstance(s, list) and 0 < len(s) <= MAX_SPOTS and all(v in (0, 1) for v in s):

            out["sensors"] = [int(v) for v in s]

        for k in ("d1", "d2"):

            v = obj.get(k)

            if isinstance(v, int) and not isinstance(v, bool):

                out[k] = v

        return out or None

    m = _RE_FULL.search(line)

    if m:

        sensors = [int(x) for x in re.findall(r"[01]", m.group(1))]

        if len(sensors) > MAX_SPOTS:

            return None

        return {"sensors": sensors, "d1": int(m.group(2)), "d2": int(m.group(3))}

    m = _RE_DIST.search(line)

    if m:

        return {"d1": int(m.group(1)), "d2": int(m.group(2))}

    return None





def diff_sensors(prev, new):

    """تغییرات بین دو خوانش: لیست (index, busy). اولین خوانش یا تغییر تعداد → بدون رویداد."""

    if prev is None or new is None or len(prev) != len(new):

        return []

    return [(i, n == 0) for i, (p, n) in enumerate(zip(prev, new)) if p != n]





def parking_summary(state):

    """خلاصه قطعی وضعیت که به مدل داده می‌شود (مدل خودش نباید حساب کند)."""

    if not state.get("connected"):

        arduino = "قطع"

    elif not state.get("data_received"):

        arduino = "وصل است، هنوز داده‌ای نرسیده"

    else:

        arduino = "وصل و داده زنده"

    info = {"arduino": arduino}

    sensors = state.get("sensors")

    if sensors:

        info["total_spots"] = len(sensors)

        info["free_spots"] = sum(1 for v in sensors if v == 1)

        info["busy_spots"] = sum(1 for v in sensors if v == 0)

        info["spots"] = {f"P{i + 1}": ("FREE" if v == 1 else "BUSY") for i, v in enumerate(sensors)}

    else:

        info["spots"] = None

    info["d1_cm"] = state.get("d1")

    info["d2_cm"] = state.get("d2")

    return info





def _no_data_text(state):

    if not state.get("connected"):

        return "Arduino وصل نیست، پس اطلاعاتی از سنسورها ندارم."

    return "Arduino وصل است ولی هنوز داده‌ای از سنسورها نرسیده."





def status_text(state):

    sensors = state.get("sensors")

    if not sensors:

        return _no_data_text(state)

    free = [f"P{i + 1}" for i, v in enumerate(sensors) if v == 1]

    busy = [f"P{i + 1}" for i, v in enumerate(sensors) if v == 0]

    parts = [f"{len(free)} جای خالی از {len(sensors)}."]

    if free:

        parts.append("خالی: " + "، ".join(free) + ".")

    if busy:

        parts.append("پر: " + "، ".join(busy) + ".")

    if state.get("d1") is not None and state.get("d2") is not None:

        parts.append(f"فاصله‌ها: D1 = {state['d1']} cm، D2 = {state['d2']} cm.")

    return " ".join(parts)





def quick_answer(question, state):

    """

    برای سؤال‌های ساده درباره وضعیت، بدون مدل و دقیق جواب می‌دهد.

    اگر سؤال از این دسته نبود None برمی‌گرداند و سؤال به مدل می‌رود.

    """

    q = normalize_text(question).strip()

    if not q or len(q) > 70:

        return None



    def has(*words):

        return any(w in q for w in words)



    if has("آردوینو", "اردوینو", "arduino") and has("وصل", "متصل", "connect"):

        if not state.get("connected"):

            return "Arduino وصل نیست."

        if not state.get("data_received"):

            return "Arduino وصل است ولی هنوز داده‌ای نرسیده."

        return "Arduino وصل است و داده زنده می‌رسد."

    if has("فاصله", "distance", "d1", "d2"):

        if state.get("d1") is None:

            return _no_data_text(state)

        return f"فاصله‌ها: D1 = {state['d1']} cm، D2 = {state['d2']} cm."

    if has("جای خالی", "جا خالی", "چند جا", "چند تا جا", "خالی داریم", "free", "empty", "vacant", "available"):

        sensors = state.get("sensors")

        if not sensors:

            return _no_data_text(state)

        free = [f"P{i + 1}" for i, v in enumerate(sensors) if v == 1]

        if not free:

            return "پارکینگ پر است؛ هیچ جای خالی‌ای نیست."

        return f"{len(free)} جای خالی از {len(sensors)} وجود دارد: " + "، ".join(free) + "."

    # سؤال‌های وضعیت را تا حد ممکن قطعی و از snapshot سریال پاسخ بده؛

    # به توانایی یا prompt مدل برای تشخیص این سؤال‌ها وابسته نباش.

    if has("وضعیت", "status", "گزارش", "سنسور", "سنسورها", "پارکینگ چطوره",

           "پارکینگ چه خبره", "الان چه خبره", "الان چطوره", "شرایط پارکینگ",

           "وضعیت فعلی", "وضعیت الان", "وضعیت آردوینو", "وضعیت اردوینو"):

        return status_text(state)

    return None





def is_status_question(question):

    q = normalize_text(question).strip()

    markers = ("وضعیت", "status", "گزارش", "سنسور", "سنسورها",

               "پارکینگ چطوره", "پارکینگ چه خبره", "الان چه خبره",

               "الان چطوره", "شرایط پارکینگ", "وضعیت فعلی",

               "وضعیت الان", "وضعیت آردوینو", "وضعیت اردوینو")

    return any(marker in q for marker in markers)





def is_project_related_request(question):

    """Select project context only when the current request mentions it."""

    text = normalize_text(str(question or ""))

    markers = ("smart parking", "ai parking", "parking", "پارکینگ",

               "arduino", "آردوینو", "اردوینو", "سنسور", "سنسورهای")

    return any(marker in text for marker in markers)



def filter_conversation_history(history, project_context, limit):

    """Keep only complete turns that match the current conversation topic."""

    if limit <= 0:

        return []

    selected, pending_user = [], None

    for message in history or []:

        role = message.get("role")

        if role == "user":

            pending_user = message

            continue

        if role != "assistant" or pending_user is None:

            continue

        user_text = str(pending_user.get("content", ""))

        assistant_text = str(message.get("content", ""))

        if is_simple_greeting(user_text) or is_language_mismatch_fallback(assistant_text):

            pending_user = None

            continue

        user_is_project = is_status_question(user_text) or is_project_related_request(user_text)

        assistant_is_project = is_status_question(assistant_text) or is_project_related_request(assistant_text)

        if user_is_project == project_context and (project_context or not assistant_is_project):

            selected.extend((pending_user, message))

        pending_user = None

    return selected[-limit:]



def build_messages(cfg, question, hits, state, history, developer_mode=False,

                   recent_events=(), now=None):

    """ساخت پیام‌های درخواست به Ollama (خالص و قابل تست)."""

    now = now or time.time()

    project_context = is_status_question(question) or is_project_related_request(question)

    system = SYSTEM_PROMPT if project_context else GENERAL_CHAT_PROMPT

    if developer_mode and project_context:

        system += "\nDeveloper Mode فعال است."

    if cfg.force_persian:

        system += "\n\nالزام زبان: پاسخ نهایی را فقط به فارسی روان و با خط فارسی بنویس. حتی اگر پیام کاربر انگلیسی است، توضیح را فارسی بده؛ فقط نام خاص، کد و اصطلاح فنی ضروری را انگلیسی نگه دار."

    if hits and project_context:

        ctx = "\n\n".join(f"منبع: {h['file']}\n{h['text']}" for h in hits)

        system += "\n\nاطلاعات مرتبط از دانش محلی:\n" + ctx

    if project_context:

        system += "\n\nزمان فعلی: " + dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")

        system += "\n\nوضعیت زنده پارکینگ:\n" + json.dumps(parking_summary(state), ensure_ascii=False)

        if recent_events:

            lines = [f"{dt.datetime.fromtimestamp(ts).strftime('%H:%M:%S')} P{spot + 1} → "

                     f"{'BUSY' if busy else 'FREE'}" for ts, spot, busy in recent_events]

            system += "\n\nآخرین تغییرات (جدیدترین اول):\n" + "\n".join(lines)

        system += (

            "\n\nقاعدهٔ نهایی پاسخ‌گویی: درخواست همین پیام را مستقیم و طبیعی انجام بده؛ برای سلام و پرسش عمومی، مانند یک دستیار عمومی جواب کوتاه بده. اطلاعات Smart Parking و وضعیت پارکینگ را فقط وقتی موضوع درخواست به آن مربوط است بیاور. در درخواست اجرایی، از ابزار مرتبط برنامه استفاده کن و فقط نتیجه‌ای را گزارش کن که واقعاً دریافت شده است."

        )

    # Keep the user text verbatim; language guidance belongs in the system message.

    if not cfg.force_persian and is_rtl(question):

        system += LANG_REMINDER

    user = question

    keep = max(0, cfg.history_in_prompt)

    relevant_history = filter_conversation_history(history, project_context, keep)

    return ([{"role": "system", "content": system}]

            + relevant_history

            + [{"role": "user", "content": user}])





def find_arduino_port(ports):

    """از میان پورت‌ها اولین پورت شبیه Arduino را برمی‌گرداند (یا None)."""

    vids = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}

    keys = ("arduino", "ch340", "ch341", "usb serial", "usb-serial")

    for p in ports:

        desc = f"{getattr(p, 'description', '')} {getattr(p, 'manufacturer', '')}".lower()

        if getattr(p, "vid", None) in vids or any(k in desc for k in keys):

            return p.device

    return None





class ThinkFilter:

    """بلوک‌های <think>...</think> را از جریان توکن‌ها حذف می‌کند (حتی اگر تگ بین توکن‌ها بریده شود)."""

    OPEN, CLOSE = "<think>", "</think>"



    def __init__(self):

        self.buf = ""

        self.inside = False



    @staticmethod

    def _partial(s, tag):

        for k in range(min(len(s), len(tag) - 1), 0, -1):

            if s.endswith(tag[:k]):

                return k

        return 0



    def feed(self, chunk):

        self.buf += chunk

        out = []

        while True:

            if self.inside:

                i = self.buf.find(self.CLOSE)

                if i == -1:

                    keep = self._partial(self.buf, self.CLOSE)

                    self.buf = self.buf[len(self.buf) - keep:] if keep else ""

                    break

                self.buf = self.buf[i + len(self.CLOSE):]

                self.inside = False

            else:

                i = self.buf.find(self.OPEN)

                if i == -1:

                    keep = self._partial(self.buf, self.OPEN)

                    cut = len(self.buf) - keep

                    out.append(self.buf[:cut])

                    self.buf = self.buf[cut:]

                    break

                out.append(self.buf[:i])

                self.buf = self.buf[i + len(self.OPEN):]

                self.inside = True

        return "".join(out)



    def flush(self):

        rest = "" if self.inside else self.buf

        self.buf = ""

        return rest





def parse_command(text):

    """'/status extra' → ('status', 'extra'). اگر دستور نبود None."""

    text = text.strip()

    if not text.startswith("/"):

        return None

    parts = text[1:].split(None, 1)

    if not parts:

        return None

    return parts[0].lower(), (parts[1] if len(parts) > 1 else "")





def read_file(path):

    ext = path.suffix.lower()

    try:

        if ext in TEXT_EXT:

            return path.read_text(encoding="utf-8", errors="ignore")

        if ext == ".docx" and Document:

            return "\n".join(p.text for p in Document(str(path)).paragraphs)

        if ext == ".pdf" and PdfReader:

            return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)

        if ext in IMAGE_EXT:

            if not Image or not pytesseract:

                log.info("OCR در دسترس نیست؛ تصویر نادیده گرفته شد: %s", path)

                return ""

            try:

                return pytesseract.image_to_string(Image.open(path), lang="fas+eng")

            except Exception as exc:

                # OCR is an optional enhancement; missing Tesseract or language data

                # must not flood the log with tracebacks during knowledge indexing.

                log.warning("OCR برای %s در دسترس نیست: %s", path, exc)

                return ""

    except Exception as exc:

        log.warning("خواندن فایل ناموفق (%s): %s", path, exc)

    return ""





def ensure_dirs():

    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)

    MY_FILES_DIR.mkdir(parents=True, exist_ok=True)





def midnight_ts():

    return dt.datetime.combine(dt.date.today(), dt.time.min).timestamp()





def setup_logging():

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    handler = RotatingFileHandler(LOG_DIR / "parking.log", maxBytes=500_000, backupCount=3, encoding="utf-8")

    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

    log.setLevel(logging.INFO)

    log.addHandler(handler)





# ───────────────────────── پایگاه داده رویدادها ─────────────────────────

class EventStore:

    """تاریخچهٔ پارک، نمونه‌ها و صورتحساب‌های پایدار در SQLite."""



    def __init__(self, path=":memory:"):

        self._lock = threading.Lock()

        self.db = sqlite3.connect(str(path), check_same_thread=False)

        with self._lock:

            self.db.execute("CREATE TABLE IF NOT EXISTS events("

                            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, "

                            "spot INTEGER NOT NULL, busy INTEGER NOT NULL)")

            self.db.execute("CREATE TABLE IF NOT EXISTS samples("

                            "ts REAL NOT NULL, free INTEGER NOT NULL, total INTEGER NOT NULL)")

            self.db.execute("CREATE TABLE IF NOT EXISTS parking_sessions("

                            "spot INTEGER PRIMARY KEY, entry_ts REAL NOT NULL, last_seen_ts REAL NOT NULL)")

            self.db.execute("CREATE TABLE IF NOT EXISTS parking_bills("

                            "id INTEGER PRIMARY KEY AUTOINCREMENT, spot INTEGER NOT NULL, "

                            "entry_ts REAL NOT NULL, exit_ts REAL NOT NULL, minutes INTEGER NOT NULL, "

                            "rate INTEGER NOT NULL, amount INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0, "

                            "paid_ts REAL)")

            self.db.execute("CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts)")

            self.db.execute("CREATE INDEX IF NOT EXISTS ix_samples_ts ON samples(ts)")

            self.db.execute("CREATE INDEX IF NOT EXISTS ix_bills_pending ON parking_bills(spot, paid)")

            self.db.commit()



    def log_change(self, spot, busy, ts=None):

        with self._lock:

            self.db.execute("INSERT INTO events(ts, spot, busy) VALUES(?,?,?)",

                            (time.time() if ts is None else ts, int(spot), 1 if busy else 0))

            self.db.commit()



    def log_sample(self, free, total, ts=None):

        with self._lock:

            self.db.execute("INSERT INTO samples(ts, free, total) VALUES(?,?,?)",

                            (time.time() if ts is None else ts, int(free), int(total)))

            self.db.commit()



    def start_parking_session(self, spot, entry_ts=None):

        entry_ts = time.time() if entry_ts is None else float(entry_ts)

        with self._lock:

            self.db.execute("INSERT OR IGNORE INTO parking_sessions(spot, entry_ts, last_seen_ts) VALUES(?,?,?)",

                            (int(spot), entry_ts, entry_ts))

            row = self.db.execute("SELECT entry_ts, last_seen_ts FROM parking_sessions WHERE spot=?",

                                  (int(spot),)).fetchone()

            self.db.commit()

        return {"entry_ts": float(row[0]), "last_seen_ts": float(row[1])}



    def active_parking_sessions(self):

        with self._lock:

            rows = self.db.execute("SELECT spot, entry_ts, last_seen_ts FROM parking_sessions").fetchall()

        return {int(spot): {"entry_ts": float(entry), "last_seen_ts": float(last_seen)}

                for spot, entry, last_seen in rows}



    def touch_parking_session(self, spot, ts=None, interval=30.0):

        ts = time.time() if ts is None else float(ts)

        with self._lock:

            row = self.db.execute("SELECT last_seen_ts FROM parking_sessions WHERE spot=?",

                                  (int(spot),)).fetchone()

            if row is None or ts - float(row[0]) < interval:

                return False

            self.db.execute("UPDATE parking_sessions SET last_seen_ts=? WHERE spot=?",

                            (ts, int(spot)))

            self.db.commit()

        return True



    def finish_parking_session(self, spot, exit_ts=None, rate=PARKING_RATE_PER_MINUTE):

        exit_ts = time.time() if exit_ts is None else float(exit_ts)

        with self._lock:

            row = self.db.execute("SELECT entry_ts FROM parking_sessions WHERE spot=?",

                                  (int(spot),)).fetchone()

            if row is None:

                return None

            entry_ts = float(row[0])

            exit_ts = max(entry_ts, exit_ts)

            minutes = parking_billable_minutes(entry_ts, exit_ts)

            amount = minutes * int(rate)

            self.db.execute("INSERT INTO parking_bills(spot, entry_ts, exit_ts, minutes, rate, amount) "

                            "VALUES(?,?,?,?,?,?)",

                            (int(spot), entry_ts, exit_ts, minutes, int(rate), amount))

            self.db.execute("DELETE FROM parking_sessions WHERE spot=?", (int(spot),))

            self.db.commit()

        return {"spot": int(spot), "entry_ts": entry_ts, "exit_ts": exit_ts,

                "minutes": minutes, "rate": int(rate), "amount": amount}



    def pending_parking_bills(self):

        with self._lock:

            rows = self.db.execute("SELECT spot, SUM(amount), COUNT(*) FROM parking_bills "

                                   "WHERE paid=0 GROUP BY spot").fetchall()

        return {int(spot): (int(amount), int(count)) for spot, amount, count in rows}



    def mark_parking_bills_paid(self, spot, paid_ts=None):

        paid_ts = time.time() if paid_ts is None else float(paid_ts)

        with self._lock:

            row = self.db.execute("SELECT COALESCE(SUM(amount),0) FROM parking_bills "

                                  "WHERE spot=? AND paid=0", (int(spot),)).fetchone()

            amount = int(row[0] or 0)

            if amount:

                self.db.execute("UPDATE parking_bills SET paid=1, paid_ts=? WHERE spot=? AND paid=0",

                                (paid_ts, int(spot)))

                self.db.commit()

        return amount



    def recent_events(self, limit=50):

        with self._lock:

            rows = self.db.execute("SELECT ts, spot, busy FROM events ORDER BY id DESC LIMIT ?",

                                   (limit,)).fetchall()

        return [(ts, spot, bool(busy)) for ts, spot, busy in rows]



    def entries_since(self, since_ts):

        with self._lock:

            return self.db.execute("SELECT COUNT(*) FROM events WHERE ts>=? AND busy=1",

                                   (since_ts,)).fetchone()[0]



    def occupancy_series(self, since_ts):

        with self._lock:

            rows = self.db.execute("SELECT ts, free, total FROM samples WHERE ts>=? ORDER BY ts",

                                   (since_ts,)).fetchall()

        return [(ts, (total - free) / total if total else 0.0) for ts, free, total in rows]



    def close(self):

        with self._lock:

            try:

                self.db.close()

            except Exception:

                pass





# ───────────────────────── دانش محلی ─────────────────────────

class KnowledgeBase:

    def __init__(self, knowledge_dir=KNOWLEDGE_DIR, base_dir=APP_DIR, autoload=False):

        self.knowledge_dir = Path(knowledge_dir)

        self.base_dir = Path(base_dir)

        self.chunks = []

        self._cache = {}  # path -> (mtime, size, chunks)

        self._lock = threading.Lock()

        if autoload:

            self.index()



    def _rel(self, p):

        try:

            return str(p.relative_to(self.base_dir))

        except ValueError:

            return str(p)



    def index(self):

        out, seen = [], set()

        for root, _, files in os.walk(self.knowledge_dir):

            for name in files:

                p = Path(root) / name

                if p.suffix.lower() not in SUPPORTED:

                    continue

                try:

                    st = p.stat()

                except OSError:

                    continue

                key = str(p)

                seen.add(key)

                cached = self._cache.get(key)

                if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:

                    out.extend(cached[2])

                    continue

                text = read_file(p)

                items = []

                if text.strip():

                    items = [{"file": self._rel(p), "text": part, "words": tokenize(part)}

                             for part in chunk_text(text)]

                self._cache[key] = (st.st_mtime, st.st_size, items)

                out.extend(items)

        for key in list(self._cache):

            if key not in seen:

                del self._cache[key]

        with self._lock:

            self.chunks = out



    def search(self, query, top_k=3):

        q = tokenize(query)

        if not q:

            return []

        with self._lock:

            chunks = self.chunks

        scored = [(len(q & c["words"]), c) for c in chunks]

        scored = [(s, c) for s, c in scored if s]

        scored.sort(key=lambda z: z[0], reverse=True)

        return [c for _, c in scored[:top_k]]





# ───────────────────────── Arduino ─────────────────────────

class ArduinoMonitor:

    """

    on_state(state_dict) و on_line(ts, line, parsed_ok) از thread خواننده صدا زده می‌شوند؛

    باید thread-safe باشند (مثلاً queue.put).

    """



    def __init__(self, on_state, on_line=None):

        self.on_state = on_state

        self.on_line = on_line

        self._lock = threading.Lock()

        self._ser = None

        self._thread = None

        self._stop = None

        self.state = self._fresh_state()



    @staticmethod

    def _fresh_state(port="", error=""):

        return {"connected": False, "data_received": False, "sensors": None, "d1": None,

                "d2": None, "btn_up": None, "btn_down": None, "raw": "",

                "last_data_ts": None, "port": port, "error": error}



    @property

    def connected(self):

        return bool(self.state.get("connected"))



    def snapshot(self):

        with self._lock:

            s = dict(self.state)

            if s["sensors"] is not None:

                s["sensors"] = list(s["sensors"])

            return s



    def _emit(self):

        try:

            self.on_state(self.snapshot())

        except Exception:

            log.exception("on_state failed")



    def ports(self):

        return list(list_ports.comports()) if list_ports else []



    def connect(self, port, baud=9600, boot_delay=ARDUINO_BOOT_DELAY):

        if not serial:

            raise RuntimeError("pyserial نصب نیست (pip install pyserial).")

        self.disconnect(emit=False)

        ser = serial.Serial(port, baud, timeout=0.5, write_timeout=1)

        stop = threading.Event()

        with self._lock:

            self._ser, self._stop = ser, stop

            self.state = self._fresh_state(port=port)

            self.state["connected"] = True

        self._thread = threading.Thread(target=self._reader, args=(ser, stop, boot_delay, port), daemon=True)

        self._thread.start()

        log.info("Arduino متصل شد: %s @ %s", port, baud)

        self._emit()



    def disconnect(self, emit=True):

        stop, thread, ser = self._stop, self._thread, self._ser

        if stop:

            stop.set()

        if thread and thread is not threading.current_thread():

            thread.join(timeout=1.5)

        try:

            if ser:

                ser.close()

        except Exception:

            pass

        with self._lock:

            self._ser = self._stop = self._thread = None

            self.state = self._fresh_state()

        if emit:

            log.info("Arduino قطع شد")

            self._emit()



    def send_line(self, text):

        with self._lock:

            ser = self._ser

        if not ser:

            raise RuntimeError("Arduino وصل نیست.")

        ser.write((text + "\n").encode("utf-8"))



    def _reader(self, ser, stop, boot_delay, port):

        # بعضی بردها با باز شدن پورت ریست می‌شوند؛ کمی صبر کن و بافر قدیمی را دور بریز

        stop.wait(boot_delay)

        try:

            ser.reset_input_buffer()

        except Exception:

            pass

        while not stop.is_set():

            try:

                line = ser.readline().decode("utf-8", errors="ignore").strip()

            except Exception:

                if not stop.is_set():

                    log.warning("ارتباط سریال قطع شد (%s)", port)

                    with self._lock:

                        self.state = self._fresh_state(port=port, error="ارتباط قطع شد (کابل را بررسی کن)")

                    self._emit()

                return

            if not line:

                continue

            now = time.time()

            parsed = parse_sensor_line(line)

            with self._lock:

                self.state["raw"] = line

                if parsed:

                    self.state.update(parsed)

                    self.state["data_received"] = True

                    self.state["last_data_ts"] = now

            if self.on_line:

                try:

                    self.on_line(now, line, parsed is not None)

                except Exception:

                    log.exception("on_line failed")

            if parsed:

                self._emit()





# ───────────────────────── Ollama ─────────────────────────

class OllamaClient:

    def __init__(self, cfg):

        self.cfg = cfg

        self._cancel = threading.Event()

        self.last_think_fallback = False



    @property

    def base(self):

        return self.cfg.ollama_url.rstrip("/")



    def list_models(self, timeout=3):

        r = requests.get(self.base + "/api/tags", timeout=timeout)

        r.raise_for_status()

        return [m.get("name", "") for m in r.json().get("models", [])]



    def cancel(self):

        self._cancel.set()



    def stream(self, messages, on_token, on_thinking=None, cancel_event=None,
               model_override=None, think_override=None, num_predict_override=None):

        """برمی‌گرداند done_reason: 'stop' | 'length' | 'cancelled'."""

        self.last_think_fallback = False

        request_cancel = cancel_event if cancel_event is not None else self._cancel

        if cancel_event is None:
            self._cancel.clear()

        if request_cancel.is_set():
            return "cancelled"

        cfg = self.cfg

        active_model = model_override or cfg.model
        active_think = cfg.think if think_override is None else bool(think_override)
        active_predict = cfg.num_predict if num_predict_override is None else int(num_predict_override)
        payload = {"model": active_model, "stream": True, "think": active_think, "messages": messages,
                   "options": {"temperature": cfg.temperature, "top_p": cfg.top_p,
                               "repeat_penalty": cfg.repeat_penalty, "num_ctx": cfg.num_ctx,
                               "num_predict": active_predict}}

        for attempt in (1, 2):

            try:

                return self._run(payload, on_token, on_thinking, request_cancel)

            except requests.HTTPError as e:

                code = e.response.status_code if e.response is not None else None

                if attempt == 1 and code == 400 and "think" in payload:

                    # مدل از thinking پشتیبانی نمی‌کند؛ بدون آن دوباره تلاش کن

                    self.last_think_fallback = True

                    payload.pop("think")

                    log.info("مدل %s از think پشتیبانی نمی‌کند؛ تلاش مجدد بدون آن", active_model)

                    continue

                raise

        return "stop"



    def _run(self, payload, on_token, on_thinking, cancel_event):

        reason, told_thinking = "stop", False

        with requests.post(self.base + "/api/chat", json=payload, stream=True, timeout=(10, 300)) as r:

            r.raise_for_status()

            for line in r.iter_lines(decode_unicode=True):

                if cancel_event.is_set():

                    return "cancelled"

                if not line:

                    continue

                try:

                    data = json.loads(line)

                except ValueError:

                    continue

                if data.get("error"):

                    raise RuntimeError(data["error"])

                msg = data.get("message", {})

                if msg.get("thinking") and on_thinking and not told_thinking:

                    told_thinking = True

                    on_thinking()

                token = msg.get("content", "")

                if token:

                    on_token(token)

                if data.get("done"):

                    reason = data.get("done_reason", "stop")

                    break

        return reason





# ───────────────────────── نمودار ─────────────────────────

def draw_occupancy_chart(canvas, series, window_s, now, colors):

    canvas.delete("all")

    w, h = max(canvas.winfo_width(), 80), max(canvas.winfo_height(), 60)

    pl, pr, pt, pb = 40, 12, 12, 22

    pw, ph = w - pl - pr, h - pt - pb

    font = ("Segoe UI", 8)

    for frac, label in ((0, "0%"), (0.5, "50%"), (1, "100%")):

        y = pt + ph * (1 - frac)

        canvas.create_line(pl, y, w - pr, y, fill=colors["border"])

        canvas.create_text(pl - 6, y, text=label, fill=colors["muted"], anchor="e", font=font)

    canvas.create_text(pl, h - 8, text=f"-{int(window_s // 60)}m", fill=colors["muted"], anchor="w", font=font)

    canvas.create_text(w - pr, h - 8, text="now", fill=colors["muted"], anchor="e", font=font)

    if not series:

        canvas.create_text(w / 2, h / 2, text="No data yet", fill=colors["muted"], font=("Segoe UI", 10))

        return

    t0 = now - window_s



    def px(ts):

        return pl + pw * min(max((ts - t0) / window_s, 0), 1)



    def py(r):

        return pt + ph * (1 - min(max(r, 0), 1))



    pts, prev = [], None

    for ts, r in series:

        x = px(ts)

        if prev is not None:

            pts.append((x, py(prev)))

        pts.append((x, py(r)))

        prev = r

    pts.append((px(now), py(prev)))

    canvas.create_line(*[v for p in pts for v in p], fill=colors["blue"], width=2)





# ───────────────────────── رابط کاربری ─────────────────────────

class SettingsDialog(tk.Toplevel if tk else object):

    ROWS = [

        ("model", "مدل Ollama", "combo"),

        ("ollama_url", "آدرس Ollama", "entry"),

        ("image_generator_url", "آدرس مولد تصویر (A1111)", "entry"),

        ("temperature", "Temperature", "entry"),

        ("top_p", "تنوع پاسخ (Top P)", "entry"),

        ("repeat_penalty", "کاهش تکرار", "entry"),

        ("num_ctx", "اندازهٔ Context", "entry"),

        ("history_in_prompt", "تعداد نوبت‌های تاریخچه", "entry"),

        ("num_predict", "حداکثر توکن پاسخ", "entry"),

        ("baud", "Baud rate", "entry"),

        ("think", "Thinking فعال (مدل‌های thinking)", "check"),

        ("force_persian", "پاسخ همیشه فارسی", "check"),

        ("voice_output", "پاسخ صوتی فارسی", "check"),

        ("voice_input_device", "میکروفون ورودی", "device"),

        ("quick_answers", "پاسخ فوری وضعیت پارکینگ (بدون مدل)", "check"),

        ("auto_connect", "اتصال خودکار به Arduino هنگام شروع", "check"),

        ("auto_reconnect", "اتصال مجدد خودکار", "check"),

        ("sound_alerts", "هشدار صوتی پر شدن پارکینگ", "check"),

    ]



    def __init__(self, app):

        super().__init__(app.root)

        self.app = app

        c = app.c

        self.title("تنظیمات")

        self.configure(bg=c["panel"])

        self.geometry("760x870")

        self.minsize(660, 620)

        self.resizable(True, True)

        self.transient(app.root)

        self.vars = {}

        style = ttk.Style(self)

        try:

            style.theme_use("clam")

        except Exception:

            pass

        style.configure("Settings.TCombobox", fieldbackground=c["input"], background=c["card"], foreground=c["text"],

                       arrowcolor=c["blue"], bordercolor=c["border"], padding=5)

        style.map("Settings.TCombobox", fieldbackground=[("readonly", c["input"])], foreground=[("readonly", c["text"])])

        tk.Label(self, text="تنظیمات برنامه", bg=c["panel"], fg=c["text"],

                 font=("Segoe UI", 15, "bold"), anchor="e").grid(

                     row=0, column=0, columnspan=2, sticky='ew', padx=18, pady=(14, 2))

        self.status_var = tk.StringVar(value="گزینه‌ها را تغییر بده؛ برای اعمال، ذخیره را بزن.")

        self.status_label = tk.Label(self, textvariable=self.status_var, bg=c["panel"], fg=c["muted"],

                                     font=("Segoe UI", 9), anchor="e")

        self.status_label.grid(row=1, column=0, columnspan=2, sticky='ew', padx=18, pady=(0, 8))

        for r, (key, label, kind) in enumerate(self.ROWS, start=2):

            value = getattr(app.cfg, key)

            label_widget = tk.Label(self, text=label, bg=c["panel"], fg=c["text"], font=("Segoe UI", 10),

                                     anchor="e", justify="right", wraplength=300)

            label_widget.grid(row=r, column=0, sticky="e", padx=(18, 10), pady=6)

            if kind == "check":

                var = tk.BooleanVar(value=bool(value))

                check = tk.Checkbutton(self, variable=var, bg=c["panel"], activebackground=c["panel"],

                                       selectcolor=c["input"], cursor="hand2")

                check.grid(row=r, column=1, sticky="w", padx=(0, 18))

                label_widget.configure(cursor="hand2")

                label_widget.bind("<Button-1>", lambda _event, target=var: self._toggle_setting(target))

                self._refresh_check_label(var, label_widget)

            else:

                var = tk.StringVar(value=str(value))

                if kind in ("combo", "device"):

                    choices = list(app.ollama_models if key == "model" else app.voice_input_devices)

                    if str(value) not in choices:

                        choices.insert(0, str(value))

                    state = "normal" if kind == "combo" else "readonly"

                    ttk.Combobox(self, textvariable=var, values=choices, width=32,

                                 state=state, style="Settings.TCombobox").grid(

                                     row=r, column=1, padx=(0, 18), pady=6)

                else:

                    tk.Entry(self, textvariable=var, width=34, bg=c["input"], fg=c["text"],

                             insertbackground=c["text"], relief="flat").grid(row=r, column=1, padx=(0, 18), pady=6)

            self.vars[key] = var

            indicator = label_widget if kind == "check" else None

            var.trace_add("write", lambda *_args, control=var, mark=indicator:

                          self._setting_changed(control, mark))

        test_bar = tk.Frame(self, bg=c["panel"])

        test_bar.grid(row=len(self.ROWS) + 2, column=0, columnspan=2, pady=(8, 4))

        self.mic_test_button = app.btn(test_bar, "🎙 تست میکروفون", self.test_microphone,

                                        bg=c["card"], padx=12, pady=6)

        self.mic_test_button.pack(side="right", padx=5)

        self.voice_test_button = app.btn(test_bar, "🔊 تست پاسخ صوتی", self.test_voice_output,

                                          bg=c["card"], padx=12, pady=6)

        self.voice_test_button.pack(side="right", padx=5)

        self.ai_test_button = app.btn(test_bar, "🧠 تست تنظیمات AI", self.test_ai_settings,

                                       bg=c["card"], padx=12, pady=6)

        self.ai_test_button.pack(side="right", padx=5)

        bar = tk.Frame(self, bg=c["panel"])

        bar.grid(row=len(self.ROWS) + 3, column=0, columnspan=2, pady=12)

        app.btn(bar, "ذخیره", self.save, bg=c["green"], fg="#06130d", padx=22, pady=6).pack(side="left", padx=6)

        app.btn(bar, "انصراف", self.destroy, padx=22, pady=6).pack(side="left", padx=6)

        self.grab_set()



    def _show_test_result(self, message, warning, button, label):

        button.configure(state='normal', text=label)

        dialog = messagebox.showwarning if warning else messagebox.showinfo

        dialog('تست تنظیمات', message, parent=self)



    def test_microphone(self):

        device = self.vars['voice_input_device'].get() or 'خودکار'

        self.mic_test_button.configure(state='disabled', text='صحبت کنید…')

        messagebox.showinfo('تست میکروفون',

                            'بعد از بستن این پیام، دو ثانیه نزدیک میکروفون صحبت کن.', parent=self)

        def worker():

            try:

                name, peak, rms = record_input_level(device, seconds=2)

                warning = peak < 100 and rms < 35

                if warning:

                    message = f"از «{name}» صدای کافی نرسید؛ ورودی و بی‌صدا نبودن میکروفون را بررسی کن."

                else:

                    message = f"میکروفون «{name}» فعال است. سطح صدا: {rms:.0f}."

            except Exception as exc:

                warning, message = True, f'تست میکروفون انجام نشد: {exc}'

            try:

                self.after(0, lambda: self._show_test_result(

                    message, warning, self.mic_test_button, '🎙 تست میکروفون'))

            except Exception:

                pass

        threading.Thread(target=worker, daemon=True, name='MicrophoneLevelTest').start()



    def test_voice_output(self):

        self.voice_test_button.configure(state='disabled', text='در حال پخش…')

        def worker():

            try:

                self.app.speech_output.speak('سلام، این صدای آزمایشی فارسی برنامه است.')

                warning, message = False, 'اگر جمله را شنیدی، خروجی صوتی آماده است.'

            except Exception as exc:

                warning, message = True, f'پخش آزمایشی انجام نشد: {exc}'

            try:

                self.after(0, lambda: self._show_test_result(

                    message, warning, self.voice_test_button, '🔊 تست پاسخ صوتی'))

            except Exception:

                pass

        threading.Thread(target=worker, daemon=True, name='PersianVoiceTest').start()



    def _collect_config(self):

        cfg = self.app.cfg

        new = replace(

            cfg,

            model=self.vars["model"].get().strip() or cfg.model,

            ollama_url=self.vars["ollama_url"].get().strip() or cfg.ollama_url,

            image_generator_url=self.vars["image_generator_url"].get().strip() or cfg.image_generator_url,

            temperature=float(self.vars["temperature"].get()),

            top_p=float(self.vars["top_p"].get()),

            repeat_penalty=float(self.vars["repeat_penalty"].get()),

            num_ctx=int(self.vars["num_ctx"].get()),

            num_predict=int(self.vars["num_predict"].get()),

            history_in_prompt=int(self.vars["history_in_prompt"].get()),

            baud=int(self.vars["baud"].get()),

            think=self.vars["think"].get(),

            force_persian=self.vars["force_persian"].get(),

            voice_output=self.vars["voice_output"].get(),

            voice_input_device=self.vars["voice_input_device"].get().strip() or "خودکار",

            quick_answers=self.vars["quick_answers"].get(),

            auto_connect=self.vars["auto_connect"].get(),

            auto_reconnect=self.vars["auto_reconnect"].get(),

            sound_alerts=self.vars["sound_alerts"].get(),

        )

        if not 0 <= new.temperature <= 2:

            raise ValueError("Temperature باید بین 0 و 2 باشد.")

        if not 0.01 <= new.top_p <= 1:

            raise ValueError("Top P باید بین 0.01 و 1 باشد.")

        if not 0.1 <= new.repeat_penalty <= 3:

            raise ValueError("Repeat penalty باید بین 0.1 و 3 باشد.")

        if not 256 <= new.num_ctx <= 65536:

            raise ValueError("Context باید بین 256 و 65536 باشد.")

        if not 64 <= new.num_predict <= 16384:

            raise ValueError("حداکثر توکن پاسخ باید بین 64 و 16384 باشد.")

        if not 0 <= new.history_in_prompt <= 20 or new.baud <= 0:

            raise ValueError("تعداد تاریخچه یا Baud rate نامعتبر است.")

        return new



    def test_ai_settings(self):

        try:

            test_cfg = self._collect_config()

        except (ValueError, TypeError) as exc:

            messagebox.showerror("تنظیمات AI", str(exc) or "یک مقدار عددی نامعتبر است.", parent=self)

            return



        question = "برای آزمایش تنظیمات، فقط یک جملهٔ کوتاه فارسی بگو."

        messages = build_messages(test_cfg, question, [], {}, [], developer_mode=False)

        client = OllamaClient(test_cfg)

        tokens = []

        self.ai_test_button.configure(state="disabled", text="در حال آزمایش…")



        def worker():

            try:

                client.stream(messages, tokens.append)

                answer = "".join(tokens).strip()

                if not answer:

                    warning = True

                    message = "مدل پاسخی برنگرداند. وضعیت Ollama و مدل را بررسی کن."

                else:

                    warning = test_cfg.force_persian and not is_rtl(answer)

                    mode = "روشن" if test_cfg.force_persian else "خاموش"

                    message = (

                        f"مدل: {test_cfg.model}\nاجبار پاسخ فارسی: {mode}"

                        f"\nTemperature: {test_cfg.temperature} • Top P: {test_cfg.top_p}"

                        f" • Context: {test_cfg.num_ctx}\n\nپاسخ آزمایشی:\n{answer}"

                    )

                    if client.last_think_fallback:

                        warning = True

                        message += "\n\nاین مدل از Thinking پشتیبانی نکرد؛ آزمایش بدون آن تکرار شد."

            except requests.exceptions.HTTPError as exc:

                if exc.response is not None and exc.response.status_code == 404:

                    message = f"مدل «{test_cfg.model}» نصب نیست. در Ollama آن را نصب کن و دوباره تست بزن."

                else:

                    message = f"درخواست Ollama ناموفق بود: {exc}"

                warning = True

            except Exception as exc:

                message = f"تست AI انجام نشد: {exc}"

                warning = True

            try:

                self.after(0, lambda: self._show_test_result(

                    message, warning, self.ai_test_button, "🧠 تست تنظیمات AI"))

            except Exception:

                pass



        threading.Thread(target=worker, daemon=True, name="AISettingsTest").start()



    def save(self):

        try:

            new = self._collect_config()

        except (ValueError, TypeError) as exc:

            messagebox.showerror("تنظیمات", str(exc) or "مقدار عددی نامعتبر است.", parent=self)

            return

        if self.app.apply_config(new, parent=self):

            self.destroy()



    def _toggle_setting(self, variable):

        variable.set(not bool(variable.get()))

        return "break"



    def _refresh_check_label(self, variable, label):

        label.configure(fg=self.app.c["green"] if variable.get() else self.app.c["text"])



    def _setting_changed(self, variable=None, indicator=None):

        if indicator is not None:

            self._refresh_check_label(variable, indicator)

        self.status_var.set("تغییر ذخیره‌نشده • برای اعمال روی ذخیره بزن؛ اثر AI از پیام بعدی است.")

        self.status_label.configure(fg=self.app.c["yellow"])





def install_clipboard_support(root):

    """Install app-wide clipboard shortcuts and a right-click menu for text widgets."""

    if tk is None or getattr(root, "_parking_clipboard_support", False):

        return

    root._parking_clipboard_support = True



    widget_types = [tk.Entry, tk.Text, tk.Listbox]

    if ttk is not None:

        widget_types.extend((ttk.Entry, ttk.Combobox))

    widget_types = tuple(widget_types)

    text_types = (tk.Text,)

    listbox_types = (tk.Listbox,)

    tag_name = "ParkingClipboard"



    def supported(widget):

        return isinstance(widget, widget_types)



    def editable(widget):

        if isinstance(widget, listbox_types):

            return False

        try:

            return str(widget.cget("state")) not in ("disabled", "readonly")

        except (tk.TclError, AttributeError):

            return False



    def selection_bounds(widget):

        try:

            if isinstance(widget, text_types):

                return widget.index("sel.first"), widget.index("sel.last")

            if isinstance(widget, listbox_types):

                return widget.curselection()

            return int(widget.index("sel.first")), int(widget.index("sel.last"))

        except (tk.TclError, AttributeError, TypeError, ValueError):

            return None



    def selected_text(widget):

        bounds = selection_bounds(widget)

        if not bounds:

            return ""

        try:

            if isinstance(widget, text_types):

                return widget.get(*bounds)

            if isinstance(widget, listbox_types):

                return "\n".join(widget.get(i) for i in bounds)

            return widget.get()[bounds[0]:bounds[1]]

        except (tk.TclError, AttributeError, TypeError, ValueError):

            return ""



    def write_clipboard(value):

        if not value:

            return False

        try:

            root.clipboard_clear()

            root.clipboard_append(value)

            root.update_idletasks()

            return True

        except tk.TclError:

            return False



    def copy_selection(widget):

        write_clipboard(selected_text(widget))

        return "break"



    def select_all(widget):

        try:

            if isinstance(widget, text_types):

                widget.tag_add("sel", "1.0", "end-1c")

            elif isinstance(widget, listbox_types):

                widget.selection_set(0, "end")

            else:

                widget.selection_range(0, "end")

            widget.focus_set()

        except (tk.TclError, AttributeError):

            pass

        return "break"



    def notify_text_change(widget):

        callback = getattr(root, "_parking_clipboard_after_edit", None)

        if callback:

            try:

                root.after_idle(lambda w=widget: callback(w))

            except tk.TclError:

                pass



    def cut_selection(widget):

        if not editable(widget):

            return "break"

        bounds = selection_bounds(widget)

        value = selected_text(widget)

        if bounds and value and write_clipboard(value):

            try:

                if isinstance(widget, text_types):

                    widget.delete(*bounds)

                elif not isinstance(widget, listbox_types):

                    widget.delete(*bounds)

                notify_text_change(widget)

            except (tk.TclError, AttributeError):

                pass

        return "break"



    def paste_clipboard(widget):

        if not editable(widget):

            return "break"

        try:

            value = root.clipboard_get()

            if isinstance(widget, text_types):

                bounds = selection_bounds(widget)

                start = bounds[0] if bounds else widget.index("insert")

                if bounds:

                    widget.delete(*bounds)

                widget.insert(start, value)

                widget.mark_set("insert", f"{start}+{len(value)}c")

                widget.see("insert")

            elif not isinstance(widget, listbox_types):

                bounds = selection_bounds(widget)

                start = bounds[0] if bounds else int(widget.index("insert"))

                if bounds:

                    widget.delete(*bounds)

                clean_value = value.replace("\r", " ").replace("\n", " ")

                widget.insert(start, clean_value)

                widget.icursor(start + len(clean_value))

            else:

                return "break"

            notify_text_change(widget)

        except (tk.TclError, AttributeError, TypeError, ValueError):

            pass

        return "break"



    def dispatch(action, event):

        widget = event.widget

        if not supported(widget):

            widget = root.focus_get()

        if not supported(widget):

            return None

        if action == "copy":

            return copy_selection(widget)

        if action == "cut":

            return cut_selection(widget)

        if action == "paste":

            return paste_clipboard(widget)

        return select_all(widget)



    def shortcut_handler(event):

        """Use physical Windows key codes too, so Persian layouts still work."""

        state = int(getattr(event, "state", 0) or 0)

        control = bool(state & 0x0004)

        shift = bool(state & 0x0001)

        key = str(getattr(event, "keysym", "")).lower()

        keycode = int(getattr(event, "keycode", 0) or 0)

        if control:

            if key == "insert" or keycode == 45:

                return dispatch("copy", event)

            action = {"c": "copy", "x": "cut", "v": "paste", "a": "all"}.get(key)

            if action is None:

                action = {67: "copy", 88: "cut", 86: "paste", 65: "all"}.get(keycode)

            if action:

                return dispatch(action, event)

        elif shift and (key == "insert" or keycode == 45):

            return dispatch("paste", event)

        elif shift and (key == "delete" or keycode == 46):

            return dispatch("cut", event)

        return None



    def show_context_menu(event):

        widget = event.widget

        if not supported(widget):

            return None

        menu = tk.Menu(widget, tearoff=0)

        has_selection = bool(selection_bounds(widget))

        can_edit = editable(widget)

        try:

            root.clipboard_get()

            has_clipboard = True

        except tk.TclError:

            has_clipboard = False

        menu.add_command(label="برش", command=lambda w=widget: cut_selection(w),

                         state="normal" if has_selection and can_edit else "disabled")

        menu.add_command(label="کپی", command=lambda w=widget: copy_selection(w),

                         state="normal" if has_selection else "disabled")

        menu.add_command(label="چسباندن", command=lambda w=widget: paste_clipboard(w),

                         state="normal" if can_edit and has_clipboard else "disabled")

        menu.add_separator()

        menu.add_command(label="انتخاب همه", command=lambda w=widget: select_all(w))

        widget._parking_clipboard_menu = menu

        try:

            menu.tk_popup(event.x_root, event.y_root)

        finally:

            try:

                menu.grab_release()

            except tk.TclError:

                pass

        return "break"



    def attach(widget):

        if supported(widget):

            try:

                tags = list(widget.bindtags())

                if tag_name not in tags:

                    class_index = tags.index(widget.winfo_class()) if widget.winfo_class() in tags else 1

                    tags.insert(class_index, tag_name)

                    widget.bindtags(tuple(tags))

            except tk.TclError:

                pass

        try:

            children = widget.winfo_children()

        except tk.TclError:

            children = ()

        for child in children:

            attach(child)



    root.bind_class(tag_name, "<KeyPress>", shortcut_handler)

    root.bind_class(tag_name, "<Button-3>", show_context_menu)

    root.bind_all("<Map>", lambda event: attach(event.widget), add="+")

    attach(root)





class App:

    COLORS = {"bg": "#070b12", "panel": "#0c131d", "card": "#111d2a", "input": "#08111b",

              "border": "#203848", "hover": "#173447", "text": "#eaf7ff", "muted": "#8fa5b8",

              "green": "#48e3c4", "blue": "#27d8f2", "red": "#ff697d", "yellow": "#ffbc68",
              "purple": "#9787ff", "chip": "#0c252f", "chip_alt": "#122033"}



    def __init__(self, root, cfg):

        ensure_dirs()

        self.root, self.cfg, self.c = root, cfg, self.COLORS

        self.events = queue.Queue()

        self.history = self.load_history()

        self.last_web_search_context = None

        self.kb = KnowledgeBase()

        self.store = EventStore(DB_FILE)

        self.parking_sessions = self.store.active_parking_sessions()

        self.billing_candidates = {}

        self.billing_needs_reconcile = True

        self.arduino = ArduinoMonitor(lambda s: self.events.put(("arduino", s)),

                                      lambda ts, line, ok: self.events.put(("serial", (ts, line, ok))))

        self.client = OllamaClient(cfg)

        self.pending_arduino_commands = {}

        self.policy = PathPolicy([APP_DIR], state_file=APP_DIR / "agent_state.json")

        self.registry = AppRegistry(APP_DIR / "apps.json")

        self.last_browser_app = None

        self.tools = SystemTools(self.policy, self.registry, APP_DIR,

                                 protected={Path(__file__).resolve(), (APP_DIR / "agent_tools.py").resolve()})

        self.play_stop = threading.Event()

        self.play_thread = None

        self.play_launch_job = None

        self.skydive_stop = threading.Event()

        self.skydive_thread = None

        self.skydive_start_job = None

        self.skydive_active = False

        self.skydive_io = None

        self.skydive_chat_busy = False

        self.skydive_chat_cancel = threading.Event()

        self.skydive_chat_client = None

        self.skydive_target_wait_deadline = None

        self.skydive_wait_notice = False

        self.developer_mode = False

        self.busy = False

        self.voice_busy = False

        self.voice_command_mode = False
        self.pet_overlay = None

        self.voice_output_enabled = bool(getattr(cfg, "voice_output", True))

        self.voice_input_devices = list_input_devices()

        self._speech_queue = queue.PriorityQueue()

        self._speech_stop = threading.Event()

        self._speech_thread = None

        self._speech_error_reported = False

        self.speech_output = PersianVoiceOutput(TTS_MODEL_PATH)

        self.web_search_cancel = threading.Event()

        self.current_ai_text = ""
        self.image_attachment_path = None
        self.chat_image_refs = []
        self.image_generation_cancel = threading.Event()
        self.image_generation_active = False

        self._stream_rtl = None

        self.want_connection = False

        self._connecting = False

        self.sensors_prev = None

        self.spot_since = []

        self.last_sample_ts = 0.0

        self.was_full = False

        self.full_candidate_since = None

        self.slot_widgets = []

        self.ollama_models = []

        self.tick_count = 0



        root.title("Parking AI • Local Studio")

        root.geometry("1440x900")

        root.minsize(1120, 720)

        self.build_ui()

        if sys.platform == "win32":
            self.pet_overlay = ParkingPetOverlay(root, self.start_voice_skydive)



        install_clipboard_support(root)

        root._parking_clipboard_after_edit = lambda widget: (

            self.update_input_direction() if widget is getattr(self, "input", None) else None)

        self.refresh_ports()

        self.load_recent_events()

        self.add_message("AI PARKING",
                         "سلام؛ سیستم آماده است.\n\n"
                         "از من دربارهٔ پارکینگ بپرس، فایل بخوان، برنامه باز کن یا با Arduino کار کن.\n"
                         "نمونه: «گیت را باز کن»  •  «فایل main.py را بخوان»  •  «این صفحه را بررسی کن»\n\n"
                         "برای کنترل صفحه، Skydive را بزن. هنگام اجرا هم می‌توانی سؤال بپرسی؛ با برگشت به پنجرهٔ هدف ادامه می‌دهد.\n"
                         "راهنمای دستورها: /help")

        self.reindex()

        self.check_ollama_async()

        self.process_events()

        self.tick()

        self.reconnect_tick()

        if cfg.auto_connect:

            self.want_connection = True

            self.root.after(600, lambda: self.start_connect(manual=False))



    # ───── ابزارهای ساخت UI ─────

    def lbl(self, parent, text, fg=None, size=9, bold=False, font="Segoe UI", **kw):

        bg = kw.pop("bg", parent["bg"])

        return tk.Label(parent, text=text, bg=bg, fg=fg or self.c["muted"],

                        font=(font, size, "bold" if bold else "normal"), **kw)



    def btn(self, parent, text, cmd, bg=None, fg=None, **kw):

        c = self.c

        base = bg or c["card"]
        hover = {c["green"]: "#69efd3", c["blue"]: "#61eaff",
                 c["red"]: "#ff899b"}.get(base, c["hover"])
        button_fg = fg or c["text"]
        if base == c["blue"] and str(button_fg).lower() in {"white", "#fff", "#ffffff"}:
            button_fg = "#06131a"

        button = tk.Button(parent, text=text, command=cmd, bg=base, fg=button_fg,

                           activebackground=hover, activeforeground=button_fg, relief="flat",

                           bd=0, highlightthickness=0, cursor="hand2", font=("Segoe UI", 9, "bold"), **kw)

        button.bind("<Enter>", lambda _e: button.configure(bg=hover))

        button.bind("<Leave>", lambda _e: button.configure(bg=base))

        return button



    def build_ui(self):

        c, r = self.c, self.root

        r.configure(bg=c["bg"])
        r.option_add("*Font", ("Segoe UI", 9))

        style = ttk.Style()

        try:

            style.theme_use("clam")

        except Exception:

            pass

        style.configure("TNotebook", background=c["panel"], borderwidth=0, tabmargins=(0, 0, 0, 0))

        style.configure("TNotebook.Tab", background=c["card"], foreground=c["muted"],

                        padding=(20, 12), borderwidth=0, font=("Segoe UI", 9, "bold"))

        style.map("TNotebook.Tab", background=[("selected", c["panel"]), ("active", c["hover"])],

                  foreground=[("selected", c["blue"]), ("active", c["text"])])

        style.configure("TCombobox", fieldbackground=c["input"], background=c["card"],
                        foreground=c["text"], arrowcolor=c["muted"], bordercolor=c["border"],
                        lightcolor=c["border"], darkcolor=c["border"], padding=(7, 5))
        style.map("TCombobox", fieldbackground=[("readonly", c["input"]), ("focus", c["input"])],
                  foreground=[("readonly", c["text"])], selectbackground=[("readonly", c["input"])],
                  selectforeground=[("readonly", c["text"])])
        style.configure("Vertical.TScrollbar", background=c["card"], troughcolor=c["panel"],
                        bordercolor=c["panel"], arrowcolor=c["muted"], width=12)
        style.configure("Horizontal.TScrollbar", background=c["card"], troughcolor=c["panel"],
                        bordercolor=c["panel"], arrowcolor=c["muted"], width=12)



        head = tk.Frame(r, bg=c["panel"], highlightbackground=c["border"], highlightthickness=1)

        head.pack(fill="x", padx=22, pady=(16, 8))

        brand = tk.Canvas(head, width=54, height=54, bg=c["panel"], highlightthickness=0)
        brand.create_oval(5, 5, 49, 49, outline=c["border"], width=1)
        brand.create_oval(10, 10, 44, 44, outline=c["blue"], width=2)
        brand.create_oval(17, 17, 37, 37, outline=c["purple"], width=1)
        brand.create_oval(22, 22, 32, 32, fill=c["green"], outline="")
        brand.create_line(27, 1, 27, 9, fill=c["green"], width=2)
        brand.create_line(27, 45, 27, 53, fill=c["green"], width=2)
        brand.create_line(1, 27, 9, 27, fill=c["green"], width=2)
        brand.create_line(45, 27, 53, 27, fill=c["green"], width=2)
        brand.pack(side="left", padx=(14, 10), pady=4)

        title_block = tk.Frame(head, bg=c["panel"])
        title_block.pack(side="left", pady=8)
        self.lbl(title_block, "PARKING AI", c["text"], 20, True).pack(anchor="w")
        self.lbl(title_block, "LOCAL CONTROL  /  AI STUDIO", c["blue"], 8, True).pack(anchor="w", pady=(2, 0))

        self.btn(head, "⚙ تنظیمات", self.open_settings, padx=12, pady=5).pack(side="right", padx=(10, 0))

        self.voice_output_btn = self.btn(head, "🔊 پاسخ صوتی: روشن" if self.voice_output_enabled else "🔇 پاسخ صوتی: خاموش",

                                         self.toggle_voice_output, padx=10, pady=5)

        self.voice_output_btn.pack(side="right", padx=(8, 0))

        self.status = self.lbl(head, "READY", c["green"], 9, True, bg=c["chip"],
                               padx=11, pady=5, highlightthickness=1, highlightbackground=c["border"])

        self.status.pack(side="right", padx=(10, 0))

        self.ollama_label = self.lbl(head, "OLLAMA  ·  …", c["muted"], 8, True, bg=c["chip_alt"],
                                     padx=11, pady=5, highlightthickness=1,
                                     highlightbackground=c["border"])

        self.ollama_label.pack(side="right", padx=10)



        self.accent = tk.Canvas(r, height=2, bg=c["bg"], highlightthickness=0)

        self.accent.pack(fill="x", padx=24, pady=(0, 10))

        self._accent_phase = 0

        self._animate_accent()



        body = tk.Frame(r, bg=c["bg"])

        body.pack(fill="both", expand=True, padx=22, pady=(4, 16))

        body.grid_columnconfigure(1, weight=1)

        body.grid_rowconfigure(0, weight=1)

        self.build_sidebar(body)



        nb = ttk.Notebook(body)

        nb.grid(row=0, column=1, sticky="nsew")

        chat_tab, dash_tab, serial_tab, ai_arduino_tab, system_tab, model_tab = (tk.Frame(nb, bg=c["panel"]) for _ in range(6))

        nb.add(chat_tab, text="گفت‌وگو")

        nb.add(dash_tab, text="داشبورد")

        nb.add(serial_tab, text="سریال مانیتور")

        nb.add(ai_arduino_tab, text="AI Arduino")

        nb.add(system_tab, text="دسترسی سیستم")

        nb.add(model_tab, text="نمای سه‌بعدی")

        self.build_chat(chat_tab)

        self.build_dashboard(dash_tab)

        self.build_serial(serial_tab)

        self.build_ai_arduino(ai_arduino_tab)

        self.build_system_access(system_tab)

        self.build_3d_view(model_tab)



    def _animate_accent(self):

        if not self.root.winfo_exists():

            return

        self._accent_phase = (self._accent_phase + 1) % 120

        width = max(1, self.accent.winfo_width())

        self.accent.delete("all")

        self.accent.create_rectangle(0, 0, width, 2, fill=self.c["border"], outline="")

        segment = max(80, width // 5)

        x = int((width + segment) * self._accent_phase / 120) - segment

        self.accent.create_rectangle(x, 0, x + segment, 2, fill=self.c["blue"], outline="")

        self.root.after(50, self._animate_accent)



    def build_sidebar(self, parent):

        c = self.c

        side = tk.Frame(parent, bg=c["panel"], highlightbackground=c["border"], highlightthickness=1, width=278)

        side.grid(row=0, column=0, sticky="nsw", padx=(0, 12))

        side.pack_propagate(False)

        self.lbl(side, "CONTROL DECK", c["blue"], 10, True).pack(anchor="w", padx=16, pady=(15, 3))

        self.lbl(side, "سیستم پارکینگ  •  کنترل زنده", c["muted"], 8).pack(anchor="w", padx=16, pady=(0, 10))



        card = tk.Frame(side, bg=c["card"], highlightbackground=c["border"], highlightthickness=1)

        card.pack(fill="x", padx=10, pady=5)

        self.lbl(card, "ARDUINO", size=8, bold=True).pack(anchor="w", padx=12, pady=(10, 3))

        self.arduino_label = self.lbl(card, "● DISCONNECTED", c["red"], 10, True)

        self.arduino_label.pack(anchor="w", padx=12)

        self.conn_error = self.lbl(card, "", c["yellow"], 8, wraplength=230, justify="left")

        self.conn_error.pack(anchor="w", padx=12)

        row = tk.Frame(card, bg=c["card"])

        row.pack(fill="x", padx=10, pady=9)

        self.port_var = tk.StringVar()

        self.port = ttk.Combobox(row, textvariable=self.port_var, state="readonly", width=10)

        self.port.pack(side="left", fill="x", expand=True)

        self.btn(row, "↻", self.refresh_ports, bg=c["panel"], width=3).pack(side="left", padx=(5, 0))

        self.connect_button = self.btn(card, "اتصال به Arduino", self.toggle_arduino, bg=c["blue"],

                                       fg="white", pady=7)

        self.connect_button.pack(fill="x", padx=10, pady=(0, 6))

        self.btn(card, "🛑 STOP موتور", self.emergency_stop, bg=c["red"], fg="white", pady=6).pack(

            fill="x", padx=10, pady=(0, 10))



        kb = tk.Frame(side, bg=c["card"], highlightbackground=c["border"], highlightthickness=1)

        kb.pack(fill="x", padx=10, pady=(8, 5))

        self.lbl(kb, "KNOWLEDGE BASE", size=8, bold=True).pack(anchor="w", padx=12, pady=(9, 2))

        self.kb_label = self.lbl(kb, "0 chunks", c["text"], 10, True)

        self.kb_label.pack(anchor="w", padx=12)

        br = tk.Frame(kb, bg=c["card"])

        br.pack(fill="x", padx=10, pady=9)

        self.btn(br, "📁 فایل", self.add_files, bg=c["panel"]).pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.btn(br, "⟳", self.reindex, bg=c["panel"], width=3).pack(side="left", padx=3)

        self.btn(br, "📂", self.open_knowledge_folder, bg=c["panel"], width=3).pack(side="left", padx=(3, 0))



        apps = tk.Frame(side, bg=c["card"], highlightbackground=c["border"], highlightthickness=1)

        apps.pack(fill="x", padx=10, pady=(0, 5))

        self.lbl(apps, "GAMES / APPS", size=8, bold=True).pack(anchor="w", padx=12, pady=(9, 2))

        ar = tk.Frame(apps, bg=c["card"])

        ar.pack(fill="x", padx=10, pady=(2, 9))

        self.btn(ar, "🎮 ثبت", self.register_app, bg=c["panel"]).pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.btn(ar, "📋", self.manage_apps, bg=c["panel"], width=3).pack(side="left", padx=3)

        self.btn(ar, "⏹ بازی", self.stop_play, bg=c["panel"]).pack(side="left", padx=(3, 0))



        self.dev = self.lbl(side, "DEVELOPER MODE  ·  OFF", c["muted"], size=8, bold=True)

        self.dev.pack(anchor="w", padx=16, pady=(14, 6))

        self.model_label = self.lbl(side, f"{self.cfg.model}", size=8)

        self.model_label.pack(anchor="w", padx=18)

        self.lbl(side, "Local Ollama • سازنده: Sam", size=8).pack(anchor="w", padx=18, pady=(3, 0))



    def build_chat(self, panel):

        c = self.c

        panel.grid_columnconfigure(0, weight=1)

        panel.grid_rowconfigure(0, weight=1)

        wrap = tk.Frame(panel, bg=c["panel"], highlightbackground=c["border"], highlightthickness=1)

        wrap.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 0))

        wrap.grid_rowconfigure(1, weight=1)

        wrap.grid_columnconfigure(0, weight=1)

        feed_head = tk.Frame(wrap, bg=c["panel"])
        feed_head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(10, 3))
        self.lbl(feed_head, "LIVE CONSOLE", c["blue"], 8, True).pack(side="left")
        self.lbl(feed_head, "گفت‌وگوی محلی  •  پاسخ با Ollama", c["muted"], 8).pack(side="right")

        self.chat = tk.Text(wrap, bg=c["bg"], fg=c["text"], insertbackground=c["text"], relief="flat",

                            wrap="word", font=("Segoe UI", 11), padx=22, pady=18, spacing1=2,
                            spacing3=4, state="disabled")

        self.chat.grid(row=1, column=0, sticky="nsew", padx=(8, 0), pady=(0, 8))

        self.chat.tag_configure("speaker", foreground=c["blue"], font=("Segoe UI", 9, "bold"),
                                spacing1=13, spacing3=4)

        self.chat.tag_configure("speaker_user", foreground=c["green"], font=("Segoe UI", 9, "bold"),
                                spacing1=13, spacing3=4)

        self.chat.tag_configure("rtl", justify="right")

        self.chat.tag_configure("warn", foreground=c["yellow"])

        self.chat.tag_configure("err", foreground=c["red"])

        self.chat.tag_configure("dim", foreground=c["muted"], font=("Segoe UI", 9))

        sb = ttk.Scrollbar(wrap, command=self.chat.yview)

        sb.grid(row=1, column=1, sticky="ns", pady=(0, 8))

        self.chat.configure(yscrollcommand=sb.set)



        bottom = tk.Frame(panel, bg=c["panel"], height=164,
                          highlightbackground=c["border"], highlightthickness=1)
        bottom.grid(row=1, column=0, sticky="ew", padx=12, pady=12)
        bottom.grid_columnconfigure(0, weight=1)
        bottom.grid_rowconfigure(0, weight=1)
        bottom.grid_propagate(False)
        self.input = tk.Text(bottom, bg=c["input"], fg=c["text"], insertbackground=c["blue"], relief="flat",
                             font=("Segoe UI", 11), wrap="word", height=3, padx=14, pady=11,
                             highlightthickness=1, highlightbackground=c["border"], highlightcolor=c["blue"])
        self.input.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        self.input.bind("<Control-Return>", self.enter_send)
        self.input.tag_configure("compose_rtl", justify="right")
        self.input.bind("<KeyRelease>", self.update_input_direction)
        self.input.bind("<<Paste>>", lambda _event: self.root.after_idle(self.update_input_direction))
        self.input.bind("<<Cut>>", lambda _event: self.root.after_idle(self.update_input_direction))
        self.root.bind("<Escape>", lambda e: self.stop_generation())
        btns = tk.Frame(bottom, bg=c["panel"])
        btns.grid(row=0, column=1, sticky="ns")
        self.send = self.btn(btns, "ارسال  ➤", self.send_message, bg=c["green"], fg="#06130d", padx=18)
        self.send.pack(fill="both", expand=True)
        self.voice_btn = self.btn(btns, "🎙 گفتار فارسی", self.start_voice_input, bg=c["card"], padx=10, pady=3)
        self.voice_btn.pack(fill="x", pady=(3, 0))
        self.stop_btn = self.btn(btns, "⏹ توقف", self.stop_generation, bg=c["red"], fg="white", padx=18)
        self.chat_arduino_btn = self.btn(btns, "تأیید فرمان Arduino", self.execute_chat_arduino,
                                         bg=c["blue"], fg="white", padx=8, pady=3)
        self.chat_arduino_btn.pack(fill="x", expand=True, pady=(4, 0))
        self.chat_arduino_btn.configure(state="disabled")
        self.chat_arduino_candidate = None
        image_tools = tk.Frame(bottom, bg=c["panel"])
        image_tools.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        self.attach_image_btn = self.btn(image_tools, "📎 پیوست عکس", self.attach_image, padx=10, pady=4)
        self.attach_image_btn.pack(side="left", padx=(0, 6))
        self.generate_image_btn = self.btn(image_tools, "🎨 ساخت تصویر", self.start_image_generation,
                                           padx=10, pady=4)
        self.generate_image_btn.pack(side="left", padx=(0, 8))

        self.skydive_btn = self.btn(image_tools, "🪂 Skydive", self.start_skydive,
                                    bg=c["blue"], fg="white", padx=10, pady=4)

        self.skydive_btn.pack(side="left", padx=(0, 8))
        self.image_attachment_label = self.lbl(image_tools, "عکسی پیوست نیست", size=8)
        self.image_attachment_label.pack(side="left", fill="x", expand=True)
        self.lbl(bottom, "Enter = خط جدید  •  Ctrl+Enter = ارسال  •  Esc = توقف  •  حین Skydive سؤال هم بپرس",
                 size=8).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))



    def stat_card(self, parent, title, col):

        c = self.c

        f = tk.Frame(parent, bg=c["card"], highlightthickness=1, highlightbackground=c["border"])

        f.grid(row=0, column=col, sticky="nsew", padx=5)

        parent.grid_columnconfigure(col, weight=1, uniform="stat")

        tk.Frame(f, bg=c["blue"], height=2).pack(fill="x")

        self.lbl(f, title, c["muted"], size=8, bold=True).pack(anchor="w", padx=12, pady=(8, 1))

        value = self.lbl(f, "—", c["text"], 17, True)

        value.pack(anchor="w", padx=12, pady=(0, 8))

        return value



    def build_dashboard(self, panel):

        c = self.c

        panel.grid_columnconfigure(0, weight=1)

        panel.grid_rowconfigure(4, weight=1)

        self.banner = self.lbl(panel, "", c["muted"], 12, True)

        self.banner.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 0))



        stats = tk.Frame(panel, bg=c["panel"])

        stats.grid(row=1, column=0, sticky="ew", padx=9, pady=(8, 4))

        self.stat_free = self.stat_card(stats, "FREE", 0)

        self.stat_busy = self.stat_card(stats, "BUSY", 1)

        self.stat_occ = self.stat_card(stats, "OCCUPANCY", 2)

        self.stat_entries = self.stat_card(stats, "ENTRIES TODAY", 3)

        self.stat_age = self.stat_card(stats, "LAST DATA", 4)

        self.stat_rate = self.stat_card(stats, "هر دقیقهٔ آغازشده", 5)

        self.stat_rate.config(text="۳۰ تومان", fg=c["yellow"])



        mid = tk.Frame(panel, bg=c["panel"])

        mid.grid(row=2, column=0, sticky="ew", padx=9)

        mid.grid_columnconfigure(0, weight=1)

        self.slots_frame = tk.Frame(mid, bg=c["panel"])

        self.slots_frame.grid(row=0, column=0, sticky="ew")

        self.occ_bar = tk.Canvas(mid, height=14, bg=c["input"], highlightthickness=0)

        self.occ_bar.grid(row=1, column=0, sticky="ew", padx=6, pady=(4, 6))

        self.ensure_slots(self.cfg.spots)



        hardware = tk.Frame(panel, bg=c["card"], highlightthickness=1, highlightbackground=c["border"])

        hardware.grid(row=3, column=0, sticky="ew", padx=9, pady=(2, 4))

        self.build_component_dashboard(hardware)



        low = tk.Frame(panel, bg=c["panel"])

        low.grid(row=4, column=0, sticky="nsew", padx=9, pady=(4, 12))

        low.grid_columnconfigure(0, weight=3)

        low.grid_columnconfigure(1, weight=2)

        low.grid_rowconfigure(1, weight=1)

        self.lbl(low, "OCCUPANCY  /  LAST 60 MIN", c["blue"], size=8, bold=True).grid(row=0, column=0, sticky="w", padx=6)

        self.lbl(low, "RECENT EVENTS", c["purple"], size=8, bold=True).grid(row=0, column=1, sticky="w", padx=6)

        self.chart = tk.Canvas(low, bg=c["card"], highlightthickness=1,
                               highlightbackground=c["border"], height=170)

        self.chart.grid(row=1, column=0, sticky="nsew", padx=5, pady=4)

        self.chart.bind("<Configure>", lambda e: self.refresh_chart())

        self.events_list = tk.Listbox(low, bg=c["card"], fg=c["text"], relief="flat", highlightthickness=1,

                                      font=("Consolas", 10), activestyle="none", selectbackground=c["border"])

        self.events_list.grid(row=1, column=1, sticky="nsew", padx=5, pady=4)



    def build_component_dashboard(self, panel):

        c = self.c

        panel.grid_columnconfigure(0, weight=3)

        panel.grid_columnconfigure(1, weight=2)

        header = tk.Frame(panel, bg=c["card"])

        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 4))

        self.lbl(header, "COMPONENT HEALTH • تست قطعات پارکینگ", c["text"], 10, True).pack(side="left")

        self.component_summary = self.lbl(header, "Arduino قطع است", c["muted"], 9, True)

        self.component_summary.pack(side="right")

        self.component_values = {}

        self.component_test_running = False

        self.bluetooth_last_seen = None



        inputs = tk.Frame(panel, bg=c["card"])

        inputs.grid(row=1, column=0, sticky="nsew", padx=(12, 6), pady=4)

        for col in range(6):

            inputs.grid_columnconfigure(col, weight=1, uniform="component-input")



        def add_card(parent, key, title, row, col, initial="در انتظار داده"):

            card = tk.Frame(parent, bg=c["panel"], highlightthickness=1, highlightbackground=c["border"], height=46)

            card.grid(row=row, column=col, sticky="nsew", padx=3, pady=3)

            card.grid_propagate(False)

            self.lbl(card, title, c["muted"], 8, True).pack(anchor="w", padx=7, pady=(4, 0))

            value = self.lbl(card, initial, c["text"], 9, True)

            value.pack(anchor="w", padx=7, pady=(0, 4))

            self.component_values[key] = value



        for index in range(6):

            add_card(inputs, f"ir{index}", f"IR • جایگاه {index + 1}", 0, index)

        add_card(inputs, "d1", "HC-SR04 • ورودی ۱", 1, 0, "— cm")

        add_card(inputs, "d2", "HC-SR04 • ورودی ۲", 1, 1, "— cm")

        add_card(inputs, "btn_up", "دکمهٔ بالا", 1, 2, "نامشخص")

        add_card(inputs, "btn_down", "دکمهٔ پایین", 1, 3, "نامشخص")



        outputs = tk.Frame(panel, bg=c["card"])

        outputs.grid(row=1, column=1, sticky="nsew", padx=(6, 12), pady=4)

        outputs.grid_columnconfigure(0, weight=1, uniform="component-output")

        outputs.grid_columnconfigure(1, weight=1, uniform="component-output")

        add_card(outputs, "servo", "سروو • راه‌بند", 0, 0, "آمادهٔ آزمون")

        add_card(outputs, "motor", "موتور DC • بالا/پایین", 0, 1, "آمادهٔ آزمون")

        add_card(outputs, "lcd", "LCD I2C • نمایشگر", 1, 0, "آمادهٔ آزمون")

        add_card(outputs, "bluetooth", "Bluetooth HC-05", 1, 1, "منتظر پیام")



        footer = tk.Frame(panel, bg=c["card"])

        footer.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(3, 9))

        self.component_hint = self.lbl(

            footer,

            "ورودی‌ها زنده‌اند؛ برای آزمون واقعی IR جسم را جابه‌جا کن و جلوی HC-SR04 مانع بگذار. آزمون عملگرها سروو و موتور را حرکت می‌دهد.",

            c["muted"], 8, wraplength=650, justify="left")

        self.component_hint.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.component_inputs_button = self.btn(footer, "بررسی ورودی‌ها", self.check_component_inputs,

                                                bg=c["card"], padx=9, pady=5)

        self.component_inputs_button.pack(side="right", padx=3)

        self.component_test_button = self.btn(footer, "تست سروو، موتور و LCD", self.start_component_tests,

                                              bg=c["blue"], fg="white", padx=9, pady=5)

        self.component_test_button.pack(side="right", padx=3)

        self.component_stop_button = self.btn(footer, "توقف تست", self.cancel_component_tests,

                                               bg=c["red"], fg="white", padx=9, pady=5)

        self.component_stop_button.pack(side="right", padx=3)

        self.component_stop_button.configure(state="disabled")



    def _set_component_value(self, key, text, color=None):

        widget = getattr(self, "component_values", {}).get(key)

        if widget is not None and widget.winfo_exists():

            widget.configure(text=text, fg=color or self.c["text"])



    def update_component_dashboard(self, state):

        if not hasattr(self, "component_values"):

            return

        c = self.c

        if not state.get("connected"):

            self.component_summary.configure(text="Arduino قطع است", fg=c["red"])

            for key in [*(f"ir{i}" for i in range(6)), "d1", "d2", "btn_up", "btn_down"]:

                self._set_component_value(key, "قطع", c["red"])

            self._set_component_value("bluetooth", "منتظر اتصال/پیام", c["muted"])

            if not self.component_test_running:

                for key in ("servo", "motor", "lcd"):

                    self._set_component_value(key, "برای آزمون وصل شو", c["muted"])

            return



        timestamp = state.get("last_data_ts")

        fresh = bool(timestamp and time.time() - timestamp <= 2.5)

        if not timestamp:

            self.component_summary.configure(text="وصل است • منتظر تله‌متری", fg=c["yellow"])

        elif fresh:

            self.component_summary.configure(text="تله‌متری زنده", fg=c["green"])

        else:

            self.component_summary.configure(text="دادهٔ سنسورها قدیمی است", fg=c["yellow"])



        sensors = state.get("sensors")

        for index in range(6):

            if not fresh or not sensors or index >= len(sensors):

                self._set_component_value(f"ir{index}", "بدون داده", c["muted"])

            elif sensors[index] == 1:

                self._set_component_value(f"ir{index}", "خالی • 1", c["green"])

            else:

                self._set_component_value(f"ir{index}", "پر • 0", c["red"])



        for key in ("d1", "d2"):

            value = state.get(key)

            if not fresh or value is None:

                label, color = "بدون داده", c["muted"]

            elif value >= 999:

                label, color = "بازتاب ندارد", c["yellow"]

            else:

                label, color = f"{value} cm", c["green"]

            self._set_component_value(key, label, color)



        for key in ("btn_up", "btn_down"):

            value = state.get(key)

            if not fresh or value not in (0, 1):

                label, color = "نامشخص", c["muted"]

            elif value == 1:

                label, color = "فشرده • HIGH", c["green"]

            else:

                label, color = "رها • LOW", c["text"]

            self._set_component_value(key, label, color)



    def check_component_inputs(self):

        state = self.arduino.snapshot()

        self.update_component_dashboard(state)

        if not state.get("connected"):

            summary, text, color = "Arduino قطع است", "برای بررسی ورودی‌ها ابتدا Arduino را وصل کن.", self.c["red"]

        elif not state.get("last_data_ts") or time.time() - state["last_data_ts"] > 2.5:

            summary, text, color = "تله‌متری تازه نیست", "دادهٔ تازه نرسیده؛ کابل، پورت و firmware را بررسی کن.", self.c["yellow"]

        else:

            count = len(state.get("sensors") or [])

            summary = "ورودی‌ها پاسخ می‌دهند"

            text = f"داده تازه است؛ {count} ورودی IR و فاصله‌سنج خوانده شد. برای آزمون فیزیکی، IRها را یکی‌یکی بپوشان و جلوی HC-SR04 مانع بگذار."

            color = self.c["green"]

        self.component_summary.configure(text=summary, fg=color)

        self.component_hint.configure(text=text, fg=color)



    def start_component_tests(self):

        if self.component_test_running:

            return

        if not self.arduino.connected:

            self.component_summary.configure(text="Arduino قطع است", fg=self.c["red"])

            self.component_hint.configure(text="برای آزمون سروو، موتور و LCD ابتدا Arduino را وصل کن.", fg=self.c["red"])

            return

        snapshot = self.arduino.snapshot()

        if not snapshot.get("last_data_ts") or time.time() - snapshot["last_data_ts"] > 2.5:

            self.component_summary.configure(text="Firmware هنوز آماده نیست", fg=self.c["yellow"])

            self.component_hint.configure(text="تا رسیدن دادهٔ زندهٔ سنسورها صبر کن؛ تست حرکتی در حالت بدون تله‌متری اجرا نمی‌شود.", fg=self.c["yellow"])

            return

        accepted = messagebox.askyesno(

            "آزمون قطعات پارکینگ",

            "این آزمون راه‌بند را باز و بسته می‌کند، موتور را کوتاه در هر دو جهت می‌چرخاند و متن LCD را عوض می‌کند. محدودهٔ حرکت را خالی و دکمه‌های بالا/پایین را رها کن؛ فقط اگر اتصالات درست است ادامه بده.",

            parent=self.root)

        if not accepted:

            return

        try:

            self.arduino.send_line("TEST_ALL")

        except Exception as exc:

            self.component_summary.configure(text="ارسال آزمون ناموفق بود", fg=self.c["red"])

            self.component_hint.configure(text=str(exc), fg=self.c["red"])

            return

        self.component_test_running = True

        self.component_test_button.configure(state="disabled")

        self.component_stop_button.configure(state="normal")

        self.component_summary.configure(text="تست قطعات در حال اجراست", fg=self.c["yellow"])

        self.component_hint.configure(text="سروو و موتور حرکت می‌کنند؛ LCD را هم بررسی کن. برای لغو، «توقف تست» را بزن.", fg=self.c["yellow"])

        for key in ("servo", "motor", "lcd"):

            self._set_component_value(key, "در حال آزمون", self.c["yellow"])

        self.append_serial(time.time(), ">> TEST_ALL", True, tx=True)

        self.root.after(6000, self._component_test_timeout)



    def cancel_component_tests(self):

        if not self.component_test_running:

            return

        stop_error = None

        try:

            self.arduino.send_line("stop")

            self.append_serial(time.time(), ">> stop", True, tx=True)

        except Exception as exc:

            stop_error = exc

        self.component_test_running = False

        self.component_test_button.configure(state="normal")

        self.component_stop_button.configure(state="disabled")

        if stop_error is None:

            self.component_summary.configure(text="تست لغو شد", fg=self.c["yellow"])

            self.component_hint.configure(text="فرمان توقف به برد ارسال شد.", fg=self.c["yellow"])

        else:

            self.component_summary.configure(text="توقف به برد نرسید", fg=self.c["red"])

            self.component_hint.configure(text=f"خطا هنگام ارسال توقف: {stop_error}", fg=self.c["red"])

        for key in ("servo", "motor", "lcd"):

            self._set_component_value(key, "لغو شد", self.c["yellow"])



    def _component_test_timeout(self):

        if not self.component_test_running:

            return

        try:

            self.arduino.send_line("stop")

        except Exception:

            pass

        self.component_test_running = False

        self.component_test_button.configure(state="normal")

        self.component_stop_button.configure(state="disabled")

        self.component_summary.configure(text="پاسخ firmware نرسید", fg=self.c["yellow"])

        self.component_hint.configure(text="آزمون تأیید نشد؛ sketch به‌روز را روی Mega بارگذاری کن و دوباره امتحان کن.", fg=self.c["yellow"])

        for key in ("servo", "motor", "lcd"):

            self._set_component_value(key, "پاسخ آزمون نرسید", self.c["yellow"])



    def handle_component_serial_line(self, line):

        line = str(line or "").strip()

        if line.startswith("ACK:"):

            ack = line.partition(":")[2].strip().lower()

            sent_at = self.pending_arduino_commands.pop(ack, None)

            if sent_at is not None:

                labels = {"open": "بازکردن راه‌بند", "close": "بستن راه‌بند", "up": "بالا بردن موتور",

                          "down": "پایین آوردن موتور", "stop": "توقف موتور"}

                self.add_message("AI PARKING • Arduino", f"برد فرمان «{labels.get(ack, ack)}» را پذیرفت؛ این فقط تأیید دریافت فرمان است.")

        elif line.startswith("ERR:UNKNOWN_COMMAND:"):

            rejected = line.rsplit(":", 1)[-1].strip().lower()

            if self.pending_arduino_commands.pop(rejected, None) is not None:

                self.add_message("AI PARKING • Arduino", f"برد فرمان «{rejected}» را نشناخت؛ firmware فعلی Mega را بررسی کن.")

        if not hasattr(self, "component_values"):

            return

        if line.startswith("BT_COMMAND:"):

            self.bluetooth_last_seen = time.time()

            command = line.partition(":")[2].strip()

            self._set_component_value("bluetooth", f"پیام دریافت شد: {command[:14]}", self.c["green"])

        elif line == "TEST_STARTED:ALL":

            self.component_test_running = True

        elif line.startswith("TEST_STAGE:"):

            stage = line.partition(":")[2].strip().upper()

            mapping = {"SERVO": ("servo", "آزمون راه‌بند"), "MOTOR": ("motor", "آزمون حرکت"), "LCD": ("lcd", "آزمون نمایشگر")}

            if stage in mapping:

                key, text = mapping[stage]

                self._set_component_value(key, text, self.c["yellow"])

        elif line == "ACK:TEST_ALL_DONE":

            self.component_test_running = False

            self.component_test_button.configure(state="normal")

            self.component_stop_button.configure(state="disabled")

            self.component_summary.configure(text="مراحل آزمون تمام شد", fg=self.c["green"])

            self.component_hint.configure(text="برد پایان مراحل را تأیید کرد؛ حرکت واقعی موتور/سروو و تصویر LCD را خودت بررسی کن.", fg=self.c["green"])

            for key in ("servo", "motor", "lcd"):

                self._set_component_value(key, "فرمان اجرا شد • چک کن", self.c["green"])

        elif line == "ACK:TEST_CANCELLED":

            self.component_test_running = False

            self.component_test_button.configure(state="normal")

            self.component_stop_button.configure(state="disabled")

            self.component_summary.configure(text="آزمون متوقف شد", fg=self.c["yellow"])

            self.component_hint.configure(text="Firmware توقف را تأیید کرد.", fg=self.c["yellow"])

            for key in ("servo", "motor", "lcd"):

                self._set_component_value(key, "متوقف شد", self.c["yellow"])

        elif line.startswith("ERR:UNKNOWN_COMMAND:") and "test_all" in line.lower():

            self.component_test_running = False

            self.component_test_button.configure(state="normal")

            self.component_stop_button.configure(state="disabled")

            self.component_summary.configure(text="Firmware از تست پشتیبانی نمی‌کند", fg=self.c["red"])

            self.component_hint.configure(text="Sketch جدید che_begam.ino را روی Mega بارگذاری کن.", fg=self.c["red"])

        elif line.startswith("ERR:TEST_BUSY"):

            self.component_test_running = False

            self.component_test_button.configure(state="normal")

            self.component_stop_button.configure(state="disabled")

            self.component_summary.configure(text="آزمون دیگری در جریان است", fg=self.c["yellow"])

            self.component_hint.configure(text="ابتدا آزمون فعلی را با دکمهٔ توقف لغو کن.", fg=self.c["yellow"])



    def build_3d_view(self, panel):

        """نمای قابل‌چرخش مدل واقعی SolidWorks همراه با وضعیت سنسورها."""

        mesh_dir = APP_DIR / "assets" / "parking_assembly"

        self.parking_3d = Parking3DView(panel, mesh_dir, self.c)

        self.parking_3d.pack(fill="both", expand=True)

        self.parking_3d.set_sensors(self.arduino.snapshot().get("sensors"))

    def build_serial(self, panel):

        c = self.c

        panel.grid_columnconfigure(0, weight=1)

        panel.grid_rowconfigure(1, weight=1)

        bar = tk.Frame(panel, bg=c["panel"])

        bar.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))

        self.serial_paused = tk.BooleanVar(value=False)

        tk.Checkbutton(bar, text="Pause", variable=self.serial_paused, bg=c["panel"], fg=c["text"],

                       activebackground=c["panel"], activeforeground=c["text"], selectcolor=c["input"]).pack(side="left")

        self.btn(bar, "Clear", self.clear_serial, padx=12).pack(side="left", padx=8)

        self.lbl(bar, "خطوط زرد = فرمت ناشناخته (اگر داشبورد داده نمی‌گیرد اینجا را نگاه کن)", size=8).pack(side="left", padx=8)

        self.serial_text = tk.Text(panel, bg=c["input"], fg=c["text"], relief="flat", font=("Consolas", 10),

                                   state="disabled", wrap="none", padx=12, pady=10,
                                   highlightthickness=1, highlightbackground=c["border"])

        self.serial_text.grid(row=1, column=0, sticky="nsew", padx=12)

        self.serial_text.tag_configure("bad", foreground=c["yellow"])

        self.serial_text.tag_configure("tx", foreground=c["blue"])

        tx = tk.Frame(panel, bg=c["panel"])

        tx.grid(row=2, column=0, sticky="ew", padx=12, pady=10)

        tx.grid_columnconfigure(0, weight=1)

        self.tx_entry = tk.Entry(tx, bg=c["input"], fg=c["text"], insertbackground=c["blue"], relief="flat",

                                 font=("Consolas", 10), highlightthickness=1,
                                 highlightbackground=c["border"], highlightcolor=c["blue"])

        self.tx_entry.grid(row=0, column=0, sticky="ew", ipady=6, padx=(0, 8))

        self.tx_entry.bind("<Return>", lambda e: self.send_serial())

        self.btn(tx, "ارسال به Arduino", self.send_serial, padx=14, pady=5).grid(row=0, column=1)



    def build_ai_arduino(self, panel):

        """Translate natural-language requests to documented serial commands; require confirmation."""

        c = self.c

        panel.grid_columnconfigure(0, weight=1)

        panel.grid_rowconfigure(3, weight=1)

        self.lbl(panel, "AI Arduino — فرمان را به زبان طبیعی بنویس", size=14, bold=True).grid(

            row=0, column=0, sticky="w", padx=16, pady=(16, 6))

        self.lbl(panel, "چت و این پنل از فرمان‌های واقعی Firmware استفاده می‌کنند؛ فرمان سخت‌افزاری پیش از ارسال تأیید می‌شود.", size=9).grid(

            row=1, column=0, sticky="w", padx=16, pady=(0, 10))

        entryrow = tk.Frame(panel, bg=c["panel"])

        entryrow.grid(row=2, column=0, sticky="new", padx=16, pady=4)

        entryrow.grid_columnconfigure(0, weight=1)

        self.ai_arduino_input = tk.Entry(entryrow, bg=c["input"], fg=c["text"],

                                         insertbackground=c["blue"], relief="flat", font=("Segoe UI", 11),
                                         highlightthickness=1, highlightbackground=c["border"],
                                         highlightcolor=c["blue"])

        self.ai_arduino_input.grid(row=0, column=0, sticky="ew", ipady=9, padx=(0, 8))

        self.ai_arduino_input.bind("<Return>", lambda _e: self.translate_ai_arduino())

        self.btn(entryrow, "تفسیر فرمان", self.translate_ai_arduino, bg=c["blue"], fg="#ffffff").grid(row=0, column=1)

        self.ai_arduino_result = tk.Text(panel, bg=c["input"], fg=c["text"], relief="flat",

                                         wrap="word", font=("Segoe UI", 10), padx=14, pady=12, height=12,
                                         highlightthickness=1, highlightbackground=c["border"])

        self.ai_arduino_result.grid(row=3, column=0, sticky="nsew", padx=16, pady=10)

        self.ai_arduino_result.insert("1.0", "فرمان‌ها: حرکت موتور، راه‌بند، توقف، تست قطعات، نوشتن متن و وضعیت روی LCD، پاک‌کردن و بازگشت نمایشگر به حالت خودکار.\nفرمان پیش از ارسال تأیید می‌شود؛ تست قطعات موتور و سروو را حرکت می‌دهد.\n")

        self.ai_arduino_result.configure(state="disabled")

        actions = tk.Frame(panel, bg=c["panel"])

        actions.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 16))

        self.ai_arduino_send_btn = self.btn(actions, "تأیید و ارسال فرمان به برد", self.execute_ai_arduino,

                                            bg=c["green"], fg="#06140d")

        self.ai_arduino_send_btn.pack(side="left")

        self.ai_arduino_send_btn.configure(state="disabled")

        self.ai_arduino_candidate = None



    def build_system_access(self, panel):

        """Local Windows tools with scoped roots, allow-listed actions and explicit approval."""

        c = self.c

        panel.grid_columnconfigure(0, weight=1)

        panel.grid_rowconfigure(3, weight=1)

        self.system_roots = self.policy.roots

        self.system_candidate = None

        self.lbl(panel, "دسترسی محلی ویندوز — کنترل‌شده", size=14, bold=True).grid(

            row=0, column=0, sticky="w", padx=16, pady=(16, 5))

        self.lbl(panel, "AI می‌تواند در پوشه‌های مجاز جست‌وجو و فایل‌های متنی بخواند، برنامه باز کند و فایل بسازد/ویرایش کند. حذف فایل، اجرای Shell آزاد و دسترسی Administrator عمداً فعال نیست.",

                 size=9, wraplength=900, justify="left").grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))

        rootbar = tk.Frame(panel, bg=c["panel"])

        rootbar.grid(row=2, column=0, sticky="ew", padx=16, pady=4)

        rootbar.grid_columnconfigure(0, weight=1)

        self.system_roots_var = tk.StringVar(value=f"پوشه‌های مجاز: {APP_DIR}")

        self.lbl(rootbar, "پوشه‌ی پروژه به‌صورت پیش‌فرض مجاز است. پوشه‌های دیگر را خودت اضافه کن.", size=9).grid(

            row=0, column=0, sticky="w")

        self.btn(rootbar, "افزودن پوشه مجاز…", self.add_system_root, bg=c["blue"], fg="white").grid(row=0, column=1, padx=5)

        self.btn(rootbar, "نمایش پوشه‌ها", self.show_system_roots).grid(row=0, column=2)

        body = tk.Frame(panel, bg=c["panel"])

        body.grid(row=3, column=0, sticky="nsew", padx=16, pady=8)

        body.grid_columnconfigure(0, weight=1)

        body.grid_rowconfigure(1, weight=1)

        self.lbl(body, "درخواستت را بنویس؛ AI ابتدا یک عملیات محدود پیشنهاد می‌کند و قبل از اجرا تأیید می‌گیرد.", size=9).grid(

            row=0, column=0, sticky="w", pady=(0, 5))

        self.system_request = tk.Text(body, height=4, bg=c["input"], fg=c["text"], insertbackground=c["blue"],

                                      relief="flat", wrap="word", font=("Segoe UI", 10), padx=12, pady=10,
                                      highlightthickness=1, highlightbackground=c["border"],
                                      highlightcolor=c["blue"])

        self.system_request.grid(row=1, column=0, sticky="nsew")

        self.system_request.insert("1.0", "مثال: فایل‌های Python پروژه را پیدا کن و فایل main.py را بخوان")

        actions = tk.Frame(body, bg=c["panel"])

        actions.grid(row=2, column=0, sticky="ew", pady=8)

        self.btn(actions, "تفسیر درخواست", self.plan_system_action, bg=c["blue"], fg="white").pack(side="left")

        self.system_execute_btn = self.btn(actions, "تأیید و اجرا", self.execute_system_action,

                                           bg=c["green"], fg="#06140d", state="disabled")

        self.system_execute_btn.pack(side="left", padx=8)

        self.btn(actions, "پاک‌کردن نتیجه", self.clear_system_result).pack(side="left")

        self.system_result = tk.Text(panel, height=10, bg=c["input"], fg=c["text"], relief="flat",

                                     wrap="word", font=("Consolas", 9), padx=14, pady=12,
                                     highlightthickness=1, highlightbackground=c["border"])

        self.system_result.grid(row=4, column=0, sticky="nsew", padx=16, pady=(0, 16))

        self.system_result.insert("1.0", "ابزارهای مجاز: list_files، search_files، read_file، open_path، run_diagnostic، create_text_file، edit_text_file.\n"

                                  "عملیات فقط در پوشه‌های تأییدشده انجام می‌شود. درخواست نامشخص رد می‌شود.\n")

        self.system_result.configure(state="disabled")



    def add_system_root(self):

        folder = filedialog.askdirectory(title="پوشه‌ای را برای دسترسی AI انتخاب کن")

        if not folder:

            return

        try:

            self.policy.add_root(folder)

        except (ValueError, PermissionError) as exc:

            messagebox.showerror("دسترسی سیستم", str(exc))

            return

        self.show_system_roots()



    def show_system_roots(self):

        messagebox.showinfo("پوشه‌های مجاز", "\n".join(str(p) for p in self.system_roots))



    def clear_system_result(self):

        self.system_candidate = None

        self.system_execute_btn.configure(state="disabled")

        self.system_result.configure(state="normal")

        self.system_result.delete("1.0", "end")

        self.system_result.see("1.0")

        self.system_result.configure(state="disabled")











    def plan_system_action(self, request_text=None, to_chat=False):

        if request_text is None:

            request_text = self.system_request.get("1.0", "end").strip()

        if not request_text:

            return

        if to_chat:

            self.add_message("AI PARKING • سیستم", "در حال تبدیل درخواست به یک عملیات محدود… هنوز هیچ کاری انجام نشده است.")

        else:

            self.system_candidate = None

            self.system_execute_btn.configure(state="disabled")

            self.system_result.configure(state="normal")

            self.system_result.delete("1.0", "end")

            self.system_result.insert("end", "AI در حال تبدیل درخواست به عملیات محدود است…\n")

            self.system_result.see("end")

            self.system_result.configure(state="disabled")

        system = plan_prompt(self.tools)



        def worker():

            try:

                resp = requests.post(self.client.base + "/api/chat", json={

                    "model": self.cfg.model, "stream": False,

                    "messages": [{"role": "system", "content": system},

                                 {"role": "user", "content": request_text}],

                    "options": {"temperature": 0, "num_predict": 1500}}, timeout=(10, 180))

                resp.raise_for_status()

                content = resp.json().get("message", {}).get("content", "")

                action = parse_plan(content, self.tools, request_text=request_text)

                self.events.put(("system_action_plan", (action, request_text, to_chat)))

            except Exception as exc:

                self.events.put(("system_action_plan", ({"error": str(exc)}, request_text, to_chat)))



        threading.Thread(target=worker, daemon=True).start()



    def render_system_action_plan(self, action, request_text, to_chat=False):

        if to_chat:

            if "error" in action:

                self.add_message("AI PARKING • سیستم", "عملیات آماده نشد: " + action["error"])

            else:

                self.confirm_and_run(action, to_chat=True)

            return

        self.system_candidate = action if "error" not in action else None

        self.system_result.configure(state="normal")

        self.system_result.delete("1.0", "end")

        self.system_result.insert("end", f"درخواست: {request_text}\n\n")

        if self.system_candidate:

            safe_view = {k: (v[:2500] + "…" if k == "content" and isinstance(v, str) and len(v) > 2500 else v)

                         for k, v in action.items() if k != "content"}

            self.system_result.insert("end", "عملیات پیشنهادی (هنوز اجرا نشده):\n" + json.dumps(safe_view, ensure_ascii=False, indent=2))

            if action.get("content"):

                self.system_result.insert("end", f"\n\nمحتوای پیشنهادی فایل: {len(action['content'])} نویسه")

            self.system_result.insert("end", "\n\nبرای اجرا، دکمه «تأیید و اجرا» را بزن. مسیرها و نوع عملیات دوباره بررسی می‌شوند.")

            self.system_execute_btn.configure(state="normal")

        else:

            self.system_result.insert("end", "عملیات آماده نشد: " + action.get("error", "خطای نامشخص"))

            self.system_execute_btn.configure(state="disabled")

        self.system_result.see("end")

        self.system_result.configure(state="disabled")



    def execute_system_action(self):

        action = self.system_candidate

        if not action:

            return

        self.confirm_and_run(action, to_chat=False)



    def confirm_and_run(self, action, to_chat):

        """اعتبارسنجی دوباره → نمایش متن دقیق عملیات → تأیید → اجرا در thread جدا."""

        try:

            action = self.tools.validate(action)

            text = self.tools.describe(action)

        except Exception as exc:

            self.render_system_result(action if isinstance(action, dict) else {"action": "?"}, str(exc), False, to_chat)

            return

        if to_chat:

            self.add_message("AI PARKING • سیستم", "عملیات آماده است؛ پنجرهٔ تأیید را ببین و برای اجرا تأیید کن.")

        if not messagebox.askyesno("تأیید عملیات محلی", text + "\n\nاین عملیات اجرا شود؟", parent=self.root):

            self.render_system_result(action, "توسط تو لغو شد.", False, to_chat)

            return

        log.info("system action approved: %s %s", action["action"], action.get("path") or action.get("name", ""))



        def worker():

            try:

                result, ok = self.tools.run(action), True

            except Exception as exc:

                log.warning("system action failed: %s", exc)

                result, ok = str(exc), False

            self.events.put(("system_result", (action, result, ok, to_chat)))



        threading.Thread(target=worker, daemon=True).start()



    def render_system_result(self, action, result, ok, to_chat):

        name, text = action.get("action", "?"), str(result)

        if ok and name == "launch_app" and is_browser_app(action.get("name")):

            self.last_browser_app = action["name"]

        if to_chat:

            shown = text[:3000] + ("\n… (برش داده شد)" if len(text) > 3000 else "")

            self.add_message("AI PARKING • سیستم", ("✅ " if ok else "⚠ ") + name + "\n" + shown)

            return

        self.system_candidate = None

        self.system_execute_btn.configure(state="disabled")

        self.system_result.configure(state="normal")

        self.system_result.insert("end", ("\n\n──── نتیجه اجرا ────\n" if ok else "\n\n──── خطا ────\n") + text[:30000])

        self.system_result.see("end")

        self.system_result.configure(state="disabled")



    def start_web_search(self, query, original_question):

        """Fetch relevant results off the UI thread and show their sourced excerpts."""

        if self.busy:

            self.add_message("AI PARKING • جست‌وجو", "یک درخواست دیگر هنوز در حال اجراست.")

            return

        self.busy = True

        self.web_search_cancel.clear()

        self.last_web_search_context = None

        self.send.pack_forget()

        self.stop_btn.pack(fill="both", expand=True)

        self.start_stream()

        self.set_status("SEARCHING WEB...")

        started = time.perf_counter()



        def worker():

            error, reason = None, "stop"

            search_context = None

            try:

                results = curate_search_results(query, web_search_results(query, limit=5))

                if self.web_search_cancel.is_set():

                    reason = "cancelled"

                elif not results:

                    search_url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query})

                    error = ("از موتور جست‌وجو نتیجهٔ مرتبطِ قابل‌خواندن دریافت نشد؛ پاسخ را حدس نمی‌زنم.\n"

                             + search_url)

                else:

                    records = [{"source": index, "title": item["title"], "url": item["url"],

                                "snippet": item["snippet"]}

                               for index, item in enumerate(results, 1)]

                    search_context = {"query": query, "sources": records}

                    if not self.web_search_cancel.is_set():

                        self.events.put(("token", format_search_excerpts(query, records)))

                        source_lines = "\n\nمنابع بررسی‌شده:\n" + "\n".join(

                            f"[{index}] {item['title']} — {item['url']}"

                            for index, item in enumerate(results, 1))

                        self.events.put(("token", source_lines))

                    else:

                        reason = "cancelled"

            except requests.exceptions.ConnectionError:

                error = "به موتور جست‌وجوی وب وصل نشدم؛ اتصال اینترنت را بررسی کن. هیچ نتیجه‌ای را حدس نزدم."

            except requests.exceptions.Timeout:

                error = "زمان جست‌وجوی وب تمام شد؛ دوباره امتحان کن."

            except requests.HTTPError as exc:

                status = exc.response.status_code if exc.response is not None else "?"

                error = f"موتور جست‌وجو درخواست را نپذیرفت (HTTP {status})."

            except Exception as exc:

                log.exception("خطا در جست‌وجوی وب از چت")

                error = f"جست‌وجوی وب انجام نشد: {exc}"

            self.events.put(("done", {"question": original_question, "error": error,

                                      "truncated": False, "cancelled": reason == "cancelled",

                                      "search_context": search_context,

                                      "elapsed": time.perf_counter() - started}))



        threading.Thread(target=worker, daemon=True).start()



    # ───── مسیریابی پیام چت به ابزارهای کنترل‌شده ─────

    def route_agent_message(self, q):

        """Route chat requests through the app, browser, game, Arduino, and local-file tools."""

        if detect_stop_play_request(q):

            if not self.stop_play():

                self.add_message("AI PARKING • بازی", "جلسه بازی فعالی برای توقف نیست.")

            return True

        # Resolve named app/game requests before hardware verbs: Persian "گیت‌هاب"

        # normalizes to a phrase beginning with "گیت" and must never trigger the gate motor.

        intent = detect_app_intent(q, self.registry)

        search_query = extract_web_search_query(q) or implicit_web_search_query(q)

        normalized_request = normalize_text(q)

        explicit_browser_search = bool(re.search(

            r"(?:\b(?:with|using|in)\s+(?:google\s+)?chrome\b|"

            r"(?:با|داخل|توی|در)\s+(?:گوگل\s*)?(?:کروم|chrome|google\s+chrome)|"

            r"(?:مرورگر|کروم)\s*(?:را|رو)?\s*(?:باز|استفاده))",

            normalized_request, re.I))

        if search_query and not explicit_browser_search and not looks_like_system_request(q):

            self.start_web_search(search_query, q)

            return True

        target = browser_target(q)

        if target and not looks_like_system_request(q) and (

            intent is None or (intent[0] == "launch" and intent[1] is None)

        ):

            browser = find_browser_app(self.registry, getattr(self, "last_browser_app", None))

            if browser:

                self.confirm_and_run({"action": "launch_app", "name": browser, "url": target}, to_chat=True)

            else:

                self.add_message(

                    "AI PARKING • سیستم",

                    "برای باز کردن سایت یا جست‌وجو، مرورگر نصب‌شده‌ای پیدا نکردم. از دکمهٔ «ثبت» مرورگر را اضافه کن.",

                )

            return True

        if intent:

            kind, name = intent

            if name is None:

                if kind == "launch":

                    candidates = self.registry.search_installed(q, limit=5)

                    if candidates:

                        lines = "\n".join(

                            f"{i}. {item['name']} — {item['path']}"

                            for i, item in enumerate(candidates, 1)

                        )

                        self.add_message(

                            "AI PARKING • سیستم",

                            "چند برنامهٔ نزدیک پیدا کردم؛ اسم دقیق را بگو تا اجرا شود:\n" + lines,

                        )

                    else:

                        self.add_message(

                            "AI PARKING • سیستم",

                            "برنامه‌ای با این نام در میان میان‌برهای نصب‌شده پیدا نکردم. "

                            "نام دقیق‌تری بگو یا از دکمهٔ «ثبت» مسیرش را انتخاب کن.",

                        )

                else:

                    names = "، ".join(self.registry.names()) or "هنوز بازی‌ای ثبت نشده"

                    self.add_message("AI PARKING • سیستم",

                                     f"کدام بازی را می‌خواهی اجرا کنم؟ ثبت‌شده‌ها: {names}")

            elif kind == "play":

                self.start_play_flow(name, q)

            else:

                action = {"action": "launch_app", "name": name}

                if target and is_browser_app(name):

                    action["url"] = target

                self.confirm_and_run(action, to_chat=True)

            return True

        connection_intent = detect_arduino_connection_intent(q)

        if connection_intent:

            if connection_intent == "connect":

                if self.arduino.connected or self.want_connection:

                    self.add_message("AI PARKING • Arduino", "Arduino از قبل متصل است یا اتصال در حال انجام است.")

                else:

                    self.toggle_arduino()

                    if self.arduino.connected:

                        message = "Arduino متصل شد."

                    elif self.want_connection or self._connecting:

                        message = "درخواست اتصال Arduino ارسال شد؛ وضعیت اتصال در پنل Arduino نمایش داده می‌شود."

                    else:

                        message = "پورت COM پیدا نشد؛ برد را وصل کن و فهرست پورت‌ها را تازه‌سازی کن."

                    self.add_message("AI PARKING • Arduino", message)

            elif self.arduino.connected or self.want_connection:

                self.toggle_arduino()

                self.add_message("AI PARKING • Arduino", "اتصال Arduino قطع شد.")

            else:

                self.add_message("AI PARKING • Arduino", "Arduino از قبل قطع است.")

            return True



        lcd_command = parse_lcd_chat_request(q)

        if lcd_command is not None:

            if isinstance(lcd_command, dict) and lcd_command.get("error"):

                self.add_message("AI PARKING • Arduino", lcd_command["error"])

            elif not self.arduino.connected:

                self.add_message("AI PARKING • Arduino", "Arduino وصل نیست؛ هیچ فرمانی ارسال نشد.")

            else:

                payload = lcd_command.get("command") if isinstance(lcd_command, dict) else lcd_command

                duration = lcd_command.get("duration_seconds") if isinstance(lcd_command, dict) else None

                self.stage_chat_arduino_command(

                    payload, q, "فرمان LCD از متن چت استخراج شد و آمادهٔ تأیید است.",

                    duration_seconds=duration)

            return True

        test_command = parse_parking_test_request(q)

        if test_command:

            if not self.arduino.connected:

                self.add_message("AI PARKING • Arduino", "Arduino وصل نیست؛ تستی ارسال نشد.")

            else:

                self.stage_chat_arduino_command(

                    test_command, q, "آزمون برد سروو و موتور را حرکت می‌دهد؛ محدودهٔ حرکت را خالی کن.")

            return True

        cmd = detect_arduino_command(q)

        if cmd:

            self.propose_arduino(cmd, q)

            return True

        if looks_like_arduino_request(q):

            if not self.arduino.connected:

                self.add_message("AI PARKING • Arduino", "Arduino وصل نیست؛ هیچ فرمانی ارسال نشد.")

            else:

                self.translate_chat_arduino(q)

            return True

        diagnostic = detect_diagnostic_request(q)

        if diagnostic:

            self.confirm_and_run({"action": "run_diagnostic", "diagnostic": diagnostic,

                                  "reason": "requested from chat"}, to_chat=True)

            return True

        if looks_like_system_request(q):

            self.plan_system_action(q, to_chat=True)

            return True

        return False



    def propose_arduino(self, cmd, q):

        if not self.arduino.connected:

            self.add_message("AI PARKING • Arduino", "Arduino وصل نیست؛ فرمانی ارسال نشد.")

            return

        if cmd != "stop" and not messagebox.askyesno("تأیید فرمان Arduino", f"فرمان «{cmd}» به برد ارسال شود؟\n\nدرخواست: {q}"):

            self.add_message("AI PARKING • Arduino", "ارسال لغو شد.")

            return

        self.send_arduino(cmd)          # توقف عمداً بدون تأیید است (ایمن‌ترین فرمان)



    def send_arduino(self, cmd):

        command = str(cmd).strip()

        try:

            self.arduino.send_line(command)

            self.append_serial(time.time(), ">> " + command, True, tx=True)

            expected_ack = command.partition("|")[0].strip().lower()

            if expected_ack in {"open", "close", "up", "down", "stop", "lcd", "lcd_clear", "lcd_auto", "lcd_status"}:

                sent_at = time.monotonic()

                self.pending_arduino_commands[expected_ack] = sent_at

                self.root.after(3000, lambda c=expected_ack, t=sent_at: self.check_arduino_ack_timeout(c, t))

                self.add_message("AI PARKING • Arduino", f"فرمان {command} ارسال شد؛ منتظر تأیید بردم.")

            else:

                self.add_message("AI PARKING • Arduino", f"فرمان {command} ارسال شد.")

            log.info("arduino command sent: %s", command)

        except Exception as exc:

            self.add_message("AI PARKING • Arduino", f"ارسال نشد: {exc}")



    def check_arduino_ack_timeout(self, command, sent_at):

        if self.pending_arduino_commands.get(command) != sent_at:

            return

        self.pending_arduino_commands.pop(command, None)

        self.add_message(

            "AI PARKING • Arduino",

            f"برای فرمان «{command}» تأیید سریال از برد نرسید. پورت انتخاب‌شده و بارگذاری firmware پروژه روی Mega را بررسی کن.",

        )



    def emergency_stop(self):

        if not self.arduino.connected:

            self.add_message("AI PARKING • Arduino", "Arduino وصل نیست.")

            return

        self.send_arduino("stop")



    # ───── ثبت برنامه/بازی ─────

    def register_app(self):

        path = filedialog.askopenfilename(title="برنامه یا بازی را انتخاب کن",

                                          filetypes=[("Programs", "*.exe *.lnk *.url"), ("All files", "*.*")])

        if not path:

            return

        name = simpledialog.askstring("نام برنامه", "یک نام ساده برای این برنامه/بازی بنویس:",

                                      initialvalue=Path(path).stem, parent=self.root)

        if not name:

            return

        try:

            self.registry.add(name, path)

            self.add_message("AI PARKING • سیستم", f"«{name}» ثبت شد. حالا بگو «{name} رو باز کن» یا «{name} رو بازی کن».")

        except Exception as exc:

            messagebox.showerror("ثبت برنامه", str(exc))



    def manage_apps(self):

        names = self.registry.names()

        if not names:

            messagebox.showinfo("برنامه‌ها", "هنوز برنامه‌ای ثبت نشده.")

            return

        listing = "\n".join(f"• {n} → {self.registry.apps[n]}" for n in names)

        victim = simpledialog.askstring("برنامه‌های ثبت‌شده", listing + "\n\nبرای حذف، نام را بنویس (خالی = بستن):",

                                        parent=self.root)

        if victim and victim.strip() in self.registry.apps:

            self.registry.remove(victim.strip())



    # ───── بازی کردن ─────

    def start_play_flow(self, name, goal):

        if sys.platform != "win32":

            self.add_message("AI PARKING • بازی", "کنترل بازی فقط روی ویندوز پشتیبانی می‌شود.")

            return

        if self.play_launch_job or (self.play_thread and self.play_thread.is_alive()):

            self.add_message("AI PARKING • بازی", "یک جلسه بازی در حال اجرا یا شروع است؛ اول «توقف بازی» را بزن.")

            return

        missing = [m for m in ("pyautogui", "PIL") if importlib.util.find_spec(m) is None]

        if missing:

            self.add_message("AI PARKING • بازی", "برای بازی کردن این‌ها لازم است:  pip install pyautogui pillow")

            return

        vm = self.cfg.vision_model

        if self.ollama_models and not any(m == vm or m.split(":")[0] == vm for m in self.ollama_models):

            self.add_message("AI PARKING • بازی", f"مدل بینایی «{vm}» نصب نیست.\nنصب:  ollama pull {vm}")

            return

        wait = self.cfg.play_launch_wait

        ok = messagebox.askyesno(

            "تأیید بازی کردن توسط AI",

            f"برنامه «{name}» اجرا می‌شود:\n{self.registry.apps.get(name, '')}\n\n"

            f"{wait} ثانیه بعد، AI فقط روی «همان پنجره‌ای که در آن لحظه فعال است» کنترل را می‌گیرد: "

            "تنها کلیدهای مجاز (جهت‌ها، حروف، اعداد، Space، Enter، Esc) و کلیک داخل همان پنجره.\n"

            f"حداکثر {self.cfg.play_max_steps} مرحله؛ اگر پنجره عوض شود متوقف می‌شود.\n"

            "توقف فوری: دکمه «⏹ بازی»، یا ماوس را به گوشه بالا-چپ صفحه ببر.\n\n"

            "فقط بازی‌های آفلاین/تک‌نفره؛ در بازی‌های آنلاین ربات ممکن است باعث بن شدن شود.\n\nشروع شود؟")

        if not ok:

            self.add_message("AI PARKING • بازی", "لغو شد.")

            return

        try:

            self.tools.run({"action": "launch_app", "name": name})

        except Exception as exc:

            self.add_message("AI PARKING • بازی", f"اجرای برنامه ناموفق بود: {exc}")

            return

        self.add_message("AI PARKING • بازی",

                         f"«{name}» اجرا شد. پنجره بازی را فعال کن (روی آن کلیک کن)؛ {wait} ثانیه بعد کنترل شروع می‌شود.")

        self.play_launch_job = self.root.after(wait * 1000, lambda: self._begin_play(goal))



    def _begin_play(self, goal):

        self.play_launch_job = None

        try:

            io = WindowsIO()

            hwnd = io.foreground()

            title, rect = io.title(hwnd), io.rect(hwnd)

        except Exception as exc:

            self.add_message("AI PARKING • بازی", f"دسترسی به پنجره ممکن نشد: {exc}")

            return

        if not hwnd or title == self.root.title() or rect[2] - rect[0] < 200 or rect[3] - rect[1] < 150:

            self.add_message("AI PARKING • بازی", "پنجره بازی فعال نبود (یا پنجره خود برنامه فعال بود)؛ جلسه شروع نشد.")

            return

        self.play_stop.clear()

        self.set_status("PLAYING...")

        self.add_message("AI PARKING • بازی", f"کنترل شروع شد روی پنجره «{title}».\n"

                                              "توقف: دکمه «⏹ بازی» یا ماوس به گوشه بالا-چپ.")

        agent = PlayAgent(goal, io, lambda png, g, hist: ask_vision(self.client.base, self.cfg.vision_model, png, g, hist),

                          hwnd, rect, max_steps=self.cfg.play_max_steps, step_delay=self.cfg.play_step_delay,

                          log=lambda text: self.events.put(("play_log", text)), stop_event=self.play_stop)



        def worker():

            try:

                reason = agent.run()

            except Exception as exc:

                reason = "failsafe" if "FailSafe" in type(exc).__name__ else f"error: {exc}"

            self.events.put(("play_done", reason))



        self.play_thread = threading.Thread(target=worker, daemon=True)

        self.play_thread.start()



    def stop_play(self):

        pending = bool(self.play_launch_job)

        if self.play_launch_job:

            try:

                self.root.after_cancel(self.play_launch_job)

            except tk.TclError:

                pass

            self.play_launch_job = None

        active = pending or bool(self.play_thread and self.play_thread.is_alive())

        if active:

            self.play_stop.set()

            self.add_message("AI PARKING • بازی", "درخواست توقف بازی ارسال شد.")

        return active



    def render_play_done(self, reason):

        texts = {"done": "بازی تمام شد (هدف انجام شد یا مدل ادامه نداد).",

                 "stopped": "با دستور تو متوقف شد.",

                 "focus_lost": "پنجره بازی از حالت فعال خارج شد؛ جلسه پایان یافت.",

                 "invalid_output": "مدل چند بار خروجی نامعتبر داد؛ مدل بینایی را بررسی کن.",

                 "max_steps": "به سقف تعداد مرحله رسید.",

                 "failsafe": "با حرکت ماوس به گوشه صفحه متوقف شد."}

        self.add_message("AI PARKING • بازی", texts.get(reason, f"پایان: {reason}"))

        self.set_status("READY")



    # ───── Skydive محلی: دیدن صفحه و پیشنهاد اقدام با تأیید کاربر ─────

    def start_skydive(self, task=None):

        if sys.platform != "win32":
            self.add_message("AI PARKING • Skydive", "کنترل صفحه فقط روی ویندوز پشتیبانی می‌شود.")
            return

        if self.busy or self.skydive_active or (self.skydive_thread and self.skydive_thread.is_alive()):
            self.add_message("AI PARKING • Skydive", "ابتدا کار فعلی را تمام یا متوقف کن.")
            return

        task = strip_bidi_controls(task or self.input.get("1.0", "end")).strip()
        if not task:
            task = simpledialog.askstring("Skydive", "بگو روی صفحه چه کاری انجام بدهم:", parent=self.root)
            task = strip_bidi_controls(task or "").strip()
        if not task:
            return

        app_to_launch = None
        intent = detect_app_intent(task, self.registry)
        if intent and intent[0] == "launch":
            app_to_launch = intent[1]
            if not app_to_launch:
                candidates = self.registry.search_installed(task, limit=5)
                if candidates:
                    names = "\n".join(f"• {item['name']}" for item in candidates)
                    message = "چند برنامهٔ نزدیک پیدا کردم؛ اسم دقیق برنامه را بگو:\n" + names
                else:
                    message = "برنامه‌ای با این درخواست پیدا نکردم. اسم دقیق‌تری بگو یا از دکمهٔ «ثبت» اضافه‌اش کن."
                self.add_message("AI PARKING • برنامه", message)
                return

        ollama_host = urllib.parse.urlsplit(str(self.cfg.ollama_url)).hostname
        if ollama_host not in {"localhost", "127.0.0.1", "::1"}:
            self.add_message("AI PARKING • Skydive", "برای خصوصی‌ماندن تصویر صفحه، Skydive فقط با Ollama روی همین کامپیوتر کار می‌کند.")
            return

        missing = [name for name in ("pyautogui", "PIL") if importlib.util.find_spec(name) is None]
        if missing:
            self.add_message("AI PARKING • Skydive", "برای این قابلیت لازم است:  pip install pyautogui pillow")
            return

        model = self.cfg.vision_model
        if self.ollama_models and not any(name == model or name.split(":")[0] == model
                                          for name in self.ollama_models):
            self.add_message("AI PARKING • Skydive", f"مدل بینایی «{model}» نصب نیست؛ در Ollama اجرا کن: ollama pull {model}")
            return

        launch_note = ""
        if app_to_launch:
            launch_note = f"ابتدا برنامهٔ «{app_to_launch}» را از برنامه‌های نصب‌شده پیدا و باز می‌کند.\n\n"
        if self.pet_overlay:
            self.pet_overlay.set_topmost(False)
        try:
            accepted = messagebox.askyesno(
                "شروع Skydive محلی",
                "این حالت از صفحه عکس می‌گیرد و برای تحلیل به مدل بینایی محلی می‌فرستد. "
                "هر کلیک، فشردن کلید یا متن پیش از اجرا جداگانه برای تأیید به تو نشان داده می‌شود.\n\n"
                + launch_note
                + "بعد از تأیید، با Alt+Tab پنجرهٔ هدف را فعال کن؛ ۱۰ ثانیه فرصت داری. "
                "رمز، کد ورود، پرداخت یا ارسال/انتشار پیام را به این حالت نسپار.\n\nشروع شود؟",
                parent=self.root)
        finally:
            if self.pet_overlay:
                self.pet_overlay.set_topmost(True)
        if not accepted:
            if self.pet_overlay:
                self.pet_overlay.set_status("آماده", ready=True)
            return

        if app_to_launch:
            try:
                self.tools.run({"action": "launch_app", "name": app_to_launch})
                self.add_message("AI PARKING • برنامه", f"«{app_to_launch}» باز شد؛ Skydive پس از شمارش روی پنجرهٔ فعال کار می‌کند.")
            except Exception as exc:
                self.add_message("AI PARKING • برنامه", f"بازکردن «{app_to_launch}» ناموفق بود: {exc}")
                if self.pet_overlay:
                    self.pet_overlay.set_status("آماده", ready=True)
                return

        self.input.delete("1.0", "end")
        self.stop_speech()
        self.skydive_stop.clear()
        self.skydive_active = True
        self.busy = True
        self.skydive_target_wait_deadline = time.monotonic() + 150
        self.skydive_wait_notice = False
        self.stop_btn.configure(text="⏹ توقف Skydive")
        self.send.pack(fill="both", expand=True)
        self.stop_btn.pack(fill="x", pady=(4, 0))
        self.add_message("YOU", f"🪂 Skydive: {task}")
        self.add_message("AI PARKING • Skydive", "۱۰ ثانیه فرصت داری با Alt+Tab پنجرهٔ هدف را فعال کنی؛ توقف با دکمهٔ ⏹ توقف یا Esc.")
        self.set_status("STARTING SKYDIVE...")
        if self.pet_overlay:
            self.pet_overlay.set_status("در حال کار")
        self.skydive_start_job = self.root.after(10000, lambda t=task: self._begin_skydive(t))

    def _begin_skydive(self, task):

        self.skydive_start_job = None
        if self.skydive_stop.is_set():
            self.render_skydive_done("stopped")
            return
        try:
            io = WindowsIO()
            hwnd = io.foreground()
            title = io.title(hwnd) if hwnd else ""
            rect = io.rect(hwnd) if hwnd else io.screen_rect()
        except Exception as exc:
            self.events.put(("skydive_done", f"error: {exc}"))
            return
        pet_title = self.pet_overlay.window.title() if self.pet_overlay else ""
        own_windows = {io.root_window(self.root.winfo_id())}
        if self.pet_overlay:
            own_windows.add(io.root_window(self.pet_overlay.window.winfo_id()))
        if hwnd in own_windows and time.monotonic() < (self.skydive_target_wait_deadline or 0):
            if not self.skydive_wait_notice:
                self.add_message("AI PARKING • Skydive",
                                 "منتظر انتخاب پنجرهٔ هدفم. با Alt+Tab به برنامهٔ موردنظر برو؛ اگر سؤال بپرسی، مکث می‌کنم و بعداً ادامه می‌دهم.")
                self.skydive_wait_notice = True
            self.skydive_start_job = self.root.after(500, lambda t=task: self._begin_skydive(t))
            return
        if (not hwnd or hwnd in own_windows or title == self.root.title() or title == pet_title
                or rect[2] - rect[0] < 300 or rect[3] - rect[1] < 200):
            self.events.put(("skydive_done", "target_missing"))
            return

        self.skydive_io = io
        self.set_status("SKYDIVE ACTIVE...")
        self.add_message("AI PARKING • Skydive",
                         f"پنجرهٔ هدف: «{title or 'بدون عنوان'}». هر اقدام تأیید می‌خواهد. می‌توانی همین حالا سؤال بپرسی؛ با فعال‌کردن پنجرهٔ Parking AI، Skydive مکث می‌کند و با Alt+Tab به هدف برمی‌گردد.")
        allowed_focus = {io.root_window(self.root.winfo_id())}
        if self.pet_overlay:
            allowed_focus.add(io.root_window(self.pet_overlay.window.winfo_id()))
        agent = SkydiveAgent(
            task, io,
            lambda png, goal, history: ask_skydive(self.client.base, self.cfg.vision_model, png, goal, history),
            self._request_skydive_confirmation, hwnd, rect,
            log=lambda text: self.events.put(("skydive_log", text)),
            stop_event=self.skydive_stop, allowed_focus_hwnds=allowed_focus)

        def worker():
            try:
                reason = agent.run()
            except Exception as exc:
                reason = "failsafe" if "FailSafe" in type(exc).__name__ else f"error: {exc}"
            self.events.put(("skydive_done", reason))

        self.skydive_thread = threading.Thread(target=worker, daemon=True, name="LocalSkydive")
        self.skydive_thread.start()


    def _request_skydive_confirmation(self, action, hwnd):

        request = {"action": action, "hwnd": hwnd, "event": threading.Event(), "approved": False}
        self.events.put(("skydive_confirm", request))
        while not request["event"].wait(0.1):
            if self.skydive_stop.is_set():
                return False
        return request["approved"]


    def confirm_skydive_action(self, request):

        action, hwnd = request["action"], request["hwnd"]
        try:
            if self.skydive_stop.is_set() or not self.skydive_io or self.skydive_io.foreground() != hwnd:
                return
            if action["action"] == "click":
                details = f"کلیک {action['button']} در مختصات {action['x']}، {action['y']}"
            elif action["action"] == "press":
                details = f"فشردن کلید {action['key']}"
            else:
                details = f"تایپ این متن:\n\n{action['text']}"
            reason = action.get("reason", "")
            prompt = f"Skydive این اقدام را پیشنهاد کرده:\n\n{details}"
            if reason:
                prompt += f"\n\nدلیل مدل: {reason}"
            prompt += "\n\nفقط اگر پنجره و اقدام درست است، تأیید کن."
            if self.pet_overlay:
                self.pet_overlay.set_topmost(False)
            try:
                approved = messagebox.askyesno("تأیید اقدام Skydive", prompt, parent=self.root)
            finally:
                if self.pet_overlay:
                    self.pet_overlay.set_topmost(True)
            if approved and not self.skydive_stop.is_set():
                if self.skydive_io.activate(hwnd):
                    request["approved"] = True
                else:
                    self.add_message("AI PARKING • Skydive", "پنجرهٔ هدف دوباره فعال نشد؛ اقدامی اجرا نشد و حالت متوقف شد.")
                    self.skydive_stop.set()
        except Exception as exc:
            self.add_message("AI PARKING • Skydive", f"تأیید اقدام ناموفق بود: {exc}")
        finally:
            if self.pet_overlay:
                self.pet_overlay.set_topmost(True)
            request["event"].set()


    def render_skydive_done(self, reason):

        texts = {"done": "Skydive کار را تمام کرد.",
                 "guided": "مدل راهنمایی متنی داد و اقدامی انجام نداد.",
                 "declined": "اقدام رد شد؛ Skydive متوقف شد.",
                 "stopped": "Skydive متوقف شد.",
                 "focus_changed": "پنجرهٔ فعال تغییر کرد؛ برای جلوگیری از اقدام روی پنجرهٔ اشتباه متوقف شد.",
                 "target_missing": "پنجرهٔ هدف فعال نشد؛ احتمالاً برنامه هنوز در جلو بوده. پس از تأیید، با Alt+Tab پنجرهٔ دیگری را انتخاب کن و ۱۰ ثانیه فرصت بده.",
                 "invalid_output": "مدل چند بار اقدام نامعتبر پیشنهاد داد؛ Skydive متوقف شد.",
                 "max_steps": "Skydive به سقف ۴۰ مرحله رسید.",
                 "failsafe": "توقف اضطراری ماوس فعال شد."}
        self.skydive_active = False
        self.skydive_start_job = None
        self.skydive_thread = None
        self.skydive_io = None
        self.skydive_target_wait_deadline = None
        self.skydive_wait_notice = False
        self.busy = self.skydive_chat_busy
        if not self.skydive_chat_busy:
            self.stop_btn.pack_forget()
            self.stop_btn.configure(text="⏹ توقف")
        else:
            self.stop_btn.configure(text="⏹ توقف پاسخ")
        if not self.send.winfo_manager():
            self.send.pack(fill="both", expand=True)
        if reason.startswith("error:"):
            message = f"خطای Skydive: {reason.partition(':')[2].strip()}"
        else:
            message = texts.get(reason, f"Skydive پایان یافت: {reason}")
        self.add_message("AI PARKING • Skydive", message)
        self.set_status("WAITING FOR CHAT..." if self.skydive_chat_busy else "READY")
        if self.pet_overlay:
            self.pet_overlay.set_status("آماده", ready=True)



    def translate_ai_arduino(self):

        request_text = self.ai_arduino_input.get().strip()

        if not request_text:

            return

        if not self.arduino.connected:

            messagebox.showwarning("AI Arduino", "ابتدا از نوار کناری به Arduino وصل شو.")

            return

        self.ai_arduino_candidate = None

        self.ai_arduino_send_btn.configure(state="disabled")

        self.ai_arduino_result.configure(state="normal")

        self.ai_arduino_result.delete("1.0", "end")

        self.ai_arduino_result.insert("end", "در حال بررسی فرمان و مستندات پروتکل…\n")

        self.ai_arduino_result.configure(state="disabled")



        def worker():

            try:

                quick = detect_arduino_command(request_text)

                if quick:

                    self.events.put(("ai_arduino_result", ({"supported": True, "command": quick,

                                                            "explanation": "تشخیص مستقیم بدون مدل."}, request_text)))

                    return

                # Protocol grounded in the user's current Arduino sketch.

                protocol = """

CURRENT FIRMWARE SERIAL PROTOCOL (one command per line):

up/down move the motor; open/close move the gate servo; stop stops motor outputs.

test_all runs a physical component test and moves servo and motor.

lcd_clear clears the display; lcd_auto restores live sensor display; lcd_status shows free count and distance readings.

lcd|LINE1|LINE2 writes printable ASCII to the 16x2 LCD; each line is at most 16 characters and cannot contain pipe/newline.

The stock LCD font cannot display Persian; transliterate Persian into Latin ASCII.

No arbitrary pin control or undocumented operations exist.

"""

                prompt = (

                    "Translate a request to ONE exact command supported by the firmware. Use only this protocol. "

                    "Transliterate Persian LCD text to Latin ASCII and keep both lines within 16 characters. "

                    "For ambiguous or unsupported requests return supported=false and an empty command. "

                    "Return ONLY JSON with supported (boolean), command (string), explanation (string).\n"

                    + protocol + "\nUSER REQUEST:\n" + request_text

                )

                response = requests.post(self.client.base + "/api/chat", json={

                    "model": self.cfg.model, "stream": False,

                    "messages": [{"role": "user", "content": prompt}],

                    "options": {"temperature": 0, "num_predict": 300}}, timeout=(10, 120))

                response.raise_for_status()

                content = response.json().get("message", {}).get("content", "")

                match = re.search(r"\{.*\}", content, re.S)

                if not match:

                    raise ValueError("مدل پاسخ JSON معتبر برنگرداند.")

                result = json.loads(match.group(0))

                command = str(result.get("command", "")).strip()

                # Strict allowlist: model output is never sent to hardware unchecked.

                try:

                    command = validate_arduino_chat_command(command)

                except ValueError:

                    command = ""

                if not result.get("supported") or not command:

                    result["supported"] = False

                    result["command"] = ""

                    result.setdefault("explanation", "این درخواست در Firmware فعلی پشتیبانی نمی‌شود.")

                else:

                    result["command"] = command

                self.events.put(("ai_arduino_result", (result, request_text)))

            except Exception as exc:

                self.events.put(("ai_arduino_result", ({"supported": False, "command": "",

                    "explanation": f"خطا در تفسیر فرمان: {exc}"}, request_text)))

        threading.Thread(target=worker, daemon=True).start()



    def render_ai_arduino_result(self, result, request_text):

        self.ai_arduino_candidate = result.get("command") if result.get("supported") else None

        self.ai_arduino_result.configure(state="normal")

        self.ai_arduino_result.delete("1.0", "end")

        self.ai_arduino_result.insert("end", f"درخواست: {request_text}\n\nنتیجه: {result.get('explanation', '')}\n")

        if self.ai_arduino_candidate:

            self.ai_arduino_result.insert("end", f"\nفرمان سریال پیشنهادی (هنوز ارسال نشده):\n{self.ai_arduino_candidate}\n")

        else:

            self.ai_arduino_result.insert("end", "\nفرمان قابل‌اعتماد پیدا نشد؛ هیچ داده‌ای به برد ارسال نشده است.\n")

        self.ai_arduino_result.configure(state="disabled")

        self.ai_arduino_send_btn.configure(state="normal" if self.ai_arduino_candidate else "disabled")



    def execute_ai_arduino(self):

        command = self.ai_arduino_candidate

        if not command:

            return

        if not self.arduino.connected:

            messagebox.showwarning("AI Arduino", "Arduino دیگر متصل نیست.")

            return

        if not messagebox.askyesno("تأیید فرمان", f"این فرمان به‌صورت سریال ارسال شود؟\n\n{command}"):

            return

        try:

            self.arduino.send_line(command)

            self.append_serial(time.time(), ">> " + command, True, tx=True)

            self.ai_arduino_candidate = None

            self.ai_arduino_send_btn.configure(state="disabled")

            self.ai_arduino_result.configure(state="normal")

            self.ai_arduino_result.insert("end", "\nفرمان ارسال شد؛ اجرای واقعی آن به پشتیبانی firmware برد بستگی دارد.\n")

            self.ai_arduino_result.configure(state="disabled")

        except Exception as exc:

            messagebox.showerror("AI Arduino", str(exc))



    # ───── صف رویدادها (thread → UI) ─────

    def process_events(self):

        try:

            while True:

                kind, payload = self.events.get_nowait()

                if kind == "arduino":

                    self.render_arduino(payload)

                elif kind == "serial":

                    self.append_serial(*payload)

                    self.handle_component_serial_line(payload[1])

                elif kind == "token":

                    self.append_stream(payload)

                elif kind == "thinking":

                    self.set_status("THINKING...")

                elif kind == "done":

                    self.finish_response(payload)

                elif kind == "kb":

                    self.kb_label.config(text=f"{payload} chunks")

                    if not self.busy:

                        self.set_status("READY")

                elif kind == "ollama":

                    self.render_ollama(*payload)

                elif kind == "ai_arduino_result":

                    self.render_ai_arduino_result(*payload)

                elif kind == "chat_arduino_result":

                    self.render_chat_arduino(*payload)

                elif kind == "system_action_plan":

                    self.render_system_action_plan(*payload)

                elif kind == "system_result":

                    self.render_system_result(*payload)

                elif kind == "play_log":

                    self._insert(f"  {payload}\n", "dim")

                elif kind == "play_done":

                    self.render_play_done(payload)

                elif kind == "skydive_log":

                    self.add_message("AI PARKING • Skydive", payload)

                elif kind == "skydive_confirm":

                    self.confirm_skydive_action(payload)

                elif kind == "skydive_done":

                    self.render_skydive_done(payload)

                elif kind == "skydive_chat_done":

                    self.finish_skydive_chat(payload)

                elif kind == "image_generated":
                    self.render_generated_image(payload)
                elif kind == "image_generation_error":
                    self.add_message("AI PARKING", payload)
                elif kind == "image_generation_done":
                    self.finish_image_generation()

                elif kind == "conn_error":

                    self.on_conn_error(*payload)

                elif kind == "voice_listening":

                    self.on_voice_listening()

                elif kind == "voice_result":

                    self.render_voice_result(*payload)

                elif kind == "tts_error":

                    if str(payload).startswith("PARKING_ALERT:"):

                        reason = str(payload).partition(":")[2]

                        message = "صدای هشدار پرشدن پخش نشد؛ بوق هشدار جایگزین شد. " + reason

                    elif "InvalidProtobuf" in payload or "Protobuf parsing failed" in payload:

                        message = "فایل مدل صدای فارسی ناقص است؛ متن پاسخ نمایش داده شد، اما پخش صدا ممکن نیست."

                    else:

                        message = f"پخش پاسخ صوتی انجام نشد: {payload}"

                    self.add_message("AI PARKING • صدا", message)

        except queue.Empty:

            pass

        self.root.after(40, self.process_events)



    def set_status(self, text):

        self.status.config(text="● " + text)



    # ───── چت ─────

    def _insert(self, text, *tags):

        self.chat.configure(state="normal")

        self.chat.insert("end", text, tags)

        self.chat.see("end")

        self.chat.configure(state="disabled")



    def add_message(self, who, text):

        self._insert("\n")

        speaker_tag = "speaker_user" if str(who).strip().upper() == "YOU" else "speaker"

        self._insert(who + "\n", speaker_tag)

        self._insert(clean_bidi_display(text) + "\n", *(("rtl",) if is_rtl(text) else ()))



    def start_stream(self):

        self._insert("\nJEV\n", "speaker")

        self.current_ai_text = ""

        self._stream_rtl = None

        self.chat.mark_set("stream_start", "end-1c")

        self.chat.mark_gravity("stream_start", "left")



    def _fix_stream_bidi(self):

        if not self.current_ai_text:

            return

        self.chat.configure(state="normal")

        self.chat.delete("stream_start", "end-1c")

        self.chat.insert("end", clean_bidi_display(self.current_ai_text),

                         *(("rtl",) if is_rtl(self.current_ai_text) else ()))

        self.chat.configure(state="disabled")



    def append_stream(self, token):

        token = strip_bidi_controls(token)

        if not token:

            return

        self.current_ai_text += token

        if self._stream_rtl is None and token.strip():

            self._stream_rtl = is_rtl(self.current_ai_text)

        self._insert(token, *(("rtl",) if self._stream_rtl else ()))



    def update_input_direction(self, _event=None):

        """Right-align Persian lines without inserting direction marks into user text."""

        widget = self.input

        try:

            cursor_line = int(widget.index("insert").split(".")[0])

            last_line = int(widget.index("end-1c").split(".")[0])

        except (tk.TclError, ValueError):

            return None



        restore_column = None

        widget.tag_remove("compose_rtl", "1.0", "end")

        for row in range(1, last_line + 1):

            start_index, end_index = f"{row}.0", f"{row}.end"

            current = widget.get(start_index, end_index)

            clean = strip_bidi_controls(current)

            if clean != current:

                if row == cursor_line:

                    restore_column = len(strip_bidi_controls(widget.get(start_index, "insert")))

                widget.delete(start_index, end_index)

                if clean:

                    widget.insert(start_index, clean)

            if is_rtl(clean):

                widget.tag_add("compose_rtl", start_index, end_index)



        if restore_column is not None:

            line_length = len(widget.get(f"{cursor_line}.0", f"{cursor_line}.end"))

            widget.mark_set("insert", f"{cursor_line}.{min(restore_column, line_length)}")

        return None



    def enter_send(self, _event):

        self.send_message()

        return "break"



    def attach_image(self):
        if self.busy or self.voice_busy:
            self.add_message("AI PARKING", "ابتدا پاسخ فعلی تمام شود یا متوقفش کن.")
            return
        selected = filedialog.askopenfilename(
            title="انتخاب عکس برای تحلیل",
            filetypes=(("تصویر", "*.png *.jpg *.jpeg *.bmp *.webp"), ("همهٔ فایل‌ها", "*.*")))
        if selected:
            self.image_attachment_path = selected
            self.image_attachment_label.config(text=f"پیوست آماده: {Path(selected).name}")



    def start_image_analysis(self, question, image_path):
        try:
            image_data = encode_chat_image(image_path)
        except Exception as exc:
            self.add_message("AI PARKING", f"عکس آمادهٔ ارسال نشد: {exc}")
            return

        self.busy = True
        self.send.pack_forget()
        self.stop_btn.pack(fill="both", expand=True)
        self.start_stream()
        self.set_status("ANALYZING IMAGE...")
        started = time.perf_counter()
        history = list(self.history)
        cfg = self.cfg
        state = self.arduino.snapshot()

        def worker():
            error, reason = None, "stop"
            filt = ThinkFilter()

            def on_token(token):
                visible = filt.feed(token)
                if visible:
                    self.events.put(("token", visible))

            try:
                msgs = build_messages(cfg, question, [], state, history, self.developer_mode,
                                     self.store.recent_events(5))
                msgs[0]["content"] += (
                    "\n\nدرخواست کاربر همراه تصویر است. تصویر را واقعاً بررسی کن و پاسخ را مستقیم به فارسی بده. "
                    "اگر متن، قطعه، خطا یا کد در تصویر هست، فقط بخش‌های خوانا را نقل کن؛ موارد ناخوانا را مشخص کن."
                )
                msgs[-1]["images"] = [image_data]
                reason = self.client.stream(
                    msgs, on_token, lambda: self.events.put(("thinking", None)),
                    model_override=cfg.vision_model, think_override=False,
                    num_predict_override=min(int(cfg.num_predict), 900))
                tail = filt.flush()
                if tail:
                    self.events.put(("token", tail))
            except requests.exceptions.ConnectionError:
                error = "به Ollama وصل نشدم. مطمئن شو سرویس Ollama اجراست."
            except requests.exceptions.Timeout:
                error = "زمان تحلیل عکس تمام شد."
            except requests.exceptions.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    error = (f"مدل بینایی «{cfg.vision_model}» نصب نیست. برای نصب آن در ترمینال اجرا کن: "
                             f"ollama pull {cfg.vision_model}")
                else:
                    error = f"خطای Ollama هنگام تحلیل عکس: {exc}"
            except Exception as exc:
                log.exception("تحلیل تصویر ناموفق بود")
                error = f"تحلیل تصویر انجام نشد: {exc}"
            self.events.put(("done", {"question": question, "error": error,
                                      "truncated": reason == "length",
                                      "cancelled": reason == "cancelled",
                                      "elapsed": time.perf_counter() - started}))

        threading.Thread(target=worker, daemon=True, name="ImageAnalysis").start()



    def start_image_generation(self, prompt=None):

        if self.busy or self.voice_busy:

            return

        if prompt is None:

            prompt = strip_bidi_controls(self.input.get("1.0", "end")).strip()

            self.input.delete("1.0", "end")

        else:

            prompt = strip_bidi_controls(str(prompt or "")).strip()

        if len(prompt) < 3:

            self.add_message("AI PARKING", "اول توضیح بده چه تصویری بسازم.")

            self.input.focus_set()

            return

        self.add_message("YOU", f"🎨 ساخت تصویر: {prompt}")

        self.busy = True

        self.image_generation_active = True

        self.image_generation_cancel.clear()

        self.send.pack_forget()

        self.stop_btn.pack(fill="both", expand=True)

        self.set_status("GENERATING IMAGE...")

        cfg = self.cfg



        def worker():

            error = None

            try:

                image_prompt = prompt

                if re.search(r"[\u0600-\u06ff]", prompt):

                    translated = []

                    translation = [

                        {"role": "system", "content": (

                            "Translate the user's image description into one concise, faithful English text-to-image prompt. "

                            "Keep the requested subject and details. Return only the prompt, with no explanation."

                        )},

                        {"role": "user", "content": prompt},

                    ]

                    try:

                        reason = self.client.stream(

                            translation, translated.append, model_override=cfg.model,

                            think_override=False, num_predict_override=180,

                        )

                        if self.image_generation_cancel.is_set() or reason == "cancelled":

                            raise RuntimeError("ساخت تصویر با درخواست شما متوقف شد.")

                        candidate = strip_bidi_controls("".join(translated)).strip()

                        if candidate:

                            image_prompt = candidate

                    except RuntimeError:

                        raise

                    except Exception:

                        log.exception("ترجمهٔ توضیح تصویر ناموفق بود؛ متن اصلی ارسال می‌شود")



                if self.image_generation_cancel.is_set():

                    raise RuntimeError("ساخت تصویر با درخواست شما متوقف شد.")

                base_url = str(getattr(cfg, "image_generator_url", "http://127.0.0.1:7860")).strip().rstrip("/")

                if not base_url:

                    raise ValueError("آدرس مولد تصویر در تنظیمات خالی است.")

                response = requests.post(

                    base_url + "/sdapi/v1/txt2img",

                    json={

                        "prompt": image_prompt,

                        "negative_prompt": "low quality, blurry, malformed, distorted, watermark",

                        "steps": 22,

                        "width": 512,

                        "height": 512,

                        "cfg_scale": 7,

                        "batch_size": 1,

                    },

                    timeout=(8, 600),

                )

                response.raise_for_status()

                payload = response.json()

                images = payload.get("images") if isinstance(payload, dict) else None

                if not images or not isinstance(images[0], str):

                    raise ValueError("مولد تصویر پاسخ PNG معتبری برنگرداند.")

                encoded = images[0].partition(",")[2] if images[0].startswith("data:") else images[0]

                image_bytes = base64.b64decode(encoded, validate=True)

                if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):

                    raise ValueError("پاسخ مولد تصویر PNG معتبر نیست.")

                if self.image_generation_cancel.is_set():

                    raise RuntimeError("ساخت تصویر با درخواست شما متوقف شد.")

                output_dir = APP_DIR / "generated_images"

                output_dir.mkdir(parents=True, exist_ok=True)

                filename = "image_" + dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".png"

                output_path = output_dir / filename

                output_path.write_bytes(image_bytes)

                self.events.put(("image_generated", {"path": str(output_path), "prompt": prompt}))

            except requests.exceptions.ConnectionError:

                error = (

                    f"سرویس تولید تصویر در {getattr(cfg, 'image_generator_url', 'http://127.0.0.1:7860')} در دسترس نیست. "

                    "Stable Diffusion WebUI را با گزینهٔ --api اجرا کن و مطمئن شو یک مدل تصویر در آن نصب شده است."

                )

            except requests.exceptions.Timeout:

                error = "زمان تولید تصویر تمام شد؛ اگر مدل هنوز در حال کار است دوباره تلاش کن."

            except requests.exceptions.HTTPError as exc:

                status = exc.response.status_code if exc.response is not None else "نامشخص"

                if status == 404:

                    error = "رابط API تصویر پیدا نشد؛ Stable Diffusion WebUI را با گزینهٔ --api اجرا کن."

                else:

                    detail = (exc.response.text or "").strip()[:300] if exc.response is not None else str(exc)

                    error = f"مولد تصویر خطای HTTP {status} داد: {detail}"

            except RuntimeError as exc:

                error = str(exc)

            except Exception as exc:

                log.exception("ساخت تصویر واقعی ناموفق بود")

                error = f"تصویر ساخته نشد: {exc}"

            if error:

                self.events.put(("image_generation_error", error))

            self.events.put(("image_generation_done", None))



        threading.Thread(target=worker, daemon=True, name="ImageGeneration").start()



    def render_generated_image(self, result):

        path = Path(result["path"])

        answer = f"تصویر ساخته شد و ذخیره شد: {path}"

        self.add_message("JEV", answer)

        try:

            photo = tk.PhotoImage(file=str(path))

            self.chat_image_refs.append(photo)

            self.chat.configure(state="normal")

            image_index = self.chat.index("end-1c")

            self.chat.image_create(image_index, image=photo, align="top")

            self.chat.tag_add("rtl", image_index, self.chat.index("end-1c"))

            self.chat.insert("end-1c", "\n")

            self.chat.see("end")

            self.chat.configure(state="disabled")

        except Exception as exc:

            log.exception("نمایش تصویر ساخته‌شده در چت ناموفق بود")

            self.add_message("AI PARKING", f"تصویر ذخیره شد، اما نمایش داخل چت انجام نشد: {exc}")

        self.history += [{"role": "user", "content": f"ساخت تصویر: {result['prompt']}"},

                         {"role": "assistant", "content": answer}]

        self.save_history()



    def finish_image_generation(self):

        self.image_generation_active = False

        self.busy = False

        self.stop_btn.pack_forget()

        self.send.pack(fill="both", expand=True)

        self.set_status("READY")



    def handle_command(self, text):

        cmd = parse_command(text)

        if not cmd:

            return False

        name, _ = cmd

        if name == "dv":

            self.developer_mode = not self.developer_mode

            on = self.developer_mode

            self.dev.config(text="DEVELOPER MODE: ON" if on else "DEVELOPER MODE: OFF",

                            fg=self.c["green"] if on else self.c["muted"])

            self.add_message("AI PARKING", "Developer Mode فعال شد." if on else "Developer Mode غیرفعال شد.")

        elif name == "clear":

            self.history = []

            self.last_web_search_context = None

            self.save_history()

            self.add_message("AI PARKING", "حافظه گفتگو پاک شد.")

        elif name == "status":

            self.add_message("AI PARKING ⚡", status_text(self.arduino.snapshot()))

        elif name == "export":

            self.export_chat()

        elif name == "stop":

            was_busy = self.busy

            self.stop_generation()

            stopped_game = self.stop_play()

            if was_busy:

                self.add_message("AI PARKING", "درخواست توقف پاسخ فرستاده شد.")

            elif not stopped_game:

                self.add_message("AI PARKING", "پاسخ یا جلسه بازی فعالی برای توقف نیست.")

        elif name == "help":

            self.add_message("AI PARKING",

                             "/status  وضعیت لحظه‌ای پارکینگ\n/clear  پاک کردن حافظه گفتگو\n"

                             "/export  ذخیره گفتگو به صورت Markdown\n/dv  Developer Mode\n/stop  توقف پاسخ یا بازی\n"

                             "درخواست طبیعی در چت: جست‌وجوی وب، بازکردن/بازی‌کردن برنامه، فایل و پوشه، و فرمان‌های واقعی Arduino.\n"

                             "نمونه: «گیت پارکینگ را باز کن»، «روی LCD بنویس سلام»، «جای خالی را روی LCD نشان بده»، «همه قطعات را تست کن».\n"

                             "فرمان‌ها پیش از ارسال تأیید می‌خواهند؛ آزمون قطعات موتور و سروو را حرکت می‌دهد.\n"
                             "هنگام Skydive هم سؤال متنی بپرس؛ با بازکردن Parking AI مکث می‌کند و با Alt+Tab ادامه می‌دهد.")

        else:

            self.add_message("AI PARKING", f"دستور ناشناخته: /{name}  (برای راهنما /help)")

        return True



    def toggle_voice_output(self):

        self.voice_output_enabled = not self.voice_output_enabled

        self.cfg.voice_output = self.voice_output_enabled

        self.cfg.save()

        self.voice_output_btn.configure(

            text="🔊 پاسخ صوتی: روشن" if self.voice_output_enabled else "🔇 پاسخ صوتی: خاموش")

        if self.voice_output_enabled:

            self._speech_stop.clear()

        else:

            self.stop_speech()



    def speak_response(self, text):

        if not self.voice_output_enabled or not text or not is_rtl(text):

            return

        self._speech_stop.clear()

        self._speech_queue.put((1, text))

        if self._speech_thread is None or not self._speech_thread.is_alive():

            self._speech_thread = threading.Thread(target=self._speech_worker,

                                                   daemon=True, name="PersianSpeechOutput")

            self._speech_thread.start()



    def speak_parking_alert(self, text):

        """Queue a priority Persian safety alert, independent of the chat voice toggle."""

        if not self.cfg.sound_alerts or not text:

            return

        self._speech_stop.clear()

        # Put the alert ahead of queued chat replies; never discard an alert because

        # conversational voice output is muted.

        self._speech_queue.put((0, text))

        if self._speech_thread is None or not self._speech_thread.is_alive():

            self._speech_thread = threading.Thread(target=self._speech_worker,

                                                   daemon=True, name="PersianSpeechOutput")

            self._speech_thread.start()



    def _speech_worker(self):

        while True:

            priority, text = self._speech_queue.get()

            if text is None:

                return

            is_alert = priority == 0

            if self._speech_stop.is_set() or (not is_alert and not self.voice_output_enabled):

                continue

            if is_alert and not self.cfg.sound_alerts:

                continue

            try:

                self.speech_output.speak(text, self._speech_stop)

            except Exception as exc:

                if is_alert:

                    self.beep("full")

                if (not self._speech_stop.is_set()

                        and (is_alert or self.voice_output_enabled)

                        and not self._speech_error_reported):

                    self._speech_error_reported = True

                    prefix = "PARKING_ALERT:" if is_alert else ""

                    self.events.put(("tts_error", prefix + str(exc)))



    def stop_speech(self, permanent=False):

        self._speech_stop.set()

        self.speech_output.stop()

        while True:

            try:

                self._speech_queue.get_nowait()

            except queue.Empty:

                break

        if permanent:

            self._speech_queue.put((2, None))



    def start_voice_skydive(self):

        if self.voice_busy or (self.busy and not self.skydive_active) or self.skydive_chat_busy:
            self.add_message("AI PARKING • گفتار", "اول کار فعلی را تمام یا متوقف کن.")
            return

        self.voice_command_mode = True
        if self.pet_overlay:
            self.pet_overlay.set_status("آماده‌سازی")
        self.start_voice_input()
        if not self.voice_busy:
            self.voice_command_mode = False
            if self.pet_overlay:
                self.pet_overlay.set_status("آماده", ready=True)


    def start_voice_input(self):

        """Record and transcribe one short Persian utterance locally."""

        if self.voice_busy or (self.busy and not self.skydive_active) or self.skydive_chat_busy:
            return

        self.stop_speech()
        missing = voice_missing_components(VOICE_MODEL_DIR)
        if missing:
            self.voice_command_mode = False
            if self.pet_overlay:
                self.pet_overlay.set_status("مدل صوتی لازم است", ready=True)
            self.add_message(
                "AI PARKING • گفتار",
                "گفتار فارسی آماده نیست؛ بسته‌های vosk و sounddevice و مدل فارسی "
                "vosk-model-small-fa-0.42 لازم‌اند."
            )
            return

        self.voice_busy = True
        self.voice_btn.configure(text="⏳ آماده‌سازی…", state="disabled")
        self.input.configure(state="disabled")
        self.send.configure(state="disabled")
        self.set_status("VOICE PREPARING")
        if self.pet_overlay:
            self.pet_overlay.set_status("آماده‌سازی")
        self.add_message("AI PARKING • گفتار", "مدل گفتار در حال آماده شدن است؛ کمی صبر کنید.")

        def worker():
            try:
                transcript = record_and_transcribe(
                    VOICE_MODEL_DIR,
                    max_seconds=7,
                    input_device_name=getattr(self.cfg, "voice_input_device", "خودکار"),
                    on_listening=lambda: self.events.put(("voice_listening", None)),
                )
                self.events.put(("voice_result", (transcript, "")))
            except Exception as exc:
                self.events.put(("voice_result", ("", str(exc))))

        threading.Thread(target=worker, daemon=True, name="PersianVoiceInput").start()


    def on_voice_listening(self):

        if not self.voice_busy:
            return
        self.voice_btn.configure(text="🎙 صحبت کنید…")
        self.set_status("LISTENING • FA")
        if self.pet_overlay:
            self.pet_overlay.set_status("گوش می‌دهم")
        self.add_message("AI PARKING • گفتار",
                         "حالا صحبت کنید؛ تا ۷ ثانیه ضبط و فقط روی همین دستگاه پردازش می‌شود.")


    def render_voice_result(self, transcript, error):

        command_mode = self.voice_command_mode
        self.voice_command_mode = False
        self.voice_busy = False
        self.voice_btn.configure(text="🎙 گفتار فارسی", state="normal")
        self.input.configure(state="normal")
        self.send.configure(state="normal")

        if error:
            if error.startswith("NO_AUDIO|"):
                device = error.partition("|")[2]
                message = f"صدایی از میکروفون «{device}» نشنیدم. میکروفون را از نظر بی‌صدا بودن بررسی کن و دوباره نزدیک آن صحبت کن."
            else:
                message = f"میکروفون در دسترس نبود: {error}. ورودی را در تنظیمات بررسی کن."
            self.add_message("AI PARKING • گفتار", message)
            self.speak_response(message)
        elif not transcript.strip():
            message = "صدا رسید، اما کلمه‌ای تشخیص ندادم. نزدیک میکروفون یک جملهٔ کوتاه و شمرده بگو."
            self.add_message("AI PARKING • گفتار", message)
            self.speak_response(message)
        elif command_mode:
            if self.skydive_active:
                self.input.delete("1.0", "end")
                self.input.insert("1.0", transcript.strip())
                self.update_input_direction()
                if self.pet_overlay:
                    self.pet_overlay.set_status("در حال کار", ready=True)
                self.send_message()
                return
            self.add_message("YOU", f"🎙 فرمان: {transcript.strip()}")
            self.start_skydive(transcript.strip())
            if self.skydive_active:
                return
        else:
            existing = self.input.get("1.0", "end-1c")
            separator = " " if existing and not existing[-1].isspace() else ""
            self.input.insert("end-1c", separator + transcript.strip())
            self.update_input_direction()
            self.input.focus_set()
            self.add_message("AI PARKING • گفتار",
                             "متن به کادر چت اضافه شد؛ برای ارسال، دکمهٔ ارسال را بزنید.")

        if self.pet_overlay:
            self.pet_overlay.set_status("در حال کار" if self.skydive_active else "آماده", ready=True)
        self.set_status("SKYDIVE ACTIVE..." if self.skydive_active else "READY")

    def start_skydive_chat(self, question):

        if self.skydive_chat_busy:
            self.add_message("AI PARKING", "یک پاسخ معمولی هنوز در حال آماده‌شدن است؛ سؤال بعدی را کمی بعد بفرست.")
            return

        if is_simple_greeting(question):
            answer = "سلام! Skydive در پس‌زمینه ادامه می‌دهد. چه چیزی می‌خواهی بدانی؟"
            self.add_message("JEV", answer)
            self.speak_response(answer)
            return

        state = self.arduino.snapshot()
        if self.cfg.quick_answers or is_status_question(question):
            answer = quick_answer(question, state)
            if answer:
                self.add_message("AI PARKING ⚡", answer)
                self.speak_response(answer)
                return

        self.skydive_chat_busy = True
        self.busy = True
        self.skydive_chat_cancel = threading.Event()
        client = OllamaClient(self.cfg)
        self.skydive_chat_client = client
        if self.skydive_start_job and self.skydive_target_wait_deadline is not None:
            self.skydive_target_wait_deadline = max(self.skydive_target_wait_deadline,
                                                    time.monotonic() + 150)
        self.set_status("SKYDIVE + THINKING...")
        started = time.perf_counter()
        cfg = self.cfg
        history = list(self.history)
        developer_mode = self.developer_mode
        recent_events = self.store.recent_events(5)

        def worker():
            error, reason = None, "stop"
            visible_parts = []
            filt = ThinkFilter()

            def collect(token):
                visible = filt.feed(token)
                if visible:
                    visible_parts.append(visible)

            try:
                hits = self.kb.search(question, 3)
                messages = build_messages(cfg, question, hits, state, history, developer_mode,
                                          recent_events)
                reason = client.stream(messages, collect, cancel_event=self.skydive_chat_cancel)
                tail = filt.flush()
                if tail:
                    visible_parts.append(tail)
            except requests.exceptions.ConnectionError:
                error = "به Ollama وصل نشدم؛ مطمئن شو سرویس محلی اجراست."
            except requests.exceptions.Timeout:
                error = "زمان پاسخ Ollama تمام شد."
            except requests.exceptions.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    error = f"مدل «{cfg.model}» نصب نیست؛ در ترمینال اجرا کن: ollama pull {cfg.model}"
                else:
                    error = f"خطای Ollama: {exc}"
            except Exception as exc:
                log.exception("پاسخ موازی Skydive ناموفق بود")
                error = f"پاسخ آماده نشد: {exc}"

            self.events.put(("skydive_chat_done", {
                "question": question, "answer": "".join(visible_parts).strip(), "error": error,
                "truncated": reason == "length", "cancelled": reason == "cancelled",
                "elapsed": time.perf_counter() - started}))

        threading.Thread(target=worker, daemon=True, name="SkydiveChatReply").start()


    def finish_skydive_chat(self, info):

        self.skydive_chat_busy = False
        self.skydive_chat_client = None
        self.busy = self.skydive_active
        answer = info.get("answer", "")
        if info.get("error"):
            self.add_message("AI PARKING", info["error"])
        elif info.get("cancelled"):
            self.add_message("AI PARKING", "پاسخ هم‌زمان متوقف شد؛ Skydive ادامه دارد." if self.skydive_active
                             else "پاسخ متوقف شد.")
        elif answer:
            self.add_message("JEV", answer)
            self._insert(f"\n⏱ {info.get('elapsed', 0.0):.1f}s\n", "dim")
            if not info.get("truncated"):
                self.history += [{"role": "user", "content": info["question"]},
                                 {"role": "assistant", "content": answer}]
                self.save_history()
                self.speak_response(answer)
            else:
                self.add_message("AI PARKING", "پاسخ به سقف طول رسید و در حافظه ذخیره نشد.")
        else:
            self.add_message("AI PARKING", "مدل پاسخی برنگرداند؛ دوباره تلاش کن.")

        if self.skydive_active:
            self.stop_btn.configure(text="⏹ توقف Skydive")
            self.set_status("SKYDIVE ACTIVE...")
        else:
            self.stop_btn.pack_forget()
            self.stop_btn.configure(text="⏹ توقف")
            self.set_status("READY")
        if self.pet_overlay:
            self.pet_overlay.set_status("در حال کار" if self.skydive_active else "آماده", ready=True)


    def send_message(self):

        if self.voice_busy:

            return

        q = strip_bidi_controls(self.input.get("1.0", "end")).strip()
        image_path = self.image_attachment_path

        if not q and not image_path:

            return

        if self.skydive_active:

            command = parse_command(q)

            if command and command[0] == "stop":

                self.input.delete("1.0", "end")

                self.handle_command(q)

                return

            if self.skydive_chat_busy:

                self.add_message("AI PARKING", "یک پاسخ در حال آماده‌شدن است؛ بعد از آن سؤال بعدی را بفرست.")

                return

            if image_path:

                self.add_message("AI PARKING", "هنگام Skydive فعلاً فقط سؤال متنی بفرست تا کنترل پنجره قطع نشود.")

                return

            self.input.delete("1.0", "end")

            self.stop_speech()

            if q.startswith("/") and self.handle_command(q):

                return

            self.add_message("YOU", q)

            self.start_skydive_chat(q)

            return

        if self.busy:

            command = parse_command(q)

            if command and command[0] == "stop":

                self.input.delete("1.0", "end")

                self.handle_command(q)

            return

        self.input.delete("1.0", "end")

        self.stop_speech()
        if image_path:
            self.image_attachment_path = None
            self.image_attachment_label.config(text="عکسی پیوست نیست")
            if not q:
                q = "این تصویر را با جزئیات توصیف کن و متن خوانای آن را جداگانه بنویس."
            self.add_message("YOU", q + f"\n📎 تصویر پیوست: {Path(image_path).name}")
            self.start_image_analysis(q, image_path)
            return


        if q.startswith("/") and self.handle_command(q):

            return

        if is_image_generation_request(q):

            self.start_image_generation(q)

            return

        self.add_message("YOU", q)

        if is_simple_greeting(q):

            answer = "سلام! من Jev هستم؛ چطور می‌تونم کمکت کنم؟"

            self.add_message("JEV", answer)

            self.speak_response(answer)

            return

        # فرمان Arduino / برنامه / فایل / بازی: مسیریابی قطعی + تأیید (بدون حدس مدل برای تشخیص نیت)

        if self.route_agent_message(q):

            return

        if is_search_followup_request(q) and self.last_web_search_context:

            context = self.last_web_search_context

            answer = format_search_excerpts(context["query"], context["sources"],

                                            followup=True, include_links=True)

            self.add_message("AI PARKING • جست‌وجو", answer)

            self.speak_response(answer)

            self.history += [{"role": "user", "content": q},

                             {"role": "assistant", "content": answer}]

            self.save_history()

            return

        if len(q) <= 1:

            self.add_message("AI PARKING", "پیامت کامل نیست؛ لطفاً درخواست یا پرسشت را کامل بنویس.")

            return

        state = self.arduino.snapshot()

        # سؤال وضعیت همیشه از داده واقعی Arduino پاسخ داده می‌شود؛ حتی اگر

        # گزینه پاسخ‌های فوری در تنظیمات خاموش باشد.

        if self.cfg.quick_answers or is_status_question(q):

            ans = quick_answer(q, state)

            if ans:

                # پاسخ فوری وارد history نمی‌شود تا وضعیت قدیمی بعداً مدل را گمراه نکند

                self.add_message("AI PARKING ⚡", ans)

                self.speak_response(ans)

                return



        self.busy = True

        self.send.pack_forget()

        self.stop_btn.pack(fill="both", expand=True)

        self.start_stream()

        self.set_status("WAITING FOR MODEL...")

        started = time.perf_counter()

        history = list(self.history)

        cfg = self.cfg



        def worker():

            error, reason = None, "stop"

            filt = ThinkFilter()



            def on_token(t):

                out = filt.feed(t)

                if out:

                    self.events.put(("token", out))



            try:

                hits = self.kb.search(q, 3)

                msgs = build_messages(cfg, q, hits, state, history, self.developer_mode,

                                      self.store.recent_events(5))

                reason = self.client.stream(msgs, on_token, lambda: self.events.put(("thinking", None)))

                tail = filt.flush()

                if tail:

                    self.events.put(("token", tail))

            except requests.exceptions.ConnectionError:

                error = f"به Ollama وصل نشدم.\nمطمئن شو Ollama اجراست:  ollama serve"

            except requests.exceptions.Timeout:

                error = "زمان پاسخ Ollama تمام شد."

            except requests.exceptions.HTTPError as e:

                if e.response is not None and e.response.status_code == 404:

                    error = f"مدل «{cfg.model}» نصب نیست.\nنصب:  ollama pull {cfg.model}"

                else:

                    error = f"خطای Ollama: {e}"

            except Exception as e:

                log.exception("خطا در پاسخ مدل")

                error = f"خطا:\n{e}"

            self.events.put(("done", {"question": q, "error": error, "truncated": reason == "length",

                                      "cancelled": reason == "cancelled",

                                      "elapsed": time.perf_counter() - started}))



        threading.Thread(target=worker, daemon=True).start()



    def _looks_like_arduino_command(self, text):

        if not self.arduino.connected:

            return False

        t = text.casefold()

        terms = ("باز کن", "بازکن", "بازکردن", "باز کردن", "ببند", "ببندش", "بستن", "بسته کن",

                 "بالا ببر", "بالا", "پایین بیار", "پایین", "توقف", "متوقف", "open", "close",

                 "up", "down", "stop", "gate", "motor")

        return any(term in t for term in terms)



    def translate_chat_arduino(self, request_text):

        if not self.arduino.connected:

            self.add_message("AI PARKING", "برای کنترل Arduino ابتدا از پنل سمت چپ به برد وصل شو.")

            return

        self.chat_arduino_candidate = None

        self.chat_arduino_btn.configure(state="disabled")

        self.add_message("AI PARKING", "در حال تفسیر درخواست برای پروتکل Arduino… هیچ فرمانی هنوز ارسال نشده است.")

        def worker():

            try:

                protocol = ("Firmware commands: up/down move motor, open/close move gate, stop stops motor outputs; "

                    "test_all physically moves servo/motor; lcd_clear clears LCD; lcd_auto restores live sensors; "

                    "lcd_status shows free count and distances; lcd|LINE1|LINE2 writes printable ASCII, max 16 chars per line. "

                    "The stock LCD font cannot display Persian, so transliterate Persian text to Latin ASCII. "

                    "Use only these commands; unsupported requests return supported=false and empty command. "

                    "Return ONLY JSON: {\"supported\": boolean, \"command\": string, \"explanation\": string}.\n")

                response = requests.post(self.client.base + "/api/chat", json={

                    "model": self.cfg.model, "stream": False,

                    "messages": [{"role": "system", "content": protocol},

                                 {"role": "user", "content": request_text}],

                    "options": {"temperature": 0, "num_predict": 250}}, timeout=(10, 120))

                response.raise_for_status()

                content = response.json().get("message", {}).get("content", "")

                match = re.search(r"\{.*\}", content, re.S)

                if not match:

                    raise ValueError("مدل پاسخ JSON معتبر برنگرداند.")

                result = json.loads(match.group(0))

                command = str(result.get("command", "")).strip()

                try:

                    command = validate_arduino_chat_command(command)

                except ValueError:

                    command = ""

                if not result.get("supported") or not command:

                    result = {"supported": False, "command": "", "explanation": result.get("explanation", "این درخواست در پروتکل فعلی پشتیبانی نمی‌شود.")}

                else:

                    result["command"] = command

                self.events.put(("chat_arduino_result", (result, request_text)))

            except Exception as exc:

                self.events.put(("chat_arduino_result", ({"supported": False, "command": "", "explanation": str(exc)}, request_text)))

        threading.Thread(target=worker, daemon=True).start()



    def stage_chat_arduino_command(self, command, request_text, explanation="", duration_seconds=None):

        try:

            command = validate_arduino_chat_command(command)

        except ValueError as exc:

            self.add_message("AI PARKING • Arduino", f"فرمان رد شد: {exc}")

            return

        self.chat_arduino_candidate = command

        self.chat_arduino_duration = duration_seconds

        description = describe_arduino_chat_command(command)

        if duration_seconds and command.startswith("lcd|"):

            description += f"\nبرای {duration_seconds} ثانیه نمایش داده می‌شود و سپس به حالت خودکار برمی‌گردد."

        suffix = ("\n" + explanation) if explanation else ""

        self.add_message("AI PARKING • Arduino",

                         f"برای درخواست «{request_text}» آماده است:\n{description}{suffix}\n"

                         "هنوز ارسال نشده؛ دکمهٔ «تأیید فرمان Arduino» را بزن.")

        self.chat_arduino_btn.configure(state="normal")



    def render_chat_arduino(self, result, request_text):

        if result.get("supported"):

            duration = _lcd_duration_seconds(request_text)

            if isinstance(duration, dict):

                duration = None

            self.stage_chat_arduino_command(

                result.get("command", ""), request_text, result.get("explanation", ""),

                duration_seconds=duration)

        else:

            self.chat_arduino_candidate = None

            self.add_message("AI PARKING • Arduino",

                             f"فرمان ارسال نشد. {result.get('explanation', 'درخواست پشتیبانی نمی‌شود.')}")

            self.chat_arduino_btn.configure(state="disabled")



    def execute_chat_arduino(self):

        command = self.chat_arduino_candidate

        if not command:

            return

        if not self.arduino.connected:

            messagebox.showwarning("Arduino", "Arduino دیگر متصل نیست.")

            self.chat_arduino_candidate = None

            self.chat_arduino_btn.configure(state="disabled")

            return

        try:

            command = validate_arduino_chat_command(command)

            description = describe_arduino_chat_command(command)

        except ValueError as exc:

            self.add_message("AI PARKING • Arduino", f"فرمان رد شد: {exc}")

            self.chat_arduino_candidate = None

            self.chat_arduino_btn.configure(state="disabled")

            return

        if not messagebox.askyesno("تأیید فرمان Arduino",

                                   description + "\n\nاین فرمان به برد ارسال شود؟"):

            return

        try:

            duration = getattr(self, "chat_arduino_duration", None)

            is_lcd_action = command.startswith("lcd|") or command in {"lcd_clear", "lcd_auto", "lcd_status"}

            if is_lcd_action and getattr(self, "lcd_auto_job", None):

                try:

                    self.root.after_cancel(self.lcd_auto_job)

                except tk.TclError:

                    pass

                self.lcd_auto_job = None

            self.arduino.send_line(command)

            self.append_serial(time.time(), ">> " + command, True, tx=True)

            self.add_message("AI PARKING • Arduino",

                             f"{description} ارسال شد؛ پاسخ برد در مانیتور سریال دیده می‌شود.")

            if command.startswith("lcd|") and duration:

                self.lcd_auto_job = self.root.after(

                    int(duration) * 1000, self.return_lcd_to_auto)

            self.chat_arduino_candidate = None

            self.chat_arduino_duration = None

            self.chat_arduino_btn.configure(state="disabled")

        except Exception as exc:

            messagebox.showerror("Arduino", str(exc))



    def return_lcd_to_auto(self):

        self.lcd_auto_job = None

        if not self.arduino.connected:

            self.add_message("AI PARKING • Arduino",

                             "زمان نمایش متن تمام شد، اما Arduino قطع است؛ LCD به حالت خودکار برنگشت.")

            return

        try:

            self.arduino.send_line("lcd_auto")

            self.append_serial(time.time(), ">> lcd_auto", True, tx=True)

            self.add_message("AI PARKING • Arduino",

                             "زمان نمایش تمام شد؛ فرمان بازگشت LCD به نمایش زندهٔ سنسورها ارسال شد.")

        except Exception as exc:

            self.add_message("AI PARKING • Arduino", f"بازگشت LCD به حالت خودکار انجام نشد: {exc}")



    def stop_generation(self):

        if self.skydive_active:
            self.skydive_stop.set()
            self.skydive_chat_cancel.set()
            if self.skydive_start_job:
                try:
                    self.root.after_cancel(self.skydive_start_job)
                except tk.TclError:
                    pass
                self.skydive_start_job = None
                self.render_skydive_done("stopped")
            else:
                self.set_status("STOPPING SKYDIVE...")
            return

        if self.skydive_chat_busy:
            self.skydive_chat_cancel.set()
            self.set_status("STOPPING CHAT RESPONSE...")
            return

        self.play_stop.set()

        if self.busy:

            self.web_search_cancel.set()

            if self.image_generation_active:

                self.image_generation_cancel.set()

                base_url = str(getattr(self.cfg, "image_generator_url", "http://127.0.0.1:7860")).strip().rstrip("/")

                def interrupt_image():

                    try:

                        requests.post(base_url + "/sdapi/v1/interrupt", timeout=(2, 4))

                    except Exception:

                        pass

                threading.Thread(target=interrupt_image, daemon=True, name="ImageGenerationInterrupt").start()

                self.set_status("STOPPING IMAGE...")

            else:

                self.client.cancel()

                self.set_status("STOPPING...")



    def finish_response(self, info):

        self._fix_stream_bidi()

        if info["error"]:

            self._insert("\n\n" + info["error"], "err")

        elif info["cancelled"]:

            self._insert("\n\n⏹ متوقف شد (ذخیره نشد).", "warn")

        elif info["truncated"]:

            self._insert("\n\n⚠ پاسخ به سقف طول رسید و ذخیره نشد. در تنظیمات «حداکثر توکن پاسخ» را زیاد کن.", "warn")

        elif self.current_ai_text.strip():

            # فقط پاسخ کامل و بدون خطا وارد حافظه می‌شود

            if "search_context" in info:

                self.last_web_search_context = info["search_context"]

            self.history += [{"role": "user", "content": info["question"]},

                             {"role": "assistant", "content": self.current_ai_text}]

            self.save_history()

            self.speak_response(self.current_ai_text)

        self._insert(f"\n\n⏱ {info['elapsed']:.1f}s\n", "dim")

        self.busy = False

        self.stop_btn.pack_forget()

        self.send.pack(fill="both", expand=True)

        self.set_status("READY")



    def export_chat(self):

        if not self.history:

            self.add_message("AI PARKING", "گفتگویی برای ذخیره نیست.")

            return

        path = filedialog.asksaveasfilename(defaultextension=".md", initialfile="parking_chat.md",

                                            filetypes=[("Markdown", "*.md")])

        if not path:

            return

        lines = ["# AI Parking PRO - Chat export", ""]

        for m in self.history:

            lines += [f"**{'You' if m['role'] == 'user' else 'AI'}:**", "", m["content"], ""]

        try:

            Path(path).write_text("\n".join(lines), encoding="utf-8")

            self.add_message("AI PARKING", f"ذخیره شد: {path}")

        except OSError as e:

            self.add_message("AI PARKING", f"ذخیره نشد: {e}")



    # ───── حافظه گفتگو ─────

    def load_history(self):

        try:

            if not MEMORY_FILE.exists():

                return []

            data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))

            ok = [m for m in data if isinstance(m, dict) and m.get("role") in ("user", "assistant")

                  and isinstance(m.get("content"), str)]

            return ok[-HISTORY_LIMIT:]

        except Exception:

            log.exception("خواندن history ناموفق بود")

            return []



    def save_history(self):

        try:

            MEMORY_FILE.write_text(json.dumps(self.history[-HISTORY_LIMIT:], ensure_ascii=False, indent=2),

                                   encoding="utf-8")

        except OSError:

            log.exception("ذخیره history ناموفق بود")



    # ───── Arduino ─────

    def refresh_ports(self):

        infos = self.arduino.ports()

        names = [p.device for p in infos]

        self.port["values"] = names

        if self.cfg.port in names:

            self.port_var.set(self.cfg.port)

        else:

            self.port_var.set(find_arduino_port(infos) or (names[0] if names else ""))



    def toggle_arduino(self):

        if self.arduino.connected or self.want_connection:

            self.want_connection = False

            self.arduino.disconnect()

            self.render_arduino(self.arduino.snapshot())

            return

        self.want_connection = True

        self.start_connect(manual=True)



    def start_connect(self, manual):

        if self._connecting or self.arduino.connected:

            return

        port = self.port_var.get()

        if not port:

            self.refresh_ports()

            port = self.port_var.get()

        if not port:

            self.want_connection = False if manual else self.want_connection

            if manual:

                messagebox.showwarning("Arduino", "پورت COM پیدا نشد. کابل را وصل کن و ↻ را بزن.")

            return

        self._connecting = True

        baud = self.cfg.baud



        def worker():

            try:

                self.arduino.connect(port, baud)

            except Exception as e:

                log.warning("اتصال به %s ناموفق: %s", port, e)

                self.events.put(("conn_error", (str(e), manual)))

            finally:

                self._connecting = False



        threading.Thread(target=worker, daemon=True).start()



    def on_conn_error(self, msg, manual):

        if manual:

            self.want_connection = False

            self.render_arduino(self.arduino.snapshot())

            messagebox.showerror("Arduino", msg)

        else:

            self.conn_error.config(text="تلاش مجدد: " + msg[:80])



    def reconnect_tick(self):

        try:

            if (self.cfg.auto_reconnect and self.want_connection and not self.arduino.connected

                    and not self._connecting):

                self.refresh_ports()

                self.start_connect(manual=False)

        finally:

            self.root.after(4000, self.reconnect_tick)



    def send_serial(self):

        text = self.tx_entry.get().strip()

        if not text:

            return

        try:

            self.arduino.send_line(text)

            self.append_serial(time.time(), ">> " + text, True, tx=True)

            self.tx_entry.delete(0, "end")

        except Exception as e:

            messagebox.showerror("Arduino", str(e))



    def append_serial(self, ts, line, ok, tx=False):

        if self.serial_paused.get() and not tx:

            return

        t = self.serial_text

        t.configure(state="normal")

        stamp = dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")

        tag = "tx" if tx else ("bad" if not ok else "")

        t.insert("end", f"{stamp}  {line}\n", tag)

        if int(t.index("end-1c").split(".")[0]) > 800:

            t.delete("1.0", "201.0")

        t.see("end")

        t.configure(state="disabled")



    def clear_serial(self):

        self.serial_text.configure(state="normal")

        self.serial_text.delete("1.0", "end")

        self.serial_text.configure(state="disabled")



    def render_arduino(self, state):

        c = self.c

        if not state["connected"]:

            text, color = ("● RECONNECTING..." if self.want_connection else "● DISCONNECTED",

                           c["yellow"] if self.want_connection else c["red"])

        elif not state["data_received"]:

            text, color = "● CONNECTED • WAITING DATA", c["yellow"]

        else:

            text, color = "● CONNECTED • LIVE", c["green"]

        self.arduino_label.config(text=text, fg=color)

        self.conn_error.config(text=state.get("error") or "")

        active = state["connected"] or self.want_connection

        self.connect_button.config(text="قطع اتصال" if active else "اتصال به Arduino",

                                   bg=c["red"] if active else c["blue"])

        self.handle_sensor_update(state["sensors"])

        self.update_component_dashboard(state)



    # ───── داشبورد ─────

    def ensure_slots(self, n):

        if len(self.slot_widgets) == n:

            return

        c = self.c

        for w in self.slots_frame.winfo_children():

            w.destroy()

        self.slot_widgets = []

        cols = 3 if n <= 6 else 4

        for col in range(cols):

            self.slots_frame.grid_columnconfigure(col, weight=1, uniform="slot")

        for i in range(n):

            card = tk.Frame(self.slots_frame, bg=c["card"], highlightthickness=2,

                            highlightbackground=c["border"], height=132)

            card.grid(row=i // cols, column=i % cols, padx=6, pady=6, sticky="nsew")

            card.pack_propagate(False)

            self.lbl(card, f"P{i + 1}", c["muted"], 10, True).pack(pady=(7, 0))

            state = self.lbl(card, "—", c["muted"], 17, True)

            state.pack()

            dur = self.lbl(card, "", c["muted"], 8)

            dur.pack()

            bill = self.lbl(card, "بدون بدهی", c["muted"], 8, True,

                            wraplength=240, justify="center")

            bill.pack(fill="x", padx=4, pady=(2, 0))

            pay = self.btn(card, "پرداخت شد", lambda spot=i: self.mark_spot_paid(spot),

                           bg=c["green"], fg="#06120d", padx=8, pady=3, state="disabled")

            pay.pack(pady=(3, 5))

            self.slot_widgets.append({"card": card, "state": state, "dur": dur,

                                      "bill": bill, "pay": pay, "spot": i})

        self.update_billing_cards()



    def _advance_billing_sessions(self, sensors, now):

        """Apply only stable sensor changes; persist sessions and create invoices on exit."""

        for i, value in enumerate(sensors):

            busy = int(value) == 0

            active = i in self.parking_sessions

            if busy == active:

                self.billing_candidates.pop(i, None)

                if active:

                    session = self.parking_sessions[i]

                    if self.store.touch_parking_session(i, now, interval=5.0):

                        session["last_seen_ts"] = now

                continue



            candidate = self.billing_candidates.get(i)

            if candidate is None or candidate["busy"] != busy:

                was_reconcile = bool(candidate and candidate.get("reconcile"))

                session = self.parking_sessions.get(i)

                stale_gap = bool(session and now - session["last_seen_ts"] > 10.0)

                self.billing_candidates[i] = {

                    "busy": busy, "since": now,

                    "reconcile": was_reconcile or self.billing_needs_reconcile or stale_gap,

                }

                continue

            if now - candidate["since"] < BILLING_DEBOUNCE_SECONDS:

                continue



            self.billing_candidates.pop(i, None)

            if busy:

                session = self.store.start_parking_session(i, candidate["since"])

                self.parking_sessions[i] = session

                if i >= len(self.spot_since):

                    self.spot_since.extend([now] * (i + 1 - len(self.spot_since)))

                self.spot_since[i] = session["entry_ts"]

                self.store.log_change(i, True, candidate["since"])

                self.add_event_row(candidate["since"], i, True)

            else:

                session = self.parking_sessions.get(i)

                exit_ts = candidate["since"]

                if session and candidate.get("reconcile"):

                    exit_ts = min(exit_ts, session["last_seen_ts"])

                bill = self.store.finish_parking_session(i, exit_ts)

                self.parking_sessions.pop(i, None)

                if bill:

                    self.store.log_change(i, False, candidate["since"])

                    self.add_event_row(candidate["since"], i, False)



    def handle_sensor_update(self, sensors):

        now = time.time()

        if not sensors:

            if hasattr(self, "parking_3d"):

                self.parking_3d.set_sensors(None)

            self.sensors_prev = None

            self.billing_candidates.clear()

            self.full_candidate_since = None

            self.billing_needs_reconcile = True

            self.render_slots(None)

            self.update_stats(None)

            self.update_billing_cards(now)

            return

        n = len(sensors)

        self.ensure_slots(n)

        if len(self.spot_since) != n:

            self.spot_since = [now] * n



        self.was_full, self.full_candidate_since, announce_full = parking_full_alert_transition(

            sensors, self.was_full, self.full_candidate_since, now)

        if announce_full:

            self.announce_parking_full()



        self._advance_billing_sessions(sensors, now)

        free = sum(1 for v in sensors if v == 1)

        if now - self.last_sample_ts >= SAMPLE_INTERVAL:

            self.store.log_sample(free, n, now)

            self.last_sample_ts = now

            self.refresh_chart()

        self.billing_needs_reconcile = False

        self.sensors_prev = list(sensors)

        self.render_slots(sensors)

        self.update_stats(sensors)

        self.update_billing_cards(now)

        if hasattr(self, "parking_3d"):

            self.parking_3d.set_sensors(sensors)



    def render_slots(self, sensors):

        c = self.c

        for i, w in enumerate(self.slot_widgets):

            v = sensors[i] if sensors and i < len(sensors) else None

            if v is None:

                text, color = "بدون داده", c["muted"]

            elif v == 1:

                text, color = "خالی", c["green"]

            else:

                text, color = "اشغال", c["red"]

            w["state"].config(text=text, fg=color)

            w["card"].config(highlightbackground=color if v is not None else c["border"])



    def update_billing_cards(self, now=None):

        now = time.time() if now is None else float(now)

        pending = self.store.pending_parking_bills()

        state = self.arduino.state if hasattr(self, "arduino") else {}

        data_ts = state.get("last_data_ts")

        live = bool(state.get("connected") and data_ts and now - float(data_ts) <= 10.0)

        for w in self.slot_widgets:

            i = w["spot"]

            amount, count = pending.get(i, (0, 0))

            active = self.parking_sessions.get(i)

            lines = []

            if active:

                end_ts = now if live else float(active["last_seen_ts"])

                minutes = parking_billable_minutes(active["entry_ts"], end_ts)

                current_due = minutes * PARKING_RATE_PER_MINUTE

                lines.append(f"جاری: {format_tomans(current_due)} • {minutes} دقیقه")

            if amount:

                lines.append(f"بدهی: {format_tomans(amount)}")

                if count > 1:

                    lines[-1] += f" ({count} صورتحساب)"

            if not lines:

                lines.append("بدون بدهی")

            color = self.c["yellow"] if active or amount else self.c["muted"]

            w["bill"].config(text="  |  ".join(lines), fg=color)

            w["pay"].config(state="normal" if amount else "disabled",

                            bg=self.c["green"] if amount else self.c["border"])



    def mark_spot_paid(self, spot):

        amount = self.store.mark_parking_bills_paid(spot)

        self.update_billing_cards()

        if amount:

            self.banner.config(text=f"✅ پرداخت جایگاه P{spot + 1} ثبت شد • {format_tomans(amount)}",

                               fg=self.c["green"])

    def update_stats(self, sensors):

        c = self.c

        bar = self.occ_bar

        bar.delete("all")

        if not sensors:

            for lab in (self.stat_free, self.stat_busy, self.stat_occ):

                lab.config(text="—", fg=c["text"])

            self.stat_entries.config(text=str(self.store.entries_since(midnight_ts())))

            self.banner.config(text="")

            return

        n = len(sensors)

        free = sum(1 for v in sensors if v == 1)

        busy = n - free

        occ = busy / n

        color = c["green"] if occ < 0.6 else (c["yellow"] if occ < 0.85 else c["red"])

        self.stat_free.config(text=f"{free}/{n}", fg=c["green"])

        self.stat_busy.config(text=str(busy), fg=c["red"] if busy else c["text"])

        self.stat_occ.config(text=f"{occ * 100:.0f}%", fg=color)

        self.stat_entries.config(text=str(self.store.entries_since(midnight_ts())))

        if free == 0:

            self.banner.config(text="⛔  پارکینگ پر است", fg=c["red"])

        else:

            self.banner.config(text=f"✅  {free} جای خالی موجود است", fg=c["green"])

        bar.update_idletasks()

        w = max(bar.winfo_width(), 1)

        bar.create_rectangle(0, 0, w * occ, 14, fill=color, outline="")



    def add_event_row(self, ts, spot, busy):

        c = self.c

        stamp = dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")

        self.events_list.insert(0, f"{stamp}   P{spot + 1}  →  {'BUSY' if busy else 'FREE'}")

        self.events_list.itemconfig(0, fg=c["red"] if busy else c["green"])

        if self.events_list.size() > 100:

            self.events_list.delete(100, "end")



    def load_recent_events(self):

        for ts, spot, busy in reversed(self.store.recent_events(30)):

            self.add_event_row(ts, spot, busy)

        self.update_stats(None)



    def refresh_chart(self):

        now = time.time()

        series = self.store.occupancy_series(now - CHART_WINDOW)

        draw_occupancy_chart(self.chart, series, CHART_WINDOW, now, self.c)



    def tick(self):

        now = time.time()

        for i, w in enumerate(self.slot_widgets):

            session = self.parking_sessions.get(i)

            if session:

                w["dur"].config(text="مدت حضور: " + format_duration(

                    max(0.0, (now if self.arduino.state.get("connected")

                              and self.arduino.state.get("last_data_ts")

                              and now - self.arduino.state["last_data_ts"] <= 10.0

                              else session["last_seen_ts"]) - session["entry_ts"])))

            else:

                w["dur"].config(text="")

        self.update_billing_cards(now)

        ts = self.arduino.state.get("last_data_ts")

        self.stat_age.config(text="—" if not ts else f"{format_duration(now - ts)} ago")

        self.tick_count += 1

        if self.tick_count % 10 == 0:

            self.refresh_chart()

        self.root.after(1000, self.tick)



    def announce_parking_full(self):

        if not self.cfg.sound_alerts:

            return

        message = "پارکینگ پر است! پر است! پارک نکنید!"

        self.add_message("AI PARKING • هشدار", message)

        self.speak_parking_alert(message)



    def beep(self, kind):

        if not (self.cfg.sound_alerts and winsound):

            return



        def run():

            try:

                for freq, ms in ((880, 150), (660, 220)):

                    winsound.Beep(freq, ms)

            except Exception:

                pass



        threading.Thread(target=run, daemon=True).start()



    # ───── Ollama ─────

    def check_ollama_async(self):

        def worker():

            try:

                models = self.client.list_models()

                self.events.put(("ollama", (True, models)))

            except Exception:

                self.events.put(("ollama", (False, [])))



        threading.Thread(target=worker, daemon=True).start()

        self.root.after(15000, self.check_ollama_async)



    def render_ollama(self, ok, models):

        c = self.c

        self.ollama_models = models

        if not ok:

            self.ollama_label.config(text="OLLAMA  ·  OFFLINE", fg=c["red"])

            return

        found = any(m == self.cfg.model or m.split(":")[0] == self.cfg.model for m in models)

        if found:

            self.ollama_label.config(text="OLLAMA  ·  ONLINE", fg=c["green"])

        else:

            self.ollama_label.config(text=f"MODEL MISSING  ·  {self.cfg.model}", fg=c["yellow"])



    # ───── تنظیمات ─────

    def open_settings(self):

        self.voice_input_devices = list_input_devices()

        SettingsDialog(self)



    def apply_config(self, new, parent=None):

        if not new.save():

            messagebox.showerror(

                "ذخیرهٔ تنظیمات",

                f"ذخیره در فایل تنظیمات انجام نشد:\n{CONFIG_FILE}",

                parent=parent or self.root,

            )

            return False

        self.cfg = new

        self.client.cfg = new

        self.model_label.config(text=new.model)

        self.voice_output_enabled = bool(new.voice_output)

        self.voice_output_btn.configure(

            text="🔊 پاسخ صوتی: روشن" if self.voice_output_enabled else "🔇 پاسخ صوتی: خاموش"

        )

        if not self.voice_output_enabled:

            self.stop_speech()

        self.add_message(

            "AI PARKING • تنظیمات",

            "تنظیمات ذخیره شد؛ پارامترهای مدل از درخواست بعدی اعمال می‌شوند."

        )

        self.check_ollama_async()

        return True





    # ───── دانش محلی ─────

    def reindex(self):

        self.set_status("INDEXING...")



        def worker():

            self.kb.index()

            self.events.put(("kb", len(self.kb.chunks)))



        threading.Thread(target=worker, daemon=True).start()



    def add_files(self):

        patterns = " ".join("*" + e for e in sorted(SUPPORTED))

        paths = filedialog.askopenfilenames(title="افزودن فایل",

                                            filetypes=[("Supported", patterns), ("All files", "*.*")])

        if not paths:

            return

        count = 0

        for src in paths:

            p = Path(src)

            if p.suffix.lower() in SUPPORTED:

                try:

                    shutil.copy2(src, MY_FILES_DIR / p.name)

                    count += 1

                except OSError:

                    log.exception("کپی فایل ناموفق: %s", src)

        self.reindex()

        messagebox.showinfo("Knowledge Base", f"{count} فایل اضافه شد.")



    def open_knowledge_folder(self):

        try:

            if hasattr(os, "startfile"):

                os.startfile(str(KNOWLEDGE_DIR))  # type: ignore[attr-defined]

            else:

                messagebox.showinfo("Knowledge Base", str(KNOWLEDGE_DIR))

        except Exception as e:

            messagebox.showerror("Knowledge Base", str(e))



    def close(self):

        self.skydive_stop.set()

        self.play_stop.set()

        try:

            self.stop_speech(permanent=True)

        except Exception:

            pass

        try:

            if self.arduino.connected:

                self.arduino.send_line("stop")      # ایمنی: موتور هنگام بستن برنامه نایستد

                time.sleep(0.15)

        except Exception:

            pass

        try:

            self.want_connection = False

            self.arduino.disconnect(emit=False)

        except Exception:

            pass

        if self.pet_overlay:
            self.pet_overlay.destroy()
        self.store.close()

        self.root.destroy()





def main():

    if tk is None:

        raise SystemExit("tkinter نصب نیست.")

    setup_logging()

    log.info("AI Parking PRO v3 شروع شد")

    try:  # متن شفاف‌تر روی ویندوز با DPI بالا

        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)

    except Exception:

        pass

    # This is a desktop app: hide the console created by python.exe on double-click.

    if sys.platform == "win32":

        try:

            import ctypes

            console = ctypes.windll.kernel32.GetConsoleWindow()

            if console:

                ctypes.windll.user32.ShowWindow(console, 0)

        except Exception:

            pass

    root = None

    try:

        cfg = Config.load()

        if not CONFIG_FILE.exists():

            cfg.save()

        root = tk.Tk()

        app = App(root, cfg)

        root.protocol("WM_DELETE_WINDOW", app.close)

        root.mainloop()

    except Exception as exc:

        log.exception("برنامه هنگام شروع یا اجرا متوقف شد")

        details = f"{type(exc).__name__}: {exc}\n\nجزئیات در فایل logs/parking.log ثبت شد."

        try:

            from tkinter import messagebox

            if root is None:

                root = tk.Tk()

                root.withdraw()

            messagebox.showerror("AI Parking SAM — خطای اجرا", details, parent=root)

        except Exception:

            pass

        finally:

            if root is not None:

                try:

                    root.destroy()

                except tk.TclError:

                    pass





if __name__ == "__main__":

    main()

