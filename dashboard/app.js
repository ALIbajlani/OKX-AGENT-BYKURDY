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
const moment = (x) => `${day(x)}${T('، ', ', ')}${clock(x)}`;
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
  const found = [];
  const start = new Date(from);
  for (let m = 0; ; m += 1) {
    const middle = Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + m, 15);
    if (middle > to) break;
    if (middle > from) found.push([middle, month(middle)]);
  }
  if (!found.length) return [[from + (to - from) / 2, day(from + (to - from) / 2)]];
  const every = Math.ceil((found.length * 80) / room);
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

function totals() {
  const bought = data.decisions.filter((d) => d.approved);
  const closed = bought.filter((d) => d.profit !== null);
  const result = [[data.start, 0]];
  for (const d of [...closed].filter((x) => x.closed).sort((a, b) => a.closed - b.closed)) {
    result.push([d.closed, result.at(-1)[1] + d.profit]);
  }
  const pairs = Object.values(data.prices);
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
  const text = [T(`الفترة من ${day(data.start)} إلى ${dayYear(data.end)}. `, `From ${day(data.start)} to ${dayYear(data.end)}. `)];
  if (t.hold.length) {
    const held = t.hold.at(-1)[1], h1 = plain(Math.abs(held));
    text.push(held < 0
      ? T(`لو اشتريت ${whole(data.limits.max_stake)}\u00a0USDT من كل عملة واحتفظت بها، لخسرت ${h1}\u00a0USDT. `, `Buying ${whole(data.limits.max_stake)}\u00a0USDT of each coin and holding would have lost ${h1}\u00a0USDT. `)
      : T(`لو اشتريت ${whole(data.limits.max_stake)}\u00a0USDT من كل عملة واحتفظت بها، لربحت ${h1}\u00a0USDT. `, `Buying ${whole(data.limits.max_stake)}\u00a0USDT of each coin and holding would have gained ${h1}\u00a0USDT. `));
  }
  text.push(T('فترة واحدة لا تثبت أن أي طريقة أفضل.', 'One period does not prove that either way is better.'));
  if (t.closed.length) text.push(T(' الرقم هنا بعد الرسوم فقط. قسم التجارب في الأسفل يخصم أيضاً الانزلاق السعري، فنتيجته أدنى قليلاً.', ' This figure is after fees only. The experiments below also take off slippage, so their result is a little lower.'));
  return h('section', { class: 'answer' },
    h('h1', {}, T(`جرّب الوكيل ${trades(t.closed.length)} بمال وهمي، ${outcome}`, `The agent tried ${trades(t.closed.length)} with pretend money ${outcome}`)),
    h('p', {}, text));
}

