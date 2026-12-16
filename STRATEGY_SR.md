# SR Breakout + Retracement (ZTC) — ملخص الاستراتيجية الجديدة

المصدر: `Stratégie de Trading — Support & Résistance (Breakout + Retracement).pdf`
+ `ZTC Bootcamp — Spécification Algorithmique (ICT & SMC).pdf`
+ `Prompt & Architecture LangChain — Bot Trading.pdf`

## الفكرة
محرك ثانٍ مستقل بجنب ICT، بنفس بوابة الثقة (كل الشروط + H4 Bias + RR≥2).

## الشروط الـ 5 (كلها إلزامية)
1. **Point A** — مستوى أفقي على **جسم** الشمعة الرئيسية (Close ديال Swing High/Low)
2. **Point B** — ثاني ملامسة بالمِذيلة (Wick) كتحترم المستوى بلا كسر بالإغلاق
3. **Breakout** — على الأقل **3 شمعات** متتالية فاتجاه الكسر، كتجاوز المستوى
4. **بلا FVG** — `low[i+2] <= high[i]` (Long) / `high[i+2] >= low[i]` (Short) — تقدم نظيف بلا فراغ
5. **Pullback** — الثمن يرجع يلامس المستوى المكسور (قلب القطب) مع شمعة رفض، **والرفض يكون حديث** (آخر الشمعات المغلقة)

## الدخول والخروج
- **Entry:** عند شمعة الرفض ديال الـ Pullback
- **LONG:** SL تحت أدنى نقطة ديال الـ Pullback (−0.2% buffer) — TP1 = 2R، TP2 = 3R
- **SHORT:** SL فوق أعلى نقطة ديال الـ Pullback (+0.2%) — TP1 = 2R، TP2 = 3R
- **RR < 2.0 → مرفوض تلقائياً**

## مثال حي (أول تشغيل بعد التحديث)
SOL/USDT SHORT — Level 55.35 — تحقق 5/5.

## ملاحظة الأمانة
هاد المحرك جديد — أول إشاراتو الحقيقية غادي تتراكم مع الوقت. ما تبدلش
الاستراتيجية الأصلية ICT؛ الاثنين كيخدمو بالتوازي بنفس الحارس (6/6 ICT أو 5/5 SR).
