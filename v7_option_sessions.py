"""Regular US cash-option sessions and three quota-bounded capture windows."""
from datetime import date,timedelta
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
MADRID=ZoneInfo('Europe/Madrid')

def nth(year,month,weekday,n):
    start=date(year,month,1)
    return start+timedelta(days=(weekday-start.weekday())%7+7*(n-1))

def observed(day):
    return day+timedelta(days=-1 if day.weekday()==5 else 1 if day.weekday()==6 else 0)

def easter(year):
    a=year%19;b=year//100;c=year%100;d=b//4;e=b%4;f=(b+8)//25
    g=(b-f+1)//3;h=(19*a+b-d-g+15)%30;i=c//4;k=c%4
    l=(32+2*e+2*i-h-k)%7;m=(a+11*h+22*l)//451
    return date(year,(h+l-7*m+114)//31,(h+l-7*m+114)%31+1)

def holiday(day):
    y=day.year
    closed={date(y,1,1),nth(y,1,0,3),nth(y,2,0,3),easter(y)-timedelta(days=2),
            observed(date(y,6,19)),observed(date(y,7,4)),
            nth(y,9,0,1),nth(y,11,3,4),observed(date(y,12,25)),date(y+1,1,1)}
    if date(y,1,1).weekday()==6:closed.add(date(y,1,2))
    closed.add(date(y,5,31)-timedelta(days=(date(y,5,31).weekday())%7))
    return day.weekday()>4 or day in closed

def cash_close_minutes(day):
    if holiday(day):
        return None
    early=day in {nth(day.year,11,3,4)+timedelta(days=1),date(day.year,12,24),date(day.year,7,3)}
    return 13*60 if early else 16*60


def session_slots(day):
    close=cash_close_minutes(day)
    return tuple((name,start) for name,start in (('open',570),('midday',720),('late',900))
                 if close is not None and start<close)


def capture_window(now, *, observation=False):
    local=now.astimezone(NY)
    day=local.date()
    minutes=local.hour*60+local.minute
    close=cash_close_minutes(day)
    earliest=570 if observation else 575
    if close is None or not earliest<=minutes<close:
        return None
    return day.isoformat(),next(name for name,start in reversed(session_slots(day)) if start<=minutes)


def friday_close(now, *, provider=False):
    """Friday session eligible for capture, including restart over the weekend."""
    madrid = now.astimezone(MADRID)
    if madrid.weekday() == 0 and daily_map_day(now):
        return None
    local = now.astimezone(NY)
    day = local.date()
    if day.weekday() < 4:
        return None
    friday = day - timedelta(days=day.weekday() - 4)
    if holiday(friday):
        return None
    hour, minute = (19, 0) if provider else (17, 30)
    if day == friday and (local.hour, local.minute) < (hour, minute):
        return None
    return friday.isoformat()


def next_standard_expiry(session):
    """Next standard US monthly expiration, adjusted for exchange holidays."""
    day = date.fromisoformat(session)
    expiry = nth(day.year, day.month, 4, 3)
    while holiday(expiry):
        expiry -= timedelta(days=1)
    if expiry <= day:
        month = day.replace(day=28) + timedelta(days=4)
        expiry = nth(month.year, month.month, 4, 3)
        while holiday(expiry):
            expiry -= timedelta(days=1)
    return expiry.isoformat()


def daily_map_day(now):
    """Date of the current scheduled Spanish weekday, after 00:01."""
    madrid = now.astimezone(MADRID)
    if madrid.weekday() >= 5 or (madrid.hour, madrid.minute) < (0, 1):
        return None
    return madrid.date().isoformat()


def completed_session(now):
    """Latest US close eligible for the Monday–Friday Madrid map."""
    madrid = now.astimezone(MADRID)
    load_day = madrid.date()
    if (madrid.hour, madrid.minute) < (0, 1):
        load_day -= timedelta(days=1)
    while load_day.weekday() >= 5:
        load_day -= timedelta(days=1)
    day = load_day - timedelta(days=1)
    while holiday(day):
        day -= timedelta(days=1)
    return day.isoformat()


def seconds_to_next_map_check(now):
    local = now.astimezone(MADRID)
    delay = (1 - local.minute % 15) * 60 - local.second
    return delay if delay > 0 else delay + 900
