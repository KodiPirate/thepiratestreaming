"""The official Times Square webcast. Only a tune request contacts the organizers."""
from calendar import timegm
from time import time

from modules import kodi_utils


START = timegm((2026, 12, 31, 23, 0, 0))
DROP = timegm((2027, 1, 1, 5, 0, 0))
END = timegm((2027, 1, 1, 5, 15, 0))
EMBED = 'https://balldropshere.com/embed/balldropshere?only=live-video'
YOUTUBE = 'https://www.youtube.com/@TimesSquareTSq/live'
CHANNEL = {
    'id': 'times_square_2027', 'number': '111', 'name': 'Times Square — New Year’s Eve 2027',
    'logo_path': 'resources/media/tv_guide/channels/times_square_2027.png',
    'description': 'Join One Times Square and Times Square Alliance for the commercial-free New Year’s Eve '
                   'webcast. Coverage begins Dec 31 at 6 PM EST (23:00 UTC). Watch the Ball Drop at midnight '
                   'EST (05:00 UTC) and the celebration through 12:15 AM EST (05:15 UTC).'
}


def phase(now):
    if now < START:
        return 'upcoming'
    if now < DROP:
        return 'countdown'
    if now < END:
        return 'celebration'
    return ''


def watch_guide(monitor):
    # Use the service's existing idle wait. A long catalog prewarm must not
    # hold the visible row past a boundary. Recheck the clock after sleep.
    while not monitor.abortRequested():
        now = time()
        state = phase(now)
        shown = kodi_utils.get_property('fenlight.tvguide_webcast')
        delay = 60
        if (shown != state and kodi_utils.get_visibility('Window.IsActive(Videos)')
                and 'mode=tvguide.main' in kodi_utils.folder_path()):
            from indexers.tv_guide import refresh_visible_guide
            refresh_visible_guide()
            delay = 3
        elif not state:
            return
        boundary = next((stamp for stamp in (START, DROP, END) if stamp > now), now + delay)
        if monitor.waitForAbort(min(delay, boundary - now)):
            return


def program(state):
    from os.path import join
    artwork = join(kodi_utils.addon_path(), 'resources', 'media', 'tv_guide', 'times_square_2027.jpg')
    caption = {
        'upcoming': 'Starts Dec 31 at 6 PM EST (23:00 UTC)',
        'countdown': 'Ball Drop at midnight EST (05:00 UTC)',
        'celebration': 'Coverage ends at 12:15 AM EST (05:15 UTC)'
    }[state]
    return {'title': caption + '  •  One Times Square and Times Square Alliance', 'plot': CHANNEL['description'],
            'media_type': 'video', 'thumb': artwork, 'fanart': artwork}


def _hls(page):
    """Read the public live-video block without executing page scripts or playing a held feed."""
    from datetime import datetime
    from json import JSONDecoder
    import re
    from urllib.parse import urlsplit
    decode = JSONDecoder().raw_decode
    chunks = []
    for part in page.split('self.__next_f.push(')[1:]:
        frame, _ = decode(part)
        if isinstance(frame, list) and len(frame) == 2 and frame[0] == 1 and isinstance(frame[1], str):
            chunks.append(frame[1])
    data = ''.join(chunks)
    match = re.search(r'\{\s*"blockId"\s*:\s*"live-video"', data)
    if not match:
        return
    block, _ = decode(data, match.start())
    if (block.get('siteSlug') != 'balldropshere' or block.get('liveGate') != 'stage'
            or block.get('liveHeld') is not False or block.get('liveStage') != 'live' or block.get('ended')):
        return
    scheduled = datetime.fromisoformat(str(block.get('liveAt')).replace('Z', '+00:00'))
    if scheduled.tzinfo is None or time() < scheduled.timestamp():
        return
    source = block.get('source')
    if not isinstance(source, dict) or source.get('kind') != 'hls':
        return
    for url in (source.get('src'), source.get('srcMobile')):
        if not isinstance(url, str) or '|' in url or ' ' in url or not url.isprintable():
            continue
        parsed = urlsplit(url)
        if (parsed.scheme == 'https' and parsed.netloc == 'video-nye.blivenyc.com'
                and parsed.path.endswith('.m3u8') and not parsed.fragment):
            return url


def _playlist(text):
    # Kodi can report a missing playlist as a normal user stop. Check once
    # before handing it to the player so Back never triggers a second tune.
    return (text.startswith('#EXTM3U') and '#EXT-X-ENDLIST' not in text
            and ('#EXT-X-STREAM-INF:' in text or '#EXTINF:' in text)
            and any(line.strip() and not line.startswith('#') for line in text.splitlines()))


