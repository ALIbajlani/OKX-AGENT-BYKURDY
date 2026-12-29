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
/** One kind of information, one lamp: its colour, its icon and its word, the same on every page. */
const LAMP = { buy: 'yes', run: 'pulse', win: 'win', loss: 'loss', no: 'no', warn: 'warn', base: 'flag', wait: 'wait' };
const lamp = (kind, text) => h('span', { class: `k k-${kind === 'no' ? 'loss' : kind}` }, icon(LAMP[kind]), text);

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
  const hidden = data.decisions.filter((d) => d.hidden).length;
  if (hidden) text.push(T(`${whole(hidden)} نتيجة بعد خط الفترة المقفلة (${dayYear(data.line)}) محجوبة، ولا تدخل في هذا المجموع. `, `${whole(hidden)} results after the line of the kept-aside period (${dayYear(data.line)}) are hidden and are not in this total. `));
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
      const [name, look, text] = d.hidden ? ['lock', 'waits', T('محجوبة', 'Hidden')] : !d.approved ? ['no', 'loss', T('رُفض', 'Refused')] : d.state === 'unfilled' ? ['warn', 'k-warn', T('لم يُنفَّذ', 'Never bought')] : d.profit === null ? ['pulse', 'k-run', T('مفتوحة', 'Open')]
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
  else if (d.hidden) story = T('قبلته طبقة المخاطر. نتيجته تقع بعد خط الفترة المقفلة، فلا تُعرض في هذه الصفحة.', 'The risk layer accepted it. Its result lies after the line of the kept-aside period, so this page does not show it.');
  else if (d.state === 'unfilled') story = T('قبلته طبقة المخاطر، لكن أمر الشراء لم يُنفَّذ في السوق، فلم تُفتح صفقة.', 'The risk layer accepted it, but the order to buy was never filled in the market, so no trade was opened.');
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
    h('div', {}, h('h2', {}, T(`${coin(d.pair)}، ${moment(d.time)}`, `${coin(d.pair)}, ${moment(d.time)}`)), h('p', {}, story), d.trade ? h('p', { class: 'muted' }, T('رقم الصفقة في Freqtrade: ', 'Trade number in Freqtrade: '), h('bdi', { dir: 'ltr' }, `#${d.trade}`)) : null),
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
      kept_aside: T('هذا القرار بعد خط الفترة المقفلة. ما حدث بعده لا يُعرض.', 'This decision lies after the line of the kept-aside period. What happened after it is not shown.'),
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
    market.behind_hours > 3 ? h('p', { class: 'row k-warn' }, icon('clock'), T(`صورة من الماضي: عمرها ${days > 1 ? `${whole(days)} يوماً` : hoursText(market.behind_hours)}. لا تصلح لقرار الآن، وتتحدث حين تُنزَّل شموع أحدث أو يتوفر اتصال مباشر بـOKX.`,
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
  if (adviser) return ['لم يُسمع المستشار، فلم يُشترَ شيء. ', /anthropic package is not installed/.test(adviser[1]) ? 'حزمة anthropic غير مثبتة على هذا الحاسوب.' : /cost of asking was not agreed/.test(adviser[1]) ? 'لم توافق على كلفة السؤال.' : /failed a moment ago/.test(adviser[1]) ? 'الخدمة فشلت قبل لحظة، فلم تُسأل من جديد.' : h('bdi', { dir: 'ltr' }, adviser[1])];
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
  baseline: [T('المرجع', 'The baseline'), T('الاستراتيجية التي تُقاس بها كل استراتيجية أخرى: AgentSlowTrend. هي الخط البنفسجي في السباق وفي كل شريط. المرجع ليس رابحاً بالضرورة؛ هو فقط نقطة المقارنة الثابتة.', 'The strategy every other one is set beside: AgentSlowTrend. It is the violet line in the race and in every bar. The baseline is not necessarily profitable; it is only the fixed point of comparison.')],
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
  ['overview', T('نظرة', 'Overview'), 'pulse'],
  ['strategies', T('الاستراتيجيات', 'Strategies'), 'all'],
  ['decisions', T('القرارات', 'Decisions'), 'eye'],
  ['insight', T('ما وراء القرار', 'Behind the decision'), 'info'],
  ['versus', T('المقارنة الحية', 'Live comparison'), 'versus'],
  ['risk', T('المخاطر', 'Risk'), 'gate'],
  ['experiments', T('سجل التجارب', 'Experiments'), 'sim'],
  ['market', T('السوق والأسعار', 'Market and prices'), 'candles'],
  ['words', T('المصطلحات', 'Glossary'), 'book'],
];

let view = 'overview', drawnAt = 0, chosenRun = null, live = { job: null, paper: null }, refusal = null, hot = null, raceBox = null;
const openRungs = new Set();
const local = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' });
const stamp = (x) => x ? local.format(typeof x === 'string' ? Date.parse(x) : x) : T('لا يوجد بعد', 'none yet');
const brief = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'numeric', year: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const season = date({ month: 'short', year: 'numeric' });
const list = (names) => new Intl.ListFormat(ar ? 'ar' : 'en', { type: 'conjunction' }).format(names);
const usdt = (x) => [h('bdi', { dir: 'ltr' }, signed(x)), '\u00a0USDT'];

function rail() {
  const waiting = data ? needs().length : 0;
  $('nav').replaceChildren(...VIEWS.map(([name, text, picture]) => h('li', {}, h('a', { href: `#${name}`, 'aria-current': name === view ? 'page' : null }, icon(picture), h('span', {}, text),
    name === 'experiments' && data?.experiments.length ? h('span', { class: 'count' }, whole(data.experiments.length)) : null,
    name === 'overview' && waiting ? h('span', { class: 'count warn', title: T('يحتاج انتباهك', 'Needs your attention') }, whole(waiting)) : null))));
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

const BUSY = T('عمل آخر يجري الآن. انتظر حتى ينتهي.', 'Other work is running now. Wait until it ends.');

/** Starts one piece of work in the dashboard program: a measurement, an update, a comparison or an estimate. */
async function startJob(where, body) {
  if (measuringNow()) { say(BUSY); return false; }
  try {
    const { ok, status, found } = await post(where, body);
    if (!ok) {
      say(status === 409 ? (/estimate/.test(found.detail ?? '') ? T('انتهت صلاحية التقدير أو تغيّر الكود أو الأسعار بعده. احسب الكلفة من جديد.', 'The estimate has expired, or the code or the prices changed after it. Count the cost again.') : BUSY)
        : T('رفض البرنامج هذا الطلب.', 'The program refused this request.'));
      if (status === 409) refresh(false);
      return false;
    }
    live.job = found;
    paintLive();
    $('jobstrip')?.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    poll();
    return true;
  } catch { say(STOPPED); return false; }
}

/** `token` is the owner's yes to an estimate of the adviser's cost. Without it only kept answers are used. */
const testNow = (name, token = '') => startJob('/api/test', { strategy: name, token });

/** A refusal in the page's language where the page knows the sentence; the program's own words otherwise. */
function why(text) {
  if (!text) return '';
  if (/the anthropic package is not installed/.test(text)) return T('هذه الاستراتيجية تسأل المستشار قبل كل شراء، وحزمة anthropic غير مثبتة على هذا الحاسوب. دونها لا يُسأل أحد ولا يُشترى شيء. ثبّتها من requirements-adviser.txt.', 'This strategy asks the adviser before every purchase, and the anthropic package is not installed on this computer. Without it nobody is asked and nothing is bought. Install it from requirements-adviser.txt.');
  if (/every new question costs money/.test(text)) return T('هذه الاستراتيجية تسأل المستشار قبل كل شراء، وكل سؤال جديد يكلّف مالاً. حدّد عدد الأسئلة التي توافق على دفعها، ثم ابدأ.', 'This strategy asks the adviser before every purchase, and every new question costs money. Say how many questions you agree to pay for, then start.');
  const unfed = /^(\w+) reads (funding rates|swap prices) beside the candles, and they cannot be had now: (.*)$/s.exec(text);
  if (unfed) return [T(`${unfed[1]} تقرأ ${unfed[2] === 'funding rates' ? 'معدلات التمويل' : 'أسعار العقود الدائمة'} بجانب الشموع، ولا يمكن جلبها مباشرة الآن، فلم تبدأ. السبب كما كتبه البرنامج: `, `${unfed[1]} reads ${unfed[2]} beside the candles, and they cannot be had live now, so it did not start. The reason in the program's own words: `), h('bdi', { dir: 'ltr' }, unfed[3])];
  if (/switched off or restarted/.test(text)) return T('أُطفئ الحاسوب أو أُعيد تشغيله أثناء عمله. يبقى متوقفاً حتى تبدأه من جديد.', 'The computer was switched off or restarted while it ran. It stays stopped until it is started again.');
  if (text.startsWith('OKX is not reachable')) return T('لا يستطيع البرنامج الوصول إلى OKX من هذه الشبكة، فلن تصل أسعار مباشرة. جرّب من الحاسوب الذي يصل إلى OKX.', 'This program cannot reach OKX from this network, so no live prices would arrive. Try from the computer that reaches OKX.');
  const busy = /^(\w+) is already paper trading/.exec(text);
  if (busy) return T(`${busy[1]} تعمل الآن على هذا الحاسوب. أوقفها أولاً.`, `${busy[1]} is paper trading on this computer now. Stop it first.`);
  if (text === 'stopped by hand') return T('أُوقف بالزر.', 'Stopped with the key.');
  const alone = /^it ended by itself: (.*)$/s.exec(text);
  if (alone) return [T('انتهى من تلقاء نفسه. آخر ما كتبه البرنامج: ', 'It ended by itself. The last thing the program wrote: '), h('bdi', { dir: 'ltr' }, alone[1])];
  return [T('السبب كما كتبه البرنامج: ', 'The reason in the program\'s own words: '), h('bdi', { dir: 'ltr' }, text)];
}

async function paperNow(action, name, key, questions = 0) {
  if (key.getAttribute('aria-disabled') === 'true') return;
  key.setAttribute('aria-disabled', 'true');
  key.lastChild.textContent = action === 'start' ? T('يفحص…', 'Checking…') : T('يوقف…', 'Stopping…');
  try {
    const { ok, found } = await post('/api/paper', { action, strategy: name, questions });
    if (!ok) { say(T('رفض البرنامج هذا الطلب.', 'The program refused this request.')); }
    refusal = ok && found.refused ? { strategy: name, text: found.refused } : null;
    await refresh(false);
    if (ok && !found.refused) say(action === 'start' ? T(`بدأ التداول التجريبي: ${name}`, `Paper trading started: ${name}`) : T('أُوقف التداول التجريبي.', 'Paper trading was stopped.'));
    else if (refusal) ($('refused') ?? $('paperbox') ?? $('needs'))?.scrollIntoView({ block: 'center', behavior: 'instant' });
  } catch { say(STOPPED); key.removeAttribute('aria-disabled'); }
}

/* ---------- the strategies ---------- */

const STAGES = [['starting', T('يبدأ', 'Starting')], ['candles', T('يقرأ الشموع', 'Reading the candles')], ['simulate', T('يحاكي الصفقات', 'Simulating the trades')], ['measure', T('يقيس النتيجة', 'Measuring the result')], ['saved', T('يحفظ', 'Saving')]];
const JOBS = {
  measure: { stages: STAGES, now: T('يُقاس الآن: ', 'Measuring now: '), failed: T('لم يكتمل القياس.', 'The measurement did not finish.') },
  update: { stages: [STAGES[0], ['fetch', T('ينزّل الملفات الجديدة', 'Fetching the new files')], ['import', T('يضيفها إلى الشموع', 'Adding them to the candles')], ['check', T('يفحص الفجوات والقياسات', 'Checking gaps and measurements')]],
    now: T('تُحدَّث البيانات: ', 'Updating the data: '), done: T('انتهى تحديث البيانات. ما جُلب لكل عملة مكتوب في «البيانات».', 'The data is updated. What was fetched for each coin stands under "The data".'), failed: T('لم يكتمل تحديث البيانات.', 'The update of the data did not finish.') },
  versus: { stages: [STAGES[0], ['journal', T('يقرأ ما فعله التداول التجريبي', 'Reading what paper trading did')], ['simulate', T('يعيد الساعات نفسها في اختبار', 'Playing the same hours in a test')], ['compare', T('يقارن قراراً بقرار', 'Comparing decision by decision')], STAGES[4]],
    now: T('يُقارَن الآن: ', 'Comparing now: '), done: T('انتهت المقارنة. كل فرق مكتوب في قسم «المقارنة الحية».', 'The comparison is done. Every difference stands in "Live comparison".'), failed: T('لم تكتمل المقارنة.', 'The comparison did not finish.') },
  estimate: { stages: [STAGES[0], STAGES[1], ['count', T('يعدّ الأسئلة دون أن يرسل شيئاً', 'Counting the questions, sending none')], STAGES[4]],
    now: T('تُحسب كلفة المستشار: ', 'Counting the adviser\'s cost: '), done: T('حُسبت الكلفة. تجدها على درجة الاستراتيجية، وتنتظر موافقتك ربع ساعة.', 'The cost is counted. It stands on the strategy\'s rung and waits a quarter of an hour for your yes.'), failed: T('لم يكتمل حساب الكلفة.', 'The cost could not be counted.') },
};

/** What a piece of work said at its end, in the page's language where the sentence is known. */
function jobWord(text) {
  const fetched = /^fetched (\d+) months? and (\d+) days?$/.exec(text), compared = /^(\d+) hours, (\d+) differences$/.exec(text);
  if (fetched) return +fetched[1] + +fetched[2] ? T(`جُلب ${whole(+fetched[1])} ملف شهري و${whole(+fetched[2])} ملف يومي`, `fetched ${whole(+fetched[1])} monthly and ${whole(+fetched[2])} daily files`) : T('لا جديد', 'nothing new');
  if (compared) return T(`${hoursText(+compared[1])}، ${whole(+compared[2])} قراراً فيه فرق`, `${hoursText(+compared[1])}, ${whole(+compared[2])} decisions with a difference`);
  return h('bdi', { dir: 'ltr' }, text);
}

function jobStrip() {
  const job = live.job;
  if (!job) return h('div', { id: 'jobstrip', hidden: true });
  const kind = job.kind in JOBS ? job.kind : 'measure', about = JOBS[kind], stages = about.stages;
  const total = Math.max(1, job.strategies.length), done = job.done.length, at = Math.max(0, stages.findIndex(([name]) => name === job.stage));
  // Said with every measurement: where it ends, and that this is before the line.
  const period = kind === 'measure' && job.period ? h('p', { class: 'row muted' }, icon('lock'), h('span', {}, T(`الفترة المقيسة من ${dayYear(job.period.first)} إلى ${dayYear(job.period.last - HOUR)}: تنتهي قبل خط الفترة المقفلة (${dayYear(job.period.line)}).`,
    `Measured from ${dayYear(job.period.first)} to ${dayYear(job.period.last - HOUR)}: it ends before the line of the kept-aside period (${dayYear(job.period.line)}).`))) : null;
  const paid = job.questions ? h('p', { class: 'row k-warn' }, icon('coin'), h('span', { style: 'white-space:normal' }, T(`وافقتَ على ${whole(job.questions)} سؤالاً جديداً للمستشار في هذا القياس.`, `You agreed to ${whole(job.questions)} new questions to the adviser for this measurement.`))) : null;
  if (job.ended !== null) {
    const failed = job.done.filter((x) => !x.ok), seconds = Math.round((job.ended - job.started) / 1000);
    const told = kind === 'measure' ? T(`انتهى القياس: ${plural(done, ['استراتيجية واحدة', 'استراتيجيتان', 'استراتيجيات', 'استراتيجية', 'استراتيجية'], ['strategy', 'strategies'])} في ${whole(seconds)} ثانية. النتيجة في سلّم الاستراتيجيات.`, `Measured ${plural(done, [], ['strategy', 'strategies'])} in ${whole(seconds)} seconds. The result is in the ladder of strategies.`) : about.done;
    return h('div', { class: 'jobstrip', id: 'jobstrip', role: 'status' },
      h('p', { class: 'row' }, icon(job.ok ? 'yes' : 'no', job.ok ? 'win' : 'loss'), h('b', {}, job.ok ? told : about.failed)), period,
      (kind === 'versus' || kind === 'estimate' ? job.done : failed).map((x) => h('p', {}, h('bdi', {}, x.strategy), ': ', jobWord(x.text))),
      job.ok ? null : job.said.map((x) => h('p', { class: 'log' }, x)));
  }
  const share = kind === 'measure' ? (done + (at + 0.5) / stages.length) / total : (at + 0.5) / stages.length;
  return h('div', { class: 'jobstrip', id: 'jobstrip', role: 'status' },
    h('p', {}, h('b', {}, about.now, job.current && job.current !== 'all' ? h('bdi', {}, job.current) : null), kind === 'measure' && total > 1 ? T(` (${whole(done + 1)} من ${whole(total)})`, ` (${whole(done + 1)} of ${whole(total)})`) : null,
      h('span', { class: 'muted' }, T(` · مضى ${whole(Math.round((Date.now() - job.started) / 1000))} ثانية`, ` · ${whole(Math.round((Date.now() - job.started) / 1000))} seconds so far`))),
    period, paid,
    h('ol', { class: 'stages' }, stages.map(([, text], i) => h('li', { class: i < at ? 'done' : i === at ? 'now' : null }, i < at ? icon('yes') : null, text))),
    h('div', { class: 'meter', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(share * 100), 'aria-label': T('التقدّم', 'Progress') }, h('i', { style: `width:${(share * 100).toFixed(1)}%` })));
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
  else if (against.verdict === 'adviser_not_asked') [tag, picture, words] = ['unasked', 'warn', T('المستشار لم يُسأل: ليست نتيجة', 'The adviser was not asked: not a result')];
  else if (against.verdict === 'adviser_partly_asked') [tag, picture, words] = ['unasked', 'warn', T('المستشار لم يُسأل في كل الأسئلة: نتيجة ناقصة', 'The adviser was not asked every question: not a whole result')];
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
  // An adviser nobody asked buys nothing: its zero trades would read like a result, so no figure is shown.
  const figures = row.unasked || row.partial ? h('p', { class: 'muted none' }, row.unasked ? T('لا أرقام: لم يُسأل المستشار، فصفر الصفقات ليس نتيجة.', 'No figures: the adviser was not asked, so zero trades is not a result.') : T('لا أرقام بعد: بعض الأسئلة لم يُرسل، فالنتيجة ناقصة.', 'No figures yet: some questions were not sent, so the result is not whole.')) : train ? [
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
      running ? h('span', { class: 'tag runs' }, icon('pulse'), T('تعمل الآن بمال وهمي', 'Running now with pretend money')) : null,
      marked && row.stale?.length ? h('span', { class: 'tag old' }, icon('clock'), T('قياس قديم', 'Old measurement')) : null),
    figures, luck,
    h('div', { class: 'keys' },
      h('button', { type: 'button', class: 'key', 'data-k': `test:${name}`, title: T('اختبار على أسعار سابقة (فترة الدراسة)', 'Test on past prices (the studied period)'), 'aria-label': T(`اختبار ${name} على أسعار سابقة`, `Test ${name} on past prices`), 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => testNow(name) }, icon('test'), h('span', {}, T('اختبار', 'Test'))),
      running ? h('button', { type: 'button', class: 'key danger', 'data-k': `paper:${name}`, 'aria-label': T(`أوقف التداول التجريبي: ${name}`, `Stop paper trading: ${name}`), onclick: (event) => paperNow('stop', name, event.currentTarget) }, icon('stop'), h('span', {}, T('أوقف', 'Stop')))
        : row.gated ? h('button', { type: 'button', class: 'key', 'data-k': `paper:${name}`, title: T('ابدأ التداول التجريبي بمال وهمي', 'Start paper trading with pretend money'), 'aria-label': T(`ابدأ التداول التجريبي: ${name}`, `Start paper trading: ${name}`), onclick: (event) => { if (row.needs?.includes('adviser')) { askFor = name; draw(false); $(`advice-${name}`)?.scrollIntoView({ block: 'center', behavior: 'instant' }); document.querySelector(`[data-k="ask:${name}"]`)?.focus({ preventScroll: true }); } else paperNow('start', name, event.currentTarget); } }, icon('play'), h('span', {}, T('ابدأ', 'Start')))
          : h('button', { type: 'button', class: 'key', 'data-k': `paper:${name}`, 'aria-disabled': 'true', 'aria-label': T(`لا تُشغَّل ${name}: خارج بوابة المخاطر`, `${name} is never started: outside the risk gate`), onclick: () => say(T('هذه الاستراتيجية خارج بوابة المخاطر، فلا تُشغَّل. السبب مكتوب في درجتها.', 'This strategy is outside the risk gate, so it is never started. The reason is on its rung.')) }, icon('lock'), h('span', {}, T('ابدأ', 'Start'))),
      opener),
    row.gated ? null : h('p', { class: 'wide-note' }, icon('lock'), h('span', {}, outside(row))),
    adviceBox(row),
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

const KINDS = { versus: T('اختبار المقارنة الحية', 'Test of the live comparison'), experiment: T('تجربة مسجّلة', 'Recorded experiment'), dry_run: T('تداول تجريبي مباشر', 'Live paper trading'), trial: T('قياس على فترة الدراسة', 'Measurement on the studied period'), backtest: T('اختبار على أسعار سابقة', 'Test on past prices') };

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
      T(' الشموع من ملفات OKX العامة، دون أي مفتاح. لتنزيل أشهر أحدث: ', ' The candles come from OKX\'s public files, with no key. To download newer months: '), h('bdi', { dir: 'ltr' }, 'scripts\\update.ps1'), T('، أو زر «حدّث البيانات» أعلاه.', ', or the "Update the data" key above.')) : null);
}

