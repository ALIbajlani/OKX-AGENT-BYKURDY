'use strict';

const ar = language === 'ar';
const T = (arabic, english) => (ar ? arabic : english);
const locale = ar ? 'ar-EG-u-nu-latn' : 'en-GB';
const HOUR = 3600e3;

/* ---------- words ---------- */

const ABOVE_200 = [T('السعر فوق متوسط 200 ساعة', 'Price above its 200-hour average'), 'close', 'ema200'];
const WEEK_HIGH = [T('السعر أعلى من أعلى إغلاق في أسبوع', 'Price above the highest close of the week'), 'close', 'high168'];
// What each analyst checks, by the names it writes into the journal.
const CHECKS = {
  'rules-v1': {
    'price above EMA200': ABOVE_200,
    'EMA20 above EMA50': [T('متوسط 20 ساعة فوق متوسط 50 ساعة', '20-hour average above the 50-hour one'), 'ema20', 'ema50'],
    'RSI between 50 and 70': [T('قوة الحركة (RSI) بين 50 و70', 'Strength of the move (RSI) between 50 and 70'), 'rsi14'],
    'price above the last 20 closes': [T('السعر أعلى من آخر 20 ساعة', 'Price above the last 20 hours'), 'close', 'high20'],
    'volume above its 20-hour mean': [T('حجم التداول فوق معدل 20 ساعة', 'Trading volume above its 20-hour mean'), 'volume', 'volume20'],
  },
  'rules-v2': {
    'price above EMA200': ABOVE_200,
    'EMA200 above its value a day ago': [T('متوسط 200 ساعة أعلى مما كان قبل يوم', 'The 200-hour average is higher than a day ago'), 'ema200', 'ema200_day_ago'],
    'close above the highest close of the last 168 hours': WEEK_HIGH,
  },
  'regime-trend-v1': {
    'the market is rising': [T('السوق صاعد: السعر فوق متوسط 200 ساعة والمتوسط يرتفع', 'The market is rising: price above its 200-hour average, and that average climbs')],
    'close above the highest close of the last 168 hours': WEEK_HIGH,
  },
  'squeeze-breakout-v1': {
    'a squeeze in the last 12 hours': [T('هدوء غير معتاد في الأسعار خلال آخر 12 ساعة', 'An unusually quiet stretch in the last 12 hours')],
    'close above the upper band': [T('السعر خرج فوق حدّه الأعلى المعتاد', 'Price broke above its usual upper bound'), 'close', 'upper20'],
    'volume at least 1.5 times its 24-hour mean': [T('حجم التداول مرة ونصف معدل 24 ساعة على الأقل', 'Volume at least 1.5 times its 24-hour mean'), 'volume', 'volume24'],
    'a day\'s turnover at least half the usual': [T('تداول اليوم نصف المعتاد على الأقل', 'The day\'s trading is at least half the usual'), 'turnover24', 'turnover_usual'],
    'the market is not falling': [T('السوق ليس هابطاً', 'The market is not falling')],
  },
  // The committee: what its specialists found for buying, then what its bear and its critic objected.
  'committee-v1': {
    'new week high': WEEK_HIGH,
    '50-hour average above the 200-hour': [T('متوسط 50 ساعة فوق متوسط 200 ساعة', 'The 50-hour average is above the 200-hour one'), 'ema50', 'ema200'],
    'higher than a day ago': [T('السعر أعلى مما كان قبل يوم', 'Price higher than a day ago'), 'close', 'close24'],
    'market rising': [T('السوق صاعد', 'The market is rising')],
    'buyers closed the hours high': [T('الساعات أغلقت قرب أعلاها، أي أن المشترين أقوى', 'The hours closed near their tops, so buyers were stronger')],
    'volume above its 24-hour mean': [T('حجم التداول فوق معدل 24 ساعة', 'Volume above its 24-hour mean'), 'volume', 'volume24'],
    'a day\'s trading at least the usual': [T('تداول اليوم لا يقل عن المعتاد', 'The day\'s trading is at least the usual'), 'turnover24', 'turnover_usual'],
    'bear: stretched far above its long average': [T('المتشائم: السعر ابتعد كثيراً فوق متوسطه الطويل', 'Bear: the price is stretched far above its long average'), 'close', 'ema200', 'against'],
    'bear: the hour closed in the lower half of its range': [T('المتشائم: الساعة أغلقت في النصف الأدنى من مداها', 'Bear: the hour closed in the lower half of its range'), null, null, 'against'],
    'critic: an entry failed in the last three days': [T('الناقد: دخول سابق فشل خلال آخر ثلاثة أيام', 'Critic: an earlier entry failed in the last three days'), 'failed72', null, 'against'],
    'critic: its recent entries on this coin lost on average': [T('الناقد: دخولاته الأخيرة في هذه العملة خسرت في المتوسط', 'Critic: its recent entries on this coin lost on average'), null, null, 'against'],
  },
};
// The baseline's own three checks, then what funding said about the purchase.
// Crowded funding needs no line of its own: the check before it fails, with both numbers.
CHECKS['funding-trend-v1'] = {
  ...CHECKS['rules-v2'],
  'funding is known': [T('معدل التمويل معروف لهذه الساعة', 'The funding rate is known for this hour')],
  'the bet on a rise is not crowded': [T('الرهان على الصعود ليس مزدحماً (تمويل اليوم مقابل سقف الشهر، %)', 'The bet on a rise is not crowded (today\'s funding against the month\'s ceiling, %)'), 'funding_pct', 'funding_ceiling_pct'],
  'funding: not known for this hour': [T('التمويل: غير معروف لهذه الساعة، فلا شراء', 'Funding: not known for this hour, so nothing is bought'), null, null, 'against'],
  'funding: those betting on a fall are paying': [T('التمويل سالب: المراهنون على الهبوط هم من يدفعون', 'Funding is negative: those betting on a fall are the ones paying'), 'funding_pct', null, 'note'],
};
// The same shape with the second source: how far the swap stands above the coin.
CHECKS['basis-trend-v1'] = {
  ...CHECKS['rules-v2'],
  'basis is known': [T('الفرق بين سعر العقد وسعر العملة معروف لهذه الساعة', 'The gap between the swap and the coin is known for this hour')],
  'the swap is not dearer than usual': [T('العقد ليس أغلى من المعتاد (فرق اليوم مقابل سقف الشهر، %)', 'The swap is not dearer than usual (today\'s gap against the month\'s ceiling, %)'), 'basis_pct', 'basis_ceiling_pct'],
  'basis: not known for this hour': [T('الفرق بين العقد والعملة: غير معروف لهذه الساعة، فلا شراء', 'The gap between the swap and the coin: not known for this hour, so nothing is bought'), null, null, 'against'],
  'basis: the swap is cheaper than the coin': [T('العقد أرخص من العملة نفسها', 'The swap is cheaper than the coin itself'), 'basis_pct', null, 'note'],
};
// The baseline's checks, then a language model that may object. Its own sentence is shown under them.
CHECKS['adviser-trend-v1'] = {
  ...CHECKS['rules-v2'],
  'adviser was heard': [T('المستشار (نموذج ذكاء اصطناعي) أجاب', 'The adviser (an AI model) answered')],
  'adviser does not object': [T('المستشار لا يعترض على الشراء', 'The adviser does not object to the purchase')],
  'adviser: not heard': [T('المستشار لم يُسمع، فلا شراء', 'The adviser was not heard, so nothing is bought'), null, null, 'against'],
  'adviser: not asked': [T('لم يُسأل المستشار: طبقة المخاطر رفضت الشراء من دونه', 'The adviser was not asked: the risk layer refused the purchase without it'), null, null, 'against'],
};
const ADVISED = 'adviser-trend-v1';
// The exit study buys as the baseline does, so it shows the baseline's checks.
CHECKS['trail-exit-v1'] = CHECKS['time-exit-v1'] = CHECKS['rules-v2'];
// The same rule read from four-hour candles: its lengths are the same stretches of time.
CHECKS['rules-v2-4h'] = CHECKS['rules-v2'];
// Who the committee's meta-agent seated, by the name it writes first.
const TEAMS = {
  'team trend': T('فريق الاتجاه، لسوق صاعد هادئ', 'the trend team, for a rising, calm market'),
  'team cautious trend': T('فريق الاتجاه الحذر، لسوق صاعد متقلب', 'the cautious trend team, for a rising, wild market'),
};
// Why each analyst leaves a trade.
const SIGNALS = {
  'rules-v1': T('لأن السعر نزل تحت متوسط 50 ساعة', 'because the price fell below its 50-hour average'),
  'rules-v2': T('لأن السعر أغلق تحت أدنى إغلاق في يومين', 'because the price closed below its lowest close of two days'),
  'regime-trend-v1': T('لأن السعر تراجع عن قمة الأسبوع بمقدار حركة يوم معتاد، أو لأن السوق انقلب هابطاً', 'because the price fell a usual day\'s range below the week\'s top, or the market turned down'),
  'squeeze-breakout-v1': T('لأن السعر عاد تحت متوسط 20 ساعة', 'because the price closed back below its 20-hour average'),
  'funding-trend-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين', 'because the price closed below its lowest close of two days'),
  'basis-trend-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين', 'because the price closed below its lowest close of two days'),
  'adviser-trend-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين', 'because the price closed below its lowest close of two days'),
  'time-exit-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين', 'because the price closed below its lowest close of two days'),
  'rules-v2-4h': T('لأن شمعة 4 ساعات أغلقت تحت أدنى إغلاق في يومين', 'because a four-hour candle closed below the lowest close of two days'),
  'trail-exit-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين، أو تراجع عن قمة الأسبوع بمقدار حركة يوم معتاد', 'because the price closed below its lowest close of two days, or fell a usual day\'s range below the week\'s top'),
  'committee-v1': T('لأن السعر أغلق تحت أدنى إغلاق في يومين، أو لأن السوق انقلب هابطاً', 'because the price closed below its lowest close of two days, or the market turned down'),
};
const REFUSALS = {
  'confidence too low': T('الشروط المتحققة أقل من الحد المطلوب', 'Too few of the checks passed'),
  'cooling down after a loss': T('خسر في هذه العملة قبل قليل، فعليه الانتظار', 'It just lost on this coin, so it has to wait'),
  'already holding this pair': T('يملك هذه العملة الآن', 'It already holds this coin'),
  'too many open trades': T('بلغ أقصى عدد من الصفقات المفتوحة', 'Too many trades are open'),
  'daily loss limit reached': T('بلغ حد الخسارة اليومية', 'The daily loss limit was reached'),
  'drawdown limit reached': T('بلغ أقصى تراجع مسموح', 'The largest allowed drop was reached'),
  'stake outside the limit': T('المبلغ خارج الحد المسموح', 'The amount is outside the limit'),
  'pair not allowed': T('العملة غير مسموحة', 'This coin is not allowed'),
  'not a buy proposal': T('ليس اقتراح شراء', 'Not a proposal to buy'),
  'buying is switched off': T('الشراء موقوف بزر الإيقاف', 'Buying is switched off by the kill switch'),
  'market data has gaps': T('بيانات الأسعار ناقصة', 'The price data has gaps'),
  'total exposure over the limit': T('مجموع الصفقات المفتوحة يتجاوز الحد', 'All open trades together would pass the limit'),
  'the market moves too little to cover costs': T('حركة السوق اليومية المعتادة أصغر من أن تغطي التكاليف', 'The market\'s usual day is too small to cover the costs'),
  'stake above what this market allows': T('المبلغ أكبر مما يسمح به تقلب السوق الآن', 'The amount is more than this swinging market allows'),
  'linked pairs together over the limit': T('العملات المترابطة معاً تتجاوز حدّها', 'Coins that move together would pass their limit'),
  'proposal is stale or from the future': T('الاقتراح قديم أو توقيته خاطئ', 'The proposal is old or has a wrong time'),
};
const EXITS = {
  exit_signal: T('لأن قواعد المحلل قالت اخرج', 'because the analyst\'s rules said to leave'),
  stop_loss: T('لأن السعر وصل إلى وقف الخسارة', 'because the price reached the stop loss'),
  force_exit: T('لأن الاختبار انتهى', 'because the test ended'),
  gave_up: T('لأن المحلل تخلى عنها: مرّت المدة التي يمهلها ولم تتقدم عن سعر الشراء', 'because the analyst gave up on it: the time it allows had passed and the price was no higher than paid'),
};
const VERDICTS = {
  coin_flip: T('أقرب إلى رمي عملة معدنية: لا أفضلية واضحة للربح أو الخسارة.', 'Close to a coin flip: no clear edge either way.'),
  rarely_finishes: T('نادراً ما يصل السعر إلى الهدف أو إلى الوقف في هذه المدة.', 'The price rarely reaches the target or the stop in this time.'),
  leans_target: T('تميل قليلاً إلى بلوغ الهدف.', 'Leans a little toward the target.'),
  leans_stop: T('تميل قليلاً إلى الخسارة.', 'Leans a little toward the loss.'),
  strongly_target: T('تميل بوضوح إلى بلوغ الهدف.', 'Leans clearly toward the target.'),
  strongly_stop: T('تميل بوضوح إلى الخسارة.', 'Leans clearly toward the loss.'),
};

const OUTCOMES = {
  too_few_trades: ['wait', '', T('لا دليل كافٍ: صفقات الفترة المقفلة أقل من 30', 'Not enough evidence: fewer than 30 trades on the kept-aside period')],
  fails: ['no', 'loss', T('فشلت: خسرت في الفترتين', 'Failed: it lost on both periods')],
  good_only_on_seen: ['no', 'loss', T('فشلت على الأسعار الجديدة: ربحت في فترة الدراسة فقط', 'Failed on new prices: it gained only on the studied period')],
  inconsistent: ['wait', '', T('غير ثابتة: ربحت في المقفلة وخسرت قبلها', 'Inconsistent: it gained on the kept-aside period and lost before it')],
  may_be_chance: ['wait', '', T('قد تكون صدفة: ربحت في الفترتين، لكن متوسط الصفقة في المقفلة لا يتميّز عن الصفر', 'May be chance: it gained on both periods, but the average kept-aside trade cannot be told apart from zero')],
  few_studied: ['wait', '', T('لا دليل كافٍ: صفقات فترة الدراسة أقل من 30، فبقيت المقفلة مغلقة', 'Not enough evidence: fewer than 30 trades on the studied period, so the kept-aside one stayed closed')],
  fails_studied: ['no', 'loss', T('فشلت في الدراسة: خسرت حيث سُمح لها أن تدرس، فبقيت المقفلة مغلقة', 'Failed where it studied: it lost on the period it could study, so the kept-aside one stayed closed')],
  looks_ahead: ['no', 'loss', T('تنظر إلى المستقبل: ربحها في الدراسة غير حقيقي، فبقيت المقفلة مغلقة', 'Looks ahead: its gain on the studied period is not real, so the kept-aside one stayed closed')],
  unchecked: ['wait', '', T('لم تُفحص: صفقاتها الحديثة أقل من أن يُتحقق من أنها لا تنظر إلى المستقبل', 'Not checked: too few recent trades to verify that it does not look ahead')],
  may_look: ['wait', '', T('ربحت في الدراسة: يمكن فتح المقفلة لها مرة واحدة', 'Gained where it studied: the kept-aside period can be opened for it once')],
  candidate: ['yes', 'win', T('مرشحة للتجربة المباشرة، وليست دليلاً على الربح', 'Candidate for paper trading, not proof of profit')],
};
const CONDITIONS = {
  up: T('صاعد', 'rising'), down: T('هابط', 'falling'), flat: T('بلا اتجاه', 'sideways'),
  calm: T('هادئ', 'calm'), wild: T('متقلب', 'volatile'), unknown: T('غير معروف بعد', 'not known yet'),
};
const condition = (name) => name.split(', ').map((x) => CONDITIONS[x] ?? x).join(T(' و', ' and '));

/* ---------- numbers and elements ---------- */

