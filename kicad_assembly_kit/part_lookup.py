"""part_lookup: price, stock, lifecycle and data sheet of every part number, read from DigiKey.

usage:
  kicad-part-lookup [ORDER_DIR | BOM_FILE...] [--root DIR] [--out DIR] [--units N] [--max-age DAYS] [--datasheets DIR]

  ORDER_DIR          the folder that holds build.json (default: order). The part numbers are those of its boards,
                     in the quantities kicad-order-sheet buys, and the answers go into its catalog.json
  BOM_FILE...        or one or more parts lists, .csv or .xlsx, with a column for the part number (and for the
                     maker and the quantity per board, if there are any). The answers go into catalog.json and
                     prices.csv
  --root DIR         the folder the board folders named in build.json are relative to (default: the current folder)
  --out DIR          write the files into DIR (default: ORDER_DIR; for parts lists the current folder)
  --units N          parts lists only: how many of each board are built (default: 1)
  --max-age DAYS     leave a part alone that was read less than DAYS days ago (default: 0, read every part)
  --datasheets DIR   also save each part's data sheet as DIR/<part number>.pdf, unless it is there already

What is written for a part in catalog.json: "checked", "checked_on", "distributor", "distributor_pn", "price",
"stock", "lifecycle", "url", "datasheet", "min_order" and "tariff". What a person wrote there stays: "note",
"substitute", any other key, and the whole entry of a part whose "distributor" is another shop.

A part number counts as found only if DigiKey has exactly that number. If several makers use it, the maker on the
schematic decides; if that does not settle it, the part is reported and not guessed. Of the packagings DigiKey
sells (reel, cut tape, tray), the one that costs least for the quantity is taken, one with enough stock first.

The DigiKey key. Make a production app with "Product Information V4" at https://developer.digikey.com and set

  DIGIKEY_CLIENT_ID       the app's client ID
  DIGIKEY_CLIENT_SECRET   its client secret
  DIGIKEY_ACCESS_TOKEN    instead of the secret: a token that is sent as it is, for a network where a proxy puts
                          the real one into the request (any text will do there)
  DIGIKEY_ACCOUNT_ID      optional: your DigiKey account number

They are read from the environment only, and never printed or written. A part takes two requests; DigiKey allows
1000 a day and 120 a minute. Prices are in US dollars, from DigiKey's US site, without shipping, duty or tariff.

Exit codes: 0 every part was found, 1 some were not, 2 an error. Standard library; openpyxl for .xlsx lists, and
kicad-cli for an order folder.
"""
import collections
import csv
import datetime
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, order_sheet
from .cli import shown_path, split_args

USAGE = ('kicad-part-lookup [ORDER_DIR | BOM_FILE...] [--root DIR] [--out DIR] [--units N] [--max-age DAYS] '
         '[--datasheets DIR]')
DISTRIBUTOR = 'DigiKey'
HOST = 'https://api.digikey.com'
AGENT = 'kicad-part-lookup/%s' % __version__
PAUSE = 0.5                                      # seconds between requests: 120 a minute
MAX_PDF = 60 * 1024 * 1024
PRICES_HEAD = ['Manufacturer', 'Part number', 'Need', 'Distributor', 'Order number', 'Unit price (USD)', 'Cost (USD)',
               'Stock', 'Lifecycle', 'Checked on', 'Note', 'Page', 'Data sheet']
COLUMNS = {                                      # what a parts list may call its columns, lower case
    'mpn': ('mpn', 'manufacturer part number', 'manufacturer_part_number', 'mfr part number', 'mfr. part #',
            'mfr part #', 'part number', 'partnumber'),
    'maker': ('manufacturer', 'mfr', 'maker', 'manufacturer name'),
    'qty': ('qty per board', 'quantity per board', 'qty', 'quantity', 'qnty'),
}


class LookupStopped(RuntimeError):
    """DigiKey refuses further requests: what was read so far is still good."""


# ---- DigiKey

