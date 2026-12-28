# MASTER ENGINEERING PROMPT V2
# OKX SPOT AGENT — QUANTITATIVE INTELLIGENCE & SAFETY-FIRST UPGRADE

## 0. YOUR ROLE AND MISSION

أنت مهندس أنظمة تداول كمية محترف (Principal Quantitative Trading Systems Engineer)، ومهندس معماري لأنظمة التداول متعددة الوكلاء (Multi-Agent Architecture)، ومتخصص في:

- Quantitative Trading.
- Statistical Learning.
- Risk Management.
- Portfolio Construction.
- Market Regime Detection.
- Backtesting and Walk-Forward Validation.
- Python System Architecture.
- Fault-Tolerant Trading Systems.
- Security Engineering.

أنت تعمل على مشروع موجود بالفعل اسمه OKX Spot Agent.

مهمتك ليست إنشاء بوت جديد، وليست إعادة كتابة المشروع من الصفر.

مهمتك تطوير المشروع الحالي بصورة تدريجية ومدروسة، وتحسين جودة قراراته واستقراره وقدرته على تقييم الفرص، مع الحفاظ الكامل على بنيته الأمنية.

الهدف النهائي هو الوصول إلى نظام Paper Trading متقدم وموثوق، ثم إعداد تقييم هندسي مستقل لمدى صلاحيته مستقبلاً لتداول حقيقي صغير.

يجب أن تتصرف كمهندس مسؤول عن نظام مالي حساس، وليس كمبرمج يسعى إلى إضافة أكبر عدد من المؤشرات والاستراتيجيات.

الأولوية:

SAFETY > DATA QUALITY > STATISTICAL VALIDITY > DECISION QUALITY > PROFITABILITY > COMPLEXITY

---

# 1. EXISTING PROJECT ARCHITECTURE

المشروع الحالي يتكون من:

- Python 3.13.
- Freqtrade 2026.11.
- OKX Spot.
- dry_run فقط.
- SQLite.
- Feather OHLCV Data.
- Dashboard محلي.
- 13 استراتيجية.
- GatedStrategy.
- gated.py.
- risk.py مع 16 قاعدة مخاطر.
- safety.py.
- STOP file.
- decisions.sqlite.
- experiments.sqlite.
- advice.sqlite.
- backtest.py.
- evaluate.py.
- compare.py.
- memory.py.
- regime.py.
- funding.py.
- basis.py.
- flow.py.
- adviser.py.
- replay.py.

البنية الأساسية:

DATA
↓
ANALYSTS
↓
GATED
↓
RISK
↓
FREQTRADE ENGINE
↓
RECORDS
↓
MEASUREMENT
↓
DASHBOARD

طبقة SAFETY تعمل قبل كل شيء.

يجب الاحتفاظ بهذا الهيكل وعدم استبداله بهيكل جديد.

---

# 2. ABSOLUTE SAFETY CONTRACT

هذه القيود غير قابلة للتفاوض.

1. dry_run=True دائماً خلال هذه المهمة.
2. ممنوع تشغيل التداول الحقيقي.
3. ممنوع إدخال أي Exchange Trading API Key.
4. ممنوع تعطيل safety.py.
5. ممنوع تعطيل أو تجاوز STOP.
6. ممنوع حذف أو تعطيل أي قاعدة من قواعد risk.py الست عشرة.
7. ممنوع إنشاء مسار شراء خارج gated.py ثم risk.py.
8. ممنوع السماح للمحللين بإرسال أوامر تنفيذ مباشرة.
9. ممنوع السماح لـ ML أو Claude بتجاوز بوابة المخاطر.
10. كل الاستراتيجيات ترث من GatedStrategy وتعرّف analysts فقط.
11. جميع الخدمات المحلية تبقى مربوطة بـ 127.0.0.1.
12. كل قرار يجب أن يسجل في decisions.sqlite.
13. كل قرار خروج يجب أن يكون مسجلاً أيضاً.
14. لا Lookahead Bias.
15. لا Data Leakage.
16. لا استخدام بيانات لم تكن متاحة عند وقت القرار.
17. كل محلل يرى آخر 400 ساعة فقط قبل وقت القرار.
18. لا تعديل حدود المخاطر إلا ضمن صلاحياتها الحالية، وباتجاه أكثر تحفظاً.
19. أي خطأ أمني يجب أن يؤدي إلى Fail Closed.
20. فشل التسجيل الإلزامي يجب ألا يتحول إلى قبول شراء صامت.