def _youtube(page):
    # The event page can point to a retired video. Only pass the official
    # channel's current broadcast ID to Kodi's YouTube add-on.
    from json import JSONDecoder
    import re
    details = re.search(r'"videoDetails"\s*:\s*(?=\{)', page)
    broadcast = re.search(r'"liveBroadcastDetails"\s*:\s*(?=\{)', page)
    if not details or not broadcast:
        return
    decode = JSONDecoder().raw_decode
    video, _ = decode(page, details.end())
    live, _ = decode(page, broadcast.end())
    title = str(video.get('title', '')).lower()
    video_id = str(video.get('videoId', ''))
    if (live.get('isLiveNow') is True and video.get('channelId') == 'UCvnyVYdbg7BXNyx1RrLpaOg'
            and 'times square' in title and '2027' in title and re.fullmatch(r'[a-zA-Z0-9_-]{11}', video_id)):
        return 'plugin://plugin.video.youtube/play/?video_id=' + video_id


def _resolve(page, parser, cancelled, limit=512 * 1024):
    from contextlib import closing
    from http.client import HTTPSConnection, HTTPException
    from requests.certs import where
    from ssl import SSLContext, PROTOCOL_TLS_CLIENT
    from time import monotonic
    from urllib.parse import urlsplit
    deadline = monotonic() + 8
    try:
        # Use platform roots as well as Kodi's Requests bundle on devices
        # where Python has no system CA directory. Never follow redirects.
        context = SSLContext(PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        context.load_verify_locations(cafile=where())
        url = urlsplit(page)
        if cancelled():
            return
        with closing(HTTPSConnection(url.hostname, timeout=4, context=context)) as connection:
            path = url.path + ('?' + url.query if url.query else '')
            connection.request('GET', path, headers={'Cache-Control': 'no-cache', 'User-Agent': 'Kodi'})
            with connection.getresponse() as response:
                if response.status != 200:
                    return
                data = bytearray()
                while not cancelled() and monotonic() < deadline and len(data) <= limit:
                    chunk = response.read1(16384)
                    if not chunk:
                        return parser(data.decode('utf-8'))
                    data.extend(chunk)
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        kodi_utils.logger('Times Square webcast', type(exc).__name__)


def _start(url, monitor, youtube):
    from xbmc import Player

    class WebcastPlayer(Player):
        outcome = None

        def onAVStarted(self):
            self.outcome = 'started'

        def onPlayBackError(self):
            self.outcome = 'failed'

        def onPlayBackStopped(self):
            if self.outcome is None:
                self.outcome = 'stopped'

    player = WebcastPlayer()
    item = kodi_utils.make_listitem()
    item.setLabel(CHANNEL['name'])
    item.getVideoInfoTag().setTitle(CHANNEL['name'])
    item.getVideoInfoTag().setPlot(CHANNEL['description'])
    if not youtube:
        item.setMimeType('application/vnd.apple.mpegurl')
        item.setContentLookup(False)
    try:
        player.play(url, item)
    except RuntimeError:
        return 'failed'
    # Only follow startup. Never stop a broadcast at the scheduled end.
    for _ in range(150):
        if player.outcome:
            return player.outcome
        if monitor.waitForAbort(0.1):
            return 'stopped'
    return 'started' if player.isPlaying() else 'timeout'


def play():
    from xbmcgui import DialogProgress
    if time() < START:
        return kodi_utils.notification('Coverage starts Dec 31 at 6 PM EST (23:00 UTC).', 6500)
    monitor = kodi_utils.kodi_monitor()
    player = kodi_utils.kodi_player()
    if time() < END and player.isPlaying():
        return kodi_utils.notification('Stop current playback to watch the webcast.')
    for youtube in (False, True):
        if monitor.abortRequested() or time() >= END:
            break
        if youtube and not kodi_utils.addon_enabled('plugin.video.youtube'):
            break
        dialog = DialogProgress()
        dialog.create(CHANNEL['name'], 'Checking the YouTube webcast…' if youtube else 'Checking the live webcast…')
        try:
            def cancelled():
                return monitor.abortRequested() or dialog.iscanceled() or player.isPlaying()
            if youtube:
                url = _resolve(YOUTUBE, _youtube, cancelled, limit=2 * 1024 * 1024)
            else:
                url = _resolve(EMBED, _hls, cancelled)
                if url and time() < END and not _resolve(url, _playlist, cancelled):
                    url = None
            if cancelled():
                return
        finally:
            dialog.close()
        if not url or time() >= END:
            continue
        if monitor.abortRequested() or player.isPlaying():
            return
        result = _start(url, monitor, youtube)
        if result in ('started', 'stopped'):
            return
        if result == 'timeout':
            break
    if not monitor.abortRequested():
        message = 'The Times Square webcast has ended.' if time() >= END else 'Webcast unavailable. Please try again shortly.'
        kodi_utils.notification(message, 5500)