function marketView() {
  const coins = Object.keys(data.ground.coins).map(coin);
  return { nodes: [
    h('section', { class: 'lede' },
      h('h1', {}, T(`${plural(coins.length, ['عملة واحدة', 'عملتان', 'عملات', 'عملة', 'عملة'], [])} بأسعار OKX الحقيقية، محفوظة على حاسوبك`, `${plural(coins.length, [], ['coin', 'coins'])} with real OKX prices, kept on your computer`)),
      h('p', {}, T('كل قياس واختبار في هذه الصفحة يقرأ من هذه الملفات فقط، دون إنترنت.', 'Every measurement and test on this page reads these files only, without the internet.'))),
    marketPane(), jobStrip(), dataPane(), coverPane(),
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

/* ---------- the first page: what runs, what needs the owner, who leads, what was decided ---------- */

async function seenNow(key) {
  if (key.getAttribute('aria-disabled') === 'true') return;
  key.setAttribute('aria-disabled', 'true');
  try { await post('/api/paper', { action: 'seen' }); await refresh(false); } catch { say(STOPPED); key.removeAttribute('aria-disabled'); }
}

const openRun = async (run) => { chosenRun = run; selected = null; await refresh(false); location.hash = 'decisions'; };
const linkKey = (where, picture, text) => h('a', { class: 'key', href: `#${where}` }, icon(picture), h('span', {}, text));
const actKey = (id, picture, text, act, look = '') => h('button', { type: 'button', class: `key ${look}`, 'data-k': id, onclick: (event) => act(event.currentTarget) }, icon(picture), h('span', {}, text));
const updateKey = (id) => h('button', { type: 'button', class: 'key', 'data-k': `job:${id}`, 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => startJob('/api/update', {}) }, icon('refresh'), h('span', {}, T('حدّث البيانات', 'Update the data')));

/** Everything that waits for the owner, worst first. Each line says what happened and what to press. */
function needs() {
  const found = [], p = live.paper ?? data.paper, a = p.attention, rows = data.strategies.rows, base = rows.find((row) => row.baseline);
  const add = (bad, title, text, ...acts) => found.push({ bad, title, text, acts: acts.filter(Boolean) });
  if (data.unsafe.length) add(true, T('إعداد غير آمن', 'Unsafe settings'), h('bdi', { dir: 'ltr' }, data.unsafe.join('; ')), linkKey('risk', 'gate', T('افتح المخاطر', 'Open Risk')));
  if (a) {
    add(true, a.how === 'restart' ? T('توقف التداول التجريبي: أُطفئ الحاسوب أو أُعيد تشغيله', 'Paper trading stopped: the computer was switched off or restarted') : T('توقف التداول التجريبي من تلقاء نفسه', 'Paper trading ended by itself'),
      [h('bdi', {}, a.strategy), T(`، توقف ${stamp(a.ended)}. لم يُشغَّل من جديد، ويبقى متوقفاً حتى تبدأه أنت. `, `, stopped ${stamp(a.ended)}. It was not started again and stays stopped until you start it. `), a.how === 'itself' ? why(a.why) : null],
      actKey('need:seen', 'yes', T('علمت', 'I have seen it'), seenNow),
      rows.find((row) => row.strategy === a.strategy)?.needs?.includes('adviser') ? linkKey('strategies', 'play', T('ابدأه من قسم الاستراتيجيات', 'Start it in Strategies'))
        : actKey('need:start', 'play', T('ابدأه من جديد', 'Start it again'), (key) => paperNow('start', a.strategy, key)));
  }
  if (refusal) add(true, T('لم يبدأ التداول التجريبي', 'Paper trading did not start'), [h('bdi', {}, refusal.strategy), '. ', why(refusal.text)]);
  if (data.halted) add(false, T('الشراء موقوف بزر الإيقاف', 'Buying is off: the kill switch is on'), [T('لن يشتري الوكيل شيئاً حتى تعيد تشغيله: ', 'The agent buys nothing until you switch it back on: '), h('bdi', { dir: 'ltr' }, 'scripts\\kill.ps1 -Off')], linkKey('risk', 'gate', T('افتح المخاطر', 'Open Risk')));
  const coins = Object.entries(data.ground.coins), missing = coins.filter(([, c]) => !c), holes = coins.filter(([, c]) => c?.gaps);
  if (missing.length) add(true, T(`لا شموع لـ${list(missing.map(([pair]) => coin(pair)))}`, `No candles for ${list(missing.map(([pair]) => coin(pair)))}`), T('لا يمكن قياس شيء حتى تُنزَّل.', 'Nothing can be measured until they are fetched.'), updateKey('need'));
  if (holes.length) add(false, T(`فجوات في شموع ${list(holes.map(([pair]) => coin(pair)))}`, `Gaps in the candles of ${list(holes.map(([pair]) => coin(pair)))}`), T('ساعات ناقصة تجعل القياس أقل صدقاً. التحديث يعيد فحصها.', 'Missing hours make a measurement less true. An update checks them again.'), updateKey('need'));
  const behind = data.market?.behind_hours ?? 0;
  if (!missing.length && behind > 48) add(false, T(`الشموع المحفوظة متأخرة ${plural(Math.floor(behind / 24), ['يوماً واحداً', 'يومين', 'أيام', 'يوماً', 'يوم'], [])}`, `The stored candles are ${plural(Math.floor(behind / 24), [], ['day', 'days'])} behind`),
    T('القياسات والاختبارات تقرأ هذه الملفات فقط. حدّثها لتشمل الأيام الجديدة.', 'Measurements and tests read these files only. Update them to take in the new days.'), updateKey('need'));
  if (data.update && data.update.ok === false) add(true, T('آخر تحديث للبيانات لم يكتمل', 'The last update of the data did not finish'), [T('السبب كما كتبه البرنامج: ', 'The reason in the program\'s own words: '), h('bdi', { dir: 'ltr' }, data.update.why ?? '')], updateKey('need2'));
  const measured = rows.filter((row) => row.trial), old = measured.filter((row) => row.stale?.length);
  if (!base?.trial) add(false, T('المرجع لم يُقَس بعد', 'The baseline has not been measured yet'), T('لا مقارنة دون قياسه.', 'Nothing can be compared before it is.'), linkKey('strategies', 'all', T('افتح الاستراتيجيات', 'Open Strategies')));
  else if (old.length) {
    const causes = new Set(old.flatMap((row) => row.stale));
    add(false, T(`${whole(old.length)} من ${whole(measured.length)} قياساً صار قديماً`, `${whole(old.length)} of ${whole(measured.length)} measurements are old`),
      causes.size > 1 ? T('تغيّر الكود والأسعار بعدها. ترتيب الاستراتيجيات لا يُعتمد حتى تُقاس من جديد.', 'The code and the prices changed after them. The ranking cannot be relied on until they are measured again.')
        : causes.has('prices') ? T('تغيّرت الأسعار بعدها. ترتيب الاستراتيجيات لا يُعتمد حتى تُقاس من جديد.', 'The prices changed after them. The ranking cannot be relied on until they are measured again.')
          : T('تغيّر الكود بعدها. ترتيب الاستراتيجيات لا يُعتمد حتى تُقاس من جديد.', 'The code changed after them. The ranking cannot be relied on until they are measured again.'),
      h('button', { type: 'button', class: 'key', 'data-k': 'test:*need', 'aria-disabled': measuringNow() || !data.ground.periods ? 'true' : null, onclick: () => data.ground.periods && testNow('*') }, icon('all'), h('span', {}, T('اختبر الكل', 'Test all'))));
  }
  const unheard = rows.filter((row) => row.unasked || row.partial);
  if (unheard.length) add(false, T('المستشار لم يُسأل', 'The adviser was not asked'), [h('bdi', {}, unheard.map((row) => row.strategy).join(', ')), T(': قياسها ليس نتيجة. كلفة الأسئلة تنتظر موافقتك في قسم الاستراتيجيات.', ': its measurement is not a result. The cost of the questions waits for your yes in Strategies.')], linkKey('strategies', 'coin', T('انظر الكلفة', 'See the cost')));
  const newest = data.incidents.recent[0];
  if (newest && Date.now() - Date.parse(newest.time) < 48 * HOUR && !(newest.source === 'paper trading' && (a || refusal))) {
    add(false, T('سجّلت الحمايات حدثاً جديداً', 'The safeguards recorded something new'), [stamp(newest.time), T('، ', ', '), h('bdi', {}, newest.source), ': ', recorded(newest.what)], linkKey('risk', 'gate', T('كل ما سُجّل', 'Everything on record')));
  }
  if (!data.journal && data.digest) add(false, T('هذا الحاسوب بلا سجل القرارات الكامل', 'This computer has no full journal of decisions'), T(`يعرض خلاصة صُنعت ${stamp(data.digest.made)} على الحاسوب الذي يتداول.`, `It shows a digest made ${stamp(data.digest.made)} on the computer that trades.`));
  return found;
}

function needsBox() {
  const found = needs();
  return h('aside', { class: 'needs plate', id: 'needs', 'aria-label': T('ما يحتاج انتباهك', 'What needs your attention') },
    h('h2', {}, icon('bell'), h('span', {}, T('يحتاج انتباهك', 'Needs your attention')), found.length ? h('span', { class: 'n' }, whole(found.length)) : null),
    found.length ? h('ul', {}, found.map((x) => h('li', { class: `need${x.bad ? ' bad' : ''}` }, icon(x.bad ? 'no' : 'warn'),
      h('div', {}, h('h3', {}, x.title), h('p', {}, x.text), x.acts.length ? h('div', { class: 'acts' }, x.acts) : null))))
      : h('div', { class: 'calm' }, icon('yes'), h('b', {}, T('لا شيء يحتاجك الآن', 'Nothing needs you now')),
        h('p', {}, T('البيانات حديثة، والقياسات على الكود الحالي، ولم تُسجّل الحمايات جديداً.', 'The data is fresh, the measurements match the code, and the safeguards recorded nothing new.'))));
}

/** One mark for every hour of the run: the newest at the end, with the lamp of "now" above it. */
function pulseStrip(f) {
  const bought = sum(f.hours, (x) => x.bought), refused = sum(f.hours, (x) => x.refused), count = whole(f.hours.length);
  if (!f.hours.some((x) => x.bought || x.refused || x.unfilled)) {
    const last = f.latest?.[0];
    return h('p', { class: 'row muted quiet-pulse' }, icon('clock'), h('span', {}, T(`لا اقتراح شراء في آخر ${count} ساعة`, `No proposal to buy in the last ${count} hours`),
      last ? T(` · آخر قرار ${stamp(last.time)}`, ` · the last decision ${stamp(last.time)}`) : null));
  }
  return h('div', { class: 'pulsebox' },
    h('div', { class: 'pulse', role: 'img', 'aria-label': T(`آخر ${count} ساعة: ${whole(bought)} شراء و${whole(refused)} رفض`, `The last ${count} hours: ${whole(bought)} bought and ${whole(refused)} refused`) },
      f.hours.map((x, i) => h('i', { class: `${x.bought ? 'b' : x.unfilled ? 'u' : x.refused ? 'r' : ''}${i === f.hours.length - 1 ? ' now' : ''}`.trim() || null, title: `${moment(x.time)} UTC` }))),
    h('div', { class: 'ends' }, h('span', {}, T(`قبل ${count} ساعة`, `${count} hours ago`)), h('span', {}, f.live ? T('الآن', 'Now') : T('آخر قرار في الاختبار', 'The last decision of the test'))),
    h('div', { class: 'wrap' }, h('span', { class: 'row' }, h('i', { class: 'sw b' }), T('ساعة فيها شراء', 'An hour with a purchase')), h('span', { class: 'row' }, h('i', { class: 'sw r' }), T('رفض فقط', 'Refusals only')),
      h('span', { class: 'row' }, h('i', { class: 'sw u' }), T('قُبل ولم يُنفَّذ', 'Accepted, never bought')), h('span', { class: 'row' }, h('i', { class: 'sw q' }), T('لا اقتراح', 'No proposal'))));
}

function stateBox() {
  const p = live.paper ?? data.paper, f = data.first_page, a = p.attention, c = f?.counts;
  const fig = (value, text, look = '') => h('div', {}, h('b', { class: look }, h('bdi', { dir: 'ltr' }, value)), h('span', {}, text));
  const wants = (name) => data.strategies.rows.find((row) => row.strategy === name)?.needs?.includes('adviser');
  const again = p.strategy ?? data.strategies.baseline;
  let said;
  if (p.running) said = h('p', {}, T(`منذ ${stamp(p.since)}، على أسعار OKX المباشرة وبمال وهمي فقط.`, `Since ${stamp(p.since)}, on live OKX prices and with pretend money only.`));
  else if (a) said = h('p', {}, T(`توقف ${stamp(a.ended)} دون أن تطلب. لم يُشغَّل من جديد.`, `It stopped ${stamp(a.ended)} without being asked. It was not started again.`));
  else if (p.strategy) said = h('p', {}, T('آخر تشغيل: ', 'Last run: '), h('bdi', {}, p.strategy), T(`، انتهى ${stamp(p.ended)}. `, `, ended ${stamp(p.ended)}. `), why(p.why));
  else said = h('p', {}, T('لم يُشغَّل على هذا الحاسوب بعد. يحتاج إلى حاسوب يصل إلى OKX.', 'Not started on this computer yet. It needs a computer that reaches OKX.'));
  const about = !f ? h('p', { class: 'muted' }, T('لا قرارات مسجلة بعد. اضغط «اختبار» على أي استراتيجية لتظهر قراراتها هنا.', 'No decisions on record yet. Press "Test" on any strategy and its decisions appear here.'))
    : f.live ? h('p', { class: 'muted' }, T('ما فعله التداول التجريبي: ', 'What paper trading did: '), h('bdi', {}, f.who ?? f.strategy ?? ''), f.first ? T(`، منذ ${dayYear(f.first)}.`, `, since ${dayYear(f.first)}.`) : '.')
      : h('p', { class: 'muted' }, T('لا تداول تجريبي مسجل على هذا الحاسوب. الأرقام من آخر اختبار على أسعار سابقة: ', 'No paper trading is on record on this computer. The figures are from the newest test on past prices: '), h('bdi', {}, f.who ?? ''),
        c.hidden ? T(`. ${whole(c.hidden)} نتيجة بعد خط الفترة المقفلة محجوبة.`, `. ${whole(c.hidden)} results after the line of the kept-aside period are hidden.`) : '.');
  return h('article', { class: `statebox plate ${p.running ? 'on' : a ? 'alarm' : ''}`, id: 'statebox' },
    h('p', { class: 'eyebrow' }, icon('pulse'), T('التداول التجريبي المباشر', 'Live paper trading'), hint('paper')),
    h('h1', { class: 'word' }, p.running ? T('يعمل', 'Running') : a ? T('توقّف', 'It stopped') : T('متوقف', 'Stopped'), p.running || a ? h('small', {}, h('bdi', {}, p.strategy)) : null),
    said, f ? pulseStrip(f) : null, about,
    c ? h('div', { class: 'figs' }, fig(whole(c.proposals), T('اقتراح شراء', 'proposals to buy')), fig(whole(c.bought), T('قبلته المخاطر', 'accepted by the risk layer')), fig(whole(c.refused), T('رفضته', 'refused'), c.refused ? 'loss' : ''),
      c.unfilled ? fig(whole(c.unfilled), T('قُبل ولم يُنفَّذ', 'accepted, never bought')) : null, fig(whole(c.open), T('صفقة مفتوحة', 'open trades')),
      fig(signed(c.profit), T(`USDT من ${trades(c.closed)} مغلقة`, `USDT from ${trades(c.closed)} closed`), c.profit < 0 ? 'loss' : c.profit > 0 ? 'win' : '')) : null,
    h('div', { class: 'acts' },
      p.running ? actKey('state:stop', 'stop', T('أوقف', 'Stop'), (key) => paperNow('stop', p.strategy, key), 'danger')
        : wants(again) ? linkKey('strategies', 'play', T('ابدأ من قسم الاستراتيجيات', 'Start in Strategies'))
          : actKey('state:start', 'play', T(`ابدأ ${again} بمال وهمي`, `Start ${again} with pretend money`), (key) => paperNow('start', again, key), 'lit'),
      f ? h('button', { type: 'button', class: 'key', 'data-k': 'state:all', onclick: () => openRun(f.run) }, icon('eye'), h('span', {}, T('كل قراراته', 'All its decisions'))) : null,
      p.running ? null : linkKey('strategies', 'all', T('اختر استراتيجية أخرى', 'Choose another strategy'))));
}

/** The strategy furthest ahead beside the baseline, week by week on the studied period. */
function leadPane() {
  const found = data.strategies, rows = found.rows, base = rows.find((row) => row.baseline), periods = data.ground.periods;
  const measured = rows.filter((row) => !row.baseline && ranked(row)), leader = measured[0], ahead = leader?.against.verdict === 'beats';
  let title;
  if (!base?.trial) title = T('لم يُقَس المرجع بعد، فلا أحد يتقدم ولا أحد يتأخر', 'The baseline has not been measured yet, so nobody leads and nobody trails');
  else if (!leader) title = T('قيس المرجع وحده. اختبر بقية الاستراتيجيات لتُقارن به', 'Only the baseline is measured. Test the others to set them beside it');
  else if (ahead) title = T(`${leader.strategy} تتقدم على المرجع بما لا يفسّره الحظ`, `${leader.strategy} leads the baseline beyond what luck explains`);
  else title = T(`لا استراتيجية تتقدم على المرجع بما لا يفسّره الحظ. الأقرب ${leader.strategy}`, `No strategy leads the baseline beyond what luck explains. The nearest is ${leader.strategy}`);
  const box = (row, mark) => h('div', {}, mark, h('b', {}, h('bdi', {}, row.strategy)),
    h('b', { class: `fig ${row.trial.train.profit < 0 ? 'loss' : row.trial.train.profit > 0 ? 'win' : ''}` }, h('bdi', { dir: 'ltr' }, signed(row.trial.train.profit)), ' USDT'),
    h('span', { class: 'muted' }, T(`${trades(row.trial.train.trades)}، أقصى تراجع ${plain(row.trial.train.drawdown)}`, `${trades(row.trial.train.trades)}, worst drop ${plain(row.trial.train.drawdown)}`)));
  const old = [base, leader].filter((row) => row?.stale?.length).length;
  const said = h('div', { class: 'said' }, h('h2', {}, title),
    base?.trial ? h('div', { class: 'versus2' }, leader ? box(leader, lamp(ahead ? 'win' : 'wait', ahead ? T('الأولى', 'The leader') : T('الأقرب', 'The nearest'))) : null, box(base, lamp('base', T('المرجع', 'The baseline')))) : null,
    leader ? h('p', {}, T('الفرق ', 'Lead '), h('bdi', { dir: 'ltr', class: leader.against.lead < 0 ? 'loss' : 'win' }, signed(leader.against.lead)), T(' USDT، ومجاله من ', ' USDT, in a range from '), h('bdi', { dir: 'ltr' }, signed(leader.against.low)), T(' إلى ', ' to '), h('bdi', { dir: 'ltr' }, signed(leader.against.high)), '.', hint('lead')) : null,
    old ? h('p', { class: 'notice' }, icon('clock'), h('span', {}, T('قياس قديم: تغيّر الكود أو الأسعار بعده. اختبرهما من جديد.', 'An old measurement: the code or the prices changed after it. Test them again.'))) : null,
    h('p', { class: 'row muted' }, icon('lock'), h('span', {}, T('فترة الدراسة فقط، بمال وهمي. ليس دليلاً على ربح قادم.', 'Studied period only, with pretend money. No proof of a gain to come.'))),
    h('div', { class: 'wrap' }, linkKey('strategies', 'all', T('افتح السلّم كله', 'Open the whole ladder'))));
  let picture = null;
  if (base?.trial && periods && (!leader || leader.trial.weeks.length === base.trial.weeks.length)) {
    const run = (row) => { let total = 0; return [0, ...row.trial.weeks.map((week) => total += week)]; };
    const mine = run(base), theirs = leader ? run(leader) : null, all = [...mine, ...(theirs ?? [])];
    const [low, high] = margin(all, 0.1), W = 1000, H = 260, x = (i) => (i / (mine.length - 1 || 1)) * W, y = (v) => ((high - v) / (high - low)) * H;
    const line = (values) => path(values.map((v, i) => [x(i), y(v)]));
    const tag = (value, name, look, shift) => h('span', { class: `endtag ${look}`, style: `inset-block-start:calc(${((y(value) / H) * 100).toFixed(1)}% + ${shift}px)` }, h('bdi', {}, name), ' ', h('bdi', { dir: 'ltr' }, signed(value)));
    const near = theirs && Math.abs(y(theirs.at(-1)) - y(mine.at(-1))) < 30, up = theirs && theirs.at(-1) >= mine.at(-1);
    picture = h('div', { class: 'leadchart' },
      h('div', { style: 'position:relative;padding-inline-end:210px' },
        s('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': T(`النتيجة التراكمية أسبوعاً بأسبوع: المرجع ${signed(mine.at(-1))} USDT${theirs ? `، ${leader.strategy} ${signed(theirs.at(-1))} USDT` : ''}`, `Running result week by week: the baseline ${signed(mine.at(-1))} USDT${theirs ? `, ${leader.strategy} ${signed(theirs.at(-1))} USDT` : ''}`) },
          theirs ? s('path', { class: 'gap', d: `${line(theirs)}${path([...mine].map((v, i) => [x(i), y(v)]).reverse()).replace('M', 'L')}Z` }) : null,
          s('line', { class: 'zero', x1: 0, x2: W, y1: y(0), y2: y(0) }),
          s('path', { class: 'lb', pathLength: 1, d: line(mine) }),
          theirs ? s('path', { class: `ll ${ahead ? 'ahead' : ''}`, pathLength: 1, d: line(theirs) }) : null),
        tag(mine.at(-1), T('المرجع', 'Baseline'), 'k-base', near ? (up ? 15 : -15) : 0),
        theirs ? tag(theirs.at(-1), leader.strategy, ahead ? 'k-win' : '', near ? (up ? -15 : 15) : 0) : null),
      h('div', { class: 'axis', style: 'padding-inline-end:210px' }, h('span', { dir: 'auto' }, dayYear(periods.first)), h('span', { dir: 'auto' }, T('USDT، تراكمي', 'USDT, running total')), h('span', { dir: 'auto' }, dayYear(periods.cut - HOUR))));
  }
  return h('section', { class: 'ov-lead plate', 'aria-label': T('من يتقدم على المرجع', 'Who leads the baseline') }, said, picture ?? h('p', { class: 'muted' }, T('يظهر الرسم بعد قياس المرجع.', 'The chart appears once the baseline is measured.')));
}

/** How one decision ended, with the lamp of its kind. */
function ending(d) {
  if (d.hidden) return [lamp('wait', T('محجوبة', 'Hidden')), T('بعد خط الفترة المقفلة', 'after the line of the kept-aside period')];
  if (!d.approved) return [lamp('no', T('رُفض', 'Refused')), d.refusals.map((x) => REFUSALS[x] ?? x).join(T('، ', ', '))];
  if (d.state === 'unfilled') return [lamp('warn', T('لم يُنفَّذ', 'Never bought')), T('قُبل، ولم يُملأ أمر الشراء', 'accepted, and the order was never filled')];
  if (d.profit === null) return [lamp('run', T('مفتوحة', 'Open')), T('اشترى بمال وهمي', 'bought with pretend money')];
  return [d.profit > 0 ? lamp('win', T('ربح', 'Gain')) : lamp('loss', T('خسارة', 'Loss')), (d.exit === 'exit_signal' && SIGNALS[d.analyst]) || EXITS[d.exit] || ''];
}

function latestPane() {
  const f = data.first_page;
  if (!f) return null;
  const top = f.refusals[0]?.[1] ?? 1;
  return h('div', { class: 'duo' },
    h('section', { class: 'plate', 'aria-label': T('أحدث القرارات', 'The newest decisions') }, h('h2', {}, T('أحدث القرارات', 'The newest decisions')),
      f.latest.length ? h('ul', { class: 'feed' }, f.latest.map((d) => {
        const [mark, text] = ending(d);
        return h('li', {}, h('span', { class: 'when' }, h('bdi', {}, brief.format(d.time))), h('b', {}, coin(d.pair)), h('span', { class: 'why' }, mark, text ? h('small', {}, text) : null),
          h('span', { class: `num ${d.profit < 0 ? 'loss' : d.profit > 0 ? 'win' : ''}` }, d.profit === null ? '' : signed(d.profit)));
      })) : h('p', { class: 'muted' }, T('لم يقترح هذا التشغيل شيئاً بعد. قد تمر ساعات أو أيام دون اقتراح.', 'This run has proposed nothing yet. Hours or days may pass without a proposal.')),
      h('div', { class: 'wrap', style: 'margin-block-start:12px' }, h('button', { type: 'button', class: 'key', 'data-k': 'feed:all', onclick: () => openRun(f.run) }, icon('eye'), h('span', {}, T('كل القرارات وأسبابها', 'Every decision and its reasons'))))),
    h('section', { class: 'plate', 'aria-label': T('أسباب الرفض', 'Reasons of refusal') }, h('h2', {}, T('لماذا رفضت طبقة المخاطر؟', 'Why did the risk layer refuse?'), hint('gate')),
      f.refusals.length ? h('ul', { class: 'bars' }, f.refusals.map(([reason, count]) => h('li', {}, h('span', {}, REFUSALS[reason] ?? h('bdi', { dir: 'ltr' }, reason)), h('b', {}, times(count)),
        h('div', { class: 'bar' }, h('i', { style: `width:${((count / top) * 100).toFixed(1)}%` })))))
        : h('p', { class: 'muted' }, T('لم يُرفض أي اقتراح في هذا التشغيل.', 'No proposal was refused in this run.')),
      h('p', { class: 'muted', style: 'margin-block-start:12px;font-size:var(--t1)' }, T('اقتراح واحد قد يُرفض لأكثر من سبب.', 'One proposal may be refused for more than one reason.'))));
}

/** The candles on this computer: how fresh they are, the key that fetches more, and what the last fetch brought. */
function dataPane() {
  const u = data.update, behind = data.market?.behind_hours, newest = Math.max(0, ...Object.values(data.ground.coins).filter(Boolean).map((c) => c.last));
  const many = (x) => Array.isArray(x) ? x.length : x ?? 0;
  const title = !newest ? T('لا شموع على هذا الحاسوب بعد', 'No candles on this computer yet')
    : behind > 48 ? T(`البيانات تنتهي ${dayYear(newest - HOUR)}: متأخرة ${plural(Math.floor(behind / 24), ['يوماً واحداً', 'يومين', 'أيام', 'يوماً', 'يوم'], [])}`, `The data ends ${dayYear(newest - HOUR)}: ${plural(Math.floor(behind / 24), [], ['day', 'days'])} behind`)
      : T(`البيانات حديثة: تنتهي ${dayYear(newest - HOUR)}`, `The data is fresh: it ends ${dayYear(newest - HOUR)}`);
  const fetched = u ? h('ul', { class: 'fetched' }, (u.instruments ?? []).map((one) => {
    const coinOf = u.coins?.[one.pair], months = many(one.months?.fetched), days = many(one.days?.fetched), none = many(one.months?.none) + many(one.days?.none);
    return h('li', {}, h('b', {}, h('bdi', { dir: 'ltr' }, one.instrument)),
      one.error ? h('span', { class: 'loss' }, h('bdi', { dir: 'ltr' }, one.error)) : h('span', {}, months || days ? [T('جُلب: ', 'Fetched: '), [months ? plural(months, ['ملف شهر واحد', 'ملفا شهرين', 'ملفات أشهر', 'ملف شهر', 'ملف شهر'], ['monthly file', 'monthly files']) : null, days ? plural(days, ['ملف يوم واحد', 'ملفا يومين', 'ملفات أيام', 'ملف يوم', 'ملف يوم'], ['daily file', 'daily files']) : null].filter(Boolean).join(T(' و', ' and '))] : T('لا جديد', 'Nothing new')),
      none ? h('span', { class: 'k-warn' }, T(`لم يُنشر بعد: ${whole(none)}`, `Not published yet: ${whole(none)}`)) : null,
      coinOf && one.kind !== 'swap' ? h('span', { class: many(coinOf.gaps) ? 'loss' : 'muted' }, coinOf.added ? T(`أُضيفت ${hoursText(coinOf.added)}، `, `${hoursText(coinOf.added)} added, `) : T('لا ساعات جديدة، ', 'no new hours, '), many(coinOf.gaps) ? T(`${whole(many(coinOf.gaps))} فجوة`, `${whole(many(coinOf.gaps))} gaps`) : T('بلا فجوات', 'no gaps')) : null);
  })) : null;
  return h('section', { class: 'ov-data plate', id: 'datapane', 'aria-label': T('البيانات', 'The data') },
    h('div', { class: 'said' }, h('h2', {}, title),
      h('p', { class: 'muted' }, T('يجلب الأشهر والأيام الجديدة للعملات الست من ملفات OKX العامة دون أي مفتاح، يضيفها، يفحص الفجوات، ويقول أي القياسات صارت قديمة.', 'It fetches the new months and days of the six coins from OKX\'s public files with no key, adds them, checks for gaps, and says which measurements became old.'))),
    h('div', { class: 'acts' }, updateKey('data'), h('span', { class: 'muted', style: 'font-size:var(--t1)' }, u ? T(`آخر تحديث: ${stamp(u.when)}`, `Last update: ${stamp(u.when)}`) : T('لم يُحدَّث من هنا بعد', 'Not updated from here yet'))),
    u && u.ok === false ? h('p', { class: 'alert', role: 'alert' }, h('b', {}, T('لم يكتمل التحديث. ', 'The update did not finish. ')), T('السبب كما كتبه البرنامج: ', 'The reason in the program\'s own words: '), h('bdi', { dir: 'ltr' }, u.why ?? '')) : null,
    fetched,
    u?.stale?.length ? h('p', { class: 'alert warn' }, h('b', {}, T(`${whole(u.stale.length)} من ${whole(u.measured ?? u.stale.length)} قياساً صار قديماً بعد هذا التحديث: `, `${whole(u.stale.length)} of ${whole(u.measured ?? u.stale.length)} measurements became old after this update: `)), h('bdi', {}, u.stale.join(', ')), T('. اختبرها من جديد.', '. Test them again.')) : null,
    u?.funding ? h('p', { class: 'muted', style: 'max-width:none;font-size:var(--t1)' }, /^Funding-rate files are not fetched/.test(u.funding) ? T('ملفات معدلات التمويل لا يجلبها هذا التحديث، لأن عنوانها على خادم ملفات OKX غير معروف. تبقى كما هي.', u.funding) : h('bdi', { dir: 'ltr' }, u.funding)) : null);
}

/** Where no journal is: the small copy that travelled from the computer that trades. */
function digestPane() {
  const d = data.digest;
  if (data.journal || !d) return null;
  const rows = Object.entries(d.strategies ?? {});
  return h('section', { class: 'plate', 'aria-label': T('خلاصة السجل', 'Digest of the journal') }, h('h2', {}, T('خلاصة السجل من الحاسوب الآخر', 'Digest of the journal from the other computer')),
    h('p', { class: 'muted' }, T(`السجل الكامل يبقى على الحاسوب الذي يتداول. هذه خلاصته كما كانت ${stamp(d.made)}.`, `The full journal stays on the computer that trades. This is its digest as of ${stamp(d.made)}.`)),
    rows.length ? h('div', { class: 'wide' }, h('table', {}, h('caption', { class: 'only-read' }, T('خلاصة السجل', 'Digest of the journal')),
      h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, T('الاستراتيجية', 'Strategy')), h('th', { scope: 'col' }, T('النوع', 'Kind')), h('th', { scope: 'col', class: 'num' }, T('اقتراحات', 'Proposals')), h('th', { scope: 'col', class: 'num' }, T('قُبل', 'Accepted')),
        h('th', { scope: 'col', class: 'num' }, T('رُفض', 'Refused')), h('th', { scope: 'col', class: 'num' }, T('مغلقة', 'Closed')), h('th', { scope: 'col', class: 'num' }, 'USDT'))),
      h('tbody', {}, rows.map(([name, x]) => h('tr', {}, h('th', { scope: 'row' }, h('bdi', {}, name)), h('td', {}, KINDS[x.kind] ?? x.kind), h('td', { class: 'num' }, whole(x.proposals ?? 0)), h('td', { class: 'num' }, whole(x.approved ?? 0)),
        h('td', { class: 'num' }, whole(x.refused ?? 0)), h('td', { class: 'num' }, whole(x.closed ?? 0)),
        h('td', { class: `num ${x.profit < 0 ? 'loss' : x.profit > 0 ? 'win' : ''}` }, x.profit === null || x.profit === undefined ? '' : signed(x.profit), x.hidden ? h('span', { class: 'muted' }, T(` (${whole(x.hidden)} محجوبة)`, ` (${whole(x.hidden)} hidden)`)) : null))))))
      : h('p', {}, T('الخلاصة فارغة.', 'The digest is empty.')));
}