function flowPanes(t) {
  const all = data.decisions.length || 1, passed = (100 * t.bought.length) / all, won = (100 * t.wins) / all;
  const edge = (size) => [50 - size / 2, 50 + size / 2];
  const [a, b] = edge(passed), full = '#16352b';
  const band = (...shapes) => s('svg', { class: 'band', viewBox: '0 0 100 100', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, shapes);
  const area = (points, fill) => s('polygon', { points, fill });
  const hours = Math.max(0, ...Object.values(data.prices).map((p) => p.hours));
  // The coins this run really had, by their symbols: the list grows when a coin joins.
  const named = new Intl.ListFormat(ar ? 'ar' : 'en', { type: 'conjunction' }).format(Object.keys(data.prices).map((pair) => pair.split('/')[0]));
  const step = (name, title, shape, value, text) => h('section', { class: `step ${name}` },
    h('h2', { class: 'row' }, icon(name), title), shape, h('strong', {}, value), h('p', { class: 'muted' }, text));
  return [
    step('candles', T('الأسعار', 'Prices'),
      band(Array.from({ length: 24 }, (_, i) => s('rect', { x: i * 4.17 + 0.8, width: 2.4, y: 22 + 18 * Math.sin(i * 1.7), height: 56, fill: '#7d9a8a' }))),
      hours ? T(`${hoursText(hours)} لكل عملة`, `${hoursText(hours)} per coin`) : T('لا أسعار لهذه الفترة', 'No prices for this period'),
      T(`أسعار ${named} الحقيقية من OKX، محفوظة على جهازك.`, `Real ${named} prices from OKX, kept on your computer.`)),
    step('eye', T('المحلل يقترح', 'Analyst'), band(area('0,0 100,0 100,100 0,100', full)),
      plural(data.decisions.length, ['اقتراح شراء واحد', 'اقتراحا شراء', 'اقتراحات شراء', 'اقتراح شراء', 'اقتراح شراء'], ['proposal to buy', 'proposals to buy']),
      data.decisions.some((d) => d.analyst === ADVISED)
        ? T('قواعد ثابتة تفحص شروطها كل ساعة، ومعها نموذج ذكاء اصطناعي مستشاراً: يعترض على الشراء فقط.', 'Fixed rules check their conditions every hour, and an AI model advises them: it can only object to a purchase.')
        : T('يفحص شروطه كل ساعة. هو قواعد ثابتة، وليس ذكاءً اصطناعياً.', 'Checks its conditions every hour. It is fixed rules, not an AI model.')),
    step('gate', T('المخاطر تقرر', 'Risk layer'),
      band(area(`0,0 100,${a} 100,${b} 0,100`, full), area(`0,0 100,0 100,${a}`, '#a9c6a8'), area(`0,100 100,100 100,${b}`, '#a9c6a8')),
      T(`رفضت ${whole(t.refused)} وقبلت ${whole(t.bought.length)}`, `Refused ${whole(t.refused)}, accepted ${whole(t.bought.length)}`),
      T('حدود لا يستطيع المحلل تغييرها. وأي خطأ يعني الرفض.', 'Limits the analyst cannot change. Any error means no.')),
    step('sim', T('المحاكاة تنفذ', 'Simulation'), band(area(`0,${a} 100,${a} 100,${b} 0,${b}`, full)),
      T(`حتى ${whole(data.limits.max_stake)}\u00a0USDT وهمية للصفقة`, `Up to ${whole(data.limits.max_stake)} pretend USDT each`),
      T('لا يصل أي أمر إلى حسابك في OKX.', 'No order ever reaches your OKX account.')),
    step('book', T('السجل يحفظ', 'Journal'),
      band(area(`0,${a} 100,${a} 100,${a + won} 0,${a + won}`, 'var(--color-win)'), area(`0,${a + won} 100,${a + won} 100,${b} 0,${b}`, 'var(--color-danger)')),
      T(`${whole(t.wins)} رابحة و${whole(t.closed.length - t.wins)} خاسرة`, `${whole(t.wins)} won, ${whole(t.closed.length - t.wins)} lost`),
      T('كل قرار وسببه ونتيجته، وتجدها كلها في الأسفل.', 'Every decision, its reason and its result. All of them are below.')),
  ];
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
    const key = month(d.closed), old = byMonth.get(key) ?? { count: 0, wins: 0, total: 0 };
    byMonth.set(key, { count: old.count + 1, wins: old.wins + (d.profit > 0), total: old.total + d.profit });
  }
  return h('section', {},
    h('h2', {}, T('كيف تغيّرت النتيجة مع الوقت؟', 'How did the result change over time?')),
    h('div', { class: 'wrap muted' },
      h('span', { class: 'row' }, h('i', { class: 'sw solid' }), T('الوكيل، بعد الرسوم وقبل الانزلاق السعري، للصفقات المغلقة', 'The agent, after fees and before slippage, closed trades')),
      t.hold.length ? h('span', { class: 'row' }, h('i', { class: 'sw dash' }), T('شراء كل عملة والاحتفاظ بها، دون تكلفة', 'Buying every coin and holding, without costs')) : null),
    picture,
    h('details', {}, h('summary', {}, T('الأرقام شهراً بشهر', 'The figures month by month')),
      h('table', {},
        h('thead', {}, h('tr', {}, [T('الشهر', 'Month'), T('الصفقات', 'Trades'), T('الرابحة', 'Won'), T('النتيجة USDT', 'Result USDT')].map((x, i) => h('th', { scope: 'col', class: i ? 'num' : null }, x)))),
        h('tbody', {}, [...byMonth].map(([name, m]) => h('tr', {}, h('th', { scope: 'row' }, name),
          h('td', { class: 'num' }, whole(m.count)), h('td', { class: 'num' }, whole(m.wins)), h('td', { class: `num ${m.total < 0 ? 'loss' : 'win'}` }, signed(m.total))))))));
}