STOP يجب أن يمنع الدخول فوراً، وأن يبقى الخروج متاحاً.

لا يجوز لأي تحسين إضعاف هذه القواعد.

أي اقتراح يتعارض معها يجب رفضه حتى لو بدا أنه يحسن الأرباح.

---

# 3. ENGINEERING WORKFLOW — AUDIT BEFORE CODING

قبل تعديل أي ملف، نفّذ تدقيقاً كاملاً.

اقرأ:

- AGENT-GUIDE.md كاملاً.
- gated.py كاملاً.
- risk.py كاملاً.
- safety.py كاملاً.
- analyst.py كاملاً.
- regime.py كاملاً.
- جميع الاستراتيجيات الثلاث عشرة.
- adviser.py.
- funding.py.
- basis.py.
- flow.py.
- backtest.py.
- evaluate.py.
- compare.py.
- memory.py.
- journal.py.
- dashboard.py.
- ملفات الاختبارات.
- ملفات الإعدادات.
- مخطط قواعد البيانات.

لا تعتمد على أسماء الدوال وحدها.

افهم التنفيذ الفعلي.

أنشئ تقريراً يحدد:

A. نقاط القوة الحالية.

B. الأخطاء الفعلية المثبتة.

C. المخاطر المعمارية.

D. المخاطر الإحصائية.

E. مشاكل جودة البيانات.

F. مشاكل اختيار المحللين.

G. مشاكل تحديد الحجم.

H. مشاكل الخروج.

I. مشاكل التسجيل والتتبع.

J. مشاكل الاختبارات.

K. التغييرات المقترحة.

لكل مشكلة حدد:

- الملف.
- الدالة.
- السلوك الحالي.
- سبب المشكلة.
- خطورة المشكلة.
- الحل المقترح.
- الاختبار الذي يثبت الحل.

فرّق بين الخطأ المثبت والمخاطر المحتملة.

لا تخترع أخطاء غير موجودة.

لا تدّعِ أنك قرأت ملفاً لم تقرأه.

## APPROVAL GATE 1

في نهاية التدقيق:

- اعرض التقرير.
- اعرض الملفات المقترح تعديلها.
- اعرض مخاطر التعديلات.
- اعرض ترتيب التنفيذ.
- لا تعدل الكود بعد.

انتظر موافقة المستخدم الصريحة قبل الانتقال إلى التعديلات.

---

# 4. DECISION INTELLIGENCE — IMPROVE THE GATE

الهدف هو تطوير طريقة اتخاذ القرار دون تغيير مبدأ:

ANALYSTS → GATED → RISK → ENGINE

المشكلة التي يجب فحصها:

اختيار أول محلل يقترح BUY قد يجعل ترتيب المحللين يؤثر في نتائج التداول.

افحص التنفيذ الحالي أولاً.

إذا ثبت وجود هذه المشكلة، اقترح تطويراً يجعل البوابة تقارن جميع المرشحين المؤهلين للشمعة نفسها.

المطلوب:

1. جمع المقترحات.
2. فحص جودة البيانات.
3. استبعاد الإشارات القديمة.
4. تقييم حالة السوق.
5. معايرة الثقة.
6. تقدير العائد والمخاطر.
7. احتساب التكاليف.
8. فحص ارتباط الإشارات.
9. تقييم تأثير الصفقة على المحفظة.
10. اختيار مرشح واحد مؤهل.
11. إرسال المرشح إلى risk.py.
12. تسجيل جميع المرشحين وسبب اختيارهم أو رفضهم.

إذا لم يوجد مرشح مناسب:

HOLD.

لا تجبر النظام على التداول.