const format = (options) => { const f = new Intl.NumberFormat(locale, options); return (x) => f.format(x); };
const whole = format({ maximumFractionDigits: 0 });
const plain = format({ maximumFractionDigits: 2 });
const signed = format({ minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' });
const percent = format({ style: 'percent', maximumFractionDigits: 0 });
const share2 = format({ style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2 });
const price2 = format({ minimumFractionDigits: 2, maximumFractionDigits: 2 });
// A coin priced in millionths of a dollar would show as 0.00: under one, keep the four digits that count.
const small = format({ maximumSignificantDigits: 4 });
const price = (x) => Math.abs(x) < 1 ? small(x) : price2(x);
const move = format({ style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' });
const signedPercent = format({ style: 'percent', maximumFractionDigits: 0, signDisplay: 'exceptZero' });
const date = (options) => { const f = new Intl.DateTimeFormat(locale, { timeZone: 'UTC', ...options }); return (x) => f.format(x); };
const day = date({ day: 'numeric', month: 'long' });
const dayYear = date({ day: 'numeric', month: 'long', year: 'numeric' });
const month = date({ month: 'long' });
const clock = date({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const moment = (x) => `${dayYear(x)}${T('، ', ', ')}${clock(x)}`;
const plural = (n, arabic, english) => {
  const form = new Intl.PluralRules(ar ? 'ar' : 'en').select(n);
  if (!ar) return `${whole(n)} ${form === 'one' ? english[0] : english[1]}`;
  if (form === 'one') return arabic[0];
  if (form === 'two') return arabic[1];
  return `${whole(n)} ${form === 'few' ? arabic[2] : form === 'many' ? arabic[3] : arabic[4] ?? arabic[0]}`;
};
const trades = (n) => plural(n, ['صفقة واحدة', 'صفقتين', 'صفقات', 'صفقة', 'صفقة'], ['trade', 'trades']);
const hoursText = (n) => plural(n, ['ساعة واحدة', 'ساعتين', 'ساعات', 'ساعة', 'ساعة'], ['hour', 'hours']);
const times = (n) => plural(n, ['مرة واحدة', 'مرتين', 'مرات', 'مرة', 'مرة'], ['time', 'times']);
// The mark keeps a number after the name on the Arabic side of it.
const coin = (pair) => pair.split('/')[0] + (ar ? '\u200f' : '');
const sum = (list, of) => list.reduce((total, x) => total + of(x), 0);

function put(node, attributes, children) {
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(name, value === true ? '' : value);
  }
  node.append(...children.flat(3).filter((x) => x !== null && x !== undefined && x !== false));
  return node;
}
const h = (tag, attributes, ...children) => put(document.createElement(tag), attributes, children);
const s = (tag, attributes, ...children) => put(document.createElementNS('http://www.w3.org/2000/svg', tag), attributes, children);
const icon = (name, look = '') => s('svg', { class: `i ${look}`, 'aria-hidden': 'true' }, s('use', { href: `#i-${name}` }));
const $ = (id) => document.getElementById(id);

/** Buttons where one is chosen. */
function segments(label, options, chosen, choose) {
  const group = h('div', { class: 'seg', role: 'group', 'aria-label': label });
  for (const [value, text] of options) {
    group.append(h('button', {
      type: 'button', 'aria-pressed': String(value === chosen),
      onclick: (event) => {
        for (const key of group.children) key.setAttribute('aria-pressed', String(key === event.currentTarget));
        choose(value);
      },
    }, text));
  }
  return group;
}

/* ---------- charts ---------- */

/** Text placed at a real side of a point. In Arabic the browser swaps what "start" means. */
function label(x, y, text, side = 'l', look = '') {
  const anchor = side === 'm' ? 'middle' : (side === 'l') !== ar ? 'start' : 'end';
  return s('text', { x, y, class: look, 'text-anchor': anchor, direction: ar ? 'rtl' : 'ltr' }, text);
}
function ticks(low, high, count) {
  const rough = (high - low) / count, size = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((x) => x * size).find((x) => x >= rough);
  const found = [];
  for (let x = Math.ceil(low / step) * step; x <= high + 1e-9; x += step) found.push(Math.abs(x) < 1e-9 ? 0 : x);
  return found;
}
const path = (points) => points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');

const redraws = new Map();
const watcher = new ResizeObserver((changes) => {
  for (const { target } of changes) if (target.clientWidth) redraws.get(target)?.();
});

/**
 * Time runs from left to right on both pages, as on OKX itself.
 * draw({svg, x, y, width}) adds the marks; near(time) returns the lines of the tooltip and its time.
 */
function chart({ title, height, times: [from, to], values: [low, high], side = 0, axis, marksOnTime, draw, near, press }) {
  const box = h('div', { class: 'chart' });
  const tip = h('div', { class: 'tip', hidden: true, 'aria-live': 'polite' });
  let at = null, view;
  const show = (time) => {
    const found = near(time);
    if (!found) return;
    at = found.time;
    tip.replaceChildren(...found.lines.map((line) => h('div', {}, line)));
    tip.hidden = false;
    const x = view.x(at), width = tip.offsetWidth;
    const start = x + 14 + width > box.clientWidth ? Math.max(0, x - width - 14) : x + 14;
    tip.style.transform = `translate(${start}px, 4px)`;
    view.cursor.setAttribute('x1', x); view.cursor.setAttribute('x2', x);
    view.cursor.removeAttribute('visibility');
  };
  const hide = () => { tip.hidden = true; view.cursor.setAttribute('visibility', 'hidden'); };
  const render = () => {
    if (!box.clientWidth) return;
    const width = box.clientWidth, before = 58, after = width > 620 ? side : 12, foot = 30, head = 14;
    const x = (time) => before + ((time - from) / (to - from)) * (width - before - after);
    const y = (value) => head + ((high - value) / (high - low)) * (height - head - foot);
    const svg = s('svg', {
      height, viewBox: `0 0 ${width} ${height}`, tabindex: near ? 0 : null, role: 'img', 'aria-label': title,
      onpointermove: (event) => near && show(from + ((event.clientX - svg.getBoundingClientRect().x - before) / (width - before - after)) * (to - from)),
      onpointerleave: hide, onblur: hide,
      onclick: () => press && at !== null && press(at),
      onkeydown: (event) => {
        const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (move && near) { event.preventDefault(); show((at ?? from) + (move * (to - from)) / 60, move); }
        if (event.key === 'Enter' && press && at !== null) press(at);
        if (event.key === 'Escape') hide();
      },
    });
    for (const value of ticks(low, high, height > 260 ? 5 : 4)) {
      svg.append(s('line', { x1: before, x2: width - after, y1: y(value), y2: y(value), class: value === 0 ? 'zero' : 'grid' }),
        label(before - 8, y(value) + 5, axis(value), 'r'));
    }
    for (const [time, text] of marksOnTime(width - before - after)) svg.append(label(x(time), height - 6, text, 'm'));
    const cursor = s('line', { y1: head, y2: height - foot, class: 'cursor', visibility: 'hidden' });
    view = { x, y, cursor };
    draw({ svg, x, y, width, wide: after > 12 });
    svg.append(cursor);
    box.querySelector(':scope > svg')?.remove();
    box.prepend(svg);
  };
  box.append(tip);
  redraws.set(box, render);
  watcher.observe(box);
  return box;
}

/** The middle of every month, or of every second one when there is no room. */
const months = (from, to) => (room) => {
  // A run longer than a year meets every month twice: there the mark says the year too.
  const found = [], long = to - from > 330 * 24 * HOUR;
  const start = new Date(from);
  for (let m = 0; ; m += 1) {
    const middle = Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + m, 15);
    if (middle > to) break;
    if (middle > from) found.push([middle, (long ? season : month)(middle)]);
  }
  if (!found.length) return [[from + (to - from) / 2, day(from + (to - from) / 2)]];
  const every = Math.ceil((found.length * (long ? 118 : 80)) / room);
  return found.filter((_, i) => i % every === 0);
};
const nearest = (list, time) => {
  let low = 0, high = list.length - 1;
  while (low < high) { const mid = (low + high) >> 1; if (list[mid] < time) low = mid + 1; else high = mid; }
  return low && time - list[low - 1] < list[low] - time ? low - 1 : low;
};
const margin = (values, share = 0.08) => {
  const low = Math.min(...values), high = Math.max(...values), more = (high - low || 1) * share;
  return [low - more, high + more];
};

/* ---------- the panes ---------- */

let data, selected, controls = { target: 0.05, hours: 72 };

/** The coins this run proposed. The journal keeps no coin list of a run, so of any other coin only that can be said. */
const proposed = () => [...new Set(data.decisions.map((d) => d.pair))];

function totals() {
  const bought = data.decisions.filter((d) => d.approved);
  const closed = bought.filter((d) => d.profit !== null);
  const result = [[data.start, 0]];
  for (const d of [...closed].filter((x) => x.closed).sort((a, b) => a.closed - b.closed)) {
    result.push([d.closed, result.at(-1)[1] + d.profit]);
  }
  // Holding is set beside the agent on the coins the agent proposed, not on every coin with prices.
  const pairs = proposed().map((pair) => data.prices[pair]).filter(Boolean);
  const steps = pairs.length ? Math.min(...pairs.map((p) => p.time.length)) : 0;
  const hold = Array.from({ length: steps }, (_, i) =>
    [pairs[0].time[i], sum(pairs, (p) => data.limits.max_stake * (p.close[i] / p.close[0] - 1))]);
  return {
    bought, closed, result, hold,
    refused: data.decisions.length - bought.length,
    wins: closed.filter((d) => d.profit > 0).length,
    total: sum(closed, (d) => d.profit),
  };
}

function answerPane(t) {
  const lost = t.total < 0, amount = plain(Math.abs(t.total));
  const outcome = lost ? T(`وخسر ${amount}\u00a0USDT`, `and lost ${amount}\u00a0USDT`) : T(`وربح ${amount}\u00a0USDT`, `and gained ${amount}\u00a0USDT`);
  const text = [T(`الفترة من ${dayYear(data.start)} إلى ${dayYear(data.end)}. `, `From ${dayYear(data.start)} to ${dayYear(data.end)}. `)];
  if (t.hold.length) {
    const held = t.hold.at(-1)[1], h1 = plain(Math.abs(held)), stake = `${whole(data.limits.max_stake)}\u00a0USDT`, coins = list(proposed().filter((pair) => data.prices[pair]).map(coin));
    text.push(T(`لو اشتريت ${stake} من كل عملة اقترحها (${coins}) واحتفظت بها، ${held < 0 ? 'لخسرت' : 'لربحت'} ${h1}\u00a0USDT. `,
      `Buying ${stake} of each coin it proposed (${coins}) and holding would have ${held < 0 ? 'lost' : 'gained'} ${h1}\u00a0USDT. `));
  }
  text.push(T('فترة واحدة لا تثبت أن أي طريقة أفضل.', 'One period does not prove that either way is better.'));
  if (t.closed.length) text.push(T(' الرقم بعد الرسوم فقط. قسم «سجل التجارب» يخصم أيضاً الانزلاق السعري، فنتيجته أدنى قليلاً.', ' This figure is after fees only. The Experiments section also takes off slippage, so its result is a little lower.'));
  return h('section', { class: 'lede two' },
    h('div', { class: 'said' }, h('h1', {}, T(`جرّب الوكيل ${trades(t.closed.length)} بمال وهمي، ${outcome}`, `The agent tried ${trades(t.closed.length)} with pretend money ${outcome}`)),
      h('p', {}, text)),
    runPicker());
}

/** A part that opens on request, and stays open when the page is drawn again. */
const openFolds = new Set();
const fold = (title, ...body) => h('details', { class: 'fold', open: openFolds.has(title), ontoggle: (event) => { if (event.currentTarget.open) openFolds.add(title); else openFolds.delete(title); } }, h('summary', {}, title), h('div', {}, body));

function flowPane(t) {
  const all = data.decisions.length || 1, passed = (100 * t.bought.length) / all, won = (100 * t.wins) / all;
  const [a, b] = [50 - passed / 2, 50 + passed / 2], full = 'var(--color-frame)', off = 'var(--color-tone)';
  const band = (...shapes) => s('svg', { class: 'band', viewBox: '0 0 100 100', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, shapes);
  const area = (points, fill) => s('polygon', { points, fill });
  const hours = Math.max(0, ...Object.values(data.prices).map((p) => p.hours));
  const step = (name, title, shape, value, text) => h('div', { class: 'step' },
    h('h3', { class: 'row' }, icon(name), title), shape, h('b', {}, value), h('p', { class: 'muted' }, text));
  return fold(T('كيف يصل الوكيل إلى قراره؟ خمس مراحل', 'How does the agent reach a decision? Five stages'), h('div', { class: 'flow' },
    step('candles', T('الأسعار', 'Prices'),
      band(Array.from({ length: 24 }, (_, i) => s('rect', { x: i * 4.17 + 0.8, width: 2.4, y: 22 + 18 * Math.sin(i * 1.7), height: 56, fill: 'var(--color-quiet)' }))),
      hours ? T(`${hoursText(hours)} لكل عملة`, `${hoursText(hours)} per coin`) : T('لا أسعار لهذه الفترة', 'No prices for this period'),
      T('أسعار OKX الحقيقية، محفوظة على جهازك.', 'Real prices from OKX, kept on your computer.')),
    step('eye', T('المحلل يقترح', 'Analyst'), band(area('0,0 100,0 100,100 0,100', full)),
      plural(data.decisions.length, ['اقتراح شراء واحد', 'اقتراحا شراء', 'اقتراحات شراء', 'اقتراح شراء', 'اقتراح شراء'], ['proposal to buy', 'proposals to buy']),
      data.decisions.some((d) => d.analyst === ADVISED)
        ? T('قواعد ثابتة تفحص شروطها كل ساعة، ومعها نموذج ذكاء اصطناعي مستشاراً: يعترض على الشراء فقط.', 'Fixed rules check their conditions every hour, and an AI model advises them: it can only object to a purchase.')
        : T('يفحص شروطه كل ساعة. هو قواعد ثابتة، وليس ذكاءً اصطناعياً.', 'Checks its conditions every hour. It is fixed rules, not an AI model.')),
    step('gate', T('المخاطر تقرر', 'Risk layer'),
      band(area(`0,0 100,${a} 100,${b} 0,100`, full), area(`0,0 100,0 100,${a}`, off), area(`0,100 100,100 100,${b}`, off)),
      T(`رفضت ${whole(t.refused)} وقبلت ${whole(t.bought.length)}`, `Refused ${whole(t.refused)}, accepted ${whole(t.bought.length)}`),
      T('حدود لا يستطيع المحلل تغييرها. وأي خطأ يعني الرفض.', 'Limits the analyst cannot change. Any error means no.')),
    step('sim', T('المحاكاة تنفذ', 'Simulation'), band(area(`0,${a} 100,${a} 100,${b} 0,${b}`, full)),
      T(`حتى ${whole(data.limits.max_stake)}\u00a0USDT وهمية للصفقة`, `Up to ${whole(data.limits.max_stake)} pretend USDT each`),
      T('لا يصل أي أمر إلى حسابك في OKX.', 'No order ever reaches your OKX account.')),
    step('book', T('السجل يحفظ', 'Journal'),
      band(area(`0,${a} 100,${a} 100,${a + won} 0,${a + won}`, 'var(--color-win)'), area(`0,${a + won} 100,${a + won} 100,${b} 0,${b}`, 'var(--color-danger)')),
      T(`${whole(t.wins)} رابحة و${whole(t.closed.length - t.wins)} خاسرة`, `${whole(t.wins)} won, ${whole(t.closed.length - t.wins)} lost`),
      T('كل قرار وسببه ونتيجته، وتجدها كلها في الجدول أعلاه.', 'Every decision, its reason and its result. All of them are in the table above.'))));
}

function totalPane(t) {
  const best = t.result.reduce((a, b) => (b[1] > a[1] ? b : a));
  const resultTimes = t.result.map((x) => x[0]), holdTimes = t.hold.map((x) => x[0]);
  const usdt = (x) => `${signed(x)}\u00a0USDT`;
  const picture = chart({
    title: T(`نتيجة الوكيل المتراكمة: ${usdt(t.total)}`, `Running result of the agent: ${usdt(t.total)}`),
    height: 330, side: 190, times: [data.start, data.end],
    values: margin([0, ...t.result.map((x) => x[1]), ...t.hold.map((x) => x[1])]),
    axis: whole, marksOnTime: months(data.start, data.end),
    draw: ({ svg, x, y, wide }) => {
      const steps = t.result.flatMap(([time, value], i) => (i ? [[x(time), y(t.result[i - 1][1])], [x(time), y(value)]] : [[x(time), y(value)]]));
      steps.push([x(data.end), y(t.total)]);
      svg.append(s('path', { d: path(t.hold.map(([a, b]) => [x(a), y(b)])), class: 'line other' }), s('path', { d: path(steps), class: 'line' }));
      if (best[1] > 0) {
        svg.append(s('circle', { cx: x(best[0]), cy: y(best[1]), r: 5, fill: 'var(--color-frame)' }),
          label(x(best[0]), y(best[1]) - 12, T(`أفضل لحظة ${usdt(best[1])}`, `Best moment ${usdt(best[1])}`), 'm', 'strong'));
      }
      if (!wide) return;
      const end = x(data.end) + 10;
      let mine = y(t.total) + 5;
      if (t.hold.length) {
        const other = y(t.hold.at(-1)[1]) + 5;
        if (Math.abs(mine - other) < 22) mine = other + (mine < other ? -22 : 22);
        svg.append(label(end, other, T(`الاحتفاظ ${usdt(t.hold.at(-1)[1])}`, `Holding ${usdt(t.hold.at(-1)[1])}`)));
      }
      svg.append(label(end, mine, T(`الوكيل ${usdt(t.total)}`, `Agent ${usdt(t.total)}`), 'l', 'strong'));
    },
    near: (time) => {
      const at = Math.min(Math.max(time, data.start), data.end);
      const mine = t.result[Math.max(0, resultTimes.findLastIndex((x) => x <= at))][1];
      const lines = [dayYear(at), T(`الوكيل: ${usdt(mine)}`, `Agent: ${usdt(mine)}`)];
      if (t.hold.length) { const held = t.hold[nearest(holdTimes, at)][1]; lines.push(T(`الاحتفاظ: ${usdt(held)}`, `Holding: ${usdt(held)}`)); }
      return { time: at, lines };
    },
  });
  const byMonth = new Map();
  for (const d of t.closed.filter((x) => x.closed)) {
    const key = season(d.closed), old = byMonth.get(key) ?? { count: 0, wins: 0, total: 0 };
    byMonth.set(key, { count: old.count + 1, wins: old.wins + (d.profit > 0), total: old.total + d.profit });
  }
  return fold(T('كيف تغيّرت النتيجة مع الوقت؟', 'How did the result change over time?'),
    h('div', { class: 'wrap muted' },
      h('span', { class: 'row' }, h('i', { class: 'sw solid' }), T('الوكيل، بعد الرسوم وقبل الانزلاق السعري، للصفقات المغلقة', 'The agent, after fees and before slippage, closed trades')),
      t.hold.length ? h('span', { class: 'row' }, h('i', { class: 'sw dash' }), T('شراء العملات نفسها والاحتفاظ بها، دون تكلفة', 'Buying the same coins and holding, without costs')) : null),
    picture,
    h('details', {}, h('summary', {}, T('الأرقام شهراً بشهر', 'The figures month by month')),
      h('table', {},
        h('thead', {}, h('tr', {}, [T('الشهر', 'Month'), T('الصفقات', 'Trades'), T('الرابحة', 'Won'), T('النتيجة USDT', 'Result USDT')].map((x, i) => h('th', { scope: 'col', class: i ? 'num' : null }, x)))),
        h('tbody', {}, [...byMonth].map(([name, m]) => h('tr', {}, h('th', { scope: 'row' }, name),
          h('td', { class: 'num' }, whole(m.count)), h('td', { class: 'num' }, whole(m.wins)), h('td', { class: `num ${m.total < 0 ? 'loss' : 'win'}` }, signed(m.total))))))));
}

let priceCoin = null;

/** One coin at a time: the keys choose it, and so does the decision opened in the table. */
function pricePane() {
  const pairs = Object.keys(data.prices);
  if (!pairs.length) return null;
  return fold(T('سعر كل عملة، وأين وقعت الصفقات عليه', 'The price of each coin, and where the trades fell on it'),
    h('div', { id: 'price-coins', 'data-pairs': pairs.join(' ') }, segments(T('العملة', 'Coin'), pairs.map((pair) => [pair, coin(pair)]), null, (pair) => { priceCoin = pair; paintPrices(); })),
    h('div', { id: 'price-body' }));
}

function paintPrices() {
  const place = $('price-body');
  if (!place) return;
  const pairs = $('price-coins').dataset.pairs.split(' '), pair = pairs.includes(priceCoin) ? priceCoin : pairs[0], p = data.prices[pair];
  [...$('price-coins').firstChild.children].forEach((key, i) => key.setAttribute('aria-pressed', String(pairs[i] === pair)));
  for (const old of place.querySelectorAll('.chart')) { watcher.unobserve(old); redraws.delete(old); }
  const offered = data.decisions.filter((d) => d.pair === pair), own = offered.filter((d) => d.approved && d.profit !== null);
  const total = sum(own, (d) => d.profit), at = (i) => p.close[i] / p.close[0] - 1, change = at(p.close.length - 1);
  const byTime = own.map((d) => d.time);
  const picture = chart({
    title: T(`تغيّر سعر ${coin(pair)}: ${signedPercent(change)}`, `Change in the price of ${coin(pair)}: ${signedPercent(change)}`),
    height: 300, times: [data.start, data.end], values: margin(p.close.map((_, i) => at(i)), 0.06), axis: signedPercent, side: 12, marksOnTime: months(data.start, data.end),
    draw: ({ svg, x, y }) => {
      svg.append(s('path', { d: path(p.time.map((time, i) => [x(time), y(at(i))])), class: 'line price' }));
      for (const d of [...own].sort((a, b) => (a.id === selected?.id) - (b.id === selected?.id))) {
        const cx = x(d.time), cy = y(at(nearest(p.time, d.time))), up = d.profit > 0, k = up ? -1 : 1;
        svg.append(s('path', { d: `M${cx - 7} ${cy - 5 * k}h14L${cx} ${cy + 8 * k}z`, class: `mark ${up ? 'up' : 'down'}${selected?.id === d.id ? ' on' : ''}` }));
      }
    },
    near: own.length ? (time) => {
      const d = own[nearest(byTime, time)];
      return { time: d.time, lines: [moment(d.time), `${d.profit > 0 ? T('ربح', 'Won') : T('خسارة', 'Lost')} ${signed(d.profit)}\u00a0USDT`, T('اضغط لترى السبب', 'Press to see why')] };
    } : null,
    press: (time) => { const d = own.find((x) => x.time === time); if (d) select(d, true); },
  });
  place.replaceChildren(
    h('p', {}, h('b', {}, offered.length ? T(`${coin(pair)}: ${trades(own.length)}، والنتيجة ${signed(total)}\u00a0USDT`, `${coin(pair)}: ${trades(own.length)}, result ${signed(total)}\u00a0USDT`)
      : T(`${coin(pair)}: لا اقتراحات لهذه العملة في هذا التشغيل`, `${coin(pair)}: no proposals for this coin in this run`))),
    ...(own.length ? [h('div', { class: 'wrap muted' }, T('الخط هو السعر، وكل علامة صفقة:', 'The line is the price, each mark is a trade:'),
      h('span', { class: 'row' }, icon('win', 'win'), T('رابحة', 'won')), h('span', { class: 'row' }, icon('loss', 'loss'), T('خاسرة', 'lost')))] : []),
    picture);
}

/** A heading that sorts its table, and the marks that say how it is sorted. */
const sortHead = (filter, fill) => (by, text, look) => h('th', { scope: 'col', class: look, 'data-by': by }, h('button', {
  type: 'button', onclick: () => { filter.down = filter.by === by ? !filter.down : by !== 'strategy'; filter.by = by; fill(); },
}, text, h('span', { 'aria-hidden': 'true' })));
function markSorted(heads, filter) {
  for (const cell of heads.querySelectorAll('[data-by]')) {
    const on = cell.dataset.by === filter.by;
    cell.setAttribute('aria-sort', on ? (filter.down ? 'descending' : 'ascending') : 'none');
    cell.querySelector('span').textContent = on ? (filter.down ? ' ▾' : ' ▴') : '';
  }
}

const listFilter = { result: 'all', pair: 'all', by: 'time', down: true }, experimentFilter = { kind: 'all', by: 'id', down: true };

function listPane() {
  const filter = listFilter;
  if (!proposed().includes(filter.pair)) filter.pair = 'all'; // another run may not have that coin
  const kinds = { all: () => true, won: (d) => d.profit > 0, lost: (d) => d.profit !== null && d.profit <= 0, refused: (d) => !d.approved };
  const body = h('tbody', {}), count = h('p', { class: 'muted', role: 'status' });
  const fill = () => {
    const rows = data.decisions.filter((d) => kinds[filter.result](d) && (filter.pair === 'all' || d.pair === filter.pair));
    const empty = filter.down ? -Infinity : Infinity;
    rows.sort((a, b) => ((b[filter.by] ?? empty) - (a[filter.by] ?? empty) || b.time - a.time) * (filter.down ? 1 : -1));
    markSorted(heads, filter);
    count.textContent = rows.length ? T(`${whole(rows.length)} من ${whole(data.decisions.length)}`, `${whole(rows.length)} of ${whole(data.decisions.length)}`)
      : T('لا قرارات بهذا الاختيار. اختر «الكل».', 'No decisions match. Choose "All".');
    body.replaceChildren(...rows.map((d) => {
      const [name, look, text] = !d.approved ? ['no', 'muted', T('رُفض', 'Refused')] : d.profit === null ? ['wait', '', T('مفتوحة', 'Open')]
        : d.profit > 0 ? ['win', 'win', T('ربح', 'Won')] : ['loss', 'loss', T('خسارة', 'Lost')];
      return h('tr', { 'data-id': d.id, 'aria-selected': String(selected?.id === d.id), onclick: () => select(d) },
        h('td', {}, h('button', { type: 'button', class: 'open' }, moment(d.time))), h('td', {}, coin(d.pair)),
        h('td', {}, h('span', { class: `row ${look}` }, icon(name), text)), h('td', { class: `num ${look}` }, d.profit === null ? '' : signed(d.profit)));
    }));
  };
  const head = sortHead(filter, fill);
  const heads = h('tr', {}, head('time', T('الوقت (UTC)', 'Time (UTC)')), h('th', { scope: 'col' }, T('العملة', 'Coin')),
    h('th', { scope: 'col' }, T('القرار', 'Decision')), head('profit', 'USDT', 'num'));
  fill();
  return h('section', { class: 'list' },
    h('h2', {}, T('كل قرار اتخذه', 'Every decision it made')),
    h('div', { class: 'wrap' },
      segments(T('النتيجة', 'Result'), [['all', T('الكل', 'All')], ['won', T('رابحة', 'Won')], ['lost', T('خاسرة', 'Lost')], ['refused', T('مرفوضة', 'Refused')]], filter.result, (x) => { filter.result = x; fill(); }),
      h('select', { 'aria-label': T('العملة', 'Coin'), onchange: (e) => { filter.pair = e.target.value; fill(); } },
        h('option', { value: 'all' }, T('كل العملات', 'All coins')), proposed().map((x) => h('option', { value: x, selected: x === filter.pair }, coin(x)))), count),
    h('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': T('القرارات', 'Decisions') }, h('table', {}, h('caption', { class: 'only-read' }, T('القرارات', 'Decisions')), h('thead', {}, heads), body)));
}

function select(decision, move) {
  selected = decision;
  priceCoin = decision.pair;
  for (const row of document.querySelectorAll('[data-id]')) {
    const on = Number(row.dataset.id) === decision.id;
    row.setAttribute('aria-selected', String(on));
    if (on && move) row.scrollIntoView({ block: 'nearest' });
  }
  paintPrices();
  const pane = $('detail');
  pane.replaceChildren(...detail(decision));
  if (move) { pane.scrollIntoView({ block: 'start' }); pane.focus({ preventScroll: true }); }
  runReplay();
}

function detail(d) {
  const amount = d.profit === null ? '' : plain(Math.abs(d.profit)), after = d.closed ? hoursText(Math.max(1, Math.round((d.closed - d.time) / HOUR))) : '';
  let story;
  if (!d.approved) story = T('اقترح المحلل الشراء، ورفضته طبقة المخاطر. لم يحدث شيء.', 'The analyst proposed to buy and the risk layer refused. Nothing happened.');
  else if (d.profit === null) story = T('اشترى بمال وهمي، والصفقة ما زالت مفتوحة.', 'It bought with pretend money and the trade is still open.');
  else {
    const why = (d.exit === 'exit_signal' && SIGNALS[d.analyst]) || EXITS[d.exit] || `(${d.exit})`;
    story = d.profit > 0 ? T(`اشترى بمال وهمي، وباع بعد ${after}، وربح ${amount}\u00a0USDT، ${why}.`, `It bought with pretend money, sold after ${after} and gained ${amount}\u00a0USDT, ${why}.`)
      : T(`اشترى بمال وهمي، وباع بعد ${after}، وخسر ${amount}\u00a0USDT، ${why}.`, `It bought with pretend money, sold after ${after} and lost ${amount}\u00a0USDT, ${why}.`);
  }
  // Funding rates and the prices of some coins are small fractions, so numbers under one keep four digits that count.
  const number = (name) => Math.abs(d.evidence[name]) < 1 ? small(d.evidence[name]) : format({ maximumFractionDigits: d.evidence[name] < 10000 ? 1 : 0 })(d.evidence[name]);
  // An analyst this page does not know is shown by the names it wrote itself.
  const known = Object.entries(CHECKS[d.analyst] ?? Object.fromEntries(d.passed.map((x) => [x, [x]])));
  // Reasons to buy are checks that passed or not. Objections are listed only where one was raised.
  const unasked = d.passed.includes('adviser: not asked');
  const checks = known.filter(([key, x]) => !x[3] && !(unasked && key.startsWith('adviser '))), objections = known.filter(([key, x]) => x[3] && d.passed.includes(key));
  const count = checks.length, passed = checks.filter(([key]) => d.passed.includes(key)).length;
  const figures = (one, two) => one in d.evidence ? (two ? T(`${number(one)} مقابل ${number(two)}`, `${number(one)} against ${number(two)}`) : number(one)) : '';
  const team = TEAMS[d.passed[0]], e = d.evidence;
  // The adviser's own sentence, in the page's language where it gave one. It goes in as text, never as markup.
  const voiced = d.passed.map((x) => /^adviser (objects|says): (.*)$/.exec(x)).find(Boolean);
  const [english, arabic] = voiced ? voiced[2].split(' [ar] ') : [];
  const sentence = voiced ? h('li', {}, icon(voiced[1] === 'objects' ? 'no' : 'yes', voiced[1] === 'objects' ? 'loss' : 'win'),
    h('span', {}, voiced[1] === 'objects' ? T('اعتراض المستشار: ', 'The adviser objects: ') : T('قال المستشار: ', 'The adviser said: '), T(arabic || english, english))) : null;
  const debate = team && 'bull' in e ? h('p', {}, T(`اختار المدير ${team}. حجة الشراء وزنها ${plain(e.bull)}. خصم المتشائم ${plain(e.bear)} والناقد ${plain(e.critic)}، فصارت الثقة ${plain(d.confidence)}.`,
    `The meta-agent seated ${team}. The case for buying weighed ${plain(e.bull)}. The bear took off ${plain(e.bear)} and the critic ${plain(e.critic)}, which left a confidence of ${plain(d.confidence)}.`),
  e.remembered ? T(` اللجنة تتذكر ${whole(e.remembered)} من دخولاتها السابقة في هذه العملة.`, ` The committee remembers ${whole(e.remembered)} of its earlier entries on this coin.`) : null) : null;
  return [
    h('div', {}, h('h2', {}, T(`${coin(d.pair)}، ${moment(d.time)}`, `${coin(d.pair)}, ${moment(d.time)}`)), h('p', {}, story)),
    h('div', {}, h('h3', {}, T(`ماذا رأى المحلل؟ تحقق ${whole(passed)} من ${whole(count)}`, `What did the analyst see? ${whole(passed)} of ${whole(count)} passed`)),
      h('ul', { class: 'checks' }, checks.map(([key, [text, one, two]]) => {
        const ok = d.passed.includes(key);
        return h('li', {}, icon(ok ? 'yes' : 'no', ok ? 'win' : 'loss'), h('span', {}, text, h('span', { class: 'muted' }, ok ? T('، نعم', ': yes') : T('، لا', ': no'))),
          h('span', { class: 'num muted' }, figures(one, two)));
      }), objections.map(([, [text, one, two, kind]]) => h('li', {}, kind === 'note' ? icon('yes', 'win') : icon('no', 'loss'), h('span', {}, text), h('span', { class: 'num muted' }, one ? figures(one, two) : ''))), sentence),
      debate),
    h('div', { class: `verdict ${d.approved ? 'win' : 'loss'}` }, h('h3', { class: 'row' }, icon(d.approved ? 'yes' : 'no'),
      d.approved ? T('طبقة المخاطر: مقبول', 'Risk layer: accepted') : T('طبقة المخاطر: مرفوض', 'Risk layer: refused')),
    d.approved ? h('p', {}, T(`كل الحدود محترمة. أقصى خسارة مخططة نحو ${plain(data.limits.max_stake * (data.limits.stop_loss + data.cost))}\u00a0USDT.`, `Every limit was respected. Planned largest loss: about ${plain(data.limits.max_stake * (data.limits.stop_loss + data.cost))}\u00a0USDT.`))
      : d.refusals.map((x) => h('p', {}, REFUSALS[x] ?? x))),
    h('div', {}, h('h3', {}, T('آلة الزمن: ماذا كان يمكن أن يحدث؟', 'Time machine: what could have happened?')),
      h('p', { class: 'muted' }, T('تعيد 10,000 مستقبل محتمل مما عُرف قبل هذا القرار فقط. هذه محاكاة وليست توقعاً، ولا يستخدمها الوكيل.', 'It plays 10,000 possible futures using only what was known before this decision. A simulation, not a forecast, and the agent does not use it.')),
      h('div', { class: 'wrap', style: 'margin-block:12px' },
        h('span', { class: 'row' }, T('الهدف', 'Target'), segments(T('الهدف', 'Target'), data.replay.targets.map((x) => [x, signedPercent(x)]), controls.target, (x) => { controls.target = x; runReplay(); })),
        h('span', { class: 'row' }, T('المدة', 'Time'), segments(T('المدة', 'Time'), [[24, T('يوم', '1 day')], [72, T('3 أيام', '3 days')], [168, T('أسبوع', '1 week')]], controls.hours, (x) => { controls.hours = x; runReplay(); }))),
      h('div', { id: 'replay', 'aria-live': 'polite' })),
  ];
}

let question = 0;
async function runReplay() {
  const mine = ++question, place = $('replay'), { target, hours } = controls;
  place.setAttribute('aria-busy', 'true');
  if (!place.children.length) place.replaceChildren(h('p', { class: 'muted' }, T('تُحسب الآن…', 'Working it out…')));
  let found, problem;
  try {
    const answer = await fetch(`/api/replay?${new URLSearchParams({ id: selected.id, target, hours })}`);
    found = await answer.json();
    if (!answer.ok) problem = found.detail;
  } catch { problem = 'offline'; }
  if (mine !== question || !selected) return; // another run was chosen meanwhile
  place.setAttribute('aria-busy', 'false');
  if (problem) {
    place.replaceChildren(h('p', {}, {
      too_early: T('هذا القرار من أول أيام البيانات، ولا يسبقه 20 يوماً تكفي للمحاكاة. اختر قراراً أحدث.', 'This decision comes from the first days of the data, without the 20 days a simulation needs. Choose a later one.'),
      no_candles: T('لا توجد على جهازك أسعار لوقت هذا القرار.', 'Your computer has no prices for the time of this decision.'),
    }[problem] ?? T('توقف برنامج اللوحة. شغّله ثم حدّث الصفحة.', 'The dashboard program has stopped. Start it, then reload the page.')));
    return;
  }
  place.replaceChildren(...replayView(found, target, hours));
}

function replayView({ simulated: m, history, actual, stake }, target, hours) {
  const stop = data.limits.stop_loss;
  const part = (look, share, text) => h('span', { class: 'row' }, h('i', { class: `sw ${look}` }), `${text} ${percent(share)}`);
  const money = (gain) => `${signed(gain * stake)}\u00a0USDT`;
  const levels = m.bands, last = selected.time + hours * HOUR;
  const at = (i) => selected.time + (i + 1) * HOUR;
  const values = [-stop, target, ...levels[0].map((x) => x - 1), ...levels[4].map((x) => x - 1), ...(actual?.path ?? []).map((x) => x - 1)];
  const area = (x, y, low, high) => `${path([[x(selected.time), y(0)], ...high.map((v, i) => [x(at(i)), y(v - 1)])])}${path([...low.map((v, i) => [x(at(i)), y(v - 1)]).reverse(), [x(selected.time), y(0)]]).replace('M', 'L')}Z`;
  const picture = chart({
    title: T('مدى الأسعار المحتملة وما حدث فعلاً', 'Range of possible prices and what really happened'),
    height: 270, side: 12, times: [selected.time, last], values: margin(values, 0.05), axis: signedPercent,
    marksOnTime: (room) => Array.from({ length: hours / 24 }, (_, i) => i + 1).filter((x) => hours / 24 < 7 || room > 500 || x % 2).map((x) => [selected.time + (x - 0.5) * 24 * HOUR, T(`اليوم ${x}`, `Day ${x}`)]),
    draw: ({ svg, x, y }) => {
      svg.append(s('path', { d: area(x, y, levels[0], levels[4]), class: 'fan1' }), s('path', { d: area(x, y, levels[1], levels[3]), class: 'fan2' }),
        s('path', { d: path([[x(selected.time), y(0)], ...levels[2].map((v, i) => [x(at(i)), y(v - 1)])]), class: 'line mid' }));
      for (const [value, look, text] of [[target, 't', T('الهدف', 'Target')], [-stop, 's', T('وقف الخسارة', 'Stop loss')]]) {
        svg.append(s('line', { x1: x(selected.time), x2: x(last), y1: y(value), y2: y(value), class: `level ${look}` }), label(x(selected.time) + 6, y(value) + (look === 't' ? -6 : 18), text, 'l'));
      }
      if (actual) svg.append(s('path', { d: path([[x(selected.time), y(0)], ...actual.path.map((v, i) => [x(at(i)), y(v - 1)])]), class: 'line' }));
    },
    near: (time) => {
      const i = Math.min(hours - 1, Math.max(0, Math.round((time - selected.time) / HOUR) - 1)), exact = format({ style: 'percent', maximumFractionDigits: 1, signDisplay: 'exceptZero' });
      const lines = [moment(at(i)), T(`90% من المحاكاة بين ${exact(levels[0][i] - 1)} و${exact(levels[4][i] - 1)}`, `90% of replays between ${exact(levels[0][i] - 1)} and ${exact(levels[4][i] - 1)}`)];
      if (actual) lines.push(T(`ما حدث: ${exact(actual.path[i] - 1)}`, `What happened: ${exact(actual.path[i] - 1)}`));
      return { time: at(i), lines };
    },
  });
  const real = actual && (actual.target ? T('وصل السعر إلى الهدف أولاً', 'the price reached the target first') : actual.stop ? T('وصل السعر إلى وقف الخسارة أولاً', 'the price reached the stop loss first') : T('لم يصل السعر إلى أي منهما', 'the price reached neither'));
  return [
    h('p', {}, h('strong', {}, VERDICTS[m.verdict]), ' ', T(`متوسط النتيجة بعد التكلفة ${money(m.gain)} للصفقة.`, `Average result after costs: ${money(m.gain)} per trade.`)),
    h('div', { class: 'odds', 'aria-hidden': 'true' }, [['t', m.target], ['s', m.stop], ['n', m.neither]].map(([look, share]) => h('i', { class: look, style: `flex:${share}` }))),
    h('div', { class: 'wrap' }, part('t', m.target, T('الهدف أولاً', 'Target first')), part('s', m.stop, T('الخسارة أولاً', 'Loss first')), part('n', m.neither, T('لا هذا ولا ذاك', 'Neither'))),
    picture,
    h('div', { class: 'wrap muted' }, h('span', { class: 'row' }, h('i', { class: 'sw fan' }), T('المدى المحتمل', 'Possible range')),
      actual ? h('span', { class: 'row' }, h('i', { class: 'sw solid' }), T('السعر الحقيقي بعد القرار', 'The real price after the decision')) : null),
    h('p', { style: 'margin-block-start:12px' },
      actual ? T(`في الواقع ${real}. `, `In reality ${real}. `) : T('لا توجد أسعار كافية بعد هذا القرار لمعرفة ما حدث. ', 'There are not enough prices after this decision to see what happened. '),
      history ? T(`وقبل هذا القرار قُبلت اقتراحات مشابهة ${times(history.count)}: الهدف أولاً ${whole(history.target)}، والخسارة أولاً ${whole(history.stop)}، ولا هذا ولا ذاك ${whole(history.neither)}.`, `Before this decision, similar proposals were accepted ${times(history.count)}: target first ${whole(history.target)}, loss first ${whole(history.stop)}, neither ${whole(history.neither)}.`) : null),
  ];
}

function limitsPane(t) {
  const l = data.limits, refusals = {};
  for (const d of data.decisions) for (const x of d.refusals) refusals[x] = (refusals[x] ?? 0) + 1;
  const stopped = t.closed.filter((d) => d.exit === 'stop_loss').length;
  const rows = [
    [T('أقل نسبة شروط متحققة', 'Smallest share of passed checks'), percent(l.min_confidence), refusals['confidence too low']],
    [T('الانتظار بعد خسارة في العملة نفسها', 'Wait after a loss on the same coin'), hoursText(l.cooldown_hours), refusals['cooling down after a loss']],
    [T('الصفقات المفتوحة معاً', 'Trades open at once'), whole(l.max_open_trades), (refusals['too many open trades'] ?? 0) + (refusals['already holding this pair'] ?? 0)],
    [T('مبلغ الصفقة', 'Amount of one trade'), `${whole(l.max_stake)}\u00a0USDT`, refusals['stake outside the limit']],
    [T('مجموع الصفقات المفتوحة', 'All open trades together'), `${whole(l.max_exposure)}\u00a0USDT`, refusals['total exposure over the limit']],
    [T('حركة اليوم المعتادة، لتغطي التكاليف', 'Usual day\'s range, to cover the costs'), T(`${percent(l.least_reach)} على الأقل`, `at least ${percent(l.least_reach)}`), refusals['the market moves too little to cover costs']],
    [T('المبلغ حسب تقلب السوق', 'Amount for how much the market swings'), T(`من ${whole(l.min_stake)} إلى ${whole(l.max_stake)}\u00a0USDT`, `${whole(l.min_stake)} to ${whole(l.max_stake)}\u00a0USDT`), refusals['stake above what this market allows']],
    [T('العملات المترابطة معاً', 'Coins that move together'), `${whole(l.max_linked_exposure)}\u00a0USDT`, refusals['linked pairs together over the limit']],
    [T('الخسارة في اليوم', 'Loss in one day'), `${whole(l.max_daily_loss)}\u00a0USDT`, refusals['daily loss limit reached']],
    [T('التراجع عن أفضل نتيجة', 'Drop from the best result'), `${whole(l.max_drawdown)}\u00a0USDT`, refusals['drawdown limit reached']],
  ].map(([a, b, c]) => [a, b, c ?? 0]).sort((a, b) => b[2] - a[2]);
  const most = Math.max(1, ...rows.map((x) => x[2]));
  return h('section', { class: 'limits' }, h('h2', {}, T('الحدود التي تحميك، وكم مرة منعت الشراء', 'The limits, and how often each one stopped a purchase')),
    h('table', {}, h('caption', { class: 'only-read' }, T('حدود المخاطر', 'Risk limits')), h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, T('الحد', 'Limit')), h('th', { scope: 'col' }, T('القيمة', 'Value')), h('th', { scope: 'col', class: 'num' }, T('منعت', 'Stopped')), h('td', {}))),
      h('tbody', {}, rows.map(([name, value, count]) => h('tr', {}, h('th', { scope: 'row' }, name), h('td', {}, h('bdi', {}, value)),
        h('td', { class: 'num' }, whole(count)), h('td', { class: 'share', 'aria-hidden': 'true' }, h('i', { style: `width:${(100 * count) / most}%` })))))),
    h('p', { class: 'muted', style: 'margin-block-start:12px' }, T(`قد يمنع الاقتراح الواحد أكثر من حد. ووقف الخسارة عند ${percent(l.stop_loss)} أغلق ${trades(stopped)}.`, `One proposal can be stopped by several limits. The stop loss at ${percent(l.stop_loss)} closed ${trades(stopped)}.`)));
}

const VOLUMES = { thin: T('ضعيف', 'thin'), usual: T('معتاد', 'usual'), heavy: T('كثيف', 'heavy'), unknown: T('غير معروف بعد', 'not known yet') };

/** What OKX Intelligence computed from the candles and the trade files, at the newest candle on this computer. */
function marketPane() {
  const market = data.market;
  if (!market) return null;
  const days = Math.floor(market.behind_hours / 24), taken = Date.parse(market.taken);
  const change = (x) => x === null || x === undefined ? h('td', { class: 'num' }, '—') : h('td', { class: `num ${x < 0 ? 'loss' : x > 0 ? 'win' : ''}` }, h('bdi', { dir: 'ltr' }, move(x)));
  const heads = [[T('العملة', 'Coin')], [T('السعر USDT', 'Price USDT'), 'num'], [T('في 24 ساعة', 'In 24 hours'), 'num'], [T('في 7 أيام', 'In 7 days'), 'num'],
    [T('الاتجاه', 'Trend')], [T('التقلب', 'Swings')], [T('حجم التداول', 'Volume')], [T('نصيب المشترين', 'Buyers\' share'), 'num']];
  return h('section', {}, h('h2', {}, T('السوق: كيف كان عند آخر شمعة؟', 'The market: how was it at the newest candle?')),
    h('p', {}, T(`هذه الأرقام محسوبة من ملفات OKX على جهازك، حتى ${moment(taken)} بتوقيت UTC. لا شيء منها نصيحة.`,
      `These numbers are computed from the OKX files on this computer, up to ${moment(taken)} UTC. None of them is advice.`)),
    market.behind_hours > 3 ? h('p', { class: 'row loss' }, icon('wait'), T(`صورة من الماضي: عمرها ${days > 1 ? `${whole(days)} يوماً` : hoursText(market.behind_hours)}. لا تصلح لقرار الآن، وتتحدث حين تُنزَّل شموع أحدث أو يتوفر اتصال مباشر بـOKX.`,
      `A picture of the past: it is ${days > 1 ? `${whole(days)} days` : hoursText(market.behind_hours)} old. It is no ground for a decision now, and is renewed when newer candles are downloaded or OKX can be reached.`)) : null,
    h('div', { class: 'wide', tabindex: 0, role: 'region', 'aria-label': T('صورة السوق', 'Market picture') },
      h('table', {}, h('caption', { class: 'only-read' }, T('صورة السوق', 'Market picture')),
        h('thead', {}, h('tr', {}, heads.map(([text, look]) => h('th', { scope: 'col', class: look }, text)))),
        h('tbody', {}, Object.values(market.pairs).map((p) => p.price === null || p.price === undefined
          ? h('tr', {}, h('th', { scope: 'row' }, h('bdi', {}, p.pair)), h('td', { colspan: 7 }, T('لا بيانات صالحة لهذه العملة.', 'No usable data for this coin.')))
          : h('tr', {}, h('th', { scope: 'row' }, h('bdi', {}, p.pair)), h('td', { class: 'num' }, price(p.price)), change(p.change['24h']), change(p.change['7d']),
            h('td', {}, CONDITIONS[p.trend.label] ?? p.trend.label), h('td', {}, CONDITIONS[p.volatility.label] ?? p.volatility.label),
            h('td', {}, VOLUMES[p.volume.label] ?? p.volume.label, p.volume.against_usual ? h('span', { class: 'muted' }, T(` (${plain(p.volume.against_usual)} من يوم معتاد)`, ` (${plain(p.volume.against_usual)} of a usual day)`)) : null),
            h('td', { class: 'num' }, p.flow ? percent(p.flow.bought_share_24h) : '—')))))),
    h('p', { class: 'muted' }, T('نصيب المشترين: نسبة حجم الصفقات التي بادر فيها المشتري خلال 24 ساعة، من ملفات Trades. فوق النصف يعني أن المستعجلين كانوا مشترين أكثر. تظهر شرطة حيث لا ملفات صفقات لذلك اليوم.',
      'Buyers\' share: the part of 24 hours of volume where the buyer was the one in a hurry, from the Trades files. Above one half, the hurried were mostly buyers. A dash means no trade files cover that day.')));
}

const judged = (e) => e.test.trades !== undefined;
/** The verdict in two or three words: what stands before the reason. */
const outcome = (e) => { const [name, look, words] = OUTCOMES[e.verdict] ?? ['wait', '', e.verdict]; return { name, look, words, brief: words.split(/:|،|, /)[0] }; };
const money = (x) => h('td', { class: `num ${x < 0 ? 'loss' : x > 0 ? 'win' : ''}` }, signed(x));

let experiment = null;

/** One line an experiment; the opened one stands beside the list. */
function experimentsList() {
  const all = data.experiments, filter = experimentFilter;
  const value = { id: (e) => e.id, strategy: (e) => e.strategy, train: (e) => e.train.profit, trades: (e) => e.train.trades, test: (e) => e.test.profit };
  const body = h('tbody', {}), count = h('p', { class: 'muted', role: 'status' });
  const fill = () => {
    const of = value[filter.by], empty = filter.down ? -Infinity : Infinity;
    const rows = all.filter((e) => filter.kind === 'all' || outcome(e).name === filter.kind);
    rows.sort((a, b) => (filter.by === 'strategy' ? of(b).localeCompare(of(a)) : (of(b) ?? empty) - (of(a) ?? empty)) * (filter.down ? 1 : -1) || b.id - a.id);
    markSorted(heads, filter);
    count.textContent = rows.length ? T(`${whole(rows.length)} من ${whole(all.length)}`, `${whole(rows.length)} of ${whole(all.length)}`) : T('لا تجارب بهذا الحكم. اختر «الكل».', 'No experiment has this verdict. Choose "All".');
    body.replaceChildren(...rows.map((e) => {
      const { name, look, brief } = outcome(e);
      return h('tr', { 'data-experiment': e.id, 'aria-selected': String(e.id === experiment), onclick: () => openExperiment(e) },
        h('td', { class: 'num' }, whole(e.id)), h('td', {}, h('button', { type: 'button', class: 'open' }, h('bdi', {}, e.strategy))),
        money(e.train.profit), h('td', { class: 'num' }, whole(e.train.trades)),
        judged(e) ? money(e.test.profit) : h('td', { class: 'num muted' }, T('مغلقة', 'closed')),
        h('td', {}, h('span', { class: `row ${look}` }, icon(name), brief)));
    }));
  };
  const head = sortHead(filter, fill);
  const heads = h('tr', {}, head('id', T('رقم', 'No.'), 'num'), head('strategy', T('الاستراتيجية', 'Strategy')), head('train', T('الدراسة USDT', 'Studied USDT'), 'num'),
    head('trades', T('صفقات الدراسة', 'Studied trades'), 'num'), head('test', T('المقفلة USDT', 'Kept-aside USDT'), 'num'), h('th', { scope: 'col' }, T('الحكم', 'Verdict')));
  fill();
  return h('section', { class: 'list wider' }, h('h2', {}, T('كل تجربة وحكمها', 'Every experiment and its verdict')),
    h('div', { class: 'wrap' }, segments(T('الحكم', 'Verdict'), [['all', T('الكل', 'All')], ['yes', T('مرشّحة', 'Candidate')], ['no', T('فشلت', 'Failed')], ['wait', T('لم تُحسم', 'Undecided')]], filter.kind, (x) => { filter.kind = x; fill(); }), count),
    h('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': T('التجارب', 'Experiments') }, h('table', {}, h('caption', { class: 'only-read' }, T('التجارب', 'Experiments')), h('thead', {}, heads), body)));
}

