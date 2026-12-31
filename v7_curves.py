"""Official curves: observed benchmarks and explicitly identified official estimates."""
import csv
import math
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
import io
import re
import zipfile
from datetime import date, datetime, timezone
from openpyxl import load_workbook
import update_feed as api


def parse_japan_csv(text):
    """MOF files contain a title, blank lines and footnotes around the table."""
    header = None
    rows = []
    for cells in csv.reader(io.StringIO(text.replace('\r\r\n', '\n'))):
        if not cells:
            continue
        if cells[0].strip().lstrip('\ufeff') == 'Date':
            header = [c.strip() for c in cells]
            continue
        if not header or not re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}', cells[0].strip()):
            continue
        day = datetime.strptime(cells[0].strip(), '%Y/%m/%d').date().isoformat()
        values = {term: api.num(value) for term, value in zip(header, cells)
                  if term in ('1Y','2Y','5Y','10Y','20Y','30Y')}
        rows.append({'date': day, 'values': values})
    return rows


def japan(feed):
    base = 'https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/'
    rows = list(feed['economies']['jp'].get('bonds', {}).get('history', []))
    # Bootstrap the history only when missing; daily refresh is a small monthly CSV.
    if len(rows) < 252 or rows[-1].get('date', '')[:7] != datetime.now(timezone.utc).strftime('%Y-%m'):
        rows = parse_japan_csv(api.get(base+'historical/jgbcme_all.csv').text)
    rows += parse_japan_csv(api.get(base+'jgbcme.csv').text)
    store_curve(feed, 'jp', rows, 'Japan Ministry of Finance', base+'jgbcme.csv',
                'Official constant-maturity JGB yields based on secondary-market closing prices; semiannual compounding. No synthetic 3M maturity.',
                status='calculated')


def parse_rba_csv(text):
    mapping = {'FCMYGBAG2D':'2Y','FCMYGBAG5D':'5Y','FCMYGBAG10D':'10Y'}
    header, publication, rows = None, None, []
    for cells in csv.reader(io.StringIO(text)):
        if not cells:
            continue
        if cells[0] == 'Publication date':
            publication = datetime.strptime(cells[1], '%d-%b-%Y').date().isoformat()
        if cells[0] == 'Series ID':
            header = cells
            continue
        if not header or not re.fullmatch(r'\d{2}-[A-Za-z]{3}-\d{4}', cells[0]):
            continue
        day = datetime.strptime(cells[0], '%d-%b-%Y').date().isoformat()
        rows.append({'date':day, 'values':{mapping[code]:api.num(value)
                    for code, value in zip(header, cells) if code in mapping}})
    return rows, publication


def australia(feed):
    url = 'https://www.rba.gov.au/statistics/tables/csv/f2-data.csv'
    rows, publication = parse_rba_csv(api.get(url).text)
    store_curve(feed, 'au', rows, 'Reserve Bank of Australia · F2', url,
                'Official interpolated Australian government nominal yields. Excludes inflation-indexed yields; weekly publication of daily observations.',
                status='estimated')
    for tenor in feed['economies']['au']['bonds']['tenors']:
        tenor['publishedAt'] = publication


def parse_uk_workbook(content):
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    rows = {}
    for sheet_name, unit, wanted in (('3. spot, short end', 'months:', {3: '3M'}),
                               ('4. spot curve', 'years:', {1: '1Y', 2: '2Y', 5: '5Y',
                                                  10: '10Y', 20: '20Y', 30: '30Y'})):
        sheet = workbook[sheet_name]
        cells = sheet.iter_rows(values_only=True)
        header = None
        for line in cells:
            if line[0] == unit:
                header = {index: wanted[round(float(value))]
                          for index, value in enumerate(line) if index and isinstance(value, (int, float))
                          and round(float(value)) in wanted and abs(float(value)-round(float(value))) < 0.001}
                continue
            if not isinstance(line[0], datetime) or not header:
                continue
            day = line[0].date().isoformat()
            values = {term: float(line[index]) for index, term in header.items()
                      if index < len(line) and isinstance(line[index], (int, float))}
            if values:
                rows.setdefault(day, {}).update(values)
    workbook.close()
    return [{'date': day, 'values': values} for day, values in sorted(rows.items())]