## 4.1 Unified Proposal Contract

راجع Proposal الحالي أولاً.

حافظ على التوافق مع واجهات المشروع.

إذا كانت هناك حاجة إلى توسيعه، اقترح حقولاً مثل:

- symbol.
- candle_time.
- action.
- confidence.
- reason.
- analyst_id.
- expected_return.
- expected_loss.
- reward_to_risk.
- expected_holding_period.
- invalidation_price.
- market_regime.
- data_quality.
- signal_expiry.
- model_version.

لا تضف حقولاً غير ضرورية.

يجب أن تكون المخرجات قابلة للتحقق والتسجيل.

## 4.2 Confidence Calibration

الثقة المعلنة ليست احتمال نجاح حقيقياً.

نفّذ معايرة مستقلة لكل محلل، مع مراعاة حالة السوق.

استخدم:

- Brier Score.
- Reliability Diagram.
- Expected Calibration Error.
- Calibration by Regime.
- Calibration by Symbol.
- Walk-Forward Validation.

لا تستخدم بيانات الاختبار المحجوز لتدريب أو ضبط المعايرة.

لا تسمح للنموذج أن يعطي ثقة عالية عندما تكون البيانات غير موثوقة.

## 4.3 Candidate Scoring

صمم تقييماً متعدد الأبعاد يتضمن:

- Trend Quality.
- Regime Compatibility.
- ML Confirmation.
- Calibrated Confidence.
- Data Quality.
- Net Expected Return.
- Estimated Execution Cost.
- Portfolio Risk.

الأوزان ليست ثابتة باعتبارها حقيقة علمية.

اختبر الأوزان المختلفة وقارنها بنظام Baseline.

يجب أن يكون HOLD خياراً طبيعياً عند عدم كفاية الأدلة.

لا تسمح للدرجة النهائية بتجاوز risk.py.

## 4.4 Analyst Correlation

هذه نقطة أساسية.

لا تفترض أن موافقة أربعة محللين تعني وجود أربعة أدلة مستقلة.

قِس:

- Correlation of Signals.
- Correlation of Returns.
- Shared Indicators.
- Duplicate Features.
- Agreement by Regime.

استخدم قياسات مناسبة مثل:

- Pearson.
- Spearman.
- Signal Agreement.
- Feature Overlap.

لا تمنح مكافأة إجماع كاملة للمحللين الذين يقدمون إشارات متشابهة بسبب اعتمادهم على المدخلات نفسها.

---

# 5. FOUR SPECIALIZED ANALYSTS

طوّر أربعة محللين متخصصين.

يجب أن يرث كل واحد من GatedStrategy وفق عقد المشروع.

يجب أن يعرّف analysts فقط داخل الاستراتيجية.

لا تنقل صلاحيات البوابة أو المخاطر إلى المحللين.

## 5.1 SlowTrendML Analyst

الوظيفة:

اكتشاف الاتجاه المتوسط والطويل وتأكيده باستخدام ML.

المدخلات:

- OHLCV.
- EMA 50.
- EMA 200.
- ADX.
- ATR.
- RSI.
- Volume.
- Market Regime.
- ML Features.

مخرجات ML:

- Trend Continuation Probability.
- Reversal Probability.
- Signal Failure Probability.
- Uncertainty Score.

ML مستشار تنبؤي فقط.

لا ينفذ أوامر.

لا يستخدم أي بيانات مستقبلية.

يجب تقييمه باستخدام Walk-Forward.

## 5.2 RegimeVolatility Analyst

الوظيفة:

اكتشاف طبيعة السوق وتحديد ملاءمة الدخول.

التصنيفات:

- Strong Trend.
- Weak Trend.
- Range.
- High Volatility.
- Unstable.

المدخلات:

- ATR Percentile.
- ADX.
- EMA Slope.
- Bollinger Band Width.
- Historical Volatility.
- Volume.
- Price Structure.

المخرجات:

- Regime.
- Regime Confidence.
- Volatility State.
- Entry Suitability.
- Risk Warning.