class DigiKey:
    def __init__(self, env=None, send=None, sleep=time.sleep, clock=time.time):
        env = os.environ if env is None else env
        self.client, self.secret = env.get('DIGIKEY_CLIENT_ID'), env.get('DIGIKEY_CLIENT_SECRET')
        self.token, self.until = env.get('DIGIKEY_ACCESS_TOKEN'), None
        self.account = env.get('DIGIKEY_ACCOUNT_ID')
        self.send, self.sleep, self.clock = send or urllib.request.urlopen, sleep, clock
        if not self.client or not (self.secret or self.token):
            raise RuntimeError('no DigiKey key: set DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET (--help says where '
                               'to get them)')
        if self.secret:
            self.token = None

    def sign_in(self):
        """A new access token when there is none or it is about to run out (DigiKey's last ten minutes)."""
        if not self.secret or (self.token and self.clock() < self.until):
            return
        form = urllib.parse.urlencode({'client_id': self.client, 'client_secret': self.secret,
                                       'grant_type': 'client_credentials'}).encode('ascii')
        request = urllib.request.Request(HOST + '/v1/oauth2/token', data=form, headers={
            'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': AGENT})
        try:
            with self.send(request, timeout=30) as r:
                answer = json.loads(r.read().decode('utf-8'))
            self.token = answer['access_token']
        except urllib.error.HTTPError as e:
            raise LookupStopped('DigiKey did not accept the key (%d %s)' % (e.code, reason(e)))
        except (OSError, ValueError, KeyError) as e:
            raise LookupStopped('DigiKey gave no access token: %s' % e)
        self.until = self.clock() + int(answer.get('expires_in', 599)) - 60

    def ask(self, path, body=None):
        """DigiKey's answer to one request, or None for a part it does not know."""
        for attempt in range(4):
            self.sign_in()
            headers = {'Authorization': 'Bearer %s' % self.token, 'X-DIGIKEY-Client-Id': self.client,
                       'X-DIGIKEY-Locale-Site': 'US', 'X-DIGIKEY-Locale-Language': 'en',
                       'X-DIGIKEY-Locale-Currency': 'USD', 'Accept': 'application/json', 'User-Agent': AGENT}
            if self.account:
                headers['X-DIGIKEY-Account-Id'] = self.account
            data = None
            if body is not None:
                data, headers['Content-Type'] = json.dumps(body).encode('utf-8'), 'application/json'
            self.sleep(PAUSE)
            try:
                with self.send(urllib.request.Request(HOST + path, data=data, headers=headers), timeout=30) as r:
                    return json.loads(r.read().decode('utf-8'))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code == 401 and self.secret and attempt == 0:
                    self.token = None            # taken back early: sign in again, once
                    continue
                if e.code == 429:
                    wait = str(e.headers.get('Retry-After') or '')
                    wait = int(wait) if wait.isdigit() else 60
                    if wait > 120:
                        raise LookupStopped("DigiKey's limit for today is used up")
                    self.sleep(wait)
                    continue
                if e.code >= 500 and attempt < 3:
                    self.sleep(2 ** attempt)
                    continue
                raise LookupStopped('DigiKey answered %d %s' % (e.code, reason(e)))
            except (OSError, ValueError) as e:
                if attempt == 3:
                    raise LookupStopped('no answer from DigiKey: %s' % e)
                self.sleep(2 ** attempt)
        raise LookupStopped('DigiKey keeps refusing requests: too many in a minute')

    def find(self, mpn, maker):
        """(product, None), or (None, why not)."""
        answer = self.ask('/products/v4/search/keyword', {'Keywords': mpn, 'Limit': 20, 'Offset': 0}) or {}
        seen, same, close = set(), [], []
        for p in (answer.get('ExactMatches') or []) + (answer.get('Products') or []):
            number, name = p.get('ManufacturerProductNumber') or '', text(p.get('Manufacturer'), 'Name')
            if (number.lower(), name) in seen:
                continue
            seen.add((number.lower(), name))
            (same if number.lower() == mpn.lower() else close).append(p)
        if not same:
            names = [p.get('ManufacturerProductNumber') for p in close if p.get('ManufacturerProductNumber')][:3]
            return None, 'not at DigiKey%s' % ('; similar there: ' + ', '.join(names) if names else '')
        fits = [p for p in same if same_maker(maker, text(p.get('Manufacturer'), 'Name'))]
        if len(same) > 1 and len(fits) != 1:
            return None, 'several makers at DigiKey use this number (%s); the maker on the schematic is %s' % (
                ', '.join(text(p.get('Manufacturer'), 'Name') for p in same), maker or 'not given')
        found = (fits or same)[0]
        # The search's own prices and stock can be a day old; the product's page has today's.
        numbers = [v['DigiKeyProductNumber'] for v in found.get('ProductVariations') or []
                   if v.get('DigiKeyProductNumber')]
        if not numbers:
            return None, 'DigiKey lists it but does not sell it'
        answer = self.ask('/products/v4/search/%s/productdetails' % urllib.parse.quote(numbers[0], safe='')) or {}
        product = answer.get('Product')
        if not product:
            return None, 'DigiKey lists it but gives no price or stock'
        money = (answer.get('SearchLocaleUsed') or {}).get('Currency')
        if money and money != 'USD':
            return None, 'DigiKey gave its price in %s, not in US dollars' % money
        return product, None


