"""Subscription summaries for the Accounts rows. Credentials stay in the provider clients."""
from datetime import datetime, timezone


def subscription(provider):
    if provider == 'rd':
        from apis.real_debrid_api import RealDebridAPI
        user = RealDebridAPI().account_info()
        return summary(user['type'].capitalize(), user.get('expiration'))
    if provider == 'ad':
        from apis.alldebrid_api import AllDebridAPI
        user = AllDebridAPI().account_info()['user']
        return summary('Premium' if user['isPremium'] else 'Inactive', user.get('premiumUntil'))
    if provider == 'pm':
        from apis.premiumize_api import PremiumizeAPI
        user = PremiumizeAPI().account_info()
        return summary('Premium' if user['premium_until'] else 'Free', user['premium_until'])
    if provider == 'tb':
        from apis.torbox_api import TorBoxAPI
        user = TorBoxAPI().account_info()['data']
        plan = {0: 'Free', 1: 'Essential', 2: 'Pro', 3: 'Standard'}.get(user['plan'], 'Connected')
        return summary(plan, user.get('premium_expires_at'))
    if provider == 'easynews':
        from apis.easynews_api import EasyNewsAPI
        user = EasyNewsAPI().account_info()
        return summary(user[3], user[2])


def summary(status, expiration):
    if not expiration or expiration in ('0', '0000-00-00'):
        return status
    if isinstance(expiration, (int, float)) or expiration.isdigit():
        expires = datetime.fromtimestamp(int(expiration), timezone.utc).astimezone()
    else:
        expires = datetime.fromisoformat(expiration.replace('Z', '+00:00'))
        if expires.tzinfo is None and len(expiration) > 10:
            expires = expires.replace(tzinfo=timezone.utc)
        expires = expires.astimezone()
    now = datetime.now().astimezone()
    days = (expires.date() - now.date()).days
    date = expires.strftime('%b %d, %Y')
    date_only = isinstance(expiration, str) and len(expiration) == 10 and '-' in expiration
    if days < 0 or (expires <= now and not date_only):
        return 'Expired ' + date
    if days == 0:
        return status + '  ·  Expires today'
    return '%s  ·  Expires %s  ·  %d %s left' % (status, date, days, 'day' if days == 1 else 'days')
