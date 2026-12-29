"""Every direct question this project asks OKX names the program that asks.

OKX answers 403 to a request that carries Python's default client name, so the keyless public questions
(the time, funding, swap candles) looked like a network that cannot reach OKX. The name is generic: it
says nothing of the person or the computer.
"""

import urllib.request


CLIENT = "okx-agent"

OPENER = urllib.request.build_opener()
OPENER.addheaders = [("User-Agent", CLIENT)]
urllib.request.install_opener(OPENER)