function overviewView() {
  const job = live.job && (live.job.ended === null || Date.now() - live.job.ended < 10 * 60e3) ? jobStrip() : h('div', { id: 'jobstrip', hidden: true });
  return { nodes: [
    h('h1', { class: 'only-read' }, T('نظرة', 'Overview')),
    h('div', { class: 'ov-top' }, stateBox(), needsBox()), job, leadPane(), latestPane(), digestPane(), dataPane(),
    h('p', { class: 'lamps', 'aria-label': T('دليل الألوان', 'Key to the colours') }, h('span', {}, T('لكل نوع لون واحد في كل الصفحات:', 'One colour for each kind, on every page:')), lamp('run', T('يعمل الآن', 'Running now')), lamp('win', T('ربح', 'Gain')),
      lamp('loss', T('خسارة', 'Loss')), lamp('no', T('رفض', 'Refusal')), lamp('warn', T('يحتاج نظرة', 'Needs a look')), lamp('base', T('المرجع', 'The baseline'))),
  ].filter(Boolean) };
}

/* ---------- paper trading beside a backtest of the same hours ---------- */

const DIFFERS = { decision: T('القرار', 'The decision'), reasons: T('أسباب الرفض', 'The reasons of refusal'), price: T('السعر', 'The price'), cost: T('التكلفة', 'The cost') };
let versusPick = null, versusFull = null, versusOnly = true;