def reason(error):
    """What an HTTP error's body says, in one line; the HTTP reason if it says nothing."""
    try:
        said = json.loads(error.read().decode('utf-8'))
        said = said.get('ErrorDetails') or said.get('detail') or said.get('ErrorMessage') or said.get('title')
    except (OSError, ValueError, AttributeError):
        said = None
    return ' '.join(str(said or error.reason).split())[:200]


def text(thing, key):
    return ((thing or {}).get(key) or '').strip()


def same_maker(a, b):
    """True if two spellings can be one maker: 'Murata' and 'Murata Electronics', 'AVX' and 'KYOCERA AVX'."""
    a, b = (set(re.findall(r'[a-z0-9]+', x.lower())) - {'inc', 'corp', 'corporation', 'co', 'ltd', 'llc', 'the', 'of',
            'and', 'electronics', 'electronic', 'semiconductor', 'semiconductors', 'technology', 'technologies',
            'components', 'international', 'group', 'america', 'usa'} for x in (a or '', b or ''))
    return bool(a & b)


def breaks(variation):
    return {int(p['BreakQuantity']): float(p['UnitPrice']) for p in variation.get('StandardPricing') or []
            if p.get('BreakQuantity') and p.get('UnitPrice') is not None}


def packaging(product, qty):
    """The variation to order qty of: one with enough stock first, then the one that costs least."""
    sold = [v for v in product.get('ProductVariations') or [] if breaks(v) and v.get('DigiKeyProductNumber')]
    sold = [v for v in sold if not v.get('MarketPlace')] or sold

    def rank(v):
        n = max(qty, int(v.get('MinimumOrderQuantity') or 1))
        cost = order_sheet.price_at(breaks(v), n) * n + float(v.get('DigiReelFee') or 0)
        return int(v.get('QuantityAvailableforPackageType') or 0) < n, cost, v['DigiKeyProductNumber']
    return min(sold, key=rank) if sold else None


def entry(product, qty, today):
    """What catalog.json gets for a product."""
    v = packaging(product, qty)
    stock = int((v or {}).get('QuantityAvailableforPackageType') or 0) if v else 0
    life = [text(product.get('ProductStatus'), 'Status') or 'status not given']
    if product.get('Discontinued') and 'discontinued' not in life[0].lower():
        life.append('discontinued at DigiKey')
    if product.get('EndOfLife') and 'obsolete' not in life[0].lower():
        life.append('end of life')
    if product.get('DateLastBuyChance'):
        life.append('last order date %s' % product['DateLastBuyChance'][:10])
    if stock < qty and str(product.get('ManufacturerLeadWeeks') or '').strip():
        life.append('lead time %s' % weeks(product['ManufacturerLeadWeeks']))
    out = collections.OrderedDict((
        ('checked', True), ('checked_on', today), ('distributor', DISTRIBUTOR),
        ('distributor_pn', v['DigiKeyProductNumber'] if v else ''),
        ('price', collections.OrderedDict((str(q), p) for q, p in sorted(breaks(v).items())) if v else {}),
        ('stock', format(stock, ',')), ('lifecycle', '; '.join(life)), ('url', web(product.get('ProductUrl'))),
        ('datasheet', web(product.get('DatasheetUrl')))))
    if v and int(v.get('MinimumOrderQuantity') or 1) > 1:
        out['min_order'] = int(v['MinimumOrderQuantity'])
    if v and v.get('TariffActive'):
        out['tariff'] = True
    return out


def weeks(said):
    said = str(said).strip()
    return '%s week%s' % (said, '' if said == '1' else 's') if said.isdigit() else said


def web(url):
    """A link as https, or ''. TI's data sheets come as a page that forwards to the real address: that one is used."""
    url = (url or '').strip()
    if url.startswith('//'):
        url = 'https:' + url
    url = re.sub(r'^http://', 'https://', url)
    if not url.startswith('https://'):
        return ''
    goto = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('gotoUrl')
    return web(goto[0]) if goto else url


# ---- what to look up

def order_parts(order, root):
    """[(part number, maker, quantity)] of an order folder, as kicad-order-sheet buys them."""
    parts = order_sheet.build(order, root)[3]
    return [(row[1], row[0], row[6]) for row in parts]


