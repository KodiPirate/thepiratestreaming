# Adapted from CocoScrapers 1.0.11-1 by KodiPirate on 2026-12-27. See NOTICE.txt.
"""
	Fenomscrapers Module changed 10-11-22 by umbrelladev
"""

import re

def get(title):
	try:
		if not title: return
		title = re.sub(r'(&#[0-9]+)([^;^0-9]+)', '\\1;\\2', title) # fix html codes with missing semicolon between groups
		title = re.sub(r'&#(\d+);', '', title).lower()
		title = title.replace('&quot;', '\"').replace('&amp;', '&').replace('&nbsp;', '')
		title = re.sub(r'\([^\d]*(\d+)[^\d]*\)', '', title) #eliminate all numbers between ()
		title = re.sub(r'[<\[{].*?[}\]>]|[^\w0-9]|[_]', '', title)
		return title
	except Exception:
		return title

def geturl(title):
	if not title: return
	title = title.lower().rstrip().translate(str.maketrans('', '', ':*?"\'.<>|&!,'))
	return title.replace('/', '-').replace(' ', '-').replace('--', '-').replace('–', '-')