function versusView() {
  const rows = data.strategies.rows.filter((row) => row.gated), p = live.paper ?? data.paper;
  const ran = [p.strategy, ...data.runs.filter((x) => x.kind === 'dry_run').map((x) => x.strategy ?? x.who), ...Object.keys(data.versus)].filter((name) => rows.some((row) => row.strategy === name));
  versusPick = rows.some((row) => row.strategy === versusPick) ? versusPick : ran[0] ?? data.strategies.baseline;
  const name = versusPick, short = data.versus[name], full = versusFull?.name === name && versusFull.when === short?.when ? versusFull.report : null;
  if (short && !full) {
    fetch(`/api/versus?strategy=${encodeURIComponent(name)}`).then((answer) => answer.ok ? answer.json() : null).then((report) => {
      if (!report) return;
      versusFull = { name, when: short.when, report };
      if (view === 'versus' && versusPick === name) draw(false);
    }).catch(() => {});
  }
  const counts = short?.counts ?? {}, differing = short ? (counts.rows ?? 0) - (counts.same ?? 0) : 0;
  const head = h('section', { class: 'vs-head' },
    h('div', { class: 'said' },
      h('h1', {}, !short ? T('ضع التداول التجريبي بجانب اختبار للساعات نفسها', 'Set paper trading beside a test of the same hours')
        : differing ? T(`اختلف التداول التجريبي عن الاختبار في ${whole(differing)} من ${whole(counts.rows)} قراراً`, `Paper trading and the test differ in ${whole(differing)} of ${whole(counts.rows)} decisions`)
          : T('التداول التجريبي والاختبار اتفقا في كل قرار', 'Paper trading and the test agree on every decision')),
      h('p', {}, T('تُعاد الساعات التي عملها التداول التجريبي في اختبار على الشموع المحفوظة، ثم يُقارن كل قرار بنظيره: هل اشترى؟ بأي سعر؟ وبأي تكلفة؟ فرق كبير يعني أن الاختبار لا يصف ما يحدث فعلاً.',
        'The hours paper trading ran are played again in a test on the stored candles, and each decision is set beside its twin: did it buy, at what price, at what cost? A large difference means the test does not describe what really happens.')),
      h('p', { class: 'row muted' }, icon('lock'), h('span', {}, T('لا يُعرض هنا أي ربح، حتى للساعات التي بعد خط الفترة المقفلة: القرار والسعر والتكلفة فقط.', 'No profit is shown here, also for hours after the line of the kept-aside period: decision, price and cost only.')))),
    h('div', { class: 'picker' },
      h('label', { class: 'row', for: 'vsname' }, icon('versus'), h('b', {}, T('الاستراتيجية', 'Strategy'))),
      h('select', { id: 'vsname', 'data-k': 'vs:name', onchange: (event) => { versusPick = event.target.value; draw(false); } }, rows.map((row) => h('option', { value: row.strategy, selected: row.strategy === name }, row.strategy + (ran.includes(row.strategy) ? T(' · لها تداول تجريبي', ' · has paper trading') : '')))),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'key lit', 'data-k': 'job:versus', 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => startJob('/api/versus', { strategy: name }) }, icon('versus'), h('span', {}, T('قارن الآن', 'Compare now')))),
      h('p', { class: 'muted' }, short ? T(`آخر مقارنة: ${stamp(short.when)}`, `Last comparison: ${stamp(short.when)}`) : T('لم تُقارَن هذه الاستراتيجية بعد.', 'This strategy has not been compared yet.'))));
  if (!short) return { nodes: [head, jobStrip(), h('section', { class: 'plate' }, h('p', {}, T('تحتاج المقارنة إلى ساعات عملها التداول التجريبي على هذا الحاسوب، وإلى شموع محفوظة تغطي تلك الساعات. إن لم تغطّها فحدّث البيانات أولاً.', 'A comparison needs hours that paper trading ran on this computer, and stored candles that cover them. If they do not, update the data first.')), h('div', { class: 'wrap', style: 'margin-block-start:12px' }, updateKey('vs')))] };
  const kinds = Object.entries(DIFFERS).map(([key, text]) => [text, counts[key] ?? 0]).sort((a, b) => b[1] - a[1]), top = Math.max(1, kinds[0][1]);
  const words = (text) => {
    if (!text) return null;
    const cut = /^(?:.*Also, )?the comparison ends at (\S+ \S+), two days after/s.exec(text);
    if (/^there is no paper-trading database/.test(text)) return h('p', { class: 'alert warn' }, T('لا قاعدة بيانات للتداول التجريبي على هذا الحاسوب، فأسعار الجهة الحية وتكاليفها غير معروفة. قورنت القرارات وحدها.', 'There is no paper-trading database on this computer, so prices and costs of the live side are unknown. Only the decisions were compared.'));
    if (cut && !/could decide only/.test(text)) return h('p', { class: 'alert warn' }, T('تنتهي المقارنة عند ', 'The comparison ends at '), h('bdi', { dir: 'ltr' }, `${cut[1]} UTC`), T('، بعد يومين من آخر اقتراح عرضه التداول التجريبي على بوابته: لا أحد يعلم هل بقي يعمل بعد ذلك.', ', two days after paper trading last put a purchase to its gate: nobody knows whether it still ran after that.'));
    return h('p', { class: 'alert warn' }, T('كما كتبه البرنامج: ', 'In the program\'s own words: '), h('bdi', { dir: 'ltr' }, text));
  };
  const summary = h('section', { class: 'vs-sum plate' },
    h('div', { class: 'said' }, h('p', { class: `bigfig ${differing ? 'some' : 'none'}` }, h('bdi', { dir: 'ltr' }, whole(differing))), h('b', {}, differing ? T('قراراً فيه فرق', 'decisions with a difference') : T('لا فرق', 'no difference')),
      h('p', { class: 'muted' }, short.first ? T(`${hoursText(short.hours)}، من ${stamp(short.first)} إلى ${stamp(short.last)}.`, `${hoursText(short.hours)}, from ${stamp(short.first)} to ${stamp(short.last)}.`) : T('لا ساعات للمقارنة.', 'No hours to compare.')),
      short.after_line ? h('p', { class: 'row k-warn' }, icon('lock'), h('span', {}, T(`${hoursText(short.after_line)} منها بعد خط الفترة المقفلة. قُرئت للمقارنة فقط، وسُجّل ذلك في الحوادث.`, `${hoursText(short.after_line)} of them lie after the line of the kept-aside period. They were read for the comparison only, and that is on record as an incident.`))) : null,
      short.assumed ? h('p', { class: 'muted' }, T('يفترض الاختبار رسماً ', 'The test assumes a fee of '), h('bdi', { dir: 'ltr' }, share2(short.assumed.fee)), T(' لكل جهة وانزلاقاً ', ' a side and slippage of '), h('bdi', { dir: 'ltr' }, percent(short.assumed.slip)), T(' من مدى الشمعة.', ' of the candle\'s range.')) : null),
    h('div', {}, h('h2', { style: 'font-size:var(--t3)' }, T('أين يقع الفرق؟', 'Where do they differ?')),
      h('ul', { class: 'bars plain' }, kinds.map(([text, count]) => h('li', {}, h('span', {}, text), h('b', {}, whole(count)), h('div', { class: 'bar' }, h('i', { style: `width:${((count / top) * 100).toFixed(1)}%${count ? ';background:var(--c-warn)' : ''}` }))))),
      words(short.why), words(short.why_prices), words(short.note)));
  const sideCell = (x) => {
    if (!x) return h('span', { class: 'muted' }, T('لا اقتراح', 'No proposal'));
    const mark = !x.approved ? lamp('no', T('رُفض', 'Refused')) : x.state === 'unfilled' ? lamp('warn', T('لم يُنفَّذ', 'Never bought')) : lamp('buy', T('اشترى', 'Bought'));
    const figures = [x.price === null || x.price === undefined ? null : T(`السعر ${price(x.price)}`, `price ${price(x.price)}`), x.cost === null || x.cost === undefined ? null : T(`التكلفة ${small(x.cost)}`, `cost ${small(x.cost)}`),
      !x.approved && x.refusals?.length ? x.refusals.map((r) => REFUSALS[r] ?? r).join(T('، ', ', ')) : null].filter(Boolean);
    return h('span', { class: 'side2' }, mark, figures.length ? h('small', {}, h('bdi', {}, figures.join(' · '))) : null);
  };
  const shown = full ? full.rows.filter((row) => !versusOnly || row.differs?.length) : [];
  const table = h('section', { class: 'plate vs' }, h('h2', { style: 'font-size:var(--t3)' }, T('قراراً بقرار', 'Decision by decision')),
    h('div', { class: 'wrap', style: 'margin-block:12px' }, segments(T('المعروض', 'Shown'), [[true, T('الفروق فقط', 'Differences only')], [false, T('الكل', 'All')]], versusOnly, (x) => { versusOnly = x; draw(false); }),
      h('span', { class: 'muted', role: 'status' }, full ? T(`${whole(shown.length)} من ${whole(full.all_rows ?? full.rows.length)}`, `${whole(shown.length)} of ${whole(full.all_rows ?? full.rows.length)}`) : T('يقرأ التقرير…', 'Reading the report…'))),
    !full ? null : shown.length ? h('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': T('المقارنة قراراً بقرار', 'The comparison, decision by decision') }, h('table', {}, h('caption', { class: 'only-read' }, T('المقارنة', 'The comparison')),
      h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, T('الوقت (UTC)', 'Time (UTC)')), h('th', { scope: 'col' }, T('العملة', 'Coin')), h('th', { scope: 'col' }, T('التداول التجريبي', 'Paper trading')), h('th', { scope: 'col' }, T('الاختبار', 'The test')), h('th', { scope: 'col' }, T('يختلفان في', 'They differ in')))),
      h('tbody', {}, shown.map((row) => h('tr', { class: row.differs?.length ? 'differs' : null, style: 'cursor:default' }, h('td', { class: 'num', style: 'text-align:start' }, h('bdi', {}, moment(Date.parse(row.candle) + HOUR))), h('td', {}, h('b', {}, coin(row.pair))),
        h('td', {}, sideCell(row.live)), h('td', {}, sideCell(row.test)), h('td', {}, row.differs?.length ? row.differs.map((x) => h('span', { class: 'pill' }, DIFFERS[x] ?? x)) : h('span', { class: 'muted' }, T('لا شيء', 'Nothing'))))))))
      : h('p', { class: 'muted' }, versusOnly ? T('لا فروق. اختر «الكل» لترى كل قرار.', 'No differences. Choose "All" to see every decision.') : T('لا قرارات في هذه الساعات.', 'No decisions in these hours.')));
  return { nodes: [head, jobStrip(), summary, table] };
}

