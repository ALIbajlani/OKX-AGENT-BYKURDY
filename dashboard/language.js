// Runs before the first paint, so the page never flips direction in front of the reader.
let language = 'ar';
try { if (localStorage.getItem('language') === 'en') language = 'en'; } catch { /* storage is blocked */ }
document.documentElement.lang = language;
document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr';
