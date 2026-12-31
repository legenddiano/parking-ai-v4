# Parking AI v4

نسخهٔ سبک برنامهٔ دسکتاپ پارکینگ هوشمند: سورس برنامه، راهنمای نصب، بستهٔ دانش متنی، firmware مگا و فایل‌های سه‌بعدی سبک.

## برای اجرای پایه نصب کن

- Windows 10 یا 11
- Python 3.11
- Ollama 0.7.0 یا جدیدتر

سپس مخزن را دریافت و `setup.bat` را اجرا کن. این فایل محیط مجازی Python را می‌سازد و نیازمندی‌های `requirements_ai_parking.txt` و `requirements_voice.txt` را نصب می‌کند.

## مدل‌های Ollama

Ollama را اجرا کن و مدل چت را بگیر:

```powershell
ollama pull qwen2.5:3b
```

برای تحلیل تصویر این مدل را هم بگیر:

```powershell
ollama pull moondream
```

بعد `run.bat` را اجرا کن. مدل بینایی `moondream` تقریباً ۱٫۶۵ گیگابایت است.

## نصب اختیاری بر اساس قابلیت

### ساخت تصویر واقعی از چت

ساخت تصویر به یک سرویس جداگانه نیاز دارد؛ مدل متنی Ollama و مدل بینایی `qwen2.5vl:3b` تصویر تولید نمی‌کنند. برنامه در حال حاضر API رابط [AUTOMATIC1111 Stable Diffusion WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/API) را استفاده می‌کند.

1. Stable Diffusion WebUI را طبق [راهنمای نصب رسمی پروژه](https://github.com/AUTOMATIC1111/stable-diffusion-webui#installation-on-windows-10-11-with-nvidia-gpus) نصب کن و یک مدل تصویری سازگار (checkpoint) جداگانه دریافت کن.
2. در `webui-user.bat` مقدار `COMMANDLINE_ARGS=--api` را تنظیم کن و WebUI را اجرا و باز نگه دار.
3. در تنظیمات Parking AI، آدرس مولد تصویر را روی `http://127.0.0.1:7860` بگذار.
4. در چت بنویس «تصویر یک موجود زنده بساز». خروجی PNG داخل چت دیده می‌شود و در پوشهٔ `generated_images/` ذخیره می‌شود.

وزن مدل تصویری داخل Git نیست و باید جداگانه نصب شود. اجرای مدل روی CPU ممکن است بسیار کند باشد؛ GPU سازگار پیشنهاد می‌شود. API بدون احراز هویت را روی اینترنت عمومی باز نکن.

### کنترل صفحه با Skydive محلی

در کادر چت کار موردنظر را بنویس و دکمهٔ `Skydive` را بزن. برنامه از نمایشگر اصلی عکس می‌گیرد و آن را به Ollama محلی می‌فرستد؛ مدل بینایی هر بار فقط یک کلیک، کلید یا متن پیشنهاد می‌دهد و قبل از اجرای همان اقدام، تأیید جداگانه می‌گیرد. پس از شروع، ۳ ثانیه برای فعال‌کردن پنجرهٔ هدف فرصت داری. با دکمهٔ توقف یا `Esc` حالت را متوقف کن. این قابلیت به نصب `moondream` و بسته‌های `pyautogui` و `pillow` نیاز دارد؛ `setup.bat` بسته‌های Python را نصب می‌کند.

Skydive این پروژه پیاده‌سازی محلی مشابه است و به سرویس اختصاصی Skydive در ChatGPT وصل نمی‌شود. تصویر صفحه فقط به Ollama روی همین کامپیوتر فرستاده می‌شود.

### پاسخ و تشخیص صوتی فارسی

بسته‌های Python صوتی با `setup.bat` نصب می‌شوند؛ وزن مدل‌ها داخل Git نیستند. برای فعال‌کردن صدا، مدل‌های Vosk و Piper را جداگانه بگیر و این مسیرها را بساز:

- Vosk: `models/vosk-model-small-fa-0.42/`
- Piper: `models/tts/fa_IR-amir-medium.onnx` و فایل `.onnx.json` کنار آن

جزئیات در [models/README.md](models/README.md) است.

### Arduino Mega

Arduino IDE را نصب کن، کتابخانهٔ `LiquidCrystal_I2C` را از Library Manager اضافه کن و فایل `arduino/parking_controller/parking_controller.ino` را روی Mega آپلود کن. برای کار واقعی، برد و قطعات باید طبق سیم‌کشی پروژه وصل باشند و پورت COM درست در تنظیمات برنامه انتخاب شود.

### OCR از تصویر یا سند اسکن‌شده

برای OCR، علاوه بر بستهٔ Python `pytesseract`, باید موتور **Tesseract OCR** را جداگانه نصب کنی و در PATH ویندوز قرار بدهی.

### اجرای برنامه‌های نصب‌شده در کامپیوتر

مسیر برنامه‌ها برای هر کامپیوتر فرق می‌کند؛ فهرست محلی برنامه‌ها را روی همان دستگاه تنظیم کن. تنظیمات شخصی داخل Git قرار نمی‌گیرد.

## فایل‌هایی که در این مخزن نیستند

برای سبک‌ماندن مخزن، وزن مدل‌های صوتی، ارائهٔ بزرگ پارکینگ، عکس‌ها و CADهای اصلی بارگذاری نشده‌اند. مدل‌های Ollama هم روی هر دستگاه جداگانه دریافت می‌شوند. تنظیمات شخصی، فهرست برنامه‌ها، دیتابیس، تاریخچه، لاگ‌ها و فایل‌های پشتیبان نیز داخل Git نیستند.

## ساختار

- `ai_parking_pro_v4.py` — برنامهٔ اصلی
- `agent_tools.py` — ابزارهای چت و سیستم
- `parking_3d.py` — نمای سه‌بعدی
- `voice_input.py`, `voice_output.py` — ورودی و خروجی صوتی
- `arduino/parking_controller/parking_controller.ino` — firmware برای Arduino Mega
- `assets/parking_assembly/` — مدل‌های سه‌بعدی سبک برنامه
- `knowledge/my_files/smart_parking_ai_knowledge_pack/knowledge/` — بستهٔ دانش متنی