/* ---------- the adviser: what it would cost, and the owner's yes ---------- */

const dollars = format({ style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 });
let askFor = null, askCount = 50;

function adviceBox(row) {
  if (!row.needs?.includes('adviser')) return null;
  const a = data.adviser, name = row.strategy, est = a.estimates[name], one = a.prices[name]?.one, heard = row.trial?.adviser;
  const lines = [h('h4', {}, icon('coin'), T('المستشار يُسأل بمال حقيقي: لا يُرسل سؤال دون موافقتك', 'The adviser is asked for real money: no question is sent without your yes'))];
  if (row.unasked) lines.push(h('p', {}, h('b', {}, T('المستشار لم يُسأل. ', 'The adviser was not asked. ')), T('لذلك لم تشترِ شيئاً في آخر قياس، وصفر الصفقات ليس نتيجة.', 'So it bought nothing in the last measurement, and zero trades is not a result.')));
  else if (row.partial) lines.push(h('p', {}, h('b', {}, T('القياس ناقص. ', 'The measurement is not whole. ')), T(`لم يُسأل المستشار في ${whole(heard.unheard)} سؤالاً من ${whole(heard.unheard + heard.kept + heard.new)}. كرّر القياس بموافقة جديدة حتى تُحفظ كل الأجوبة.`, `The adviser was not asked ${whole(heard.unheard)} of ${whole(heard.unheard + heard.kept + heard.new)} questions. Measure again with a new yes until every answer is kept.`)));
  else if (heard) lines.push(h('p', {}, T(`آخر قياس استخدم ${whole(heard.kept)} جواباً محفوظاً و${whole(heard.new)} جواباً جديداً.`, `The last measurement used ${whole(heard.kept)} kept answers and ${whole(heard.new)} new ones.`)));
  if (!a.installed) lines.push(h('p', { class: 'k-warn', style: 'white-space:normal' }, T('حزمة anthropic غير مثبتة على هذا الحاسوب، فلن يُسأل أحد حتى لو وافقت. ثبّتها بالأمر:', 'The anthropic package is not installed on this computer, so nobody is asked even with your yes. Install it with:')),
    h('code', { class: 'command' }, '.venv\\Scripts\\python.exe -m pip install -r requirements-adviser.txt'));
  else if (a.credential === 'not set') lines.push(h('p', { class: 'k-warn', style: 'white-space:normal' }, T('لا مفتاح ANTHROPIC_API_KEY في النافذة التي شغّلت اللوحة. ضعه فيها ثم شغّل اللوحة من جديد. لا يُكتب المفتاح في أي ملف.', 'No ANTHROPIC_API_KEY is set in the window that started the dashboard. Set it there, then start the dashboard again. The key is written into no file.')));
  if (est && est.age < a.valid) {
    lines.push(h('p', {}, T(`قياسها على فترة الدراسة يسأل ${whole(est.questions)} سؤالاً: ${whole(est.kept)} جوابها محفوظ مجاناً، و${whole(est.new)} جديدة.`, `Measuring it on the studied period asks ${whole(est.questions)} questions: ${whole(est.kept)} are answered from the kept ones for free, ${whole(est.new)} are new.`)));
    if (!est.new) lines.push(h('div', { class: 'acts' }, h('span', { class: 'cost' }, dollars(0)), h('button', { type: 'button', class: 'key', 'data-k': `yes:${name}`, 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => testNow(name, est.token) }, icon('test'), h('span', {}, T('قِس الآن دون كلفة', 'Measure now at no cost')))));
    else if (!est.cost) lines.push(h('p', { class: 'k-warn', style: 'white-space:normal' }, T('سعر النموذج غير مكتوب في البرنامج، فلا تُعرف الكلفة ولا يمكن الموافقة عليها.', 'The price of the model is not written in the program, so the cost is not known and cannot be agreed to.')));
    else {
      const share = est.paid / est.new;
      lines.push(h('p', {}, T(`هذا التشغيل يدفع ${whole(est.paid)} سؤالاً: `, `This run pays for ${whole(est.paid)} questions: `), h('span', { class: 'cost' }, T('نحو ', 'about '), h('bdi', { dir: 'ltr' }, dollars(est.cost.likely * share))),
        T('، وعلى الأكثر ', ', at most '), h('bdi', { dir: 'ltr' }, dollars(est.cost.most * share)), '.',
        est.new > est.paid ? T(` الحد ${whole(a.most)} سؤالاً للتشغيل الواحد، فيبقى ${whole(est.new - est.paid)} لتشغيلات لاحقة بموافقة جديدة لكل منها. الكل معاً نحو `, ` One run pays for at most ${whole(a.most)}, so ${whole(est.new - est.paid)} are left for later runs, each with a new yes. All together about `) : null,
        est.new > est.paid ? [h('bdi', { dir: 'ltr' }, dollars(est.cost.likely)), '.'] : null),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'key', 'data-k': `yes:${name}`, 'aria-disabled': measuringNow() || !a.installed ? 'true' : null,
        onclick: () => a.installed ? testNow(name, est.token) : say(T('ثبّت حزمة anthropic أولاً. الأمر مكتوب فوق الزر.', 'Install the anthropic package first. The command stands above this key.')) }, icon('yes'), h('span', {}, T(`أوافق على ${whole(est.paid)} سؤالاً، وقِس`, `I agree to ${whole(est.paid)} questions: measure`))),
      h('span', { class: 'muted' }, T(`الموافقة لهذا القياس وحده، وتنتهي صلاحية التقدير بعد ${whole(Math.max(1, Math.round((a.valid - est.age) / 60)))} دقيقة.`, `The yes is for this one measurement, and the estimate expires in ${whole(Math.max(1, Math.round((a.valid - est.age) / 60)))} minutes.`))));
    }
  } else {
    lines.push(h('div', { class: 'acts' }, h('button', { type: 'button', class: 'key', 'data-k': `job:est:${name}`, 'aria-disabled': measuringNow() ? 'true' : null, onclick: () => startJob('/api/estimate', { strategy: name }) }, icon('coin'), h('span', {}, T('احسب كلفة قياسها', 'Count what measuring it costs'))),
      h('span', { class: 'muted' }, est ? T('انتهت صلاحية التقدير السابق. العدّ لا يرسل شيئاً ولا يكلّف شيئاً.', 'The earlier estimate has expired. Counting sends nothing and costs nothing.') : T('العدّ لا يرسل شيئاً ولا يكلّف شيئاً. «اختبار» دون موافقة يستخدم الأجوبة المحفوظة فقط.', 'Counting sends nothing and costs nothing. "Test" without a yes uses kept answers only.'))));
  }
  if (askFor === name) {
    const cost = h('span', { class: 'cost' }), field = h('input', { type: 'number', id: `ask-${name}`, 'data-k': `ask:${name}`, min: 1, max: a.most, step: 1, value: askCount, inputmode: 'numeric' });
    const count = () => Math.min(a.most, Math.max(0, Math.floor(Number(field.value) || 0)));
    const tell = () => { askCount = count(); cost.replaceChildren(...(one ? [T('نحو ', 'about '), h('bdi', { dir: 'ltr' }, dollars(one.likely * askCount)), T('، وعلى الأكثر ', ', at most '), h('bdi', { dir: 'ltr' }, dollars(one.most * askCount))] : [T('كلفة السؤال غير معروفة', 'the cost of a question is not known')])); };
    field.addEventListener('input', tell);
    tell();
    lines.push(h('p', {}, h('b', {}, T('التداول التجريبي يسأل المستشار قبل كل شراء. ', 'Paper trading asks the adviser before every purchase. ')), T('كم سؤالاً جديداً يدفع هذا التشغيل على الأكثر؟ بعدها لا يشتري حتى توقفه وتبدأه بموافقة جديدة.', 'How many new questions may this run pay for at most? After them it buys nothing until you stop it and start it with a new yes.')),
      h('div', { class: 'acts' }, h('label', { for: `ask-${name}` }, T('عدد الأسئلة', 'Questions'), field), cost,
        h('button', { type: 'button', class: 'key', 'data-k': `askyes:${name}`, onclick: (event) => { if (!count()) { say(T('اكتب عدداً من 1 فأكثر.', 'Type a number from 1 up.')); return; } askFor = null; paperNow('start', name, event.currentTarget, count()); } }, icon('play'), h('span', {}, T('أوافق وابدأ', 'I agree: start'))),
        h('button', { type: 'button', class: 'key quiet', 'data-k': `askno:${name}`, onclick: () => { askFor = null; draw(false); } }, T('إلغاء', 'Cancel'))));
  }
  return h('div', { class: 'advice', id: `advice-${name}` }, lines);
}