function pricePanes(t) {
  const pairs = Object.entries(data.prices);
  if (!pairs.length) return [];
  const range = margin(pairs.flatMap(([, p]) => p.close.map((c) => c / p.close[0] - 1)), 0.06);
  return pairs.map(([pair, p]) => {
    const own = t.closed.filter((d) => d.pair === pair);
    const total = sum(own, (d) => d.profit), change = p.close.at(-1) / p.close[0] - 1;
    const height = (d) => p.close[nearest(p.time, d.time)] / p.close[0] - 1;
    const byTime = own.map((d) => d.time);
    const picture = chart({
      title: T(`تغيّر سعر ${coin(pair)}: ${signedPercent(change)}`, `Change in the price of ${coin(pair)}: ${signedPercent(change)}`),
      height: 250, times: [data.start, data.end], values: range, axis: signedPercent, side: 12, marksOnTime: months(data.start, data.end),
      draw: ({ svg, x, y }) => {
        svg.append(s('path', { d: path(p.time.map((time, i) => [x(time), y(p.close[i] / p.close[0] - 1)])), class: 'line price' }));
        for (const d of own) {
          const cx = x(d.time), cy = y(height(d)), up = d.profit > 0, k = up ? -1 : 1;
          svg.append(s('path', { d: `M${cx - 7} ${cy - 5 * k}h14L${cx} ${cy + 8 * k}z`, class: `mark ${up ? 'up' : 'down'}${selected?.id === d.id ? ' on' : ''}` }));
        }
      },
      near: own.length ? (time) => {
        const d = own[nearest(byTime, time)];
        return { time: d.time, lines: [moment(d.time), `${d.profit > 0 ? T('ربح', 'Won') : T('خسارة', 'Lost')} ${signed(d.profit)}\u00a0USDT`, T('اضغط لترى السبب', 'Press to see why')] };
      } : null,
      press: (time) => { const d = own.find((x) => x.time === time); if (d) select(d, true); },
    });
    return h('section', { class: 'half' },
      h('h2', {}, T(`${coin(pair)}: ${trades(own.length)}، والنتيجة ${signed(total)}\u00a0USDT`, `${coin(pair)}: ${trades(own.length)}, result ${signed(total)}\u00a0USDT`)),
      h('div', { class: 'wrap muted' }, T('الخط هو السعر، وكل علامة صفقة:', 'The line is the price, each mark is a trade:'),
        h('span', { class: 'row' }, icon('win', 'win'), T('رابحة', 'won')), h('span', { class: 'row' }, icon('loss', 'loss'), T('خاسرة', 'lost'))),
      picture);
  });
}