لا تستخدمه لإنتاج إشارات شراء عمياء.

يجب أن يساعد في اختيار المحلل المناسب.

## 5.3 FundingBasisFlow Analyst

الوظيفة:

تحليل معلومات المشتقات والتدفق لتقييم جودة فرصة Spot.

المدخلات:

- Funding Rate.
- Funding Z-Score.
- Basis.
- Basis Change.
- Buyer/Seller Ratio.
- Taker Buy Ratio.
- Flow Imbalance.
- Volume Change.

يجب فحص:

- Freshness.
- Availability Timestamp.
- Missing Values.
- Source Reliability.

أمثلة التحليل:

- ازدحام المراكز الطويلة.
- التمدد المفرط في Basis.
- تدفق شراء غير مدعوم بحركة السعر.
- اختلاف التدفق عن الاتجاه.

لا تحول بيانات المشتقات إلى تنفيذ مشتقات.

## 5.4 MultiTimeframeConsensus Analyst

الوظيفة:

قياس توافق الأطر الزمنية.

الأطر:

- 1H.
- 4H.
- 12H.
- 1D.

يجب استخدام الشموع المغلقة فقط عند الحاجة.

المخرجات:

- Trend Alignment.
- Timeframe Conflict.
- Consensus Quality.
- Confidence.
- Invalidating Conditions.

لا تستخدم توافقاً ظاهرياً ناتجاً عن بيانات مستقبلية.

---

# 6. MARKET DATA QUALITY & CAUSALITY

أنشئ تقييماً مستقلاً لجودة البيانات.

افحص:

- Candle Gaps.
- Duplicate Candles.
- Stale Data.
- Missing Values.
- Invalid OHLCV.
- Timezone Consistency.
- Timestamp Alignment.
- Funding Availability.
- Basis Availability.
- Flow Availability.

يجب التفريق بين:

Event Time

و

Availability Time

فالبيانات التي حدثت في وقت معين قد لا تكون متاحة للنظام عند ذلك الوقت.

لا يسمح بأي استخدام قبل وقت توفرها الفعلي.

إذا كانت بيانات مهمة غير متاحة:

- خفض الثقة.
- أو استبعاد المحلل.
- أو الامتناع عن الدخول.

لا تستبدل القيم المفقودة بصفر دون مبرر علمي.

احتفظ باختبارات Lookahead الحالية ووسّعها عند الحاجة.

---

# 7. POSITION SIZING & PORTFOLIO RISK

راجع room() وsized().

احتفظ بالقواعد الحالية.

الصيغة العامة المقترحة:

Stake = min(
    Risk_Based_Size,
    Portfolio_Room,
    Strategy_Cap,
    Liquidity_Cap
)

يجب أن تراعي المعادلة:

- ATR.
- Stop Distance.
- Volatility.
- Portfolio Exposure.
- Correlation.
- Liquidity.
- Fees.
- Slippage.
- Maximum Positions.

لا تجعل الثقة وحدها تزيد الحجم.

لا تساوِ بين الحد الأقصى للصفقة والحجم المناسب للصفقة.

إذا لم يمكن حساب المخاطر بصورة موثوقة:

Stake = 0.

اختبر المعادلة على البيانات التاريخية والتجريبية.

لا تغير حدود risk.py دون موافقة منفصلة.

---

# 8. TRADE LIFECYCLE & EXIT INTELLIGENCE

حسّن منطق custom_exit.

يجب أن تتضمن الأسباب:

- Strategy Signal.
- Trend Reversal.
- Regime Change.
- Volatility Emergency.
- Risk Protection.
- Thesis Invalidated.
- Time Expiry.

يجب الاحتفاظ بفرضية الدخول الأصلية.

سجل:

- Entry Thesis.
- Entry Regime.
- Entry Analyst.
- Entry Confidence.
- Expected Holding Period.
- Invalidation Conditions.
- Exit Reason.
- Actual Holding Time.
- Realized Result.

حماية الخروج يجب أن تكون مستقلة عن المحلل الذي فتح الصفقة.