/* ---------- insight: six readings of the records ---------- */

let insight = null, insightFor, insightFailed = false, insightAsked = 0;

async function readInsight() {
  const asked = ++insightAsked, run = chosenRun;
  try {
    const answer = await fetch(`/api/insight${run ? `?run=${encodeURIComponent(run)}` : ''}`);
    if (!answer.ok) throw new Error(answer.status);
    const found = await answer.json();
    if (asked !== insightAsked) return;
    [insight, insightFor, insightFailed] = [found, run, false];
  } catch {
    if (asked !== insightAsked) return;
    [insight, insightFor, insightFailed] = [null, run, true];
  }
  if (view === 'insight') draw(false);
}

const daysText = (n) => plural(n, ['يوماً واحداً', 'يومين', 'أيام', 'يوماً', 'يوم'], ['day', 'days']);
const behind = (hours) => hours === null || hours === undefined ? '' : hours < 48 ? hoursText(Math.floor(hours)) : daysText(Math.floor(hours / 24));
const head = (...names) => h('thead', {}, h('tr', {}, names.map((name) => Array.isArray(name) ? h('th', { scope: 'col', class: 'num' }, name[0]) : h('th', { scope: 'col' }, name))));
const pane = (letter, wide, title, ...body) => h('section', { class: `plate ins ${wide}`, 'aria-labelledby': `ins-${letter}` }, h('h2', { id: `ins-${letter}` }, h('span', { class: 'letter', 'aria-hidden': 'true' }, letter), title), body);

