<div dir="rtl">

# OKX Agent AI

مشروع **تداول تجريبي** على OKX Spot، مبني على [Freqtrade](https://github.com/freqtrade/freqtrade). يحلل السوق، ويقترح صفقات، ويمررها عبر إدارة مخاطر مستقلة، ثم يسجل كل قرار ونتيجته.

> **لا يتداول هذا المشروع بأموال حقيقية.** لا يحتاج إلى مفاتيح API، ويرفض العمل إذا وجدها في إعداداته. نتائجه السابقة خاسرة، وليست نصيحة مالية.

## الحالة الحالية

| الجزء | الحالة |
|---|---|
| Backtesting على ملفات OKX | يعمل دون إنترنت |
| المحلل وإدارة المخاطر وسجل القرارات | يعمل. المحلل قواعد ثابتة، وليس نموذج ذكاء اصطناعي |
| اللوحة التي تشرح القرارات | تعمل على هذا الجهاز فقط، بالعربية والإنجليزية |
| واجهة FreqUI | تعمل على هذا الجهاز فقط |
| Paper Trading بأسعار مباشرة | **لم يُختبر**، ويحتاج إلى شبكة تصل إلى OKX |
| Docker | الملف جاهز، و**لم يُختبر** |

## ابدأ من هنا: اللوحة

انقر مرتين على `Open-Dashboard.cmd`، فتفتح `http://127.0.0.1:8090` في متصفحك. أغلق النافذة السوداء لإيقافها.

تعرض اللوحة ما فعله الوكيل، وسبب كل قرار، وما رفضته إدارة المخاطر، والنتيجة. هي للعرض فقط: لا تشتري ولا تبيع ولا تغيّر شيئاً. وتقرأ آخر تشغيل من سجل القرارات، فشغّل Backtesting أولاً إن كانت فارغة.

**آلة الزمن** داخل كل قرار تعيد 10,000 مستقبل محتمل من الأسعار التي سبقته فقط، ثم تقارنها بما حدث فعلاً. هي محاكاة وليست توقعاً، ولا يستخدمها الوكيل في قراراته. تخلط ساعات الماضي عشوائياً، فلا تحفظ استمرار الاتجاهات ولا فترات التقلب. فكرتها من [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill). بقية ذلك المشروع للأسهم الأمريكية وYahoo وAlpaca، فلم تُضف.

## التثبيت

تحتاج إلى Windows و[Git](https://git-scm.com) و[uv](https://docs.astral.sh/uv/). افتح PowerShell داخل مجلد المشروع ونفّذ:

<div dir="ltr">

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.lock.txt
.\.venv\Scripts\python.exe -m freqtrade install-ui
```

</div>

ثم تأكد من سلامة التثبيت:

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\validate.ps1
```

</div>

يجب أن ترى `SAFE` ثم `OK` ثم نجاح كل الاختبارات.

## البيانات

**إذا كانت شبكتك تصل إلى OKX**، فنزّل آخر 180 يوماً مباشرة. هذا الأمر لم يُختبر باتصال فعلي بعد:

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\download.ps1 -Days 180
```

</div>

**وإلا فنزّلها من المتصفح** وضعها في `user_data\data\okx_raw`:

1. من [صفحة البيانات التاريخية](https://www.okx.com/en-us/historical-data)، نزّل Candlestick لسوق Spot وزوجي BTC-USDT وETH-USDT. تُقبل ملفات ZIP وCSV.
2. افتح [قائمة الأسواق](https://www.okx.com/api/v5/public/instruments?instType=SPOT)، واحفظها بـ `Ctrl+S` باسم `instruments.json`.

## تشغيل Backtesting

يستورد هذا الأمر الملفات من `okx_raw` ثم يختبر عليها:

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\backtest.ps1 --strategy AgentStrategy
```

</div>

- الاستراتيجيات المتاحة: `AgentStrategy` (الوكيل) و`EmaCrossDemo` (مثال بسيط للمقارنة).
- لتحديد فترة، أضف مثلاً `--timerange 20260701-20261001`.
- تحتاج الاستراتيجيتان إلى أول 400 ساعة للتهيئة، فاستخدم عدة أشهر.
- التكلفة المفترضة 0.15% لكل عملية، وتُعدّل من `COST` في `okx_agent\backtest.py`.

لعرض آخر قرارات الوكيل وأسباب الرفض:

<div dir="ltr">

```powershell
.\.venv\Scripts\python.exe -m okx_agent.journal
```

</div>

## الواجهة FreqUI

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\ui.ps1
```

</div>

1. افتح `http://127.0.0.1:8080`.
2. اسم المستخدم وكلمة المرور في الملف `user_data\ui.local.json`، ويُنشأ تلقائياً عند أول تشغيل. لا تشاركه.
3. اضغط **Backtest** ثم **Load from disk** واختر نتيجة.

لا يمكن فتح الواجهة من أجهزة أخرى. شغّل الاختبارات الجديدة من السكربت، لأن زر **Start backtest** يحتاج إلى اتصال بـ OKX. وتطلب الواجهة بعض الأيقونات من `api.iconify.design`.

## Paper Trading

يستخدم رصيداً وهمياً قدره 1000 USDT وأسعار OKX المباشرة:

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Strategy AgentStrategy
```

</div>

إذا كانت OKX محجوبة، يتوقف الأمر برسالة `STOPPED`. إذا سبق أن شغّلت الواجهة مرة، فستتوفر أثناء التداول التجريبي على العنوان نفسه، لذلك أوقف `ui.ps1` أولاً.

## الإيقاف

اضغط `Ctrl+C` في نافذة التشغيل. إذا أُغلقت النافذة وبقي البرنامج يعمل:

<div dir="ltr">

```powershell
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
```

</div>

## كيف يُتخذ القرار؟

<div dir="ltr">

```text
OKX candles -> analyst.py -> risk.py -> Freqtrade (dry run)
                  proposes     decides     simulates
                      \___________|___________/
                          journal.py records
```

</div>

- **المحلل** يرى الشموع فقط. لا يرى الرصيد ولا يستطيع إرسال أوامر.
- **إدارة المخاطر** تقبل الشراء أو ترفضه، ولا تمنع الخروج من صفقة أبداً.
- **عند أي خطأ** في الفحص أو السجل، يُرفض الشراء.
- **نسبة الثقة** هي نسبة الشروط المتحققة، وليست احتمال الربح.

حدود المخاطر في `okx_agent\risk.py`:

| الحد | القيمة |
|---|---|
| الصفقة الواحدة | 50 USDT |
| الصفقات المفتوحة | 2 |
| وقف الخسارة | 5% |
| الخسارة اليومية | 10 USDT |
| أقصى تراجع قبل منع الشراء | 50 USDT |
| الانتظار بعد خسارة في العملة نفسها | 12 ساعة |
| أدنى ثقة | 80% |

تُحسب الخسارة اليومية والتراجع من الصفقات المغلقة فقط.

## النتائج حتى الآن

من 17 يونيو إلى 30 نوفمبر 2026، على BTC وETH:

| | الصفقات | النتيجة |
|---|---|---|
| `EmaCrossDemo` | 49 | ‎-20.91 USDT |
| `AgentStrategy` | 103 | ‎-5.45 USDT |
| شراء 50 USDT من كل عملة والاحتفاظ بها | 2 | نحو ‎-9.3 USDT |

هذه فترة واحدة، ولا تثبت أن أي طريقة أفضل. لا تعدّل القواعد لتحسين هذه الأرقام ثم تعتمد عليها، بل اختبر أي تعديل على فترة لم تُستخدم من قبل.

## الأمان

- يفحص `safety.py` الإعداد النهائي قبل التشغيل، بما فيه متغيرات البيئة. ويرفض تعطيل `dry_run`، وأي مفاتيح، وأي منصة غير OKX، وأي سوق غير Spot.
- يمرر سكربت التداول `--dry-run` دائماً كقفل ثانٍ. لا تشغّل أمر `freqtrade trade` مباشرة، لأنه يتجاوز الفحص.
- يستبعد `.gitignore` كلمات المرور والبيانات وقواعد البيانات من Git.
- لا تضع مفاتيح API في أي ملف أو محادثة. وإن كانت لديك مفاتيح، فأبقِ صلاحية السحب معطّلة.

## الملفات

| المسار | المحتوى |
|---|---|
| `okx_agent\` | المحلل، والمخاطر، والسجل، والاستيراد، والأمان |
| `user_data\config.json` | إعداد Freqtrade |
| `user_data\strategies\` | الاستراتيجيات |
| `okx_agent\dashboard.py` و`dashboard\` | اللوحة |
| `okx_agent\replay.py` | آلة الزمن |
| `scripts\` | أوامر التشغيل |
| `tests\` | الاختبارات |
| `THIRD_PARTY.md` | تراخيص ما استُخدم من مشاريع أخرى |
| `user_data\decisions.sqlite` | سجل القرارات (لا يدخل Git) |

## مشكلات شائعة

| الرسالة | الحل |
|---|---|
| `STOPPED: OKX is not reachable` | شبكتك لا تصل إلى OKX. استخدم الملفات المنزّلة، واسأل مزوّد الإنترنت |
| `STOPPED: No .csv or .zip files` | ضع ملفات OKX في `okx_raw` |
| `no column for ...` | نزّلت Trades بدل Candlestick |
| `REFUSED: ...` | الإعداد غير آمن، والسبب مذكور في الرسالة |

</div>
