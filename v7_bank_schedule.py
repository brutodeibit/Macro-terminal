"""Decision dates from official calendars, separate from released decisions.
Dates without an explicitly verified release time remain date-only.
"""
import re
import calendar
from datetime import date, datetime, timezone
from bs4 import BeautifulSoup

SOURCES={
 'us':('USD','Fed','https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'),
 'eu':('EUR','BCE','https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html'),
 'uk':('GBP','BoE','https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates'),
 'jp':('JPY','BoJ','https://www.boj.or.jp/en/mopo/mpmsche_minu/'),
 'au':('AUD','RBA','https://www.rba.gov.au/schedules-events/board-meeting-schedules.html'),
 'nz':('NZD','RBNZ','https://www.rbnz.govt.nz/news-and-events/how-we-release-information/ocr-decision-dates-and-financial-stability-report-dates-to-feb-2028'),
 'ca':('CAD','BoC','https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/'),
 'ch':('CHF','SNB','https://www.snb.ch/en/services-events/digital-services/event-schedule'),
}
# Official calendars reviewed on 2026-12-06. Date-only fallbacks; not decisions.
SEED_2027={
 'us': '01-27 03-17 04-28 06-09 07-28 09-15 11-17', # October strategy meeting excluded
 'eu': '02-04 03-18 04-29 06-10 07-22 09-09 10-28 12-16',
 'uk': '02-04 03-18 04-29 06-17 07-29 09-16 11-04 12-16',
 'jp': '01-22 03-18 04-28 06-11 07-22 09-22 10-29 12-17',
 'au': '02-09 03-23 05-04 06-22 08-10 09-28 11-02 12-14',
 'nz': '02-10 03-17 05-05 06-16 08-04 09-15 10-27 12-08',
 'ca': '01-27 03-03 04-28 06-02 07-21 09-08 10-27 12-08',
 'ch': '03-18',
}
MONTHS={name.lower():i for i,name in enumerate(calendar.month_name) if i}
MONTHS.update({name.lower():i for i,name in enumerate(calendar.month_abbr) if i})
MONTHS['sept']=9

def month_number(s):
    return MONTHS.get(s.lower().rstrip('.'))

def parse_date_words(s,year):
    # Supports final day of a range (RBA) and month-first (BoC).
    found=re.findall(r'(\d{1,2})\s+([A-Za-z]+)\b',s)
    for d,m in reversed(found):
        if month_number(m):return date(year,month_number(m),int(d)).isoformat()
    found=re.findall(r'([A-Za-z]+)\.?\s+(\d{1,2})\b',s)
    for m,d in reversed(found):
        if month_number(m):return date(year,month_number(m),int(d)).isoformat()
    return None

def parse_schedule(eid,html):
    soup=BeautifulSoup(html,'html.parser');out=[]
    if eid=='us':
        for heading in soup.find_all('h4'):
            year=re.search(r'(20\d{2}) FOMC Meetings',heading.get_text(' ',strip=True))
            if not year:continue
            panel=heading.find_parent(class_='panel')
            if not panel:continue
            for row in panel.select('.fomc-meeting'):
                if 'strategy meeting' in row.get_text(' ',strip=True).lower():continue
                m=row.select_one('.fomc-meeting__month');d=row.select_one('.fomc-meeting__date')
                if not m or not d:continue
                month=month_number(m.get_text(' ',strip=True).split('/')[-1]);nums=re.findall(r'\d{1,2}',d.get_text())
                if month and nums:out.append(date(int(year[1]),month,int(nums[-1])).isoformat())
    elif eid=='eu':
        for dd in soup.find_all('dd'):
            if 'monetary policy meeting' not in dd.get_text().lower() or 'Day 2' not in dd.get_text():continue
            dt=dd.find_previous_sibling('dt');match=re.search(r'\d{2}/\d{2}/20\d{2}',dt.get_text() if dt else '')
            if match:out.append(datetime.strptime(match[0],'%d/%m/%Y').date().isoformat())
    elif eid=='ch':
        for tag in soup.find_all('h3'):
            match=re.search(r'Monetary policy assessment of (\d{1,2} [A-Za-z]+ (20\d{2})) \(press release\)',tag.get_text(' ',strip=True),re.I)
            if match:out.append(parse_date_words(match[1],int(match[2])))
    else:
        for table in soup.find_all('table'):
            h=table.find_previous(['h2','h3','h4']);cap=table.find('caption')
            desc=' '.join(x.get_text(' ',strip=True) for x in (h,cap) if x)
            match=re.search(r'20\d{2}',desc);year=int(match[0]) if match else None
            if eid=='au' and 'board meeting schedule' not in desc.lower() and 'monetary policy board' not in table.get_text().lower():continue
            for tr in table.find_all('tr'):
                cells=[c.get_text(' ',strip=True) for c in tr.find_all('td')]
                if not cells:continue
                if re.fullmatch(r'20\d{2}',cells[0]):year=int(cells[0]);continue
                if not year or len(cells)<2:continue
                a,b=cells[:2]
                if eid=='uk' and 'mpc' in b.lower():out.append(parse_date_words(a,year))
                elif eid=='ca' and 'interest rate announcement' in b.lower():out.append(parse_date_words(a,year))
                elif eid=='nz' and 'ocr' in b.lower():out.append(parse_date_words(a,year))
                elif eid=='au':out.append(parse_date_words(b,year))
                elif eid=='jp':
                    # First column is meeting date, not minutes/outlook release.
                    m=re.search(r'([A-Za-z]+)\.?\s+(\d{1,2})\s*\(',a)
                    nums=re.findall(r'(\d{1,2})\s*\([A-Za-z.]+\)',a)
                    if m and nums and month_number(m[1]):out.append(date(year,month_number(m[1]),int(nums[-1])).isoformat())
    return sorted(set(d for d in out if d))


