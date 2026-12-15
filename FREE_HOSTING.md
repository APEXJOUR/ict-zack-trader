# 🆓 تشغيل SMC Terminal فابور 24/7 (بلا Oracle، بلا PC)

## الحل الأسرع: Render.com (Free Tier)
السيرفر كيخدم فابور فالإنترنت. المشكل الوحيد: كيدخل فـ Sleep ملي ما كاين حتى طلب
لمدة ~15 دقيقة. العلاج: **Ping تلقائي كل 5 دقائق** من خدمة فابورة (UptimeRobot)
— هكا كيبقى فايق 24/7.

---

## الخطوة 1: حط المشروع فـ GitHub
```powershell
cd "C:\Users\Zack\Desktop\SMT DAY TRADER"
git init
git add -A
git commit -m "SMC Terminal 24/7"
```
⚠️ **قبل هادشي**: تأكد بـ `.gitignore` أن `.env` و `trading_system.db` ما غاديش يتصيفطو
(الملف واجد فالمشروع). الأسرار ديالك ما كتخرجش من الـ PC.
- أنشئ Repo جديد فـ github.com (Private أحسن)
- `git remote add origin https://github.com/YOURNAME/smc-terminal.git`
- `git push -u origin main`

## الخطوة 2: أنشئ الخدمة فـ Render
1. دخل render.com → سجل بـ GitHub
2. **New + → Web Service** → اختار Repo ديالك
3. Render غادي يقرا `render.yaml` بوحدو:
   - Build: `pip install -r deploy/requirements-prod.txt`
   - Start: `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
   - Plan: **Free**
4. فـ **Environment** عمر:
   - `TELEGRAM_TOKEN` = التوكين ديالك
   - `TELEGRAM_CHAT_ID` = الـ Chat ID ديالك
5. **Create Web Service** — صبر 3–5 دقائق حتى يخدم

## الخطوة 3: Keep-Alive (Ping كل 5 دقائق) — مهم!
1. دخل **uptimerobot.com** (فابور) → أنشئ حساب
2. **Add New Monitor** → نوع HTTP(S):
   - URL: `https://YOUR-SERVICE.onrender.com/api/health`
   - Interval: **5 minutes**
3. صافي ✅ — دابا الخدمة ما غاديش تدخل Sleep

## الخطوة 4: جرّب
- افتح: `https://YOUR-SERVICE.onrender.com`
- خاصك تشوف الداشبورد خدامة، والـ Scanner ON
- Telegram خاصو يوصلوك: "🟢 Scanner ON" فالبداية

---

## ⚠️ حدود الخطة الفابورة (صارح بيها)
- **Sleep**: بلا Ping كيدخل Sleep بعد ~15 دقيقة بلا زيارة. مع UptimeRobot كل 5 دقائق = خدام ديما.
- **RAM**: 512MB — المشروع خفيف بزاف (Python + pandas)، كافي.
- **البيانات (DB)**: Render Free ما عندوش تخزين دائم — SQLite كيتمسح ملي الخدمة كتتعاود (Deploy/Restart).
  - الأثر: تاريخ الـ Signals كيتصفر، ولكن البوت كيهضر يخدم عادي ويعاود يبني من جديد.
  - الـ Settings كترجع للافتراضي — عاود ظبط Watchlist من الداشبورد إلا لزم.
- **Backup**: استعمل زر Backup فالداشبورد قبل أي Deploy.

## بديل آخر: تليفون قديم عندك فالدار 📱
إلا عندك Android قديم:
1. ثبت **Termux** (من F-Droid)
2. `pkg install python git` → نسخ المشروع → `python backend/main.py`
3. خليه موصول بالشارجور فالدار — كيخدم 24/7 بحال VPS صغير
4. العيب: إلا مشى الضو/الويفي ولا ماتت الباتري...

## الخلاصة
- **Render فابور + UptimeRobot** = الخيار الأحسن بلا تعقيد ✅
- VPS مدفوع (~€5) = بلا Sleep وبلا حدود، ملي تبغي الاستقرار الكامل