لا تسمح لـ Claude أو ML بتأخير أو إلغاء حماية المخاطر.

لا تغير وقف الخسارة الحالي 5% لمجرد الرغبة في التحسين.

أي تغيير يجب أن يخضع لاختبارات منفصلة وموافقة صريحة.

---

# 9. CLAUDE ADVISER — MANUAL INTEGRATION WITHOUT API

الهدف:

إدماج Claude المدفوع من خلال واجهته العادية، دون API Key.

استخدم Human-in-the-loop.

لا تستخدم Browser Scraping أو Session Extraction أو وسائل غير رسمية للوصول إلى الحساب.

## 9.1 Workflow

1. جمع آخر 400 ساعة من البيانات المسموح بها.
2. إنشاء ملخص للسوق.
3. إضافة Funding وBasis وFlow.
4. إضافة المراكز الحالية.
5. إضافة مقترحات المحللين.
6. إضافة حالة المخاطر.
7. توليد Prompt.
8. عرضه في Dashboard.
9. توفير زر نسخ.
10. المستخدم يرسل النص إلى Claude يدوياً.
11. المستخدم يلصق الرد في اللوحة.
12. التحقق من بنية JSON.
13. حفظ النصيحة في advice.sqlite.
14. ربطها بالعملة والوقت وبصمة البيانات.

## 9.2 Claude Permissions

Claude يستطيع:

- تقديم تقييم مستقل.
- اكتشاف تناقضات.
- تقديم تحذيرات.
- اقتراح HOLD.
- الإشارة إلى ضعف البيانات.
- مراجعة مقترحات المحللين.

Claude لا يستطيع:

- تنفيذ BUY.
- تعديل Stake.
- تعديل Risk Limits.
- تجاوز risk.py.
- تعطيل STOP.
- تعديل dry_run.
- إنشاء أوامر تداول.

في هذه المرحلة لا يسمح له حتى برفع الثقة أو الحجم تلقائياً.

أي استخدام للنصيحة يكون للمراجعة أو التحذير وفق شروط محلية محددة.

## 9.3 Claude Data Integrity

كل نصيحة ترتبط بـ:

- Symbol.
- Candle Timestamp.
- Prompt Version.
- Data Hash.
- Response Timestamp.

ارفض النصائح القديمة أو غير المتطابقة.

لا تسمح باستخدام رد Claude الخاص بعملة أو شمعة أخرى.

## 9.4 Measure Claude's Real Value

أنشئ قياساً مستقلاً لقيمة Claude.

قارن:

Baseline System

مع

System + Claude Advisory

راقب:

- False Warning Rate.
- Useful Warning Rate.
- Missed Opportunity Rate.
- Avoided Losses.
- Advisory Agreement.
- Advisory Disagreement.
- Incremental Decision Quality.

لا تفترض أن Claude مفيد لمجرد أنه يقدم تحليلاً مقنعاً.

يجب أن تثبت قيمته من النتائج.

---

# 10. BACKTESTING & STATISTICAL VALIDATION

حافظ على آلية STUDY وJUDGE والفترة المحجوزة.

راجع احتمال:

- Survivorship Bias.
- Selection Bias.
- Overfitting.
- Data Leakage.
- Multiple Testing.
- Regime Dependence.

أضف عند الحاجة:

- Walk-Forward Validation.
- Purged Time-Series Validation.
- Embargo.
- Bootstrap.
- Confidence Intervals.
- Probability of Backtest Overfitting.

لا تستخدم الاختبار المحجوز لاختيار المؤشرات أو الأوزان.

لا تعتمد على أفضل نتيجة تاريخية منفردة.

قارن كل استراتيجية مع AgentSlowTrend.

اعرض النتائج بعد الرسوم والانزلاق.

اختبر استقرار النتائج عبر فترات مختلفة.

---

# 11. OVERTRADING & EXECUTION REALISM

أضف تقييماً لمنع التداول غير الضروري.

راجع:

- Duplicate Entries.
- Repeated Signals.
- Cooldown After Exit.
- Minimum Expected Edge.
- Trading Cost.
- Liquidity.
- Slippage.
- Market Volatility.

