# TCL Grid Guard — دليل التشغيل السريع

أداة مفتوحة المصدر للتحكم التلقائي بمكيفات **TCL Inverter** عند انقطاع الكهرباء الوطنية والتحول إلى المولدة، لتجنب فصل القاطع أو زيادة الأمبير.

**[English Documentation](README.md)**

## طرق التشغيل المتاحة
1. **Render + Webhook (الأسهل بدون حساب Tuya):**
   ارفع المشروع على Render بزر **Deploy to Render** الموجود في الصفحة الرئيسية، واضبط `SENSOR_MODE=webhook` مع `WEBHOOK_SECRET`. يمكنك استخدام هاتف قديم مربوط بشاحن الوطنية فقط عبر **iOS Shortcuts** لإرسال `{"grid": "on"}` عند الشحن و `{"grid": "off"}` عند انقطاع الشحن.
2. **Render + قابس Tuya ذكي:**
   اربط قابس Tuya بمنفذ **وطنية فقط** (بدون مولدة). الأداة تفحص القابس بأمر فعلي (Cache-Buster) لأن حالة `online` التقليدية في Tuya تتأخر لساعات بعد الانقطاع.
3. **Docker / Raspberry Pi + LAN Ping:**
   يعمل محلياً داخل المنزل بدون أي API خارجي للحساس، عبر فحص عنوان IP محلي لقابس أو راوتر موصول بالوطنية فقط.

## التشغيل المحلي السريع
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
pip install -r requirements.txt
python setup.py
python main.py
```

## أوضاع المولدة والمواسم
- **الموسم:** اضبط `SEASON_PRESET=winter` (تدفئة 30°C) أو `summer` (تبريد 24°C).
- **عند انقطاع الوطنية:**
  - `GRID_OFF_ACTION=off`: إطفاء المكيف تلقائياً.
  - `GRID_OFF_ACTION=generator`: تشغيل وضع تحديد الأمبير للمولدة عبر `GRID_OFF_GENERATOR_MODE` (مثلاً `2` أو `3`).
- **التجربة الآمنة أولاً:** اترك `DRY_RUN=1` للتأكد من قراءة الحساس والمكيف في السجلات، ثم غيّرها إلى `0`.

## لوحة المتابعة من الهاتف
افتح الرابط الرئيسي `/` لمتابعة حالة الوطنية، وضع المكيف الحالي، وزر **إيقاف / استئناف** المحمي برمز `DASHBOARD_TOKEN`.
