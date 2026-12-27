# Third-party work

## day-trader-skill

`okx_agent/replay.py` adapts the method of the "Time Machine" from
https://github.com/Jakeschincariol/day-trader-skill (commit 3d0f4ef).

    MIT License

    Copyright (c) 2026 Jake Schincariol

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.

## Vibe-Trading

Two ideas in `okx_agent/evaluate.py` come from https://github.com/HKUDS/Vibe-Trading (MIT, commit e3cc15a):
a range for a result found by drawing the observations again (`agent/backtest/validation.py`), and a
fingerprint of the input data that results are tied to (`agent/backtest/frozen.py`). They are written
anew here and no code was copied.

## Vazirmatn

The font in `dashboard/fonts` is under the SIL Open Font License, see `dashboard/fonts/OFL.txt`.