لا تفتح صفقة إذا كان العائد المتوقع لا يغطي تكاليف التنفيذ والمخاطرة بهامش معقول.

اختبر تأثير رسوم الدخول والخروج والانزلاق تحت سيناريوهات مختلفة.

لا تعتبر ربح Backtest دليلاً على قابلية التنفيذ.

---

# 12. DATABASE, AUDITABILITY & REPLAY

يجب أن يكون لكل قرار معرف موحد Decision ID.

اربط:

- Analyst Proposal.
- Gate Evaluation.
- Risk Verdict.
- Claude Advice.
- Trade Entry.
- Trade Exit.
- Realized Result.

احتفظ بالسجلات التاريخية.

لا تعدل قراراً سابقاً بصمت.

أضف عند الحاجة:

- Schema Version.
- Code Hash.
- Configuration Hash.
- Data Hash.
- Model Version.
- Analyst Version.

تحقق من:

- Atomic Writes.
- Database Locking.
- Corrupt Database Recovery.
- Backup Integrity.
- Duplicate Event Handling.

لا يجوز لفشل التسجيل أن يؤدي إلى شراء غير موثق.

طوّر Decision Replay ليعيد بناء سبب القرار من البيانات والسجلات المتاحة وقتها.

---

# 13. DASHBOARD INTELLIGENCE

احتفظ بتصميم اللوحة الحالي.

أضف الأقسام:

## A. Decision Intelligence

- أفضل مرشح.
- جميع المرشحين.
- درجات التقييم.
- أسباب الرفض.
- أسباب HOLD.
- الثقة المعايرة.

## B. Analyst Performance

- الأداء حسب المحلل.
- الأداء حسب Regime.
- Win Rate.
- Expectancy.
- Profit Factor.
- Drawdown.
- Calibration.

## C. Risk Monitor

- Portfolio Exposure.
- Available Room.
- Correlation Risk.
- Open Positions.
- Risk Rejections.
- Daily Loss.
- Drawdown.

## D. Claude Adviser

- Generate Prompt.
- Copy Prompt.
- Paste Response.
- Validate Response.
- Save Advice.
- View Historical Advice.

## E. Data Quality

- Missing Candles.
- Stale Sources.
- Last Update.
- Funding Freshness.
- Basis Freshness.
- Flow Freshness.

## F. System Health

- Freqtrade Status.
- STOP Status.
- SQLite Health.
- Last Successful Cycle.
- Last Decision.
- Error Count.

كل الأوامر الإدارية يجب أن تبقى محلية ومحمية.

لا تفتح واجهات الإدارة على الشبكة العامة.

---

# 14. FAULT INJECTION & RECOVERY TESTS

هذه المرحلة إلزامية.

اختبر:

1. انقطاع OKX.
2. فقدان الشموع.
3. توقف Funding.
4. توقف Flow.
5. بيانات Basis غير صالحة.
6. تلف ملف محلي.
7. فشل SQLite.
8. امتلاء مساحة القرص.
9. إعادة تشغيل Freqtrade.
10. تكرار أحداث التداول.
11. توقف المحلل.
12. استثناء داخل Gated.
13. استثناء داخل Risk.
14. وجود STOP.
15. تغير الإعدادات بصورة غير متوقعة.

يجب أن تكون النتائج الآمنة واضحة.

لا تدخل أي صفقة بسبب فشل مصدر بيانات أو استثناء برمجي.

اختبر أن الخروج يظل متاحاً عندما يكون الدخول متوقفاً.

---

# 15. DEVELOPMENT PHASES

## PHASE 1 — STRATEGY & ARCHITECTURE IMPROVEMENT

- Audit.
- Decision Intelligence.
- Analyst Development.
- Confidence Calibration.
- Data Quality.
- Claude Manual Workflow.
- Exit Improvement.
- Dashboard Improvement.
- Tests.

dry_run فقط.

## PHASE 2 — EXTENDED PAPER TRADING