function listPane() {
  const filter = { result: 'all', pair: 'all', by: 'time', down: true };
  const kinds = { all: () => true, won: (d) => d.profit > 0, lost: (d) => d.profit !== null && d.profit <= 0, refused: (d) => !d.approved };
  const body = h('tbody', {}), count = h('p', { class: 'muted', role: 'status' });
  const head = (by, text, look) => h('th', { scope: 'col', class: look, 'data-by': by }, h('button', {
    type: 'button', onclick: () => { filter.down = filter.by === by ? !filter.down : true; filter.by = by; fill(); },
  }, text, h('span', { 'aria-hidden': 'true' })));
  const heads = h('tr', {}, head('time', T('الوقت (UTC)', 'Time (UTC)')), h('th', { scope: 'col' }, T('العملة', 'Coin')),
    h('th', { scope: 'col', class: 'hide-small' }, T('القرار', 'Decision')), head('profit', 'USDT', 'num'));
  const fill = () => {
    const rows = data.decisions.filter((d) => kinds[filter.result](d) && (filter.pair === 'all' || d.pair === filter.pair));
    const empty = filter.down ? -Infinity : Infinity;
    rows.sort((a, b) => ((b[filter.by] ?? empty) - (a[filter.by] ?? empty) || b.time - a.time) * (filter.down ? 1 : -1));
    for (const cell of heads.querySelectorAll('[data-by]')) {
      const on = cell.dataset.by === filter.by;
      cell.setAttribute('aria-sort', on ? (filter.down ? 'descending' : 'ascending') : 'none');
      cell.querySelector('span').textContent = on ? (filter.down ? ' ▾' : ' ▴') : '';
    }
    count.textContent = rows.length ? T(`${whole(rows.length)} من ${whole(data.decisions.length)}`, `${whole(rows.length)} of ${whole(data.decisions.length)}`)
      : T('لا قرارات بهذا الاختيار. اختر «الكل».', 'No decisions match. Choose "All".');
    body.replaceChildren(...rows.map((d) => {
      const [name, look, text] = !d.approved ? ['no', 'muted', T('رُفض', 'Refused')] : d.profit === null ? ['wait', '', T('مفتوحة', 'Open')]
        : d.profit > 0 ? ['win', 'win', T('ربح', 'Won')] : ['loss', 'loss', T('خسارة', 'Lost')];
      return h('tr', { 'data-id': d.id, 'aria-selected': String(selected?.id === d.id) },
        h('td', {}, h('button', { type: 'button', class: 'open', onclick: () => select(d) }, moment(d.time))), h('td', {}, coin(d.pair)),
        h('td', { class: 'hide-small' }, h('span', { class: `row ${look}` }, icon(name), text)), h('td', { class: `num ${look}` }, d.profit === null ? '' : signed(d.profit)));
    }));
  };
  fill();
  return h('section', { class: 'list' },
    h('h2', {}, T('كل قرار اتخذه', 'Every decision it made')),
    h('div', { class: 'wrap' },
      segments(T('النتيجة', 'Result'), [['all', T('الكل', 'All')], ['won', T('رابحة', 'Won')], ['lost', T('خاسرة', 'Lost')], ['refused', T('مرفوضة', 'Refused')]], 'all', (x) => { filter.result = x; fill(); }),
      h('label', { class: 'row' }, T('العملة', 'Coin'), h('select', { onchange: (e) => { filter.pair = e.target.value; fill(); } },
        h('option', { value: 'all' }, T('كلتاهما', 'Both')), data.limits.pairs.map((x) => h('option', { value: x }, coin(x))))), count),
    h('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': T('القرارات', 'Decisions') }, h('table', {}, h('caption', { class: 'only-read' }, T('القرارات', 'Decisions')), h('thead', {}, heads), body)));
}