function decisionPane(d) {
  if (!d.time) return pane('A', '', T('القرار: من رُشّح ولماذا', 'The decision: who was a candidate, and why'), h('p', {}, T('لا اقتراح شراء في هذا التشغيل بعد.', 'This run has no proposal to buy yet.')));
  const became = (c) => c.approved ? [lamp('buy', T('اشتُري', 'Bought'))]
    : c.stepped ? [lamp('wait', T('تنحّى', 'Stepped aside')), h('span', {}, T('لمرشح أقوى في الساعة نفسها: ', 'for a stronger candidate of the same hour: '), h('bdi', {}, c.before ?? ''))]
      : [lamp('no', T('رُفض', 'Refused')), h('span', {}, c.refusals.map((x) => REFUSALS[x] ?? x).join(T('، ', ', ')))];
  const best = d.candidates[0];
  return pane('A', '', T('القرار: من رُشّح ولماذا', 'The decision: who was a candidate, and why'),
    h('p', { class: 'muted' }, T(`آخر ساعة فيها اقتراح شراء: ${moment(d.time)}. المرشحون مرتبون: من اشتُري أولاً، ثم الأعلى ثقة.`, `The newest hour with a proposal to buy: ${moment(d.time)}. The candidates in order: the one bought first, then by confidence.`)),
    h('p', {}, h('b', {}, T('أفضل مرشح: ', 'Best candidate: ')), h('bdi', {}, coin(best.pair)), T('، بثقة ', ', confidence '), percent(best.confidence), best.approved ? T('، واشتُري.', ', and it was bought.') : T('، ولم يُشترَ.', ', and it was not bought.')),
    h('div', { class: 'wide' }, h('table', {}, h('caption', { class: 'only-read' }, T('مرشحو آخر ساعة', 'Candidates of the newest hour')),
      head(T('العملة', 'Coin'), T('المحلل', 'Analyst'), [T('الثقة', 'Confidence')], [T('المبلغ', 'Amount')], T('حالة السوق', 'Market'), T('ما آل إليه', 'What became of it')),
      h('tbody', {}, d.candidates.map((c) => h('tr', {}, h('th', { scope: 'row' }, h('bdi', {}, coin(c.pair))), h('td', {}, h('bdi', { dir: 'ltr' }, c.analyst)),
        h('td', { class: 'num' }, c.confidence === null ? '' : percent(c.confidence)), h('td', { class: 'num' }, c.stake ? `${plain(c.stake)}\u00a0USDT` : ''),
        h('td', {}, c.condition ? condition(c.condition) : ''), h('td', { class: 'became' }, became(c))))))),
    h('dl', { class: 'facts' },
      h('div', {}, h('b', {}, whole(d.proposed)), h('span', {}, T('اقتراح شراء في التشغيل كله', 'proposals to buy in the whole run'))),
      h('div', {}, h('b', {}, whole(d.approved)), h('span', {}, T('قُبل', 'accepted'))),
      h('div', {}, h('b', {}, whole(d.refused)), h('span', {}, T('رُفض', 'refused'))),
      h('div', {}, h('b', {}, whole(d.stepped_aside)), h('span', {}, T('تنحّى لمرشح أقوى', 'stepped aside')))),
    h('p', { class: 'muted note' }, T('الساعات التي قال فيها المحلل «انتظر» لا تُكتب في السجل، فلا تظهر هنا. والثقة هي ما صرّح به المحلل، وقيمتها الفعلية في القسم التالي.', 'Hours where the analyst said "wait" are not written to the journal, so they do not appear here. Confidence is what the analyst stated; what it was worth is in the next section.')));
}

function analystsPane(found) {
  const title = T('المحللون: ماذا كانت نتيجة كل واحد', 'The analysts: what each one came to');
  if (!found.length) return pane('B', '', title, h('p', {}, T('لا صفقات مغلقة في هذا التشغيل بعد.', 'This run has no closed trade yet.')));
  const read = (c) => !c.scored ? T('الصفقات أقل من أن تُقاس الثقة', 'Too few trades to measure the confidence')
    : c.brier > c.brier_of_share_so_far ? T('ثقته لا تتنبأ بشيء: تخمين نسبة الربح السابقة كان أدق منها', 'Its confidence predicts nothing: guessing the past share of wins was more accurate')
      : T('ثقته أدق من تخمين نسبة الربح السابقة', 'Its confidence is more accurate than guessing the past share of wins');
  return pane('B', '', title,
    h('p', { class: 'muted' }, T('من الصفقات المغلقة في السجل. «متوسط الصفقة» هو الربح مقسوماً على عدد الصفقات، و«معامل الربح» مجموع الأرباح على مجموع الخسائر: فوق 1 يعني أن الأرباح أكبر.', 'From the closed trades in the journal. "Per trade" is the profit divided by the number of trades, and "profit factor" is all gains over all losses: above 1 means the gains were larger.')),
    h('div', { class: 'wide' }, h('table', {}, h('caption', { class: 'only-read' }, title),
      head(T('المحلل', 'Analyst'), [T('الصفقات', 'Trades')], [T('ربحت', 'Won')], [T('المجموع USDT', 'Total USDT')], [T('متوسط الصفقة', 'Per trade')], [T('معامل الربح', 'Profit factor')], [T('أكبر تراجع', 'Largest drop')]),
      h('tbody', {}, found.map((a) => h('tr', {}, h('th', { scope: 'row' }, h('bdi', { dir: 'ltr' }, a.analyst), a.hidden ? h('span', { class: 'muted' }, T(` (${whole(a.hidden)} محجوبة)`, ` (${whole(a.hidden)} hidden)`)) : null),
        h('td', { class: 'num' }, whole(a.trades)), h('td', { class: 'num' }, a.trades ? percent(a.won / a.trades) : ''), a.trades ? money(a.profit) : h('td', {}),
        a.expectancy === null ? h('td', {}) : money(a.expectancy), h('td', { class: 'num' }, a.profit_factor === null ? '' : plain(a.profit_factor)), h('td', { class: 'num' }, a.trades ? plain(a.drawdown) : '')))))),
    found.filter((a) => a.trades).map((a) => h('div', { class: 'analyst' },
      h('h3', {}, h('bdi', { dir: 'ltr' }, a.analyst)),
      h('p', {}, h('b', {}, T('الثقة: ', 'Confidence: ')), T(`صرّح في المتوسط بـ ${percent(a.confidence.stated)}، وربح فعلاً ${percent(a.confidence.won)} من صفقاته. `, `It stated ${percent(a.confidence.stated)} on average, and ${percent(a.confidence.won)} of its trades won. `), read(a.confidence), '.',
        a.confidence.scored ? h('span', { class: 'muted' }, T(` (خطأ الثقة ${plain(a.confidence.brier)} مقابل ${plain(a.confidence.brier_of_share_so_far)} للتخمين، والأقل أفضل)`, ` (error of the confidence ${plain(a.confidence.brier)} against ${plain(a.confidence.brier_of_share_so_far)} for the guess; lower is better)`)) : null),
      h('div', { class: 'wide' }, h('table', {}, h('caption', { class: 'only-read' }, T('حسب حالة السوق', 'By market condition')),
        head(T('حالة السوق', 'Market condition'), [T('الصفقات', 'Trades')], [T('ربحت', 'Won')], [T('المجموع USDT', 'Total USDT')]),
        h('tbody', {}, a.by_state.map((x) => h('tr', {}, h('th', { scope: 'row' }, x.state === 'not recorded' ? T('غير مسجلة', 'not recorded') : condition(x.state)),
          h('td', { class: 'num' }, whole(x.trades)), h('td', { class: 'num' }, percent(x.won / x.trades)), money(x.profit)))))))));
}

function meter(label, used, most, unit) {
  if (used === null || used === undefined) return h('div', { class: 'meter' }, h('span', {}, label), h('b', { class: 'muted' }, T('غير مسجَّل', 'not recorded')));
  const share = most ? Math.min(1, Math.max(0, used / most)) : 0;
  return h('div', { class: 'meter' }, h('span', {}, label), h('b', { class: 'num' }, h('bdi', { dir: 'ltr' }, `${plain(used)} / ${plain(most)}`), unit ? `\u00a0${unit}` : ''),
    h('i', { class: share >= 1 ? 'full' : share >= 0.75 ? 'near' : '', 'aria-hidden': 'true' }, h('i', { style: `inline-size:${100 * share}%` })));
}

function riskPane(r, halted) {
  const title = T('المخاطر: ما المشغول وما المتاح', 'The risk: what is in use, what is free');
  const most = Math.max(1, ...r.refusals.map((x) => x.times));
  return pane('C', 'half', title,
    halted ? h('p', { class: 'alert', role: 'alert' }, h('b', {}, T('زر الإيقاف يعمل: ', 'The kill switch is on: ')), T('كل شراء جديد مرفوض، والخروج من الصفقات متاح.', 'every new purchase is refused, and leaving a trade stays possible.')) : null,
    r.at ? [h('p', { class: 'muted' }, T(`كما كانت حين سُئلت طبقة المخاطر آخر مرة: ${moment(r.at)}.`, `As things stood when the risk layer was last asked: ${moment(r.at)}.`)),
      meter(T('المبلغ في الصفقات المفتوحة', 'Amount in open trades'), r.exposure, r.max_exposure, 'USDT'),
      meter(T('الصفقات المفتوحة', 'Open trades'), r.held?.length, r.max_open_trades),
      meter(T('في العملات المترابطة مع المرشح', 'In coins that move with the candidate'), r.linked_exposure, r.max_linked_exposure, 'USDT'),
      meter(T('خسارة اليوم', 'Loss of the day'), r.day_loss, r.max_daily_loss, 'USDT'),
      meter(T('التراجع عن أفضل نتيجة', 'Drop from the best result'), r.drawdown, r.max_drawdown, 'USDT'),
      r.room === null || r.seats_free === null ? null : h('p', {}, T(`المتاح لصفقة جديدة: ${plain(r.room)} USDT`, `Free for a new trade: ${plain(r.room)} USDT`), T('، و', ', and '), plural(r.seats_free, ['مقعد واحد', 'مقعدان', 'مقاعد', 'مقعداً', 'مقعد'], ['seat', 'seats']), '. ',
        r.held.length ? [T('كان يملك: ', 'It held: '), list(r.held.map(coin)), '.'] : T('لم يكن يملك شيئاً.', 'It held nothing.'))]
      : h('p', {}, T('لا يحمل هذا التشغيل أرقام المخاطر لحظة السؤال: سُجّل قبل أن تُكتب هذه الأرقام، أو لم يُقترح فيه شراء بعد.', 'This run carries no risk figures of the moment of asking: it was recorded before they were written, or nothing was proposed in it yet.')),
    r.open.length ? h('p', {}, h('b', {}, T('ما زالت مفتوحة: ', 'Still open: ')), list(r.open.map((x) => `${coin(x.pair)}${x.stake ? ` (${plain(x.stake)} USDT)` : ''}`))) : null,
    h('h3', {}, T('أي الحدود رفضت، في التشغيل كله', 'Which limits refused, over the whole run')),
    r.refusals.length ? h('table', {}, h('caption', { class: 'only-read' }, T('الرفض حسب السبب', 'Refusals by reason')),
      h('tbody', {}, r.refusals.map((x) => h('tr', {}, h('th', { scope: 'row' }, REFUSALS[x.reason] ?? h('bdi', { dir: 'ltr' }, x.reason)), h('td', { class: 'num' }, whole(x.times)),
        h('td', { class: 'share', 'aria-hidden': 'true' }, h('i', { style: `width:${(100 * x.times) / most}%` }))))))
      : h('p', { class: 'muted' }, T('لم يُرفض شيء.', 'Nothing was refused.')));
}