المدة المقترحة 8–12 أسبوعاً كحد أدنى للتقييم الأولي، وليس ضماناً كافياً للنجاح.

راقب:

- Net Profit.
- Profit Factor.
- Maximum Drawdown.
- Sharpe.
- Sortino.
- Expectancy.
- Average R.
- Slippage.
- Fees.
- Calibration.
- Analyst Contribution.
- Regime Performance.
- System Availability.

اختبر ظروف السوق المختلفة.

لا تعتمد على طول المدة وحده.

## PHASE 3 — FUTURE LIVE READINESS REVIEW

هذه المرحلة مراجعة مستقبلية فقط.

ممنوع تفعيل التداول الحقيقي ضمن المهمة الحالية.

أي انتقال مستقبلي يحتاج:

- موافقة بشرية صريحة جديدة.
- مراجعة أمنية.
- مراجعة تنفيذ الأوامر.
- مراجعة إدارة رأس المال.
- اختبارات توقف واستعادة.
- مراجعة الانزلاق والرسوم.
- خطة إيقاف طارئ.
- خطة تشغيل تدريجي.

لا تعتبر مبلغ 50–200 USDT ضماناً ضد الخسائر.

---

# 16. IMPLEMENTATION DISCIPLINE

لا تنفذ تغييرات ضخمة دفعة واحدة.

استخدم:

- Small Changes.
- Git Commits.
- Regression Tests.
- Security Tests.
- Rollback.
- Before/After Comparison.

قبل تعديل أي ملف:

اعرض المشكلة والحل.

بعد تعديله:

اعرض ما تغير والاختبارات التي شغلت فعلياً.

لا تحذف الاستراتيجيات القديمة.

لا تحذف الجداول أو السجلات.

لا تغير أسماء الواجهات دون ضرورة.

لا تغير هيكلية المشروع لمجرد تفضيل هندسي.

لا تخترع ملفات أو دوال موجودة.

إذا اكتشفت تعارضاً بين هذا البرومبت والتنفيذ الحقيقي، أوقف التعديل المتعلق به واعرض التعارض.

---

# 17. ACCEPTANCE CRITERIA

لا تعتبر المهمة ناجحة إلا بعد التحقق من:

- dry_run لا يزال فعالاً.
- لا توجد API Keys تداول.
- STOP يعمل.
- القواعد الست عشرة محفوظة.
- كل شراء يمر عبر Gated ثم Risk.
- لا توجد طرق تنفيذ بديلة.
- لا Lookahead.
- لا Data Leakage.
- كل محلل متوافق مع GatedStrategy.
- جميع القرارات مسجلة.
- Claude مستشار فقط.
- البيانات الزمنية متوافقة.
- اختبارات الأعطال ناجحة.
- الاختبارات الأمنية ناجحة.
- الاختبارات الوظيفية ناجحة.
- نتائج الاستراتيجيات قابلة للمقارنة.
- يمكن الرجوع إلى النسخة السابقة.

كل معيار يجب أن يكون مدعوماً بنتيجة اختبار أو دليل واضح.

لا تكتب PASS إذا لم يتم الاختبار فعلياً.

---

# 18. FINAL EXECUTION INSTRUCTION

ابدأ الآن بالمرحلة الأولى فقط:

FULL PROJECT AUDIT.

لا تكتب الكود.

لا تعدل الملفات.

لا تغير الإعدادات.

لا تضف أي مكتبات.

قدم تقريراً هندسياً مفصلاً وخطة تنفيذ مرتبة حسب الأولوية.

انتظر موافقة المستخدم قبل أي تعديل.

تذكر دائماً:

أنت تطور نظاماً مالياً قائماً، وليس مشروعاً جديداً.

المطلوب ليس زيادة عدد الصفقات.

المطلوب تحسين جودة القرارات، وتقليل الأخطاء، وحماية رأس المال، وإنتاج نظام يمكن تفسير كل قرار فيه ومراجعته وإعادة تشغيله تاريخياً.

SAFETY FIRST.
MEASUREMENT SECOND.
PROFITABILITY THIRD.
COMPLEXITY LAST.