function openExperiment(e) {
  experiment = e.id;
  for (const row of document.querySelectorAll('[data-experiment]')) row.setAttribute('aria-selected', String(Number(row.dataset.experiment) === e.id));
  $('detail').replaceChildren(...experimentDetail(e));
}

function experimentDetail(e) {
  const newest = data.experiments.at(-1), { name: picture, look: colour, words } = outcome(e);
  const room = (x) => h('bdi', { dir: 'ltr' }, share2(x));
  // The kept-aside period of an idea is only named until it is opened for it.
  const shown = judged(e) ? e.test : e.train, markets = Object.entries(shown.market).sort((a, b) => b[1] - a[1]);
  return [
    h('div', { class: 'said' }, h('h2', {}, T(`التجربة ${whole(e.id)}: `, `Experiment ${whole(e.id)}: `), h('bdi', {}, e.strategy)),
      h('p', { class: `row ${colour}` }, icon(picture), h('b', {}, words)),
      h('p', {}, h('bdi', { dir: /[\u0600-\u06ff]/.test(e.change) ? 'rtl' : 'ltr' }, e.change)),
      e.parent ? h('p', { class: 'muted' }, T(`تعديل على التجربة ${whole(e.parent)}.`, `It changes experiment ${whole(e.parent)}.`)) : null,
      e.data === newest.data ? null : h('p', { class: 'muted' }, e.data ? T('قيست على أسعار غير أسعار أحدث تجربة، فلا تُقارن بها.', 'Measured on other prices than the newest experiment, so the two are not compared.') : T('لم تُسجَّل بصمة أسعارها.', 'The fingerprint of its prices was not recorded.'))),
    h('div', {}, h('h3', {}, T('ما مدى متانة النتيجة؟', 'How solid is the result?')),
      h('ul', { class: 'ranges' }, [[T('فترة الدراسة', 'Studied period'), e.train], [T('الفترة المقفلة', 'Kept-aside period'), e.test]].map(([name, part]) => {
        const edges = part.interval;
        const rate = (x) => h('bdi', { dir: 'ltr' }, share2(x)), side = part.paid ?? data.cost / 2; // what it paid a side; data.cost is the fee for both sides
        const line = (...parts) => h('span', { class: 'line' }, parts);
        // What the same trades would have needed, and what is left without the few best ones.
        const edge = part.breakeven, paid = `${plain(part.costs ?? 0)}\u00a0USDT`;
        const slipped = part.slippage === undefined ? T('، والانزلاق السعري غير محسوب فيها', ', slippage not counted') : T(`، منها ${plain(part.slippage)}\u00a0USDT انزلاق سعري`, `, ${plain(part.slippage)}\u00a0USDT of it slippage`);
        const cost = edge === null || edge === undefined ? null
          : edge <= 0 ? line(T(`دفعت ${paid} تكاليف${slipped}، وتخسر حتى لو كانت التكلفة صفراً.`, `It paid ${paid} in costs${slipped}, and loses even at no cost.`))
            : line(T(`دفعت ${paid} تكاليف${slipped}. تصبح النتيجة صفراً عند تكلفة `, `It paid ${paid} in costs${slipped}. The result is zero at a cost of `), rate(edge), T(' للجهة، وقد دفعت ', ' a side; it paid '), rate(side), '.',
              edge < side ? T(' أي أنها تخسر بما دفعته.', ' So it loses at what it paid.') : edge < 2 * side ? T(' لو تضاعفت التكلفة لخسرت.', ' At twice that cost it loses.') : null);
        // What one trade is worth, and what was gained for every USDT lost.
        const worth = part.expectancy === null || part.expectancy === undefined ? null : line(T('الصفقة الواحدة تساوي في المتوسط ', 'One trade is worth on average '), usdt(part.expectancy),
          part.profit_factor === null || part.profit_factor === undefined ? '.' : T(`، وربحت ${plain(part.profit_factor)}\u00a0USDT مقابل كل USDT خسرته.`, `, and it gained ${plain(part.profit_factor)}\u00a0USDT for every USDT it lost.`));
        const best = part.without_best === null || part.without_best === undefined ? null : line(T('دون أفضل 3 صفقات: ', 'Without its 3 best trades: '), usdt(part.without_best), '.');
        // The same result in equal stretches of time: a gain from one stretch alone is not a rule.
        const gained = (part.parts ?? []).filter((x) => x.profit > 0).length, count = (part.parts ?? []).length;
        const pieces = count && part.trades ? line(T(`على ${whole(count)} أجزاء متساوية من الزمن: `, `In ${whole(count)} equal stretches of time: `),
          part.parts.flatMap((x, i) => [i ? T('، ', ', ') : null, h('bdi', { dir: 'ltr' }, signed(x.profit))]), '\u00a0USDT. ',
          T(`ربحت في ${whole(gained)} من ${whole(count)}.`, `It gained in ${whole(gained)} of ${whole(count)}.`),
          part.profit > 0 && gained * 2 <= count ? T(' الربح جاء من جزء من الفترة فقط.', ' The gain came from only a part of the period.') : null) : null;
        const when = part.first ? line(h('span', { class: 'muted' }, T(`من ${dayYear(Date.parse(part.first))} إلى ${dayYear(Date.parse(part.last))}`, `${dayYear(Date.parse(part.first))} to ${dayYear(Date.parse(part.last))}`))) : null;
        // The command is given for the newest experiment alone: an older one was measured under other code or prices.
        if (part.trades === undefined) return h('li', {}, icon('lock'), h('span', {}, h('b', {}, name), when, line(e.verdict !== 'may_look'
          ? T('ما زالت مغلقة، وهذه الفكرة لم تكسب حق فتحها.', 'Still closed, and this idea has not earned a look at it.')
          : e === newest ? T('ما زالت مغلقة. هذه الفكرة كسبت حق فتحها مرة واحدة، بهذا الأمر في مجلد المشروع:', 'Still closed. This idea earned one look at it, with this command in the project folder:')
            : T('ما زالت مغلقة. ربحت هذه الفكرة في الدراسة وقت تسجيلها.', 'Still closed. This idea gained where it studied when it was recorded.')),
        e.verdict === 'may_look' && e === newest ? h('code', { class: 'command' }, `powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1 --judge ${e.id}`) : null));
        // A later look at the same period is held to more than the usual range.
        const held = part.chance === undefined ? null : line(T(`كانت هذه النظرة رقم ${whole(e.test_uses + 1)} إلى الفترة المقفلة، فتُرك للصدفة `, `This was look number ${whole(e.test_uses + 1)} at the kept-aside period, which left luck `), room(part.chance), T('.', ' of room.'),
          part.bar === null ? null : [T(' بهذا القدر لا يقل متوسط الصفقة عن ', ' With that little room an average trade is worth at least '), usdt(part.bar), '.', part.bar > 0 ? null : T(' وهذا لا يتجاوز الصفر.', ' That does not clear zero.')]);
        if (!edges) return h('li', {}, icon('wait'), h('span', {}, h('b', {}, name), when, line(part.trades < 30 ? T(`${trades(part.trades)} فقط. أقل من 30 صفقة لا تكفي لحساب مجال.`, `Only ${trades(part.trades)}. Fewer than 30 are too few to give a range.`)
          : T(`${trades(part.trades)}. لم يُحسب مجال الثقة في هذه التجربة.`, `${trades(part.trades)}. No range was computed for this experiment.`)), cost, worth, held, pieces));
        const beyond = edges[0] > 0 || edges[1] < 0;
        // At a later look the usual range can clear zero while what the idea is held to does not.
        const short = edges[0] > 0 && typeof part.bar === 'number' && part.bar <= 0;
        return h('li', {}, icon(short ? 'wait' : beyond ? (edges[0] > 0 ? 'yes' : 'no') : 'wait'), h('span', {}, h('b', {}, name), when,
          line(trades(part.trades), '. ', T('متوسط الصفقة بين ', 'An average trade lies between '), h('bdi', { dir: 'ltr' }, signed(edges[0])), T(' و', ' and '), usdt(edges[1]), '. ',
            short ? T('المجال المعتاد فوق الصفر، لكنه لا يكفي في نظرة لاحقة.', 'The usual range is above zero, but that is not enough at a later look.')
              : beyond ? (edges[0] > 0 ? T('المجال كله فوق الصفر.', 'The whole range is above zero.') : T('المجال كله تحت الصفر.', 'The whole range is below zero.')) : T('المجال يشمل الصفر، فالنتيجة قد تكون صدفة.', 'The range includes zero, so the result may be chance.')), held, cost, worth, best, pieces));
      }))),
    h('div', {},
      fold(judged(e) ? T('حسب حالة السوق، في الفترة المقفلة', 'By market condition, on the kept-aside period') : T('حسب حالة السوق، في فترة الدراسة', 'By market condition, on the studied period'),
        h('table', {}, h('caption', { class: 'only-read' }, T('حسب حالة السوق', 'By market condition')), h('thead', {}, h('tr', {}, [[T('حالة السوق', 'Market condition')], [T('من الوقت', 'Of the time'), 'num'], [T('الصفقات', 'Trades'), 'num'], ['USDT', 'num']].map(([text, look]) => h('th', { scope: 'col', class: look }, text)))),
          h('tbody', {}, markets.map(([name, share]) => {
            const got = shown.by_condition[name] ?? { trades: 0, profit: 0 };
            return h('tr', {}, h('th', { scope: 'row' }, condition(name)), h('td', { class: 'num' }, percent(share)), h('td', { class: 'num' }, whole(got.trades)), money(got.profit));
          })))),
      fold(T('كيف يُحسب المجال، وما بصمة الأسعار؟', 'How is the range computed, and what is the fingerprint?'),
        h('p', {}, T('المجال يحوي متوسط الصفقة 95 مرة من 100 لو أُعيد سحب الصفقات نفسها. الصفقات ليست مستقلة تماماً، فالمجال الحقيقي أوسع.', 'The range holds the average trade 95 times in 100 if the same trades are drawn again. Trades are not fully independent, so the true range is wider.')),
        e.data ? h('p', {}, T('بصمة الأسعار المستخدمة: ', 'Fingerprint of the prices used: '), h('bdi', { dir: 'ltr' }, e.data), T('. تتغير إذا تغيّر أي سعر، ولا تُقارن تجربتان ببصمتين مختلفتين.', '. It changes if any price changes, and two experiments with different fingerprints are not compared.')) : null)),
  ];
}