def united_kingdom(feed):
    url = 'https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip'
    response = api.requests.get(url, headers={'User-Agent': 'Mozilla/5.0',
                                               'Referer': 'https://www.bankofengland.co.uk/'}, timeout=30)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        workbook = archive.read('GLC Nominal daily data current month.xlsx')
    recent = parse_uk_workbook(workbook)
    prior = feed['economies']['uk'].get('bonds', {}).get('history', [])
    store_curve(feed, 'uk', list(prior)+recent, 'Bank of England · nominal gilt spot curve', url,
                'Official fitted nominal zero-coupon gilt curve; estimated spot yields, not individual bond quotes. Published next business day.',
                status='estimated')


def parse_rbnz_workbook(content):
    """Read exact B2 benchmark IDs, never swap rates or dated individual issues."""
    codes = {'INM.DG101.NZZCF': '1Y', 'INM.DG102.NZZCF': '2Y',
             'INM.DG105.NZZCF': '5Y', 'INM.DG110.NZZCF': '10Y'}
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    sheet = workbook['Data']
    columns = None
    rows = []
    for cells in sheet.iter_rows(values_only=True):
        if any(str(cell or '').strip().lower() == 'series id' for cell in cells):
            columns = {index: codes[str(cell).strip()] for index, cell in enumerate(cells)
                       if str(cell).strip() in codes}
            continue
        if not columns:
            continue
        day = cells[0]
        if isinstance(day, (datetime, date)):
            day = day.date().isoformat() if isinstance(day, datetime) else day.isoformat()
        elif isinstance(day, str):
            day = day.strip()[:10]
        if not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            continue
        values = {term: api.num(cells[index]) for index, term in columns.items()
                  if index < len(cells) and api.num(cells[index]) is not None}
        if values:
            rows.append({'date': day, 'values': values})
    workbook.close()
    if not rows or not {'1Y', '2Y', '5Y', '10Y'}.issubset({term for row in rows for term in row['values']}):
        raise ValueError('RBNZ B2: missing dated benchmark columns')
    return rows


def parse_nz_alternative(payload, page):
    """Use page labels, not assumed series order; timestamps are NZ calendar dates."""
    import math
    from zoneinfo import ZoneInfo
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page, 'html.parser')
    options = soup.select('#chart-wrapper-79437 .chart-selector option')
    data = payload.get('79437', {})
    series = data.get('csv_data', [])
    rows = {}
    for option in options:
        match = re.fullmatch(r'Govt bond (1|2|5|10) yrs? %', option.get_text(' ', strip=True))
        index_match = re.fullmatch(r'chart-79437-(\d+)', option.get('value', ''))
        if not match or not index_match:
            continue
        index = int(index_match[1])
        if index >= len(series):
            continue
        term = match[1] + 'Y'
        for point in series[index]:
            if not isinstance(point, list) or len(point) != 2:
                continue
            stamp, value = point
            if any(type(x) not in (int, float) or not math.isfinite(x) for x in (stamp, value)):
                continue
            if not -5 <= value <= 40:
                continue
            try:
                day = datetime.fromtimestamp(stamp/1000, ZoneInfo('Pacific/Auckland')).date().isoformat()
            except (ValueError, OverflowError, OSError):
                continue
            if day > datetime.now(timezone.utc).astimezone(ZoneInfo('Pacific/Auckland')).date().isoformat():
                continue
            rows.setdefault(day, {})[term] = value
    if not rows or not {'2Y','5Y','10Y'}.issubset({t for v in rows.values() for t in v}):
        raise ValueError('NZ alternative: no dated government benchmark series')
    return [{'date': day, 'values': values} for day, values in sorted(rows.items())]