function adviserPane(a) {
  const title = T('المستشار: ماذا قال، وهل أفاد', 'The adviser: what it said, and whether it helped');
  const w = a.worth;
  return pane('D', 'half', title,
    h('p', { class: 'muted' }, T('المستشار نموذج ذكاء اصطناعي يستطيع أن يعترض على شراء فقط. لا يقترح ولا يشتري ولا يغيّر مبلغاً أو حداً، وطبقة المخاطر تحكم بعده. يُسأل من البرنامج مباشرة، فلا نسخ ولا لصق هنا.', 'The adviser is an AI model that can only object to a purchase. It proposes nothing, buys nothing and changes no amount or limit, and the risk layer rules after it. The program asks it directly, so nothing is copied or pasted here.')),
    a.asked ? h('dl', { class: 'facts' },
      h('div', {}, h('b', {}, whole(a.asked)), h('span', {}, T('قراراً توقف على جوابه', 'decisions hung on its answer'))),
      h('div', {}, h('b', {}, whole(a.heard)), h('span', {}, T('سُمع فيها', 'where it was heard'))),
      h('div', {}, h('b', {}, whole(a.objected)), h('span', {}, T('اعترض فيها', 'where it objected'))))
      : h('p', {}, T('لم يتوقف أي قرار في هذا التشغيل على جواب من المستشار.', 'No decision of this run hung on an answer of the adviser.')),
    w ? h('p', {}, h('b', {}, T('قيمة اعتراضاته: ', 'What its objections were worth: ')),
      w.objections_known ? T(`من ${whole(w.objections_known)} اعتراضاً عُرفت نتيجته: ${whole(w.useful)} جنّب خسارة، و${whole(w.false)} أضاع ربحاً. `, `Of ${whole(w.objections_known)} objections whose outcome is known: ${whole(w.useful)} avoided a loss, and ${whole(w.false)} missed a gain. `) : T('لا اعتراض عُرفت نتيجته بعد. ', 'No objection has a known outcome yet. '),
      w.enough ? null : h('span', { class: 'k-warn' }, T('العدد أقل من أن يُحكم به.', 'Too few to judge by.')))
      : h('p', { class: 'alert warn' }, h('b', {}, T('لم تُقس قيمته. ', 'Its value is not measured. ')),
        a.asked && a.why ? [T('السبب كما كتبه البرنامج: ', 'The reason in the program\'s own words: '), h('bdi', { dir: 'ltr' }, a.why), '. '] : T('لا يوجد تشغيل سُئل فيه نموذج حقيقي وقورن بالمرجع. ', 'No run exists where a real model was asked and compared with the baseline. '),
        T('تحليل مقنع ليس دليلاً على فائدة.', 'A convincing analysis is no proof of use.')),
    a.history.length ? [h('h3', {}, T('آخر أجوبته', 'Its latest answers')), h('ul', { class: 'status' }, a.history.map((x) => h('li', {},
      icon(x.heard !== true ? 'wait' : x.objects ? 'no' : 'yes', x.heard !== true ? 'waits' : x.objects ? 'loss' : 'win'),
      h('div', {}, h('h3', {}, h('bdi', {}, coin(x.pair)), T('، ', ', '), moment(x.time)),
        h('p', { class: 'muted' }, x.heard !== true ? T('لم يُسمع، فلم يُشترَ شيء.', 'It was not heard, so nothing was bought.') : x.objects ? T('اعترض: ', 'It objected: ') : T('لم يعترض: ', 'It did not object: '), x.heard === true ? h('bdi', { dir: 'ltr' }, x.words) : null)))))] : null,
    h('p', { class: 'muted note' }, T(`الأجوبة المحفوظة على هذا الحاسوب: ${a.kept === null ? 'لم تُقرأ' : whole(a.kept)}. الجواب المحفوظ لا يُدفع ثمنه مرتين، ولا يُقبل إلا للسؤال نفسه حرفاً بحرف.`, `Answers kept on this computer: ${a.kept === null ? 'not read' : whole(a.kept)}. A kept answer is not paid for twice, and is accepted only for the very same question.`)));
}

function qualityPane(q) {
  const title = T('البيانات: هل هي كاملة وحديثة', 'The data: whether it is whole and fresh');
  const cell = (feed) => !feed || feed.last === null ? h('td', { class: 'muted' }, T('لا ملفات', 'no files'))
    : h('td', { class: feed.behind_hours > 72 ? 'k-warn' : '' }, h('bdi', {}, dayYear(feed.last - HOUR)), h('small', {}, T(`متأخرة ${behind(feed.behind_hours)}`, `${behind(feed.behind_hours)} behind`)));
  return pane('E', 'wider', title,
    h('p', { class: 'muted' }, T('لكل عملة: الساعات الناقصة في شموعها، وآخر يوم وصل من كل مصدر. الشموع هي ما تقرر عليه الاستراتيجيات. التمويل والفارق مع العقود وضغط الشراء مصادر إضافية جُرّبت ولم تدخل المرجع.', 'For every coin: the hours missing from its candles, and the last day each source reached. The candles are what the strategies decide on. Funding, the gap to the swap and buying pressure are extra sources that were tried and are not part of the baseline.')),
    h('div', { class: 'wide' }, h('table', { class: 'fresh' }, h('caption', { class: 'only-read' }, title),
      head(T('العملة', 'Coin'), [T('ساعات ناقصة', 'Missing hours')], T('الشموع', 'Candles'), T('التمويل', 'Funding'), T('الفارق مع العقود', 'Gap to the swap'), T('ضغط الشراء', 'Buying pressure')),
      h('tbody', {}, Object.entries(q).map(([pair, x]) => h('tr', {}, h('th', { scope: 'row' }, h('bdi', {}, coin(pair))),
        h('td', { class: `num ${x.candles?.gaps ? 'loss' : ''}` }, x.candles ? whole(x.candles.gaps) : ''), cell(x.candles), cell(x.funding), cell(x.basis), cell(x.flow)))))),
    h('p', { class: 'muted note' }, T('اللون الأصفر: المصدر متأخر أكثر من ثلاثة أيام. يُحدَّث من زر «حدّث البيانات» في صفحة «نظرة».', 'Yellow: the source is more than three days behind. It is updated with the "Update the data" key on the Overview page.')));
}

function healthPane(x, paperNow, halted) {
  const title = T('النظام: هل كل شيء سليم', 'The system: whether all is sound');
  const line = (name, look, heading, text) => h('li', {}, icon(name, look), h('div', {}, h('h3', {}, heading), h('p', { class: 'muted' }, text)));
  const size = (bytes) => bytes > 1048576 ? `${plain(bytes / 1048576)} MB` : `${whole(bytes / 1024)} KB`;
  const FILES = { 'decisions.sqlite': T('سجل القرارات', 'The journal of decisions'), 'experiments.sqlite': T('سجل التجارب', 'The registry of experiments'), 'advice.sqlite': T('أجوبة المستشار المحفوظة', 'The kept answers of the adviser') };
  return pane('F', 'narrow', title, h('ul', { class: 'status' },
    paperNow.running ? line('yes', 'win', T('Freqtrade يعمل في التداول التجريبي', 'Freqtrade is running in paper trading'), h('bdi', {}, paperNow.strategy))
      : line('wait', 'waits', T('Freqtrade متوقف', 'Freqtrade is stopped'), T('لا تداول تجريبي يعمل الآن. الاختبارات على الأسعار السابقة لا تحتاج إليه.', 'No paper trading runs now. Tests on past prices do not need it.')),
    halted ? line('no', 'loss', T('زر الإيقاف: الشراء موقوف', 'Kill switch: buying is off'), T('الخروج من الصفقات يبقى متاحاً.', 'Leaving a trade stays possible.'))
      : line('yes', 'win', T('زر الإيقاف: الشراء مسموح', 'Kill switch: buying is allowed'), T('يوقف كل شراء جديد فوراً متى شغّلته.', 'It stops every new purchase at once when switched on.')),
    x.files.map((f) => !f.exists ? line('wait', 'waits', FILES[f.file] ?? f.file, T('الملف غير موجود على هذا الحاسوب.', 'The file is not on this computer.'))
      : f.ok === null ? line('wait', 'waits', FILES[f.file] ?? f.file, [T('لم يُفحص الآن، فالملف مشغول: ', 'Not checked now, the file is busy: '), h('bdi', { dir: 'ltr' }, f.said ?? '')])
      : f.ok ? line('yes', 'win', FILES[f.file] ?? f.file, [T('سليم بفحص SQLite، حجمه ', 'Sound by SQLite\'s check, its size '), h('bdi', { dir: 'ltr' }, size(f.bytes))])
        : line('no', 'loss', FILES[f.file] ?? f.file, [T('الفحص وجد خللاً: ', 'The check found a fault: '), h('bdi', { dir: 'ltr' }, f.said ?? '')])),
    x.unread ? line('no', 'loss', T('لم يُقرأ سجل القرارات', 'The journal could not be read'), h('bdi', { dir: 'ltr' }, x.unread)) : null,
    x.unread ? null : line('clock', '', T('آخر اقتراح شراء في التداول التجريبي', 'Last proposal to buy in paper trading'), x.last_paper ? [moment(x.last_paper.time), T('، ', ', '), h('bdi', {}, coin(x.last_paper.pair)), T('. الساعات التي ينتظر فيها المحلل لا تُكتب، فهذا ليس آخر وقت عمل فيه البرنامج.', '. Hours where the analyst waits are not written, so this is not the last time the program was alive.')] : T('لم يُسجَّل اقتراح من تداول تجريبي بعد.', 'No proposal of paper trading is on record yet.')),
    x.unread ? null : line('clock', '', T('آخر قرار مسجَّل', 'Last decision on record'), x.last_decision ? [moment(x.last_decision.time), T('، ', ', '), h('bdi', {}, coin(x.last_decision.pair)), T('، ', ', '), x.last_decision.approved ? T('قُبل', 'accepted') : T('رُفض', 'refused')] : T('السجل فارغ.', 'The journal is empty.')),
    x.unread ? null : x.incidents.all ? line('warn', 'waits', T(`تدخّلت الحمايات ${times(x.incidents.all)}`, `Safeguards had to act ${times(x.incidents.all)}`),
      [T(`منها ${whole(x.incidents.day)} في آخر 24 ساعة. حسب المصدر: `, `${whole(x.incidents.day)} of them in the last 24 hours. By source: `), x.incidents.by_source.map((one, at) => [at ? T('، ', ', ') : '', h('bdi', { dir: 'ltr' }, one.source), ` ${whole(one.times)}`]), T('. التفاصيل في صفحة «المخاطر».', '. The details are on the Risk page.')])
      : line('yes', 'win', T('لا أخطاء مسجَّلة', 'No fault on record'), T('كل تدخّل من الحمايات يُكتب ويُعدّ هنا.', 'Every time a safeguard acts it is written and counted here.'))));
}

function insightView() {
  const lede = (more) => h('section', { class: 'lede' }, h('h1', {}, T('ما وراء القرار', 'Behind the decision')),
    h('p', {}, T('ستة أسئلة عن التشغيل المختار، تُجاب من السجلات كما هي: من رُشّح، كيف أدّى كل محلل، ما حال المخاطر، ماذا قال المستشار، هل البيانات سليمة، وهل النظام يعمل. هذه الصفحة تقرأ فقط ولا تغيّر شيئاً.', 'Six questions about the chosen run, answered from the records as they are: who was a candidate, how each analyst did, how the risk stands, what the adviser said, whether the data is sound, and whether the system works. This page only reads and changes nothing.')), more);
  if (insightFor !== chosenRun || (!insight && !insightFailed)) { readInsight(); if (!insight) return { nodes: [lede(h('p', { class: 'muted', role: 'status' }, T('تُقرأ السجلات…', 'Reading the records…')))] }; }
  if (!insight) return { nodes: [lede(h('p', { class: 'alert', role: 'alert' }, h('b', {}, T('لم تُقرأ السجلات. ', 'The records could not be read. ')), T('تأكد أن برنامج اللوحة يعمل ثم حدّث الصفحة.', 'Check that the dashboard program is running, then reload the page.')))] };
  const x = insight, run = data.runs.find((r) => r.run === x.run), halted = x.halted;
  return { nodes: [
    lede(run ? h('p', { class: 'muted' }, T('التشغيل المعروض: ', 'The run shown: '), h('bdi', {}, x.strategy ?? run.who ?? ''), T('، ', ', '), KINDS[run.kind] ?? run.kind, T('. يُغيَّر من قائمة التشغيل في صفحة «القرارات».', '. It is changed in the list of runs on the Decisions page.'))
      : h('p', { class: 'muted' }, T('لا تشغيل مسجَّل بعد، فالأقسام الأربعة الأولى فارغة.', 'No run is on record yet, so the first four sections are empty.')),
    x.unread ? h('p', { class: 'alert', role: 'alert' }, h('b', {}, T('لم يُقرأ سجل هذا التشغيل، فالأقسام الأربعة الأولى ليست فارغة حقاً. ', 'The journal of this run could not be read, so the first four sections are not truly empty. ')), h('bdi', { dir: 'ltr' }, x.unread)) : null),
    decisionPane(x.decision), analystsPane(x.analysts), riskPane(x.risk, halted), adviserPane(x.adviser), qualityPane(x.quality), healthPane(x.health, live.paper ?? x.paper, halted),
  ] };
}

const DRAW = { overview: overviewView, strategies: strategiesView, decisions: decisionsView, insight: insightView, versus: versusView, risk: riskView, experiments: experimentsView, market: marketView, words: wordsView };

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
  for (const key of document.querySelectorAll('[data-k^="test:"],[data-k^="job:"]')) {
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
  // The six readings follow the journal: when the page reads it again, they are read again too.
  // A change of run is read by the section itself as it is drawn.
  if (view === 'insight' && insightFor === chosenRun) readInsight();
  drawnAt = Date.now();
  draw(entering);
}

let pollTimer;
async function poll() {
  clearTimeout(pollTimer);
  if (data && !document.hidden) {
    try {
      const found = await (await fetch('/api/live')).json(), was = live;
      const key = (x) => JSON.stringify([x.job?.ended ?? 0, x.job?.done.length ?? 0, x.job?.started ?? 0, x.paper?.running, x.paper?.strategy, x.paper?.ended, x.paper?.attention?.ended ?? 0]);
      live = found;
      // The first page tells what a running strategy did: it is read again once a minute while one runs.
      if (key(was) !== key(found) || (view === 'overview' && found.paper?.running && Date.now() - drawnAt > 60e3)) await refresh(false); else paintLive();
    } catch { /* the program stopped: the next press says so */ }
  }
  pollTimer = setTimeout(poll, measuringNow() ? 1200 : live.paper?.running ? 5000 : 9000);
}

function go() {
  const wanted = location.hash.slice(1);
  view = wanted in DRAW ? wanted : 'overview';
  if (view === 'insight') insightFor = undefined;  // entered again: read again, what was shown is from the last visit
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