def bom_rows(path):
    if path.lower().endswith('.xlsx'):
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise RuntimeError('openpyxl is needed to read %s (pip install openpyxl)' % shown_path(path))
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return [['' if v is None else str(v) for v in row] for row in book.worksheets[0].iter_rows(values_only=True)]
        finally:
            book.close()
    with io.open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.reader(f))


def bom_parts(paths, units):
    """[(part number, maker, quantity)] of parts lists, equal part numbers added up."""
    total = collections.OrderedDict()
    for path in paths:
        where = None
        for row in bom_rows(path):
            if where is None:                    # the first row that names a part number column is the heading
                names = [c.strip().lower() for c in row]
                where = {k: next((names.index(n) for n in known if n in names), None) for k, known in COLUMNS.items()}
                if where['mpn'] is None:
                    where = None
                continue

            def cell(key):
                i = where[key]
                return row[i].strip() if i is not None and i < len(row) else ''
            if not cell('mpn'):
                continue
            try:
                n = float(cell('qty') or 1) * units
            except ValueError:
                raise RuntimeError('%s: the quantity of %s is %r, not a number'
                                   % (shown_path(path), cell('mpn'), cell('qty')))
            t = total.setdefault(cell('mpn'), [cell('maker'), 0])
            t[0], t[1] = t[0] or cell('maker'), t[1] + int(-(-n // 1))
        if where is None:
            raise RuntimeError('%s: no column for the part number (known names: %s)'
                               % (shown_path(path), ', '.join(COLUMNS['mpn'])))
    return [(mpn, maker, n) for mpn, (maker, n) in total.items()]


# ---- the files

def days_since(day, today):
    try:
        return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(str(day))).days
    except ValueError:
        return None


def json_text(catalog):
    """catalog.json's text, with a part's price breaks on one line."""
    return re.sub(r'("price": )\{([^{}]*)\}', lambda m: m.group(1) + '{%s}' % ', '.join(
        x.strip().rstrip(',') for x in m.group(2).splitlines() if x.strip()),
        json.dumps(catalog, indent=2, ensure_ascii=False)) + '\n'


def prices(wanted, catalog):
    """prices.csv's rows: each part of the lists with its price at that quantity."""
    rows = []
    for mpn, maker, need in wanted:
        cat = catalog['parts'].get(mpn, {})
        known = bool(cat.get('checked'))
        n = max(need, int(cat.get('min_order') or 1))
        unit = order_sheet.price_at(cat.get('price'), n) if known else None
        rows.append([maker, mpn, need, cat.get('distributor', ''), cat.get('distributor_pn', ''),
                     '' if unit is None else '%.4f' % unit, '' if unit is None else '%.2f' % (unit * n),
                     cat.get('stock', '') if known else 'not checked', cat.get('lifecycle', ''),
                     cat.get('checked_on', catalog.get('checked_on', '')) if known else '',
                     order_sheet.catalog_note(cat, need), cat.get('url', ''), cat.get('datasheet', '')])
    return rows


def save(path, said):
    if os.path.dirname(path) and not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    with io.open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(said)
    print('written    %s' % shown_path(path))


def save_datasheet(url, path, send=None):
    """None once the PDF is in path, or why it is not."""
    if not url:
        return 'DigiKey has no link'
    try:
        request = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': 'application/pdf,*/*'})
        with (send or urllib.request.urlopen)(request, timeout=60) as r:
            data = r.read(MAX_PDF + 1)
    except (OSError, ValueError) as e:
        return '%s (%s)' % (url, e)
    if len(data) > MAX_PDF:
        return '%s (larger than %d MB)' % (url, MAX_PDF // 1024 // 1024)
    if b'%PDF-' not in data[:1024]:
        return '%s (not a PDF: open it in a browser)' % url
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    with open(path, 'wb') as f:
        f.write(data)
    return None


def file_name(mpn):
    return re.sub(r'[^A-Za-z0-9.+()-]+', '_', mpn).strip('.') + '.pdf'


def look_up(wanted, catalog, digikey, today, max_age=0, say=print):
    """Ask for every part and write the answers into catalog. (found, [(part number, why not)], why it stopped)"""
    found, lacks = 0, []
    for mpn, maker, qty in wanted:
        old = catalog['parts'].get(mpn, {})
        if old.get('distributor') and old['distributor'].lower() != DISTRIBUTOR.lower():
            say('kept       %s: bought at %s' % (mpn, old['distributor']))
            continue
        age = days_since(old.get('checked_on', catalog.get('checked_on')), today) if old.get('checked') else None
        if age is not None and age < max_age:
            continue
        try:
            product, why = digikey.find(mpn, maker)
        except LookupStopped as e:
            return found, lacks, str(e)
        if product is None:
            lacks.append((mpn, why))
            say('NOT FOUND  %s: %s' % (mpn, why))
            if old:                              # an old price must not pass for one of today
                catalog['parts'][mpn] = dict(old, checked=False)
            continue
        found += 1
        new = entry(product, qty, today)
        keep = collections.OrderedDict((k, v) for k, v in old.items() if k not in ('min_order', 'tariff'))
        keep.update(new)
        catalog['parts'][mpn] = keep
        seller = text(product.get('Manufacturer'), 'Name')
        if maker and seller and not same_maker(maker, seller):
            say('look       %s: the maker is %s on the schematic and %s at DigiKey' % (mpn, maker, seller))
        if not new['price']:
            say('look       %s: no price at DigiKey' % mpn)
        elif int(new['stock'].replace(',', '')) < qty:
            say('look       %s: %s in stock, %d needed (%s)' % (mpn, new['stock'], qty, new['lifecycle']))
        if not re.match(r'active\b', new['lifecycle'], re.I):
            say('look       %s: %s' % (mpn, new['lifecycle']))
    return found, lacks, None


def main(argv=None, digikey=None, today=None, send=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ('-h', '--help') for a in args):
        print(__doc__)
        return 0
    try:
        opts, given = split_args(args, valued=('--root', '--out', '--units', '--max-age', '--datasheets'))
        given = given or [order_sheet.ORDER_DIR]
        lists = all(re.search(r'\.(csv|xlsx)$', g, re.I) for g in given)
        if not lists and len(given) > 1:
            raise ValueError('one order folder, or parts lists that end in .csv or .xlsx')
        if lists and '--root' in opts:
            raise ValueError('--root goes with an order folder')
        if not lists and '--units' in opts:
            raise ValueError('--units goes with parts lists: build.json says how many are built')
        units, max_age = int(opts.get('--units', 1)), int(opts.get('--max-age', 0))
        if units < 1 or max_age < 0:
            raise ValueError('--units must be 1 or more and --max-age 0 or more')
    except ValueError as e:
        print('ERROR: %s (usage: %s)' % (e, USAGE), file=sys.stderr)
        return 2
    out = opts.get('--out', '.' if lists else given[0])
    today = today or datetime.date.today().isoformat()
    path = os.path.join(out, 'catalog.json')
    try:
        digikey = digikey or DigiKey()
        if not lists and not os.path.isdir(given[0]):
            raise RuntimeError('the order folder %s does not exist' % shown_path(given[0]))
        wanted = bom_parts(given, units) if lists else order_parts(given[0], opts.get('--root', '.'))
        source = out if lists or os.path.exists(path) else given[0]
        catalog = order_sheet.load(source, 'catalog.json', {})
        if not isinstance(catalog.setdefault('parts', {}), dict):
            raise RuntimeError('%s: "parts" must be an object' % shown_path(path))
        found, lacks, stopped = look_up(wanted, catalog, digikey, today, max_age)
        if found or lacks or not os.path.exists(path):
            save(path, json_text(catalog))
        if lists:
            save(os.path.join(out, 'prices.csv'), order_sheet.csv_text(PRICES_HEAD, prices(wanted, catalog)))
        if '--datasheets' in opts:
            have, missing = 0, []
            for mpn, _, _ in wanted:
                pdf = os.path.join(opts['--datasheets'], file_name(mpn))
                cat = catalog['parts'].get(mpn, {})
                if not cat.get('datasheet') and not cat.get('checked') and not os.path.exists(pdf):
                    continue                     # not found: said above
                why = None if os.path.exists(pdf) else save_datasheet(cat.get('datasheet'), pdf, send)
                have += why is None
                if why:
                    missing.append(mpn)
                    print('no PDF     %s: %s' % (mpn, why))
            print('%d data sheets in %s; %d could not be saved' % (have, shown_path(opts['--datasheets']), len(missing)))
    except (RuntimeError, OSError, KeyError, ValueError, TypeError, AttributeError) as e:
        print('ERROR: %s: %s' % (type(e).__name__, e), file=sys.stderr)
        return 2
    print('%d part numbers; %d read from DigiKey now; %d not found' % (len(wanted), found, len(lacks)))
    if stopped:
        print('ERROR: %s. The parts read before that are saved; run again with --max-age 3 for the rest' % stopped,
              file=sys.stderr)
        return 2
    return 1 if lacks else 0


if __name__ == '__main__':
    sys.exit(main())