def new_zealand(feed):
    url = 'https://www.rbnz.govt.nz/-/media/project/sites/rbnz/files/statistics/series/b/b2/hb2-daily-close.xlsx'
    try:
        response = api.requests.get(url, headers={'User-Agent': 'Mozilla/5.0',
                                                   'Referer': 'https://www.rbnz.govt.nz/statistics/'}, timeout=30)
        response.raise_for_status()
        rows = parse_rbnz_workbook(response.content)
        source = 'Reserve Bank of New Zealand · B2'
        feed.setdefault('sourceWarnings', {}).pop('NZ_PRIMARY', None)
    except (api.requests.RequestException, ValueError, KeyError, zipfile.BadZipFile) as exc:
        feed.setdefault('sourceWarnings', {})['NZ_PRIMARY'] = 'RBNZ unavailable; alternative RBNZ redistribution: ' + type(exc).__name__
        url = 'https://www.interest.co.nz/charts/interest-rates/government-bond-rates'
        page = api.get(url).text
        response = api.requests.post('https://www.interest.co.nz/chart-data/get-csv-data',
                                     data={'nids[]': '79437'}, timeout=30)
        response.raise_for_status()
        rows = parse_nz_alternative(response.json(), page)
        source = 'interest.co.nz · RBNZ government bond yields'
    prior = feed['economies']['nz'].get('bonds', {}).get('history', [])
    # Refuse to replace a more recent stored series with an older fallback.
    if prior and max(r['date'] for r in rows) < max(r['date'] for r in prior):
        raise ValueError('NZ source is older than stored observations; retained')
    store_curve(feed, 'nz', rows, source, url,
                'RBNZ benchmark government closing yields; delayed daily observations. NZ calendar date; not swaps, bank bills or exact constant-maturity 20Y/30Y estimates.',
                status='observed')


def store_curve(feed, eid, rows, source, url, methodology, status='observed'):
    now = datetime.now(timezone.utc)
    prior=feed['economies'][eid].get('bonds',{})
    fresh_rows=[r for r in rows if r.get('date') and r['date']<=now.date().isoformat() and any(v is not None for v in r.get('values',{}).values())]
    if not fresh_rows:raise ValueError(source+': no dated curve observations')
    records = {}
    # Extend only history produced by the same method/source. Do not calculate
    # changes across a redefinition of the instrument or an unrelated proxy.
    if prior.get('source')==source and prior.get('methodology')==methodology:
        for row in prior.get('history',[]):
            if str(row.get('date',''))<=now.date().isoformat():records[row['date']]=dict(row.get('values',{}))
    for row in fresh_rows:
        day = row['date']
        records.setdefault(day, {}).update({k:v for k,v in row['values'].items() if v is not None})
    history = [{'date':d,'values':v} for d,v in sorted(records.items()) if v]
    if not history:raise ValueError(source+': no dated curve observations')
    terms = ['3M','1Y','2Y','5Y','10Y','20Y','30Y','LT']
    tenors = []
    for term in terms:
        series = [(r['date'], r['values'][term]) for r in history if term in r['values']]
        if not series:continue
        day,value = series[-1]
        item = dict(term=term,yield_=value,observedAt=day,publishedAt=None,fetchedAt=now.isoformat(),
                    source=source,sourceUrl=url,status=status,unit='percent',methodology=methodology,
                    isKey=term in ('2Y','10Y'))
        item['yield']=f'{item.pop("yield_"):.3f}%'
        for n,name in ((1,'change1dBp'),(5,'change5sBp'),(21,'change21sBp')):
            item[name]=round((value-series[-1-n][1])*100,2) if len(series)>n else None
        prior_year=[v for d,v in series if d[:4]==str(now.year-1)]
        item['changeYtdBp']=round((value-prior_year[-1])*100,2) if prior_year else None
        tenors.append(item)
    previous={r['term']:r for r in prior.get('tenors',[]) if r.get('observedAt') and r.get('yield') is not None}
    current={r['term']:r for r in tenors}
    for term,row in previous.items():
        if term not in current or row['observedAt']>current[term]['observedAt']:
            current[term]=row
    tenors=[current[term] for term in terms if term in current]
    feed['economies'][eid]['bonds'] = dict(tenors=tenors,history=history[-520:],date=history[-1]['date'],
        source=source,sourceUrl=url,methodology=methodology,status=status)