def refresh(feed,get,now,legacy_events=()):
    today=now.date().isoformat();old=feed.get('officialBankSchedule',{});schedule={}
    for eid,(code,bank,url) in SOURCES.items():
        fallback=[r for r in legacy_events if r.get('economyId')==eid and r['date'][:10]>=today]
        dates={r['date'][:10] for r in fallback}|{'2027-'+d for d in SEED_2027[eid].split() if '2027-'+d>=today}
        previous=old.get(eid,{});dates=set(previous.get('dates') or dates)
        try:
            parsed=[x for x in parse_schedule(eid,get(url).text) if x>=today]
            if not parsed:raise ValueError('No future official decision dates identified')
            # Keep known future years when the provider only returned a short horizon.
            years={d[:4] for d in parsed}
            dates={d for d in dates if d[:4] not in years}|set(parsed)
            status='retrieved';verified_at=now.isoformat()
        except Exception:
            status='retained' if previous else 'reviewed_seed';verified_at=previous.get('verifiedAt') or '2026-12-06'
        dates=sorted(d for d in dates if d>=today)
        schedule[eid]={'dates':dates,'sourceUrl':url,'checkedAt':now.isoformat(),'verifiedAt':verified_at,'status':status,'timePrecision':'date'}
        eco=feed['economies'].get(eid,{})
        eco.setdefault('rates',{}).update(nextMeeting=dates[0] if dates else 'Calendario por actualizar',nextMeetingSourceUrl=url,nextMeetingCalendarStatus=status)
    feed['officialBankSchedule']=schedule
    if 'de' in feed['economies'] and 'eu' in feed['economies']:
        feed['economies']['de'].setdefault('rates',{}).update({k:v for k,v in feed['economies']['eu']['rates'].items() if k.startswith('nextMeeting')})
    return schedule


def events(schedule,legacy_events=()):
    exact={(r['economyId'],r['date'][:10]):r for r in legacy_events}
    out=[]
    for eid,record in schedule.items():
        code,bank,url=SOURCES[eid]
        for day in record['dates']:
            row=dict(exact.get((eid,day),{})) if eid!='jp' else {}  # BoJ release follows meeting; exact time not guaranteed
            row.update(economyId=eid,currency=code,country=code,event=f'{bank} · decisión de política monetaria',
                       date=row.get('date',day),source=bank,sourceUrl=url,status='scheduled',
                       timestampPrecision='datetime' if row.get('date') and 'T' in row['date'] else 'date',
                       calendarStatus=record['status'],fetchedAt=record['checkedAt'],actual='',forecast='',previous='',importance=3)
            out.append(row)
    return out


def apply_cached(feed,now,legacy_events=()):
    schedule=feed.get('officialBankSchedule') or {}
    if not schedule:return
    today=now.date().isoformat()
    cash=feed.setdefault('economicCalendar',{})
    bank_prefix=('fed ·','bce ·','boe ·','boj ·','snb ·','rba ·','rbnz ·','boc ·')
    old=[e for e in cash.get('events',[]) if not str(e.get('event','')).lower().startswith(bank_prefix)]
    active={}
    for eid,r in schedule.items():
        verified=[x.get('date','') for x in feed.get('economies',{}).get(eid,{}).get('conference',{}).get('history',[]) if x.get('verified') and x.get('publicationType')=='decision']
        last=max(verified,default='')
        active[eid]={**r,'dates':[d for d in r.get('dates',[]) if d>=today and d>last]}
    cash['events']=sorted(old+events(active,legacy_events),key=lambda e:e.get('date',''))
    cash['bankScheduleStatus']='partial' if any(r.get('status')!='retrieved' for r in schedule.values()) else 'retrieved'
    for eid,eco in feed.get('economies',{}).items():
        data=active.get('eu' if eid=='de' else eid)
        if data is not None:
            dates=data['dates']
            eco.setdefault('rates',{}).update(nextMeeting=dates[0] if dates else 'Calendario por actualizar',nextMeetingSourceUrl=data.get('sourceUrl'),nextMeetingCalendarStatus=data.get('status'))