function select(decision, move) {
  selected = decision;
  for (const row of document.querySelectorAll('[data-id]')) {
    const on = Number(row.dataset.id) === decision.id;
    row.setAttribute('aria-selected', String(on));
    if (on && move) row.scrollIntoView({ block: 'nearest' });
  }
  for (const box of document.querySelectorAll('.half .chart')) redraws.get(box)();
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
  const checks = known.filter(([, x]) => !x[3]), objections = known.filter(([key, x]) => x[3] && d.passed.includes(key));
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
  if (mine !== question) return;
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
    h('div', { class: 'wrap muted' }, h('span', { class: 'row' }, h('i', { class: 'sw', style: 'background:#a9cda8' }), T('المدى المحتمل', 'Possible range')),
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
  return h('section', { class: 'half' }, h('h2', {}, T('الحدود التي تحميك، وكم مرة منعت الشراء', 'The limits, and how often each one stopped a purchase')),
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

function experimentsPane() {
  const all = data.experiments, newest = all.at(-1);
  const title = h('h2', {}, T('التجارب: ما الذي جُرّب وكيف انتهى؟', 'Experiments: what was tried and how did it end?'));
  if (!newest) {
    return h('section', {}, title,
      h('p', {}, T('لا تجارب مسجلة بعد. شغّل هذا الأمر في مجلد المشروع، ثم حدّث الصفحة:', 'No experiments recorded yet. Run this in the project folder, then reload the page:')),
      h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1'));
  }
  const span = (part) => T(`من ${day(Date.parse(part.first))} إلى ${dayYear(Date.parse(part.last))}`, `${day(Date.parse(part.first))} to ${dayYear(Date.parse(part.last))}`);
  const money = (x) => h('td', { class: `num ${x < 0 ? 'loss' : x > 0 ? 'win' : ''}` }, signed(x));
  const heads = [[T('رقم', 'No.'), 'num'], [T('الاستراتيجية', 'Strategy')], [T('ما الذي تغيّر', 'What changed')],
    [T('الدراسة USDT', 'Studied USDT'), 'num'], [T('صفقات الدراسة', 'Studied trades'), 'num'],
    [T('المقفلة USDT', 'Kept-aside USDT'), 'num'], [T('صفقات المقفلة', 'Kept-aside trades'), 'num'], [T('الحكم', 'Verdict')]];
  // The kept-aside period of an idea is only named until it is opened for it.
  const judged = (e) => e.test.trades !== undefined, shown = judged(newest) ? newest.test : newest.train;
  const markets = Object.entries(shown.market).sort((a, b) => b[1] - a[1]), look = data.look;
  const room = (x) => h('bdi', { dir: 'ltr' }, share2(x));
  return h('section', {}, title,
    h('p', {}, T(`كل فكرة تُدرس أولاً على فترة يُسمح بدراستها (${span(newest.train)}). الفترة المقفلة بعدها (${span(newest.test)}) لا تُفتح لفكرة إلا إذا ربحت في الدراسة، ومرة واحدة فقط، ونتيجتها لا تُعاد.`,
      `Every idea is first studied on a period it may learn from (${span(newest.train)}). The later period kept aside (${span(newest.test)}) is opened for an idea only if it gained where it studied, only once, and the result stands.`)),
    look ? h('p', { class: 'muted' }, look.number === 1 ? T('لم تُفتح هذه الفترة المقفلة لأي فكرة بعد.', 'This kept-aside period has not been opened for any idea yet.')
      : [T(`عدد النسخ التي فُتحت لها هذه الفترة المقفلة حتى الآن: ${whole(look.number - 1)}. النظرة التالية رقمها ${whole(look.number)}، ويُترك فيها للصدفة `, `Versions this kept-aside period has been opened for so far: ${whole(look.number - 1)}. The next look would be number ${whole(look.number)}, and leaves luck `),
        room(look.chance), T(' بدل ', ' of room, against '), room(0.025), T(' في النظرة الأولى. كل فكرة لاحقة تحتاج ربحاً أوضح لتُحسب.', ' at the first look. Each later idea needs a clearer gain to count.')]) : null,
    h('div', { class: 'wide', tabindex: 0, role: 'region', 'aria-label': T('التجارب', 'Experiments') },
      h('table', {}, h('caption', { class: 'only-read' }, T('التجارب', 'Experiments')),
        h('thead', {}, h('tr', {}, heads.map(([text, look]) => h('th', { scope: 'col', class: look }, text)))),
        h('tbody', {}, [...all].reverse().map((e) => {
          const [name, look, words] = OUTCOMES[e.verdict] ?? ['wait', '', e.verdict];
          return h('tr', {}, h('th', { scope: 'row', class: 'num' }, whole(e.id)), h('td', {}, h('bdi', {}, e.strategy)),
            h('td', {}, h('bdi', { dir: 'auto' }, e.change), e.parent ? h('span', { class: 'muted' }, T(` (تعديل على ${whole(e.parent)})`, ` (changes no. ${whole(e.parent)})`)) : null,
              e.data === newest.data ? null : h('span', { class: 'muted' }, e.data ? T(' · قيست على أسعار أخرى', ' · measured on other prices') : T(' · أسعارها غير مسجّلة', ' · its prices were not recorded'))),
            money(e.train.profit), h('td', { class: 'num' }, whole(e.train.trades)),
            ...(judged(e) ? [money(e.test.profit), h('td', { class: 'num' }, whole(e.test.trades))] : [h('td', { class: 'num muted' }, T('مغلقة', 'closed')), h('td', { class: 'num muted' }, '—')]),
            h('td', {}, h('span', { class: `row ${look}` }, icon(name), words)));
        })))),
    h('h3', {}, T(`التجربة ${whole(newest.id)}: ما مدى متانة النتيجة؟`, `Experiment ${whole(newest.id)}: how solid is the result?`)),
    h('ul', { class: 'ranges' }, [[T('فترة الدراسة', 'Studied period'), newest.train], [T('الفترة المقفلة', 'Kept-aside period'), newest.test]].map(([name, part]) => {
      const edges = part.interval;
      const rate = (x) => h('bdi', { dir: 'ltr' }, share2(x)), side = part.paid ?? data.cost / 2; // what it paid a side; data.cost is the fee for both sides
      const usdt = (x) => [h('bdi', { dir: 'ltr' }, signed(x)), '\u00a0USDT'];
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
      if (part.trades === undefined) return h('li', {}, icon('wait'), h('span', {}, h('b', {}, name), line(newest.verdict === 'may_look'
        ? T('ما زالت مغلقة. هذه الفكرة كسبت حق فتحها مرة واحدة، بهذا الأمر في مجلد المشروع:', 'Still closed. This idea earned one look at it, with this command in the project folder:')
        : T('ما زالت مغلقة، وهذه الفكرة لم تكسب حق فتحها.', 'Still closed, and this idea has not earned a look at it.')),
        newest.verdict === 'may_look' ? h('code', { class: 'command' }, `powershell -ExecutionPolicy Bypass -File scripts\\evaluate.ps1 --judge ${newest.id}`) : null));
      // A later look at the same period is held to more than the usual range.
      const held = part.chance === undefined ? null : line(T(`كانت هذه النظرة رقم ${whole(newest.test_uses + 1)} إلى الفترة المقفلة، فتُرك للصدفة `, `This was look number ${whole(newest.test_uses + 1)} at the kept-aside period, which left luck `), room(part.chance), T('.', ' of room.'),
        part.bar === null ? null : [T(' بهذا القدر لا يقل متوسط الصفقة عن ', ' With that little room an average trade is worth at least '), usdt(part.bar), '.', part.bar > 0 ? null : T(' وهذا لا يتجاوز الصفر.', ' That does not clear zero.')]);
      if (!edges) return h('li', {}, icon('wait'), h('span', {}, h('b', {}, name), line(T(`${trades(part.trades)} فقط. أقل من 30 صفقة لا تكفي لحساب مجال.`, `Only ${trades(part.trades)}. Fewer than 30 are too few to give a range.`)), cost, worth, held, pieces));
      const beyond = edges[0] > 0 || edges[1] < 0;
      // At a later look the usual range can clear zero while what the idea is held to does not.
      const short = edges[0] > 0 && typeof part.bar === 'number' && part.bar <= 0;
      return h('li', {}, icon(short ? 'wait' : beyond ? (edges[0] > 0 ? 'yes' : 'no') : 'wait'), h('span', {}, h('b', {}, name),
        line(T('متوسط الصفقة بين ', 'An average trade lies between '), h('bdi', { dir: 'ltr' }, signed(edges[0])), T(' و', ' and '), usdt(edges[1]), '. ',
          short ? T('المجال المعتاد فوق الصفر، لكنه لا يكفي في نظرة لاحقة.', 'The usual range is above zero, but that is not enough at a later look.')
            : beyond ? (edges[0] > 0 ? T('المجال كله فوق الصفر.', 'The whole range is above zero.') : T('المجال كله تحت الصفر.', 'The whole range is below zero.')) : T('المجال يشمل الصفر، فالنتيجة قد تكون صدفة.', 'The range includes zero, so the result may be chance.')), held, cost, worth, best, pieces));
    })),
    h('p', { class: 'muted' }, T('المجال يحوي متوسط الصفقة 95 مرة من 100 لو أُعيد سحب الصفقات نفسها. الصفقات ليست مستقلة تماماً، فالمجال الحقيقي أوسع. ', 'The range holds the average trade 95 times in 100 if the same trades are drawn again. Trades are not fully independent, so the true range is wider. '),
      newest.data ? T('بصمة الأسعار المستخدمة: ', 'Fingerprint of the prices used: ') : null, newest.data ? h('bdi', { dir: 'ltr' }, newest.data) : null,
      newest.data ? T('. تتغير البصمة إذا تغيّر أي سعر، ولا تُقارن تجربتان ببصمتين مختلفتين.', '. It changes if any price changes, and two experiments with different fingerprints are not compared.') : null),
    h('details', {}, h('summary', {}, judged(newest) ? T(`التجربة ${whole(newest.id)} حسب حالة السوق، في الفترة المقفلة`, `Experiment ${whole(newest.id)} by market condition, on the kept-aside period`)
      : T(`التجربة ${whole(newest.id)} حسب حالة السوق، في فترة الدراسة`, `Experiment ${whole(newest.id)} by market condition, on the studied period`)),
      h('div', { class: 'wide small', tabindex: 0, role: 'region', 'aria-label': T('حسب حالة السوق', 'By market condition') }, h('table', {}, h('caption', { class: 'only-read' }, T('حسب حالة السوق', 'By market condition')), h('thead', {}, h('tr', {}, [[T('حالة السوق', 'Market condition')], [T('نسبتها من الوقت', 'Share of the time'), 'num'], [T('الصفقات', 'Trades'), 'num'], ['USDT', 'num']].map(([text, look]) => h('th', { scope: 'col', class: look }, text)))),
        h('tbody', {}, markets.map(([name, share]) => {
          const got = shown.by_condition[name] ?? { trades: 0, profit: 0 };
          return h('tr', {}, h('th', { scope: 'row' }, condition(name)), h('td', { class: 'num' }, percent(share)), h('td', { class: 'num' }, whole(got.trades)), money(got.profit));
        }))))));
}

function statusPane() {
  const answer = h('p', { role: 'status' });
  const check = h('button', { type: 'button', class: 'key', onclick: async () => {
    check.disabled = true; answer.textContent = T('يُفحص الآن…', 'Checking…');
    try {
      const { reachable } = await (await fetch('/api/okx')).json();
      answer.textContent = reachable ? T('OKX متاحة لهذا البرنامج. يمكن تجربة التداول التجريبي المباشر.', 'This program can reach OKX. Live paper trading can be tried.')
        : T('لا يستطيع البرنامج الوصول إلى OKX من هذه الشبكة، حتى لو فتح موقعها في المتصفح.', 'This program cannot reach OKX from this network, even if its website opens in your browser.');
    } catch { answer.textContent = T('توقف برنامج اللوحة. شغّله ثم حدّث الصفحة.', 'The dashboard program has stopped. Start it, then reload the page.'); }
    check.disabled = false;
  } }, T('افحص الوصول إلى OKX', 'Check access to OKX'));
  const line = (name, look, title, text, more) => h('li', {}, icon(name, look), h('div', {}, h('h3', {}, title), h('p', { class: 'muted' }, text), more));
  return h('section', { class: 'half' }, h('h2', {}, T('ما الذي يعمل الآن؟', 'What works now?')), h('ul', { class: 'status' },
    line('yes', 'win', T('الاختبار على أسعار سابقة', 'Testing on past prices'), T('يعمل دون إنترنت، وهو مصدر كل ما في هذه الصفحة.', 'Works without the internet. It is where this page comes from.')),
    data.available.dry_run ? line('yes', 'win', T('التداول التجريبي المباشر', 'Live paper trading'), T('توجد قرارات مسجلة. اخترها من أعلى الصفحة.', 'It has recorded decisions. Choose it at the top of the page.'))
      : line('wait', '', T('التداول التجريبي المباشر', 'Live paper trading'), T('لم يبدأ بعد. يحتاج إلى أسعار OKX المباشرة.', 'Not started yet. It needs live prices from OKX.'), h('div', { class: 'wrap', style: 'margin-block-start:8px' }, check, answer)),
    data.decisions.some((d) => d.analyst === ADVISED)
      ? line('yes', 'win', T('نموذج ذكاء اصطناعي', 'An AI model'), T('مستشار في هذا التشغيل: يعترض على الشراء فقط. لا يقترح ولا ينفذ، وطبقة المخاطر تحكم بعده.', 'It advises in this run and can only object to a purchase. It proposes and places nothing, and the risk layer rules after it.'))
      : line('wait', '', T('نموذج ذكاء اصطناعي', 'An AI model'), T('غير مستخدم في هذا التشغيل. المحلل قواعد ثابتة.', 'Not used in this run. The analyst is a set of fixed rules.')),
    data.halted ? line('no', 'loss', T('زر الإيقاف: الشراء موقوف', 'Kill switch: buying is off'), T('لن يشتري الوكيل شيئاً حتى تعيد تشغيله بالأمر:', 'The agent buys nothing until you switch it back on with:'), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\kill.ps1 -Off'))
      : line('yes', 'win', T('زر الإيقاف: الشراء مسموح', 'Kill switch: buying is allowed'), T('لإيقاف كل شراء جديد فوراً شغّل:', 'To stop every new purchase at once, run:'), h('code', { class: 'command' }, 'powershell -ExecutionPolicy Bypass -File scripts\\kill.ps1')),
    data.incidents.count ? line('wait', '', T(`تدخّلت الحمايات ${times(data.incidents.count)}`, `Safeguards had to act ${times(data.incidents.count)}`), T('آخر مرة:', 'Last time:'), h('code', { class: 'command' }, `${data.incidents.recent[0].time.slice(0, 16).replace('T', ' ')} · ${data.incidents.recent[0].source}: ${data.incidents.recent[0].what}`))
      : line('yes', 'win', T('لم تُسجَّل أي محاولة لتجاوز الحدود', 'No attempt to get past a limit is on record'), T('كل محاولة لتجاوز حد أو تعطيل حماية تُسجَّل وتظهر هنا.', 'Every attempt to pass a limit or switch a safeguard off is recorded and shown here.')),
    line('no', 'loss', T('التداول بمال حقيقي', 'Trading real money'), T('مغلق. سكربتات التشغيل ترفض العمل إن وجدت مفاتيح أو تعطّل الوضع التجريبي.', 'Closed. The start scripts refuse to run if they find keys or if paper mode is off.'))));
}

/* ---------- start ---------- */

function message(...lines) {
  $('main').setAttribute('aria-busy', 'false');
  $('main').replaceChildren(h('div', { class: 'message', role: 'status' }, lines));
}

async function load(kind) {
  try {
    const answer = await fetch(`/api/state?kind=${kind}`);
    if (!answer.ok) throw new Error(answer.status);
    data = await answer.json();
  } catch {
    message(h('p', {}, T('لم تصل بيانات من برنامج اللوحة. تأكد أن نافذته ما زالت مفتوحة، ثم حدّث الصفحة.', 'No data came from the dashboard program. Check that its window is still open, then reload the page.')));
    return;
  }
  const ok = !data.unsafe.length;
  $('safe').replaceChildren(icon(ok ? 'gate' : 'no'), ok ? T('محاكاة فقط: لا مال حقيقي ولا مفاتيح', 'Simulation only: no real money, no keys') : T(`إعداد غير آمن: ${data.unsafe.join('، ')}`, `Unsafe settings: ${data.unsafe.join(', ')}`),
    data.halted ? h('span', { class: 'halt' }, T('الشراء موقوف', 'Buying is off')) : '');
  const kinds = segments(T('مصدر القرارات', 'Source of the decisions'), [['backtest', T('أسعار سابقة', 'Past prices')], ['dry_run', T('مباشر تجريبي', 'Live paper')]], kind, load);
  [...kinds.children].forEach((key, i) => { key.disabled = !Object.values(data.available)[i]; });
  kinds.id = 'kinds';
  $('kinds').replaceWith(kinds);
  if (!data.decisions.length) {
    message(h('p', {}, T('لا قرارات مسجلة بعد. شغّل هذا الأمر في مجلد المشروع، ثم حدّث الصفحة:', 'No decisions recorded yet. Run this in the project folder, then reload the page:')),
      h('code', {}, 'powershell -ExecutionPolicy Bypass -File scripts\\backtest.ps1 --strategy AgentStrategy'));
    return;
  }
  watcher.disconnect();
  redraws.clear();
  const t = totals();
  // Opens on a trade old enough to show what really happened after it.
  const known = t.closed.findLast((d) => d.time + controls.hours * HOUR <= data.end);
  selected = known ?? t.closed.at(-1) ?? data.decisions.at(-1);
  $('main').replaceChildren(answerPane(t), ...flowPanes(t), totalPane(t), ...pricePanes(t), listPane(),
    h('section', { class: 'detail', id: 'detail', tabindex: -1, 'aria-label': T('القرار المختار', 'The chosen decision') }), ...[marketPane()].filter(Boolean), experimentsPane(), limitsPane(t), statusPane());
  $('main').setAttribute('aria-busy', 'false');
  select(selected);
}

$('language').textContent = T('English', 'العربية');
$('language').lang = T('en', 'ar');
$('language').addEventListener('click', () => {
  try { localStorage.setItem('language', T('en', 'ar')); } catch { /* the choice lasts until reload */ }
  location.reload();
});
$('message').textContent = T('تُقرأ القرارات…', 'Reading the decisions…');
load('backtest');