def canada(feed):
    base='https://www.bankofcanada.ca/valet/observations/'
    start=f'{datetime.now(timezone.utc).year-1}-12-01'
    rows=[]
    mapping={'BD.CDN.2YR.DQ.YLD':'2Y','BD.CDN.5YR.DQ.YLD':'5Y','BD.CDN.10YR.DQ.YLD':'10Y','BD.CDN.LONG.DQ.YLD':'LT',
             'TB.CDN.90D.MID':'3M','TB.CDN.1Y.MID':'1Y'}
    for path in ('group/bond_yields_all/json','TB.CDN.90D.MID,TB.CDN.1Y.MID/json'):
        try:data=api.get(base+path,{'start_date':start}).json()
        except Exception as exc:
            feed.setdefault('sourceWarnings',{})['CANADA_'+path]=str(exc)[:150]
            continue
        for row in data.get('observations',[]):
            values={term:api.num(row.get(code,{}).get('v')) for code,term in mapping.items()}
            rows.append({'date':row['d'],'values':values})
    prior = feed['economies']['ca'].get('bonds', {})
    store_curve(feed,'ca',rows,'Bank of Canada',base+'group/bond_yields_all/json',
        '3M/1Y: secondary-market Treasury bills; 2Y/5Y/10Y: benchmark bonds. LT: designated long-term benchmark, not an exact 30Y maturity.')
    # store_curve conserves prior dated tenors, including long zero-coupon yields.


def canada_long(feed):
    url = 'https://www.bankofcanada.ca/stats/results/csv'
    today = datetime.now(timezone.utc).date()
    response = api.get(url, {'lookupPage': 'lookup_yield_curve.php', 'startRange': '1986-01-01',
                            'searchRange': '', 'dFrom': f'{today.year-1}-12-01', 'dTo': today.isoformat()})
    rows = []
    for record in csv.DictReader(io.StringIO(response.text.lstrip('\ufeff')), skipinitialspace=True):
        day = (record.get('Date') or '').strip()
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            continue
        values = {}
        for term, column in [('20Y', 'ZC2000YR'), ('30Y', 'ZC3000YR')]:
            value = api.num(record.get(column))
            if value is not None:
                values[term] = value * 100
        rows.append({'date': day, 'values': values})
    result = {'economies': {'ca': {}}}
    store_curve(result, 'ca', rows, 'Bank of Canada · zero-coupon curve', response.url,
                'Official model-derived zero-coupon yield at exact maturity. Typically published with a two-week lag.',
                status='estimated')
    long_curve = result['economies']['ca']['bonds']
    bonds = feed['economies']['ca']['bonds']
    existing = {row['term']: row for row in bonds.get('tenors', [])}
    for row in long_curve['tenors']:
        previous = existing.get(row['term'], {})
        if row['observedAt'] >= (previous.get('observedAt') or ''):
            existing[row['term']] = row
    bonds['tenors'] = list(existing.values())


def parse_snb_csv(text):
    lines = text.replace('\r\r\n', '\n').lstrip('\ufeff').splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith('"Date";')), None)
    if start is None:
        raise ValueError('SNB: missing dated table')
    rows = []
    for row in csv.DictReader(lines[start:], delimiter=';'):
        term = row.get('D1', '').replace('J','Y')
        if row.get('D0') != 'CHF' or term not in ('1Y','2Y','5Y','10Y','20Y','30Y'):
            continue
        day = row.get('Date','')
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):
            rows.append({'date':day,'values':{term:api.num(row.get('Value'))}})
    return rows


def switzerland(feed):
    url = 'https://data.snb.ch/api/cube/rendeiduebd/data/csv/en'
    rows = parse_snb_csv(api.get(url, {'fromDate':f'{datetime.now(timezone.utc).year-1}-12-01'}).text)
    store_curve(feed, 'ch', rows, 'Swiss National Bank · Confederation spot curve', url,
                'Official estimated zero-coupon Swiss Confederation curve. Daily observations published with delay; EUR and corporate borrower categories excluded.',
                status='estimated')


SNB_DAILY_RSS = 'https://www.snb.ch/public/rss/en/interestRates'


