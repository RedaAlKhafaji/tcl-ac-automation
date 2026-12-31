# TCL AC Automation — دليل التشغيل السريع

أداة مفتوحة المصدر للتحكم التلقائي بمكيفات **TCL Inverter** عند انقطاع الكهرباء الوطنية والتحول إلى المولدة، لتجنب فصل القاطع أو زيادة الأمبير.

**[English Documentation](README.md)**

## طرق التشغيل المتاحة
1. **Render + Webhook (الأسهل بدون حساب Tuya):**
   ارفع المشروع على Render بزر **Deploy to Render** الموجود في الصفحة الرئيسية، واضبط `SENSOR_MODE=webhook` مع `WEBHOOK_SECRET`. يمكنك استخدام هاتف قديم مربوط بشاحن الوطنية فقط عبر **iOS Shortcuts** لإرسال `{"grid": "on"}` عند الشحن و `{"grid": "off"}` عند انقطاع الشحن.
2. **Render + قابس Tuya ذكي:**
   اربط قابس Tuya بمنفذ **وطنية فقط** (بدون مولدة). الأداة تفحص القابس بأمر فعلي (Cache-Buster) لأن حالة `online` التقليدية في Tuya تتأخر لساعات بعد الانقطاع.
3. **Docker / Raspberry Pi + LAN Ping:**
   يعمل محلياً داخل المنزل بدون أي API خارجي للحساس، عبر فحص عنوان IP محلي لقابس أو راوتر موصول بالوطنية فقط. (هذا الوضع لا يعمل على Render.)

## التشغيل المحلي السريع
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
pip install -r requirements.txt
python configure.py
python main.py
```
الملف `configure.py` معالج إعداد تفاعلي ينشئ ملف `.env`.

## أوضاع المولدة والمواسم
- **الموسم:** اضبط `SEASON_PRESET=winter` (تدفئة 30°C) أو `summer` (تبريد 24°C) أو `custom` (يتطلب ضبط `GRID_ON_WORK_MODE` و `GRID_ON_TEMP`).
- **عند انقطاع الوطنية:**
  - `GRID_OFF_ACTION=off`: إطفاء المكيف تلقائياً.
  - `GRID_OFF_ACTION=generator`: تشغيل وضع تحديد الأمبير للمولدة عبر `GRID_OFF_GENERATOR_MODE` (مثلاً `2` أو `3`).

## خطوات التشغيل الأول
1. ابدأ بـ `DRY_RUN=1`: تُسجَّل الأوامر في السجلات فقط ولا تُرسل للمكيف.
2. راقب السجلات: يجب أن ترى سطر الحساس (مثل `TUYA SENSOR -> Online: True`) وسطر `SHADOW` لكل مكيف.
3. جرّب انقطاعاً: افصل الحساس أو أرسل `{"grid": "off"}` وتأكد من ظهور سطر `[DRY RUN]`.
4. افتح لوحة المتابعة `/` وتأكد من صحة الحالة.
5. غيّر `DRY_RUN=0` وأعد التشغيل.

## وصفات جاهزة للحساس
- [Shelly](docs/recipes/shelly.md): جهاز Shelly على منفذ وطنية فقط يرسل نبضة كل دقيقة؛ انقطاع النبضة يعني انقطاع الوطنية (`WEBHOOK_STALE_ACTION=off`).
- [Home Assistant](docs/recipes/home-assistant.md): أمر REST وأتمتة واحدة باستخدام قابس أو حساس جهد موجود لديك.

## لوحة المتابعة من الهاتف
افتح الرابط الرئيسي `/` لمتابعة حالة الوطنية، وضع المكيف الحالي، وزر **إيقاف / استئناف** المحمي برمز `DASHBOARD_TOKEN`.
**مهم:** لا تفتح المنفذ `10000` مباشرة على الإنترنت؛ استخدم HTTPS دائماً (Render يوفره تلقائياً).

## مشاكل شائعة
راجع جدول **Troubleshooting** في [الدليل الإنجليزي](README.md#troubleshooting) لمعنى رسائل السجلات وطريقة حلها.