/** What a safeguard recorded, in the page's language where the page knows the sentence; the program's own words otherwise. */
function recorded(what) {
  if (!ar) return h('bdi', { dir: 'ltr' }, what);
  const paper = /^(\w+) was not started: (.*)$/s.exec(what);
  if (paper) return [h('bdi', {}, paper[1]), ' لم تُشغَّل. ', why(paper[2])];
  const adviser = /^the adviser was not heard: (.*)$/s.exec(what);
  if (adviser) return ['لم يُسمع المستشار، فلم يُشترَ شيء. ', /anthropic package is not installed/.test(adviser[1]) ? 'حزمة anthropic غير مثبتة على هذا الحاسوب.' : /failed a moment ago/.test(adviser[1]) ? 'الخدمة فشلت قبل لحظة، فلم تُسأل من جديد.' : h('bdi', { dir: 'ltr' }, adviser[1])];
  const stop = /^something tried to set it to (.*)$/.exec(what);
  if (stop) return ['حاول شيء تغيير وقف الخسارة إلى ', h('bdi', { dir: 'ltr' }, stop[1]), '، ورُفض.'];
  return h('bdi', { dir: 'ltr' }, what);
}

function statusPane() {
  const answer = h('p', { role: 'status' });
  const check = h('button', { type: 'button', class: 'key', onclick: async () => {
    check.disabled = true; answer.textContent = T('يُفحص الآن…', 'Checking…');
    try {
      const { found: { reachable } } = await post('/api/okx', {});
      answer.textContent = reachable ? T('OKX متاحة لهذا البرنامج. يمكن تجربة التداول التجريبي المباشر.', 'This program can reach OKX. Live paper trading can be tried.')
        : T('لا يستطيع البرنامج الوصول إلى OKX من هذه الشبكة، حتى لو فتح موقعها في المتصفح.', 'This program cannot reach OKX from this network, even if its website opens in your browser.');
    } catch { answer.textContent = T('توقف برنامج اللوحة. شغّله ثم حدّث الصفحة.', 'The dashboard program has stopped. Start it, then reload the page.'); }
    check.disabled = false;
  } }, T('افحص الوصول إلى OKX', 'Check access to OKX'));
  const line = (name, look, title, text, more) => h('li', {}, icon(name, look), h('div', {}, h('h3', {}, title), h('p', { class: 'muted' }, text), more));
  return h('section', { class: 'works plate' }, h('h2', {}, T('ما الذي يعمل الآن؟', 'What works now?')), h('ul', { class: 'status' },
    line('yes', 'win', T('الاختبار على أسعار سابقة', 'Testing on past prices'), T('يعمل دون إنترنت، وهو مصدر كل ما في هذه الصفحة.', 'Works without the internet. It is where this page comes from.')),
    data.available.dry_run ? line('yes', 'win', T('التداول التجريبي المباشر', 'Live paper trading'), T('توجد قرارات مسجلة. اخترها من قائمة التشغيل في قسم القرارات.', 'It has recorded decisions. Choose it in the list of runs in the Decisions section.'))
      : line('wait', '', T('التداول التجريبي المباشر', 'Live paper trading'), T('لا قرارات له بعد. يبدأ بزر «ابدأ» في قسم الاستراتيجيات، ويحتاج إلى أسعار OKX المباشرة.', 'It has no decisions yet. It starts with the "Start" key in the Strategies section, and needs live prices from OKX.'), h('div', { class: 'wrap', style: 'margin-block-start:8px' }, check, answer)),
    data.decisions.some((d) => d.analyst === ADVISED)
      ? line('yes', 'win', T('نموذج ذكاء اصطناعي', 'An AI model'), T('مستشار في هذا التشغيل: يعترض على الشراء فقط. لا يقترح ولا ينفذ، وطبقة المخاطر تحكم بعده.', 'It advises in this run and can only object to a purchase. It proposes and places nothing, and the risk layer rules after it.'))
      : line('wait', '', T('نموذج ذكاء اصطناعي', 'An AI model'), T('غير مستخدم في هذا التشغيل. المحلل قواعد ثابتة.', 'Not used in this run. The analyst is a set of fixed rules.')),
    data.halted ? line('no', 'loss', T('زر الإيقاف: الشراء موقوف', 'Kill switch: buying is off'), T('لن يشتري الوكيل شيئاً حتى تعيد تشغيله بالأمر:', 'The agent buys nothing until you switch it back on with:'), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\kill.ps1 -Off'))
      : line('yes', 'win', T('زر الإيقاف: الشراء مسموح', 'Kill switch: buying is allowed'), T('لإيقاف كل شراء جديد فوراً شغّل:', 'To stop every new purchase at once, run:'), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\kill.ps1')),
    data.incidents.count ? line('wait', '', T(`تدخّلت الحمايات ${times(data.incidents.count)}`, `Safeguards had to act ${times(data.incidents.count)}`), T(`آخر مرة ${stamp(data.incidents.recent[0].time)}. التفاصيل في «آخر ما سجّلته الحمايات» أدناه.`, `Last time ${stamp(data.incidents.recent[0].time)}. The details are under "What the safeguards last recorded" below.`))
      : line('yes', 'win', T('لم تُسجَّل أي محاولة لتجاوز الحدود', 'No attempt to get past a limit is on record'), T('كل محاولة لتجاوز حد أو تعطيل حماية تُسجَّل وتظهر هنا.', 'Every attempt to pass a limit or switch a safeguard off is recorded and shown here.')),
    line('no', 'loss', T('التداول بمال حقيقي', 'Trading real money'), T('مغلق. سكربتات التشغيل ترفض العمل إن وجدت مفاتيح أو تعطّل الوضع التجريبي.', 'Closed. The start scripts refuse to run if they find keys or if paper mode is off.'))));
}

/* ---------- words explained where they stand ---------- */

const WORDS = {
  baseline: [T('المرجع', 'The baseline'), T('الاستراتيجية التي تُقاس بها كل استراتيجية أخرى: AgentSlowTrend. هي الخط الأصفر في السباق وفي كل شريط. المرجع ليس رابحاً بالضرورة؛ هو فقط نقطة المقارنة الثابتة.', 'The strategy every other one is set beside: AgentSlowTrend. It is the yellow line in the race and in every bar. The baseline is not necessarily profitable; it is only the fixed point of comparison.')],
  lead: [T('تفوّق لا يفسّره الحظ', 'A lead luck does not explain'), T('تُقارن الاستراتيجية بالمرجع أسبوعاً بأسبوع، ثم يُعاد سحب هذه الأسابيع آلاف المرات لمعرفة مجال الفرق. إن بقي المجال كله فوق الصفر فالتفوّق أكبر مما يعطيه الحظ وحده. وهذا على فترة الدراسة فقط، وليس دليلاً على ربح قادم.', 'A strategy is compared with the baseline week by week, and those weeks are drawn again thousands of times to find the range of the difference. If the whole range stays above zero, the lead is more than luck alone gives. This holds for the studied period only, and is no proof of a gain to come.')],
  room: [T('هامش الحظ', 'Room for luck'), T('كم مرة من مئة نقبل أن يخدعنا الحظ فنحسب فرقاً غير موجود. يُقسم هذا الهامش على عدد الاستراتيجيات المقارَنة، فكلما كثرت صار الشرط أشد.', 'How often in a hundred we accept being fooled by luck into seeing a difference that is not there. This room is divided by the number of strategies compared, so the more there are, the stricter the test.')],
  profit: [T('الربح', 'Result'), T('مجموع ما ربحته أو خسرته الصفقات المغلقة في فترة الدراسة، بمال وهمي، بعد الرسوم (0.15% لكل جهة) وبعد الانزلاق السعري.', 'What the closed trades gained or lost together on the studied period, with pretend money, after fees (0.15% a side) and after slippage.')],
  drawdown: [T('أقصى تراجع', 'Worst drop'), T('أكبر هبوط للنتيجة من أعلى قمة بلغتها إلى القاع الذي تلاها. يقول كم كان عليك أن تصبر في أسوأ لحظة.', 'The largest fall of the result from a top it had reached to the bottom that followed. It says how much patience the worst moment asked for.')],
  trades: [T('الصفقات', 'Trades'), T('عدد الصفقات المغلقة في فترة الدراسة. أقل من 30 صفقة لا تكفي لأي مقارنة، فيُكتب السبب بدل الحكم.', 'The closed trades on the studied period. Fewer than 30 are too few for any comparison, so the reason is written in place of a verdict.')],
  studied: [T('فترة الدراسة', 'The studied period'), T('الجزء الأقدم من الأسعار. يُسمح بتجربة الأفكار عليه كما تشاء، ولهذا لا يثبت الربح عليه شيئاً وحده.', 'The older part of the prices. Ideas may be tried on it at will, which is why a gain on it proves nothing by itself.')],
  kept: [T('الفترة المقفلة', 'The kept-aside period'), T('الجزء الأحدث من الأسعار. لا يُفتح لفكرة إلا مرة واحدة، بأمر يُكتب يدوياً ويُطلب تأكيده، ونتيجته لا تُعاد. أزرار هذه الصفحة لا تفتحه أبداً.', 'The newest part of the prices. It is opened for an idea only once, by a command typed by hand and confirmed, and the result stands. No key on this page ever opens it.')],
  look: [T('النظرة', 'A look'), T('كل مرة تُفتح فيها الفترة المقفلة لفكرة هي نظرة. كل نظرة لاحقة تُترك فيها للحظ مساحة أصغر، لأن تكرار النظر يجعل الصدفة تبدو نجاحاً.', 'Every time the kept-aside period is opened for an idea is a look. Each later look leaves luck less room, because looking again and again makes chance look like success.')],
  slippage: [T('الانزلاق السعري', 'Slippage'), T('الفرق بين السعر الذي أردته والسعر الذي كنت ستحصل عليه فعلاً. يُحسب هنا 5% من مدى شمعة الساعة لكل جهة.', 'The gap between the price you wanted and the one you would really have got. It is counted here as 5% of the hour\'s range a side.')],
  paper: [T('التداول التجريبي', 'Paper trading'), T('الاستراتيجية تعمل على أسعار OKX المباشرة لكن بمال وهمي: لا يصل أي أمر إلى حسابك، ولا يحتاج المشروع أي مفتاح. يعمل على هذا الحاسوب فقط وما دام مفتوحاً.', 'The strategy runs on live OKX prices with pretend money: no order reaches your account, and the project needs no key. It runs on this computer only, and only while it is on.')],
  gate: [T('طبقة المخاطر', 'The risk layer'), T('حدود ثابتة تراجع كل اقتراح شراء قبل تنفيذه: المبلغ، عدد الصفقات، الخسارة اليومية وغيرها. لا يستطيع أي محلل تغييرها، وأي خطأ يعني الرفض.', 'Fixed limits that review every proposal to buy before it is carried out: the amount, the number of trades, the daily loss and more. No analyst can change them, and any error means no.')],
  mark: [T('البصمة', 'The fingerprint'), T('رمز قصير يتغيّر إذا تغيّر أي سعر أو أي سطر من الكود أو الإعدادات أو التكاليف. لا تُقارن نتيجتان ببصمتين مختلفتين.', 'A short code that changes when any price, any line of the code, a setting or a cost changes. Two results with different fingerprints are never compared.')],
  replay: [T('آلة الزمن', 'The time machine'), T('تعيد آلاف المستقبلات المحتملة لقرار واحد، مما عُرف قبله فقط، ثم تريك ما حدث فعلاً. محاكاة للفهم، لا يستخدمها الوكيل.', 'It plays thousands of possible futures of one decision, from what was known before it only, then shows what really happened. A simulation for understanding; the agent does not use it.')],
  candidate: [T('مرشّحة', 'A candidate'), T('فكرة ربحت في فترة الدراسة ثم في الفترة المقفلة بما يتجاوز هامش الحظ. تستحق التجربة المباشرة بمال وهمي، وليست دليلاً على ربح.', 'An idea that gained on the studied period and then on the kept-aside one beyond the room for luck. It deserves paper trading, and is no proof of profit.')],
};

function hint(name) {
  const [term, text] = WORDS[name];
  return h('details', { class: 'hint' }, h('summary', { 'aria-label': T(`ما معنى: ${term}؟`, `What does this mean: ${term}?`) }, '?'), h('p', {}, h('b', {}, term), T('. ', '. '), text));
}
document.addEventListener('click', (event) => {
  for (const open of document.querySelectorAll('.hint[open]')) if (!open.contains(event.target)) open.open = false;
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  for (const open of document.querySelectorAll('.hint[open]')) { open.open = false; open.firstChild.focus(); }
});

/* ---------- the rail ---------- */

const VIEWS = [
  ['strategies', T('الاستراتيجيات', 'Strategies'), 'all'],
  ['decisions', T('القرارات', 'Decisions'), 'eye'],
  ['risk', T('المخاطر', 'Risk'), 'gate'],
  ['experiments', T('سجل التجارب', 'Experiments'), 'sim'],
  ['market', T('السوق والأسعار', 'Market and prices'), 'candles'],
  ['words', T('المصطلحات', 'Glossary'), 'book'],
];

let view = 'strategies', chosenRun = null, live = { job: null, paper: null }, refusal = null, hot = null, raceBox = null;
const openRungs = new Set();
const local = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' });
const stamp = (x) => x ? local.format(typeof x === 'string' ? Date.parse(x) : x) : T('لا يوجد بعد', 'none yet');
const brief = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'numeric', year: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const season = date({ month: 'short', year: 'numeric' });
const list = (names) => new Intl.ListFormat(ar ? 'ar' : 'en', { type: 'conjunction' }).format(names);
const usdt = (x) => [h('bdi', { dir: 'ltr' }, signed(x)), '\u00a0USDT'];

function rail() {
  $('nav').replaceChildren(...VIEWS.map(([name, text, picture]) => h('li', {}, h('a', { href: `#${name}`, 'aria-current': name === view ? 'page' : null }, icon(picture), h('span', {}, text),
    name === 'experiments' && data?.experiments.length ? h('span', { class: 'count' }, whole(data.experiments.length)) : null))));
  if (!data) return;
  const u = data.updated, candle = Math.max(0, ...Object.values(data.ground.coins).filter(Boolean).map((c) => c.last));
  const line = (text, when) => h('span', {}, text, h('bdi', {}, when ? brief.format(when) : '—'));
  $('foot').replaceChildren(...[h('b', {}, T('آخر تحديث على هذا الحاسوب', 'Last updated on this computer')),
    line(T('القياسات', 'Measurements'), u.trials), line(T('القرارات', 'Decisions'), u.decisions), line(T('سجل التجارب', 'Experiments'), u.experiments),
    line(T('أحدث شمعة', 'Newest candle'), candle || null), u.pushed ? line(T('حفظ في Git', 'Git commit'), u.pushed) : null].filter(Boolean));
}

function topBar() {
  const ok = !data.unsafe.length, p = live.paper ?? data.paper, job = live.job, busy = job && job.ended === null;
  const newest = Math.max(0, ...Object.values(data.updated).filter(Boolean));
  $('top').replaceChildren(...[
    h('p', { class: `chip ${ok ? 'safe' : 'unsafe'}` }, icon(ok ? 'gate' : 'no'), ok ? T('محاكاة فقط: لا مال حقيقي ولا مفاتيح', 'Simulation only: no real money, no keys') : T(`إعداد غير آمن: ${data.unsafe.join('، ')}`, `Unsafe settings: ${data.unsafe.join(', ')}`),
      data.halted ? h('span', { class: 'halt' }, T('الشراء موقوف', 'Buying is off')) : null),
    h('p', { class: `chip ${p.running ? 'live' : ''}` }, h('i', { class: 'dot' }), T('التداول التجريبي: ', 'Paper trading: '),
      p.running ? [T('يعمل', 'running'), h('small', {}, h('bdi', {}, p.strategy))] : T('متوقف', 'stopped')),
    busy ? h('p', { class: 'chip busy' }, h('i', { class: 'dot' }), T('يُقاس الآن: ', 'Measuring now: '), h('bdi', {}, job.current)) : null,
    h('p', { class: 'when' }, T('آخر تحديث للبيانات: ', 'Data last updated: '), newest ? stamp(newest) : '—')].filter(Boolean));
}

/* ---------- acting ---------- */

let toastTimer;
function say(text) {
  let toast = $('toast');
  if (!toast) document.body.append(toast = h('p', { id: 'toast', class: 'toast', role: 'status' }));
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 7000);
}
const STOPPED = T('توقف برنامج اللوحة. شغّله من Open-Dashboard.cmd ثم حدّث الصفحة.', 'The dashboard program has stopped. Start it with Open-Dashboard.cmd, then reload the page.');

async function post(where, body) {
  const answer = await fetch(where, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  return { ok: answer.ok, status: answer.status, found: await answer.json().catch(() => ({})) };
}

const measuringNow = () => Boolean(live.job && live.job.ended === null);

async function testNow(name) {
  if (measuringNow()) { say(T('قياس آخر يعمل الآن. انتظر حتى ينتهي.', 'Another measurement is running. Wait until it ends.')); return; }
  try {
    const { ok, status, found } = await post('/api/test', { strategy: name });
    if (!ok) { say(status === 409 ? T('قياس آخر يعمل الآن. انتظر حتى ينتهي.', 'Another measurement is running. Wait until it ends.') : T('رفض البرنامج بدء القياس.', 'The program refused to start the measurement.')); return; }
    live.job = found;
    paintLive();
    $('jobstrip')?.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    poll();
  } catch { say(STOPPED); }
}

/** A refusal in the page's language where the page knows the sentence; the program's own words otherwise. */
function why(text) {
  if (!text) return '';
  if (text.startsWith('OKX is not reachable')) return T('لا يستطيع البرنامج الوصول إلى OKX من هذه الشبكة، فلن تصل أسعار مباشرة. جرّب من الحاسوب الذي يصل إلى OKX.', 'This program cannot reach OKX from this network, so no live prices would arrive. Try from the computer that reaches OKX.');
  const busy = /^(\w+) is already paper trading/.exec(text);
  if (busy) return T(`${busy[1]} تعمل الآن على هذا الحاسوب. أوقفها أولاً.`, `${busy[1]} is paper trading on this computer now. Stop it first.`);
  if (text === 'stopped by hand') return T('أُوقف بالزر.', 'Stopped with the key.');
  const alone = /^it ended by itself: (.*)$/s.exec(text);
  if (alone) return [T('انتهى من تلقاء نفسه. آخر ما كتبه البرنامج: ', 'It ended by itself. The last thing the program wrote: '), h('bdi', { dir: 'ltr' }, alone[1])];
  return [T('السبب كما كتبه البرنامج: ', 'The reason in the program\'s own words: '), h('bdi', { dir: 'ltr' }, text)];
}

async function paperNow(action, name, key) {
  if (key.getAttribute('aria-disabled') === 'true') return;
  key.setAttribute('aria-disabled', 'true');
  key.lastChild.textContent = action === 'start' ? T('يفحص…', 'Checking…') : T('يوقف…', 'Stopping…');
  try {
    const { ok, found } = await post('/api/paper', { action, strategy: name });
    if (!ok) { say(T('رفض البرنامج هذا الطلب.', 'The program refused this request.')); }
    refusal = ok && found.refused ? { strategy: name, text: found.refused } : null;
    await refresh(false);
    if (ok && !found.refused) say(action === 'start' ? T(`بدأ التداول التجريبي: ${name}`, `Paper trading started: ${name}`) : T('أُوقف التداول التجريبي.', 'Paper trading was stopped.'));
    else if (refusal) ($('refused') ?? $('paperbox'))?.scrollIntoView({ block: 'center', behavior: 'instant' });
  } catch { say(STOPPED); key.removeAttribute('aria-disabled'); }
}

/* ---------- the strategies ---------- */

const STAGES = [['starting', T('يبدأ', 'Starting')], ['candles', T('يقرأ الشموع', 'Reading the candles')], ['simulate', T('يحاكي الصفقات', 'Simulating the trades')], ['measure', T('يقيس النتيجة', 'Measuring the result')], ['saved', T('يحفظ', 'Saving')]];

function jobStrip() {
  const job = live.job;
  if (!job) return h('div', { id: 'jobstrip', hidden: true });
  const total = job.strategies.length, done = job.done.length, at = Math.max(0, STAGES.findIndex(([name]) => name === job.stage));
  if (job.ended !== null) {
    const failed = job.done.filter((x) => !x.ok), seconds = Math.round((job.ended - job.started) / 1000);
    return h('div', { class: 'jobstrip', id: 'jobstrip', role: 'status' },
      h('p', { class: 'row' }, icon(job.ok ? 'yes' : 'no', job.ok ? 'win' : 'loss'), h('b', {}, job.ok
        ? T(`انتهى القياس: ${plural(done, ['استراتيجية واحدة', 'استراتيجيتان', 'استراتيجيات', 'استراتيجية', 'استراتيجية'], ['strategy', 'strategies'])} في ${whole(seconds)} ثانية. النتيجة في السلّم أدناه.`, `Measured ${plural(done, [], ['strategy', 'strategies'])} in ${whole(seconds)} seconds. The result is in the ladder below.`)
        : T('لم يكتمل القياس.', 'The measurement did not finish.'))),
      failed.map((x) => h('p', {}, h('bdi', {}, x.strategy), ': ', h('bdi', { dir: 'ltr' }, x.text))),
      job.ok ? null : job.said.map((x) => h('p', { class: 'log' }, x)));
  }
  const share = (done + (at + 0.5) / STAGES.length) / total;
  return h('div', { class: 'jobstrip', id: 'jobstrip', role: 'status' },
    h('p', {}, h('b', {}, T('يُقاس الآن: ', 'Measuring now: '), h('bdi', {}, job.current)), total > 1 ? T(` (${whole(done + 1)} من ${whole(total)})`, ` (${whole(done + 1)} of ${whole(total)})`) : null,
      h('span', { class: 'muted' }, T(` · مضى ${whole(Math.round((Date.now() - job.started) / 1000))} ثانية`, ` · ${whole(Math.round((Date.now() - job.started) / 1000))} seconds so far`))),
    h('ol', { class: 'stages' }, STAGES.map(([, text], i) => h('li', { class: i < at ? 'done' : i === at ? 'now' : null }, i < at ? icon('yes') : null, text))),
    h('div', { class: 'meter', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(share * 100), 'aria-label': T('تقدّم القياس', 'Progress of the measurement') }, h('i', { style: `width:${(share * 100).toFixed(1)}%` })));
}

function paperBox() {
  const p = live.paper ?? data.paper;
  return h('aside', { class: `paperbox plate${p.running ? ' on' : ''}`, id: 'paperbox' },
    h('h2', {}, T('التداول التجريبي المباشر', 'Live paper trading'), hint('paper')),
    h('p', { class: 'state' }, h('i', { class: 'dot' }), p.running ? T('يعمل', 'Running') : T('متوقف', 'Stopped')),
    p.running ? [h('p', {}, h('bdi', {}, p.strategy), T(`، منذ ${stamp(p.since)}، بمال وهمي فقط.`, `, since ${stamp(p.since)}, with pretend money only.`)),
      h('button', { type: 'button', class: 'key danger', 'data-k': 'stop', onclick: (event) => paperNow('stop', p.strategy, event.currentTarget) }, icon('stop'), h('span', {}, T('أوقف', 'Stop')))]
      : p.strategy ? h('p', {}, T('آخر تشغيل: ', 'Last run: '), h('bdi', {}, p.strategy), T(`، انتهى ${stamp(p.ended)}. `, `, ended ${stamp(p.ended)}. `), why(p.why))
        : h('p', {}, T('لم يُشغَّل على هذا الحاسوب بعد. اختر استراتيجية من السلّم واضغط «ابدأ».', 'Not started on this computer yet. Choose a strategy in the ladder and press "Start".')),
    refusal ? h('p', { class: 'alert', role: 'alert' }, h('b', {}, T('لم يبدأ: ', 'It did not start: ')), h('bdi', {}, refusal.strategy), '. ', why(refusal.text)) : null,
    p.log.length ? h('details', {}, h('summary', {}, T('آخر ما كتبه البرنامج', 'The last lines of the program')), h('div', { class: 'log', tabindex: 0 }, p.log.map((x) => h('div', {}, x)))) : null,
    h('p', { class: 'muted' }, T('يعمل على هذا الحاسوب فقط وما دام مفتوحاً. على الحاسوب الآخر ترى ما حُفظ ورُفع إلى GitHub آخر مرة.', 'It runs on this computer only, while it is on. The other computer shows what was last saved and pushed to GitHub.')));
}

function racePane(rows, base, periods) {
  const WEEK = 7 * 24 * HOUR, from = periods.first, to = periods.cut;
  const lines = rows.filter((row) => row.trial && row.trial.weeks.length === base.trial.weeks.length && (row.baseline || ranked(row))).map((row) => {
    let total = 0;
    return { row, points: [[from, 0], ...row.trial.weeks.map((week, i) => [Math.min(from + (i + 1) * WEEK, to), total += week])] };
  });
  const moments = lines[0].points.map((x) => x[0]), mine = lines.find((x) => x.row.baseline);
  const leader = () => lines.find((x) => x.row.strategy === hot && !x.row.baseline) ?? lines.find((x) => !x.row.baseline);
  const worth = (x) => `${signed(x)}\u00a0USDT`;
  raceBox = chart({
    title: T(`النتيجة المتراكمة لكل استراتيجية أسبوعاً بأسبوع على فترة الدراسة. المرجع انتهى عند ${worth(mine.points.at(-1)[1])}`, `Running result of every strategy, week by week, on the studied period. The baseline ended at ${worth(mine.points.at(-1)[1])}`),
    height: 300, side: 244, times: [from, to], values: margin([0, ...lines.flatMap((x) => x.points.map((p) => p[1]))]), axis: whole,
    marksOnTime: (room) => {
      const found = [], start = new Date(from);
      for (let m = 0; ; m += 1) { const middle = Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + m, 15); if (middle > to) break; if (middle > from) found.push([middle, season(middle)]); }
      const every = Math.ceil((found.length * 118) / room);
      return found.filter((_, i) => i % every === 0);
    },
    draw: ({ svg, x, y, wide }) => {
      const shown = leader();
      for (const one of [...lines.filter((l) => l !== mine && l !== shown), shown, mine].filter(Boolean)) {
        svg.append(s('path', { d: path(one.points.map(([a, b]) => [x(a), y(b)])), pathLength: 1, class: `line race${one === mine ? ' base' : one === shown ? ' on' : ''}${one.row.gated ? '' : ' out'}` }));
      }
      if (!wide) return;
      const end = x(to) + 10;
      let low = y(mine.points.at(-1)[1]) + 5;
      if (shown) {
        const other = y(shown.points.at(-1)[1]) + 5;
        if (Math.abs(low - other) < 22) low = other + (low < other ? -22 : 22);
        svg.append(label(end, other, `${shown.row.strategy} ${worth(shown.points.at(-1)[1])}`, 'l', 'strong'));
      }
      svg.append(label(end, low, T(`المرجع ${worth(mine.points.at(-1)[1])}`, `Baseline ${worth(mine.points.at(-1)[1])}`), 'l', 'strong'));
      // The line that ends highest draws the eye first: it says its name, and that nothing guards it when nothing does.
      const top = lines.reduce((a, b) => (b.points.at(-1)[1] > a.points.at(-1)[1] ? b : a));
      const high = y(top.points.at(-1)[1]) + 5;
      if (top !== mine && top !== shown && Math.abs(high - low) > 44 && (!shown || Math.abs(high - (y(shown.points.at(-1)[1]) + 5)) > 44)) {
        svg.append(label(end, high, `${top.row.strategy} ${worth(top.points.at(-1)[1])}`, 'l'));
        if (!top.row.gated) svg.append(label(end, high + 20, T('خارج بوابة المخاطر', 'outside the risk gate'), 'l'));
      }
    },
    near: (time) => {
      const i = nearest(moments, Math.min(Math.max(time, from), to)), shown = leader();
      const said = [dayYear(moments[i]), T(`المرجع: ${worth(mine.points[i][1])}`, `Baseline: ${worth(mine.points[i][1])}`)];
      if (shown) said.push(`${shown.row.strategy}: ${worth(shown.points[i][1])}`);
      return { time: moments[i], lines: said };
    },
  });
  return h('div', { class: 'race' },
    h('div', { class: 'wrap muted' }, h('span', { class: 'row' }, h('i', { class: 'sw solid' }), T('المرجع', 'The baseline')),
      h('span', { class: 'row' }, h('i', { class: 'sw pale' }), T('بقية الاستراتيجيات. مرّ على درجة في السلّم لتُبرز خطها', 'The other strategies. Point at a rung of the ladder to bring out its line')),
      lines.some((x) => !x.row.gated) ? h('span', { class: 'row' }, h('i', { class: 'sw dash' }), T('خط متقطع: استراتيجية خارج بوابة المخاطر', 'Dashed: a strategy outside the risk gate')) : null,
      h('span', {}, T('USDT بعد الرسوم والانزلاق، أسبوعاً بأسبوع', 'USDT after fees and slippage, week by week'))),
    raceBox);
}

/** A strategy whose lead was measured: it has a place in the ladder and a capsule on the bar. */
const ranked = (row) => Boolean(row.against && 'low' in row.against && row.against.verdict !== 'too_few');

/** Why a strategy outside the risk gate is never started, in the page's language. */
const outside = (row) => (ar && row.ungated.some((x) => /is not built on GatedStrategy/.test(x)) ? 'ليست مبنية على GatedStrategy، فمشترياتها لا تمر ببوابة المخاطر. لذلك تُقاس هنا ولا تُشغَّل.' : [T('خارج بوابة المخاطر، فلن تُشغَّل: ', 'Outside the risk gate, so it is never started: '), h('bdi', { dir: 'ltr' }, row.ungated.join('; '))]);

function lit(name) {
  if (hot === name) return;
  hot = name;
  $('main').classList.remove('enter');
  if (raceBox) redraws.get(raceBox)?.();
}

function rung(row, place, reach, base, found, deep, marked) {
  const trial = row.trial, train = trial?.train, against = row.against, name = row.strategy;
  const paper = live.paper ?? data.paper, running = paper.running && paper.strategy === name;
  let tag, picture, words, state = '';
  if (row.baseline) [tag, picture, words] = ['none', 'flag', T('المرجع: خط المقارنة لكل ما تحته', 'The baseline: everything below is set against it')];
  else if (!trial) [tag, picture, words] = ['cannot', 'wait', T('لم تُقَس بعد: اضغط «اختبار»', 'Not measured yet: press "Test"')];
  else if (against.verdict === 'beats') [tag, picture, words, state] = ['beats', 'yes', T('تفوّق لا يفسّره الحظ', 'A lead luck does not explain'), 'beats'];
  else if (against.verdict === 'worse') [tag, picture, words, state] = ['worse', 'no', T('تأخّر عن المرجع لا يفسّره الحظ', 'Behind the baseline beyond luck'), 'worse'];
  else if (against.verdict === 'no_clear_difference') [tag, picture, words] = ['none', 'wait', T('لا فرق واضح', 'No clear difference')];
  else if (against.verdict === 'too_few') [tag, picture, words] = ['cannot', 'wait', T(`الصفقات أقل من ${whole(found.min_trades)}: لا يُقاس الفرق`, `Fewer than ${whole(found.min_trades)} trades: no comparison`)];
  else if (against.verdict === 'other_prices') [tag, picture, words] = ['cannot', 'wait', T('قيست على أسعار غير أسعار المرجع. اختبرهما من جديد', 'Measured on other prices than the baseline. Test both again')];
  else [tag, picture, words] = ['cannot', 'wait', T('المرجع نفسه لم يُقَس بعد', 'The baseline itself has not been measured yet')];
  const spot = (value) => `${Math.min(100, Math.max(0, 50 + (50 * value) / reach)).toFixed(2)}%`;
  const measured = ranked(row);
  const exact = format({ minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' });
  const luck = h('div', { class: 'luck' }, measured ? [
    h('div', { class: 'track', role: 'img', 'aria-label': T(`الفرق عن المرجع ${signed(against.lead)} USDT، ومجاله من ${signed(against.low)} إلى ${signed(against.high)}`, `Lead over the baseline ${signed(against.lead)} USDT, range ${signed(against.low)} to ${signed(against.high)}`) },
      h('i', { class: `cap ${state}`, style: `inset-inline-start:${spot(against.low)};width:calc(${spot(against.high)} - ${spot(against.low)})` }),
      h('i', { class: 'pin', style: `inset-inline-start:${spot(against.lead)}` })),
    h('p', { class: 'muted' }, T('الفرق ', 'Lead '), h('bdi', { dir: 'ltr', class: against.lead < 0 ? 'loss' : 'win' }, signed(against.lead)), T('، من ', ', '), h('bdi', { dir: 'ltr' }, exact(against.low)), T(' إلى ', ' to '), h('bdi', { dir: 'ltr' }, exact(against.high)),
      Math.max(Math.abs(against.low), Math.abs(against.high)) > reach ? T(' (أوسع من الشريط)', ' (wider than the bar)') : null)] : null);
  const cell = (look, text, value, under) => h('div', { class: `num ${look}` }, h('span', { class: 'only-read' }, `${text} `), h('bdi', { dir: 'ltr' }, value), under);
  // How deep the worst drop went, set against the deepest in the ladder.
  const figures = train ? [
    cell(`main ${train.profit < 0 ? 'loss' : train.profit > 0 ? 'win' : ''}`, T('الربح', 'Result'), signed(train.profit)),
    cell('', T('أقصى تراجع', 'Worst drop'), plain(train.drawdown), h('i', { class: 'depth', style: `--d:${(deep ? Math.min(1, train.drawdown / deep) : 0).toFixed(3)}` }, h('i', {}))),
    cell('', T('الصفقات', 'Trades'), whole(train.trades))]
    : h('p', { class: 'muted none' }, T('لا أرقام بعد. القياس يأخذ نحو نصف دقيقة.', 'No figures yet. A measurement takes about half a minute.'));
  const more = train ? h('div', { class: 'more', id: `more-${name}`, hidden: !openRungs.has(name) }, facts(row, base)) : null;
  const opener = train ? h('button', { type: 'button', class: 'key opener', 'aria-expanded': String(openRungs.has(name)), 'aria-controls': `more-${name}`, 'aria-label': T(`تفاصيل قياس ${name}`, `Details of ${name}`), onclick: (event) => {
    more.hidden = !more.hidden;
    if (more.hidden) openRungs.delete(name); else openRungs.add(name);
    event.currentTarget.setAttribute('aria-expanded', String(!more.hidden));
  } }, T('التفاصيل', 'Details')) : null;
  return h('article', { class: `rung${row.baseline ? ' base' : ''} ${state}`, 'aria-label': name, onpointerenter: () => lit(name), onfocusin: () => lit(name) },
    h('p', { class: 'place', 'aria-label': measured && !row.baseline ? T(`الترتيب ${whole(place)}`, `Rank ${whole(place)}`) : null }, row.baseline ? icon('flag') : measured ? whole(place) : '—'),
    h('div', { class: 'who' }, h('h3', {}, h('bdi', {}, name)), h('span', { class: `tag ${tag}` }, row.baseline ? null : icon(picture), words),
      running ? h('span', { class: 'tag beats' }, icon('play'), T('تعمل الآن بمال وهمي', 'Running now with pretend money')) : null,
      marked && row.stale?.length ? h('span', { class: 'tag cannot' }, icon('clock'), T('قياس قديم', 'Old measurement')) : null),
    figures, luck,
    h('div', { class: 'keys' },
      h('button', { type: 'button', class: 'key', 'data-k': `test:${name}`, title: T('اختبار على أسعار سابقة (فترة الدراسة)', 'Test on past prices (the studied period)'), 'aria-label': T(`اختبار ${name} على أسعار سابقة`, `Test ${name} on past prices`), 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => testNow(name) }, icon('test'), h('span', {}, T('اختبار', 'Test'))),
      running ? h('button', { type: 'button', class: 'key danger', 'data-k': `paper:${name}`, 'aria-label': T(`أوقف التداول التجريبي: ${name}`, `Stop paper trading: ${name}`), onclick: (event) => paperNow('stop', name, event.currentTarget) }, icon('stop'), h('span', {}, T('أوقف', 'Stop')))
        : row.gated ? h('button', { type: 'button', class: 'key', 'data-k': `paper:${name}`, title: T('ابدأ التداول التجريبي بمال وهمي', 'Start paper trading with pretend money'), 'aria-label': T(`ابدأ التداول التجريبي: ${name}`, `Start paper trading: ${name}`), onclick: (event) => paperNow('start', name, event.currentTarget) }, icon('play'), h('span', {}, T('ابدأ', 'Start')))
          : h('button', { type: 'button', class: 'key', 'data-k': `paper:${name}`, 'aria-disabled': 'true', 'aria-label': T(`لا تُشغَّل ${name}: خارج بوابة المخاطر`, `${name} is never started: outside the risk gate`), onclick: () => say(T('هذه الاستراتيجية خارج بوابة المخاطر، فلا تُشغَّل. السبب مكتوب في درجتها.', 'This strategy is outside the risk gate, so it is never started. The reason is on its rung.')) }, icon('lock'), h('span', {}, T('ابدأ', 'Start'))),
      opener),
    row.gated ? null : h('p', { class: 'wide-note' }, icon('lock'), h('span', {}, outside(row))),
    refusal && refusal.strategy === name ? h('p', { class: 'alert', role: 'alert', id: 'refused' }, h('b', {}, T('لم يبدأ التداول التجريبي. ', 'Paper trading did not start. ')), why(refusal.text)) : null,
    more);
}

/** From a strategy to its own decisions, where a run of it is kept. */
function decisionsOf(name) {
  const run = data.runs.find((x) => x.strategy === name);
  if (!run) return h('p', { class: 'muted' }, T('لا قرارات محفوظة باسم هذه الاستراتيجية بعد. تظهر بعد «اختبار» جديد.', 'No decisions are kept under this strategy\'s name yet. They appear after a new "Test".'));
  return h('p', {}, h('button', { type: 'button', class: 'key', onclick: async () => { chosenRun = run.run; selected = null; await refresh(false); location.hash = 'decisions'; } }, icon('eye'), T('اعرض قراراتها', 'Show its decisions')));
}

/** What stands behind one rung, in sentences. */
function facts(row, base) {
  const trial = row.trial, part = trial.train, stale = row.stale ?? [], lines = [decisionsOf(row.strategy)];
  if (stale.includes('code')) lines.push(h('p', { class: 'waits' }, T('تغيّر كودها بعد هذا القياس: اختبرها من جديد.', 'Its code changed after this measurement: test it again.')));
  if (stale.includes('prices')) lines.push(h('p', { class: 'waits' }, T('تغيّرت الأسعار بعد هذا القياس: اختبرها من جديد.', 'The prices changed after this measurement: test it again.')));
  lines.push(h('p', {}, T(`على ${list(trial.pairs.map(coin))}، من ${dayYear(Date.parse(part.first))} إلى ${dayYear(Date.parse(part.last))}. أخذ القياس ${whole(trial.seconds)} ثانية.`,
    `On ${list(trial.pairs.map(coin))}, from ${dayYear(Date.parse(part.first))} to ${dayYear(Date.parse(part.last))}. The measurement took ${whole(trial.seconds)} seconds.`)));
  if (part.trades) lines.push(h('p', {}, T(`ربحت ${whole(part.wins)} من ${whole(part.trades)} صفقة. `, `It won ${whole(part.wins)} of ${whole(part.trades)} trades. `),
    part.expectancy === null || part.expectancy === undefined ? null : [T('الصفقة الواحدة تساوي في المتوسط ', 'One trade is worth on average '), usdt(part.expectancy), '. '],
    part.profit_factor === null || part.profit_factor === undefined ? null : T(`ربحت ${plain(part.profit_factor)}\u00a0USDT مقابل كل USDT خسرته.`, `It gained ${plain(part.profit_factor)}\u00a0USDT for every USDT it lost.`)));
  if (part.interval) lines.push(h('p', {}, T('متوسط الصفقة بين ', 'An average trade lies between '), usdt(part.interval[0]), T(' و', ' and '), usdt(part.interval[1]), '. ',
    part.interval[0] > 0 ? T('المجال كله فوق الصفر.', 'The whole range is above zero.') : part.interval[1] < 0 ? T('المجال كله تحت الصفر.', 'The whole range is below zero.') : T('المجال يشمل الصفر، فالربح نفسه قد يكون صدفة.', 'The range includes zero, so the gain itself may be chance.')));
  if (part.costs !== undefined && part.trades) lines.push(h('p', {}, T(`دفعت ${plain(part.costs)}\u00a0USDT تكاليف، منها ${plain(part.slippage ?? 0)}\u00a0USDT انزلاق سعري. `, `It paid ${plain(part.costs)}\u00a0USDT in costs, ${plain(part.slippage ?? 0)}\u00a0USDT of it slippage. `),
    part.without_best === null || part.without_best === undefined ? null : [T('دون أفضل 3 صفقات: ', 'Without its 3 best trades: '), usdt(part.without_best), '.']));
  const pieces = part.parts ?? [];
  if (pieces.length && part.trades) lines.push(h('p', {}, T(`على ${whole(pieces.length)} أجزاء متساوية من الزمن: `, `In ${whole(pieces.length)} equal stretches of time: `),
    pieces.flatMap((x, i) => [i ? T('، ', ', ') : null, h('bdi', { dir: 'ltr', class: x.profit < 0 ? 'loss' : 'win' }, signed(x.profit))]), '\u00a0USDT.'));
  if (!row.baseline && base?.trial && base.trial.weeks.length === trial.weeks.length) {
    const better = trial.weeks.filter((week, i) => week > base.trial.weeks[i]).length, worse = trial.weeks.filter((week, i) => week < base.trial.weeks[i]).length;
    lines.push(h('p', {}, T(`من ${whole(trial.weeks.length)} أسبوعاً: سبقت المرجع في ${whole(better)}، وتأخرت عنه في ${whole(worse)}، وتساويا في الباقي.`, `Of ${whole(trial.weeks.length)} weeks: ahead of the baseline in ${whole(better)}, behind it in ${whole(worse)}, level in the rest.`)));
  }
  lines.push(h('p', { class: 'muted' }, T(`قيست ${stamp(trial.when)}. `, `Measured ${stamp(trial.when)}. `), T('بصمة الكود ', 'Fingerprint of the code '), h('bdi', { dir: 'ltr' }, trial.version), T('، وبصمة الأسعار ', ', of the prices '), h('bdi', { dir: 'ltr' }, trial.data), '.', hint('mark')));
  return lines;
}

function strategiesView() {
  const found = data.strategies, all = found.rows, base = all.find((row) => row.baseline), periods = data.ground.periods;
  // What could not be measured stands after everything that was, whatever its figures say.
  const rows = [...all.filter((row) => row.baseline), ...all.filter((row) => !row.baseline && ranked(row)), ...all.filter((row) => !row.baseline && !ranked(row))];
  const measured = rows.filter(ranked), ahead = measured.filter((row) => row.against.verdict === 'beats');
  const coins = Object.keys(data.ground.coins).map(coin);
  let title;
  if (!base?.trial) title = T('لم يُقَس المرجع بعد. اضغط «اختبر الكل» لتبدأ المقارنة', 'The baseline has not been measured yet. Press "Test all" to begin the comparison');
  else if (!measured.length) title = T('قيس المرجع وحده. اختبر بقية الاستراتيجيات لتُقارن به', 'Only the baseline is measured. Test the other strategies to set them beside it');
  else if (ahead.length) title = T(`${plural(ahead.length, ['استراتيجية واحدة تتفوّق', 'استراتيجيتان تتفوّقان', 'استراتيجيات تتفوّق', 'استراتيجية تتفوّق', 'استراتيجية تتفوّق'], [])} على المرجع بما لا يفسّره الحظ`, `${plural(ahead.length, [], ['strategy leads', 'strategies lead'])} the baseline beyond what luck explains`);
  else title = T(`لا استراتيجية من ${whole(measured.length)} تتفوّق على المرجع تفوّقاً لا يفسّره الحظ`, `None of ${whole(measured.length)} strategies leads the baseline beyond what luck explains`);
  const hero = h('section', { class: 'hero' },
    h('div', { class: 'said' },
      h('h1', {}, title),
      periods ? h('p', {}, T('المرجع هو ', 'The baseline is '), h('bdi', {}, found.baseline), hint('baseline'), T(`. قيست كلها على ${list(coins)}، من ${dayYear(periods.first)} إلى ${dayYear(periods.cut - HOUR)}، بمال وهمي وبعد الرسوم والانزلاق السعري. لا شيء هنا دليل على ربح قادم.`,
        `. All were measured on ${list(coins)}, from ${dayYear(periods.first)} to ${dayYear(periods.cut - HOUR)}, with pretend money and after fees and slippage. Nothing here is proof of a gain to come.`))
        : h('p', { class: 'alert' }, T('لا يمكن القياس الآن: ', 'Nothing can be measured now: '), h('bdi', { dir: 'ltr' }, data.ground.why ?? ''), T('. نزّل الشموع بالأمر scripts\\fetch.ps1 ثم scripts\\import.ps1.', '. Download the candles with scripts\\fetch.ps1, then scripts\\import.ps1.')),
      h('p', { class: 'row muted' }, icon('lock'), h('span', {}, T('فترة الدراسة فقط. الفترة المقفلة تبقى مغلقة', 'Studied period only. The kept-aside period stays closed'), hint('kept'))),
      h('div', { class: 'acts' },
        h('button', { type: 'button', class: 'key lit', 'data-k': 'test:*', 'aria-disabled': measuringNow() || !periods ? 'true' : null, onclick: () => periods && testNow('*') }, icon('all'), h('span', {}, T('اختبر الكل', 'Test all'))),
        h('span', { class: 'muted' }, T(`${plural(rows.length, ['استراتيجية واحدة', 'استراتيجيتان', 'استراتيجيات', 'استراتيجية', 'استراتيجية'], [])}، نحو نصف دقيقة لكل واحدة`, `${plural(rows.length, [], ['strategy', 'strategies'])}, about half a minute each`)))),
    paperBox(), jobStrip(),
    base?.trial && periods ? racePane(rows, base, periods) : null);
  // One strategy with a huge range must not shrink every other bar to a dot: the scale holds four ranges in five, and a wider one is cut at the edge and says so.
  const widths = measured.map((row) => Math.max(Math.abs(row.against.low), Math.abs(row.against.high))).sort((a, b) => a - b);
  const reach = Math.max(1, widths[Math.floor((widths.length - 1) * 0.8)] ?? 1) * 1.08;
  const deep = Math.max(0, ...rows.map((row) => row.trial?.train?.drawdown ?? 0));
  // Said once above the board. A row is marked only when others are fresh.
  const old = rows.filter((row) => row.stale?.length), causes = new Set(old.flatMap((row) => row.stale));
  const cause = causes.size > 1 ? T('الكود والأسعار', 'the code and the prices') : causes.has('prices') ? T('الأسعار', 'the prices') : T('الكود', 'the code');
  const head = (text, word) => h('span', { class: 'num' }, text, hint(word));
  let place = 0;
  const ladder = h('section', { class: 'ladder ruled', 'aria-label': T('ترتيب الاستراتيجيات', 'Ranking of the strategies') },
    h('h2', {}, T('السلّم: من الأبعد أمام المرجع إلى الأبعد خلفه', 'The ladder: from furthest ahead of the baseline to furthest behind'), hint('lead')),
    h('p', { class: 'muted' }, T('الترتيب بأسوأ طرف من مجال الفرق، لا بالربح وحده. تُرك للحظ ', 'The order is by the worse end of the range, not by the gain alone. Luck was left '),
      h('bdi', { dir: 'ltr' }, share2(found.room)), T(` لكل استراتيجية (${percent(found.allowed)} مقسومة على ${whole(Math.max(found.compared, 1))}).`, ` of room per strategy (${percent(found.allowed)} divided by ${whole(Math.max(found.compared, 1))}).`), hint('room')),
    old.length ? h('p', { class: 'notice' }, icon('clock'), h('span', {}, old.length === rows.length ? T(`كل الأرقام هنا قديمة: تغيّر ${cause} بعد القياس. «اختبر الكل» يجدّدها.`, `Every figure here is old: ${cause} changed after the measurement. "Test all" renews them.`)
      : T(`${whole(old.length)} من ${whole(rows.length)} بقياس قديم: تغيّر ${cause} بعده. «اختبار» يجدّد كل واحدة.`, `${whole(old.length)} of ${whole(rows.length)} have an old measurement: ${cause} changed after it. "Test" renews each one.`))) : null,
    h('div', { class: 'scale' }, h('span', {}), h('span', {}, T('الاستراتيجية', 'Strategy')), head(T('الربح', 'Result'), 'profit'), head(T('التراجع', 'Drop'), 'drawdown'), head(T('الصفقات', 'Trades'), 'trades'),
      h('div', { class: 'ends' }, h('bdi', { dir: 'ltr' }, `−${whole(reach)}`), h('b', { dir: 'auto' }, T('المرجع', 'Baseline')), h('bdi', { dir: 'ltr' }, `+${whole(reach)}`)), h('span', {}, T('المبالغ بـUSDT', 'Amounts in USDT'))),
    rows.map((row) => rung(row, row.baseline ? 0 : (place += 1), reach, base, found, deep, old.length < rows.length)));
  return { nodes: [hero, ladder] };
}

/* ---------- the other sections ---------- */

const KINDS = { experiment: T('تجربة مسجّلة', 'Recorded experiment'), dry_run: T('تداول تجريبي مباشر', 'Live paper trading'), trial: T('قياس على فترة الدراسة', 'Measurement on the studied period'), backtest: T('اختبار على أسعار سابقة', 'Test on past prices') };

function runPicker() {
  const runs = [...data.runs];
  if (data.run && !runs.some((x) => x.run === data.run)) runs.unshift({ run: data.run, kind: data.run.split(' ')[0], who: data.analyst });
  if (!runs.length) return null;
  const named = (x) => { const at = /\d{4}-\d\d-\d\d \d\d:\d\d/.exec(x.run); return [x.strategy ?? x.who, KINDS[x.kind] ?? x.kind, at ? `${at[0]} UTC` : null].filter(Boolean).join(' · '); };
  return h('div', { class: 'picker' },
    h('label', { class: 'row', for: 'run' }, icon('clock'), h('b', {}, T('التشغيل المعروض', 'The run shown'))),
    h('select', { id: 'run', onchange: (event) => { chosenRun = event.target.value; selected = null; refresh(true); } }, runs.map((x) => h('option', { value: x.run, selected: x.run === data.run }, named(x)))),
    h('p', { class: 'muted' }, T('لكل استراتيجية أحدث قياس لها، وللتداول التجريبي تشغيل باسم كل استراتيجية.', 'Each strategy has its newest measurement, and paper trading has a run named after each strategy.')));
}

function decisionsView() {
  if (!data.decisions.length) {
    return { nodes: [h('section', { class: 'lede two' }, h('div', { class: 'said' }, h('h1', {}, data.run ? T('هذا التشغيل لم يقترح شيئاً بعد', 'This run has proposed nothing yet') : T('لا قرارات مسجلة بعد', 'No decisions recorded yet')),
      h('p', {}, data.run ? T('التداول التجريبي يقترح حين تتحقق شروط المحلل، وقد تمر ساعات أو أيام دون اقتراح. اختر تشغيلاً آخر من القائمة.', 'Paper trading proposes when the analyst\'s conditions are met, and hours or days may pass without a proposal. Choose another run in the list.')
        : T('اضغط «اختبار» على أي استراتيجية في قسم الاستراتيجيات، ثم عد إلى هنا لترى كل قرار وسببه.', 'Press "Test" on any strategy in the Strategies section, then come back to see every decision and its reason.'))), runPicker())] };
  }
  const t = totals();
  const known = t.closed.findLast((d) => d.time + controls.hours * HOUR <= data.end);
  selected = data.decisions.find((d) => d.id === selected?.id) ?? known ?? t.closed.at(-1) ?? data.decisions.at(-1);
  return {
    nodes: [answerPane(t), h('div', { class: 'pair' }, listPane(), h('section', { class: 'detail plate', id: 'detail', tabindex: -1, 'aria-label': T('القرار المختار', 'The chosen decision') })),
      h('section', { class: 'folds', 'aria-label': T('المزيد عن هذا التشغيل', 'More about this run') }, [totalPane(t), pricePane(), flowPane(t)].filter(Boolean))],
    after: () => select(selected),
  };
}

function riskView() {
  const l = data.limits;
  return { nodes: [
    h('section', { class: 'lede' },
      h('h1', {}, T('حدود لا يستطيع أي محلل تجاوزها', 'Limits no analyst can pass')),
      h('p', {}, T(`كل اقتراح شراء يمر بهذه الحدود قبل أن يُنفَّذ، في الاختبار وفي التداول التجريبي معاً. العملات المسموحة ${whole(l.pairs.length)}: ${list(l.pairs.map(coin))}. ملف محلي يستطيع أن يشدّد الحدود فقط، ولا يستطيع أن يرخيها.`,
        `Every proposal to buy passes these limits before it is carried out, in a test and in paper trading alike. ${whole(l.pairs.length)} coins are allowed: ${list(l.pairs.map(coin))}. A local file can only tighten the limits, never loosen them.`), hint('gate'))),
    statusPane(), limitsPane(totals()),
    h('section', { class: 'ruled' }, h('h2', {}, T('آخر ما سجّلته الحمايات', 'What the safeguards last recorded')),
      data.incidents.count ? [h('p', { class: 'muted' }, T(`في السجل ${times(data.incidents.count)}. هذه أحدثها:`, `On record ${times(data.incidents.count)}. These are the newest:`)),
        h('ul', { class: 'status' }, data.incidents.recent.map((x) => h('li', {}, icon('wait', 'waits'), h('div', {}, h('h3', {}, h('bdi', {}, x.source), T('، ', ', '), stamp(x.time)), h('p', { class: 'muted' }, recorded(x.what))))))]
        : h('p', {}, T('لا شيء. كل رفض لبدء التداول التجريبي وكل محاولة لتجاوز حد تُكتب هنا بسببها.', 'Nothing. Every refusal to start paper trading and every attempt to pass a limit is written here with its reason.'))),
  ] };
}

function experimentsView() {
  const look = data.look, kept = data.kept, newest = data.experiments.at(-1);
  const tile = (value, text) => h('div', {}, h('b', {}, h('bdi', { dir: 'ltr' }, value)), h('span', {}, text));
  const span = (part) => T(`من ${dayYear(Date.parse(part.first))} إلى ${dayYear(Date.parse(part.last))}`, `${dayYear(Date.parse(part.first))} to ${dayYear(Date.parse(part.last))}`);
  const chosen = data.experiments.find((e) => e.id === experiment) ?? newest;
  experiment = chosen?.id ?? null;
  return { nodes: [
    h('section', { class: 'lede' },
      h('h1', {}, T('كل فكرة جُرّبت، وهل كسبت حق النظر إلى الفترة المقفلة', 'Every idea that was tried, and whether it earned a look at the kept-aside period')),
      newest ? h('p', {}, T(`تُدرس الفكرة أولاً على فترة الدراسة (${span(newest.train)}). الفترة المقفلة بعدها (${span(newest.test)}) لا تُفتح لها إلا إذا ربحت في الدراسة، ومرة واحدة فقط، ونتيجتها لا تُعاد.`,
        `An idea is first studied on the studied period (${span(newest.train)}). The later period kept aside (${span(newest.test)}) is opened for it only if it gained there, only once, and the result stands.`), hint('look'))
        : [h('p', {}, T('لا تجارب مسجلة بعد. شغّل هذا الأمر في مجلد المشروع، ثم حدّث الصفحة:', 'No experiments recorded yet. Run this in the project folder, then reload the page:')),
          h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1')],
      h('div', { class: 'facts' }, tile(whole(kept.experiments), T('تجارب مسجّلة', 'experiments on record')), tile(whole(kept.backups), T('نسخ احتياطية', 'backups')),
        look ? tile(whole(look.number), T('رقم النظرة التالية', 'number of the next look')) : null, look ? tile(share2(look.chance), T('هامش الحظ فيها', 'its room for luck')) : null)),
    newest ? h('div', { class: 'pair' }, experimentsList(), h('section', { class: 'detail plate', id: 'detail', tabindex: -1, 'aria-label': T('التجربة المختارة', 'The chosen experiment') }, experimentDetail(chosen))) : null,
    h('section', { class: 'folds', 'aria-label': T('عن السجل', 'About the registry') },
      look ? fold(T('كم مرة فُتحت الفترة المقفلة؟', 'How often was the kept-aside period opened?'),
        h('p', {}, look.number === 1 ? T('لم تُفتح لأي فكرة بعد.', 'It has not been opened for any idea yet.')
          : [T(`عدد النسخ التي فُتحت لها حتى الآن: ${whole(look.number - 1)}. النظرة التالية رقمها ${whole(look.number)}، ويُترك فيها للصدفة `, `Versions it has been opened for so far: ${whole(look.number - 1)}. The next look would be number ${whole(look.number)}, and leaves luck `),
            h('bdi', { dir: 'ltr' }, share2(look.chance)), T(' بدل ', ' of room, against '), h('bdi', { dir: 'ltr' }, share2(0.025)), T(' في النظرة الأولى. كل فكرة لاحقة تحتاج ربحاً أوضح لتُحسب.', ' at the first look. Each later idea needs a clearer gain to count.')])) : null,
      fold(T('أوامر تكتبها بيدك، ولا زرّ لها هنا عمداً', 'Commands typed by hand, with no key here on purpose'), h('ul', { class: 'status' },
        h('li', {}, icon('sim'), h('div', {}, h('h3', {}, T('دراسة فكرة على فترة الدراسة وتسجيلها', 'Study an idea on the studied period and record it')), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1 --strategy AgentSlowTrend --change "what changed"'))),
        h('li', {}, icon('lock'), h('div', {}, h('h3', {}, T('الحكم على الفترة المقفلة، مرة واحدة', 'Judge on the kept-aside period, once')),
          h('p', { class: 'muted' }, T('يعرض الأمر الاستراتيجية ورقم النظرة وهامش الحظ، ولا يعمل حتى تكتب رقم التجربة مرة ثانية. تؤخذ نسخة احتياطية قبله.', 'The command shows the strategy, the number of the look and the room for luck, and does not run until you type the experiment number again. A backup is taken first.')),
          h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1 --judge <number>'))),
        h('li', {}, icon('book'), h('div', {}, h('h3', {}, T('حذف قرارات الاختبارات القديمة من السجل الكبير', 'Delete the decisions of old tests from the large journal')),
          h('p', { class: 'muted' }, T('يبقي أحدث تشغيل لكل استراتيجية وكل قرارات التداول التجريبي، ويعرض ما سيحذفه قبل أن يحذف.', 'It keeps the newest run of every strategy and every decision of paper trading, and shows what it would delete before deleting.')),
          h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\prune.ps1'))))),
      fold(T('أين يُحفظ السجل؟', 'Where is the registry kept?'), h('p', {}, T('في ملف صغير مستقل (user_data\\experiments.sqlite) يُحفظ في Git، فتراه على الحاسوب الآخر بعد الرفع. تؤخذ منه نسخة احتياطية قبل كل حكم.', 'In a small file of its own (user_data\\experiments.sqlite) kept in Git, so the other computer sees it after a push. A backup of it is taken before every judgement.')))),
  ].filter(Boolean) };
}

function coverPane() {
  const g = data.ground, coins = Object.entries(g.coins).filter(([, c]) => c), missing = Object.entries(g.coins).filter(([, c]) => !c);
  const from = Math.min(...coins.map(([, c]) => c.first)), to = Math.max(...coins.map(([, c]) => c.last)), p = g.periods;
  const at = (x) => `${(((x - from) / (to - from)) * 100).toFixed(2)}%`;
  const part = (look, a, b) => b > a ? h('i', { class: look, style: `inset-inline-start:${at(a)};width:calc(${at(b)} - ${at(a)})` }) : null;
  return h('section', { class: 'ruled' }, h('h2', {}, T('ما الذي تغطيه الشموع على هذا الحاسوب؟', 'What do the candles on this computer cover?')),
    coins.length ? h('div', { class: 'cover' },
      coins.map(([pair, c]) => {
        const seenTo = p ? Math.min(p.cut, c.last) : c.last, seenFrom = p ? Math.max(p.first, c.first) : c.first;
        return h('div', { class: 'coin' }, h('b', {}, h('bdi', {}, coin(pair))),
          h('div', { class: 'span', role: 'img', 'aria-label': T(`${coin(pair)}: من ${dayYear(c.first)} إلى ${dayYear(c.last - HOUR)}`, `${coin(pair)}: ${dayYear(c.first)} to ${dayYear(c.last - HOUR)}`) },
            part('warm', c.first, seenFrom), part('seen', seenFrom, seenTo), p ? part('kept', Math.max(p.cut, c.first), c.last) : null),
          h('span', { class: c.gaps ? 'loss' : 'muted' }, T(`${whole(c.hours)} ساعة، `, `${whole(c.hours)} hours, `), c.gaps ? T(`${whole(c.gaps)} فجوة`, `${whole(c.gaps)} gaps`) : T('بلا فجوات', 'no gaps')));
      }),
      h('div', { class: 'axis', 'aria-hidden': 'true' }, h('span', {}), h('div', {}, h('span', { dir: 'auto' }, dayYear(from)), p ? h('span', { dir: 'auto' }, T(`خط الفصل ${dayYear(p.cut)}`, `The line ${dayYear(p.cut)}`)) : null, h('span', { dir: 'auto' }, dayYear(to - HOUR))), h('span', {})),
      h('div', { class: 'wrap muted' }, h('span', { class: 'row' }, h('i', { class: 'sw warm' }), T('تمهيد للمؤشرات', 'Warm-up for the indicators')),
        h('span', { class: 'row' }, h('i', { class: 'sw seen' }), T('فترة الدراسة', 'Studied period'), hint('studied')),
        h('span', { class: 'row' }, h('i', { class: 'sw kept' }), T('الفترة المقفلة', 'Kept-aside period'), hint('kept'))))
      : null,
    missing.length ? h('p', { class: 'alert' }, T(`لا شموع لهذه العملات: ${list(missing.map(([pair]) => coin(pair)))}. نزّلها بالأمر:`, `No candles for these coins: ${list(missing.map(([pair]) => coin(pair)))}. Download them with:`), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\fetch.ps1')) : null,
    g.why && !missing.length ? h('p', { class: 'alert' }, h('bdi', { dir: 'ltr' }, g.why)) : null,
    g.prices ? h('p', { class: 'muted' }, T('بصمة الأسعار الآن: ', 'Fingerprint of the prices now: '), h('bdi', { dir: 'ltr' }, g.prices), '.', hint('mark'),
      T(' الشموع من ملفات OKX العامة، دون أي مفتاح. لتنزيل أشهر أحدث: ', ' The candles come from OKX\'s public files, with no key. To download newer months: '), h('bdi', { dir: 'ltr' }, 'scripts\\fetch.ps1')) : null);
}

function marketView() {
  const coins = Object.keys(data.ground.coins).map(coin);
  return { nodes: [
    h('section', { class: 'lede' },
      h('h1', {}, T(`${plural(coins.length, ['عملة واحدة', 'عملتان', 'عملات', 'عملة', 'عملة'], [])} بأسعار OKX الحقيقية، محفوظة على حاسوبك`, `${plural(coins.length, [], ['coin', 'coins'])} with real OKX prices, kept on your computer`)),
      h('p', {}, T('كل قياس واختبار في هذه الصفحة يقرأ من هذه الملفات فقط، دون إنترنت.', 'Every measurement and test on this page reads these files only, without the internet.'))),
    marketPane(), coverPane(),
  ].filter(Boolean) };
}

/** Arabic is searched without its small marks, and with one form of the alef. */
const searchable = (text) => text.toLowerCase().replace(/[\u064b-\u0652]/g, '').replace(/[أإآ]/g, 'ا');

let wordSought = '';

function wordsView() {
  const all = Object.values(WORDS), found = h('dl', { class: 'words' }), count = h('p', { class: 'muted', role: 'status' });
  const field = h('input', { type: 'search', id: 'word', 'data-k': 'word', value: wordSought, placeholder: T('مثلاً: الانزلاق', 'For example: slippage'), oninput: () => { wordSought = field.value; fill(); } });
  const fill = () => {
    const wanted = searchable(field.value.trim()), rows = all.filter(([term, text]) => searchable(`${term} ${text}`).includes(wanted));
    count.textContent = rows.length ? T(`${whole(rows.length)} من ${whole(all.length)}`, `${whole(rows.length)} of ${whole(all.length)}`) : T(`لا مصطلح فيه «${field.value.trim()}». جرّب كلمة أخرى أو امسح البحث.`, `No term holds "${field.value.trim()}". Try another word or clear the search.`);
    found.replaceChildren(...rows.map(([term, text]) => h('div', {}, h('dt', {}, term), h('dd', {}, text))));
  };
  fill();
  return { nodes: [
    h('section', { class: 'lede' },
      h('h1', {}, T('كل كلمة في هذه الصفحة، بجملة بسيطة', 'Every word on this page, in a plain sentence')),
      h('p', {}, T('وتجد علامة «?» بجانب كل مصطلح حيث يظهر، تشرحه في مكانه.', 'A "?" stands beside each term where it appears and explains it in place.'))),
    h('section', {}, h('div', { class: 'wrap' }, h('label', { for: 'word' }, T('ابحث عن كلمة', 'Find a word')), field, count), found),
  ] };
}

const DRAW = { strategies: strategiesView, decisions: decisionsView, risk: riskView, experiments: experimentsView, market: marketView, words: wordsView };

/* ---------- start ---------- */

function message(...lines) {
  $('main').setAttribute('aria-busy', 'false');
  $('main').replaceChildren(h('div', { class: 'message', role: 'status' }, lines));
}

let enterTimer;
function draw(entering) {
  const main = $('main'), held = document.activeElement?.dataset?.k, scroll = window.scrollY;
  watcher.disconnect();
  redraws.clear();
  raceBox = null;
  rail();
  topBar();
  const { nodes, after } = DRAW[view]();
  main.classList.toggle('enter', entering);
  clearTimeout(enterTimer);
  if (entering) enterTimer = setTimeout(() => main.classList.remove('enter'), 2800);
  main.replaceChildren(...nodes);
  main.setAttribute('aria-busy', 'false');
  after?.();
  if (entering) window.scrollTo(0, 0);
  else {
    window.scrollTo(0, scroll);
    if (held) document.querySelector(`[data-k="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
  }
}

/** What changes while somebody watches, painted without rebuilding the section. */
function paintLive() {
  if (!data) return;
  topBar();
  $('jobstrip')?.replaceWith(jobStrip());
  for (const key of document.querySelectorAll('[data-k^="test:"]')) {
    if (measuringNow()) key.setAttribute('aria-disabled', 'true'); else key.removeAttribute('aria-disabled');
  }
}

async function state() {
  const answer = await fetch(`/api/state${chosenRun ? `?run=${encodeURIComponent(chosenRun)}` : ''}`);
  if (answer.status === 404 && chosenRun) { chosenRun = null; return state(); }
  if (!answer.ok) throw new Error(answer.status);
  return answer.json();
}

async function refresh(entering) {
  try {
    data = await state();
    // Without a choice the page shows paper trading where it ran, then the baseline's measurement, then the newest run.
    if (!chosenRun && !data.decisions.length && data.runs.length) {
      chosenRun = (data.runs.find((x) => x.kind === 'dry_run') ?? data.runs.find((x) => x.strategy === data.strategies.baseline) ?? data.runs[0]).run;
      data = await state();
    }
  } catch {
    message(h('p', {}, T('لم تصل بيانات من برنامج اللوحة. تأكد أن نافذته ما زالت مفتوحة، ثم حدّث الصفحة.', 'No data came from the dashboard program. Check that its window is still open, then reload the page.')));
    return;
  }
  chosenRun = data.run ?? chosenRun;
  live = { ...live, job: data.job, paper: data.paper };
  draw(entering);
}

let pollTimer;
async function poll() {
  clearTimeout(pollTimer);
  if (data && !document.hidden) {
    try {
      const found = await (await fetch('/api/live')).json(), was = live;
      const key = (x) => JSON.stringify([x.job?.ended ?? 0, x.job?.done.length ?? 0, x.job?.started ?? 0, x.paper?.running, x.paper?.strategy, x.paper?.ended]);
      live = found;
      if (key(was) !== key(found)) await refresh(false); else paintLive();
    } catch { /* the program stopped: the next press says so */ }
  }
  pollTimer = setTimeout(poll, measuringNow() ? 1200 : live.paper?.running ? 5000 : 9000);
}

function go() {
  const wanted = location.hash.slice(1);
  view = wanted in DRAW ? wanted : 'strategies';
  if (data) { draw(true); $('main').focus({ preventScroll: true }); }
}
window.addEventListener('hashchange', go);
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

$('frequi').append(icon('out'), h('span', {}, T('افتح FreqUI', 'Open FreqUI')));
$('frequi').title = T('تفتح في تبويب جديد', 'Opens in a new tab');
$('frequi').addEventListener('click', () => {
  if (live.frequi === false) say(T('FreqUI متوقفة. شغّل scripts\\ui.ps1 ثم اضغط الزر مرة أخرى.', 'FreqUI is not running. Start scripts\\ui.ps1, then press this again.'));
  else window.open('http://127.0.0.1:8080', '_blank', 'noopener');
});
$('language').append(icon('globe'), h('span', {}, T('English', 'العربية')));
$('language').lang = T('en', 'ar');
$('language').addEventListener('click', () => {
  try { localStorage.setItem('language', T('en', 'ar')); } catch { /* the choice lasts until reload */ }
  location.reload();
});
$('side').setAttribute('aria-label', T('أقسام الصفحة', 'Sections of the page'));
$('message').textContent = T('تُقرأ البيانات…', 'Reading the data…');
go();
rail();
refresh(true).then(poll);