def parse_snb_daily_10y(text):
    """Select the SNB R10 spot rate, never SARON or the policy rate."""
    ns = {'cb':'http://www.cbwiki.net/wiki/index.php/Specification_1.2/'}
    root = ET.fromstring(text)
    for item in root.findall('./channel/item'):
        stats = item.find('cb:statistics',ns)
        if stats is None or stats.findtext('cb:country',namespaces=ns) != 'CH':
            continue
        rate = stats.find('cb:interestRate',ns)
        if rate is None or rate.findtext('cb:rateName',namespaces=ns) != 'R10':
            continue
        if rate.findtext('cb:observation/cb:unit',namespaces=ns) != 'percent':
            continue
        day = date.fromisoformat(rate.findtext('cb:observationPeriod/cb:period',default='',namespaces=ns))
        value = float(rate.findtext('cb:observation/cb:value',default='',namespaces=ns))
        if not math.isfinite(value):
            raise ValueError('SNB R10 nonfinite value')
        published = parsedate_to_datetime(item.findtext('pubDate','')).astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if day > now.date() or published > now or published.date()<day:
            raise ValueError('SNB R10 invalid observation or publication date')
        return day.isoformat(),value,published.isoformat()
    raise ValueError('SNB RSS: CHF R10 not found')


def swiss_daily_10y(feed):
    # The daily benchmark can advance before SNB publishes the complete curve.
    # Preserve the coherent curve and its history for spreads and period changes.
    day,value,published = parse_snb_daily_10y(api.get(SNB_DAILY_RSS).text)
    bonds = feed['economies']['ch'].setdefault('bonds',{})
    tenors = bonds.setdefault('tenors',[])
    current = next((r for r in tenors if r['term']=='10Y'),None)
    if current and day <= (current.get('observedAt') or ''):
        return
    row = {'term':'10Y','yield':f'{value:.3f}%','observedAt':day,'publishedAt':published,
           'fetchedAt':datetime.now(timezone.utc).isoformat(),'source':'Swiss National Bank · daily R10',
           'sourceUrl':SNB_DAILY_RSS,'unit':'percent','status':'estimated','isKey':True,
           'methodology':'SNB daily 10Y spot benchmark; full curve and spread use the latest common curve date.',
           'change1dBp':None,'change5sBp':None,'change21sBp':None,'changeYtdBp':None}
    if current:
        tenors[tenors.index(current)]=row
    else:
        tenors.append(row)


def parse_bundesbank_csv(text, term):
    rows = []
    for cells in csv.reader(io.StringIO(text.lstrip('\ufeff'))):
        if len(cells)<2 or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',cells[0]):
            continue
        value = api.num(cells[1])
        if value is not None:
            rows.append({'date':cells[0],'values':{term:value}})
    return rows


def germany(feed):
    base = 'https://api.statistiken.bundesbank.de/rest/data/BBSIS/'
    rows = []
    for years in (1,2,5,10,20,30):
        term = f'{years}Y'
        key = f'D.I.ZST.ZI.EUR.S1311.B.A604.R{years:02d}XX.R.A.A._Z._Z.A'
        try:
            response = api.get(base+key, {'format':'csv','lang':'en',
                                'startPeriod':f'{datetime.now(timezone.utc).year-1}-12-01'})
            rows.extend(parse_bundesbank_csv(response.text, term))
        except Exception as exc:
            feed.setdefault('sourceWarnings', {})['GERMANY_'+term] = str(exc)[:180]
    store_curve(feed, 'de', rows, 'Deutsche Bundesbank · Svensson spot curve', base,
                'Official fitted zero-coupon yields on German Federal securities; no app interpolation or euro-area substitution.',
                status='estimated')


def euro_area(feed):
    suffixes='SR_3M+SR_1Y+SR_2Y+SR_5Y+SR_10Y+SR_20Y+SR_30Y'
    url='https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.'+suffixes
    response=api.get(url,{'format':'csvdata','startPeriod':f'{datetime.now(timezone.utc).year-1}-12-01'})
    rows=[]
    for row in csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))):
        term=row.get('KEY','').split('.')[-1].removeprefix('SR_')
        value=api.num(row.get('OBS_VALUE'))
        day=row.get('TIME_PERIOD','')
        if term in ('3M','1Y','2Y','5Y','10Y','20Y','30Y') and value is not None and len(day)==10:
            rows.append({'date':day,'values':{term:value}})
    store_curve(feed,'eu',rows,'ECB · AAA zero-coupon spot curve',url,
        'Official ECB Svensson fitted spot curve for AAA euro-area sovereigns. Estimated maturities, including 20Y; not a German benchmark or an interpolated series produced by this app.',status='estimated')
