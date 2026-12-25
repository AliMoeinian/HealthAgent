<div align="center">

<img src="assets/hero-banner.svg" alt="VitalStride AI" width="100%" />

<p>
  <a href="README.md"><strong>English README</strong></a> ·
  <a href="#قابلیت‌های-کلیدی"><strong>قابلیت‌ها</strong></a> ·
  <a href="#معماری-سیستم"><strong>معماری</strong></a> ·
  <a href="#راه‌اندازی-سریع"><strong>راه‌اندازی</strong></a>
</p>

</div>

---

پروژه **VitalStride AI** داده‌های فرم سلامت کاربر را در کنار فایل‌های هفتگی **InBody / BMI** و **آزمایش‌های پزشکی (PDF یا تصویر)** قرار می‌دهد، اطلاعات ساختاریافته را استخراج می‌کند و در یک **پایگاه دانش شخصی (Knowledge Base)** با حافظه سه‌لایه و سیستم **RAG هیبریدی** نگهداری می‌کند تا چهار عامل هوشمند (تحلیلگر سلامت، مربی تمرین و استقامت/ماراتن، متخصص تغذیه و مشاور ریکاوری) دقیق‌ترین تصمیم‌ها را بگیرند.

## معماری سیستم

<p align="center">
  <img src="assets/architecture.svg" alt="معماری سیستم VitalStride AI" width="100%" />
</p>

<a id="قابلیت‌های-کلیدی"></a>
## قابلیت‌های کلیدی

- **استخراج خودکار PDF و تصویر**: ترکیب `PyMuPDF`، استخراج جدول با `pdfplumber` و مدل Vision LLM به همراه اعتبارسنجی `Pydantic` و امکان ویرایش دستی مقادیر استخراج‌شده.
- **تاریخچه و روند هفتگی**: مقایسه خودکار وزن، BMI، درصد چربی، توده عضلانی، چربی احشایی، BMR و بیومارکرهای آزمایشگاهی در طول زمان، تشخیص پلاتو و ریکامپوزیشن، و تشخیص مغایرت بین فرم اولیه و آخرین گزارش.
- **سیستم Hybrid RAG واقعی**: جستجوی ترکیبی **برداری (Dense Vectors)** + **واژگانی (BM25Okapi)** + ادغام **RRF (k=60)**، گسترش پرس‌وجوی دوزبانه (فارسی و انگلیسی)، رتبه‌بندی زمانی و نمایش **منابع و امتیازها (Citations)**.
- **حافظه سه‌لایه پایدار**: پنجره پیام‌های اخیر، خلاصه‌سازی تدریجی گفتگوهای قدیمی، و حافظه اپیزودیک مشترک بین هر چهار ایجنت.
- **رابط کاربری کامل**: داشبورد پلن‌ها با نمایش منابع RAG، صفحه اختصاصی **Knowledge Base** برای آپلود، ویرایش و جستجوی تعاملی RAG، و صفحه **Progress & Labs** با نمودارهای روند و جدول بیومارکرها.

<p align="center">
  <img src="assets/rag-pipeline.svg" alt="پایپ‌لاین Hybrid RAG" width="100%" />
</p>

<p align="center">
  <img src="assets/memory-tiers.svg" alt="حافظه سه‌لایه" width="100%" />
</p>

<details>
<summary><strong>مشاهده راهنمای راه‌اندازی سریع (کلیک کنید)</strong></summary>

<br/>

1. فایل `apikey.env.example` را با نام `apikey.env` کپی کرده و کلید `OPENROUTER_API_KEY` (یا `OPENAI_API_KEY`) و نام مدل‌ها را تنظیم کنید.
2. نصب وابستگی‌ها و اجرای بک‌اند:
   ```powershell
   pip install -r requirements.txt
   python Main.py
   ```
3. اجرای فرانت‌اند در یک ترمینال جدید:
   ```powershell
   cd frontend
   npm install
   npm start
   ```
   *(اگر مسیر پوشه در ویندوز شامل کاراکتر `&` باشد، به‌جای `npm start` از دستور `node node_modules/react-scripts/bin/react-scripts.js start` استفاده کنید.)*

</details>

---

ساخته‌شده توسط **Ali Moeinian** · **RAG Branch, University of Isfahan**
