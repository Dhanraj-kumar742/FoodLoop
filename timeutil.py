from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # every stored time is UTC


def now(add_hours=0):
    return (datetime.now(timezone.utc) + timedelta(hours=add_hours)).strftime(TIME_FORMAT)


def parse(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def to_utc(value, app_tz):
    moment = parse(value)
    if moment.tzinfo is None:  # form fields have no time zone
        moment = moment.replace(tzinfo=ZoneInfo(app_tz))
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def local(value, app_tz):
    return parse(value).astimezone(ZoneInfo(app_tz))


def pretty(value, app_tz):
    if not value:
        return "Not recorded"
    moment = local(value, app_tz)
    hour = moment.hour % 12 or 12
    return f"{moment.day} {moment:%b %Y}, {hour}:{moment:%M %p} {moment.tzname()}"


def for_input(value, app_tz):
    return local(value, app_tz).strftime("%Y-%m-%dT%H:%M") if value else ""
