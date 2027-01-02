"""part_lookup against a made-up DigiKey (no network, no key, no KiCad)."""
import csv
import email.message
import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from kicad_assembly_kit import order_sheet, part_lookup

from ._util import read_text, run, tmpdir

KEY = {'DIGIKEY_CLIENT_ID': 'an-id', 'DIGIKEY_CLIENT_SECRET': 'a-secret'}
TODAY = '2026-11-02'


def variation(number, prices, stock=5000, least=1, **more):
    return dict({'DigiKeyProductNumber': number, 'PackageType': {'Id': 1, 'Name': 'Cut Tape (CT)'},
                 'StandardPricing': [{'BreakQuantity': q, 'UnitPrice': p, 'TotalPrice': q * p} for q, p in prices.items()],
                 'MyPricing': [], 'MarketPlace': False, 'TariffActive': False, 'QuantityAvailableforPackageType': stock,
                 'MinimumOrderQuantity': least, 'DigiReelFee': 0}, **more)


def product(mpn, maker='Test Parts', *variations, **more):
    variations = variations or (variation('T-%s-ND' % mpn, {1: 0.5, 10: 0.4}),)
    return dict({'ManufacturerProductNumber': mpn, 'Manufacturer': {'Id': 7, 'Name': maker},
                 'ProductUrl': 'https://www.example.com/p/%s' % mpn, 'DatasheetUrl': '//www.example.com/d/%s.pdf' % mpn,
                 'ProductVariations': list(variations), 'ProductStatus': {'Id': 0, 'Status': 'Active'},
                 'Discontinued': False, 'EndOfLife': False, 'DateLastBuyChance': None, 'ManufacturerLeadWeeks': '12'},
                **more)


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def refusal(url, code, said=None, **headers):
    h = email.message.Message()
    for k, v in headers.items():
        h[k.replace('_', '-')] = v
    return urllib.error.HTTPError(url, code, 'Refused', h, io.BytesIO(json.dumps({'ErrorDetails': said}).encode()))


class Shop:
    """DigiKey's two requests and its sign-in. `first` are answers to give before the real ones: an exception each."""
    def __init__(self, *products, **kw):
        self.products, self.first, self.asked = products, list(kw.get('first', ())), []
        self.currency = kw.get('currency', 'USD')

    def __call__(self, request, timeout=None):
        url = urllib.parse.urlsplit(request.full_url)
        self.asked.append(request)
        if url.path == '/v1/oauth2/token':
            form = urllib.parse.parse_qs(request.data.decode())
            assert form == {'client_id': ['an-id'], 'client_secret': ['a-secret'], 'grant_type': ['client_credentials']}
            return Answer(json.dumps({'access_token': 'tok', 'expires_in': 599, 'token_type': 'Bearer'}).encode())
        if self.first:
            raise self.first.pop(0)
        if url.path == '/products/v4/search/keyword':
            word = json.loads(request.data.decode())['Keywords'].lower()
            hits = [p for p in self.products if p['ManufacturerProductNumber'].lower().startswith(word[:4])]
            exact = [p for p in hits if p['ManufacturerProductNumber'].lower() == word]
            return Answer(json.dumps({'Products': hits, 'ExactMatches': exact, 'ProductsCount': len(hits)}).encode())
        number = urllib.parse.unquote(url.path.split('/')[4])
        assert url.path.endswith('/productdetails') and '/' not in url.path.split('/search/')[1].split('/productd')[0]
        hit, = [p for p in self.products if any(v['DigiKeyProductNumber'] == number for v in p['ProductVariations'])]
        return Answer(json.dumps({'Product': hit, 'SearchLocaleUsed': {'Currency': self.currency}}).encode())

    def paths(self):
        return [urllib.parse.urlsplit(r.full_url).path for r in self.asked]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tmpdir()
        self.dir = tmp.__enter__()
        self.addCleanup(tmp.__exit__, None, None, None)
        self.slept = []

    def digikey(self, shop, env=KEY, clock=lambda: 0):
        return part_lookup.DigiKey(env, shop, self.slept.append, clock)

    def write(self, name, text):
        with io.open(os.path.join(self.dir, name), 'w', encoding='utf-8') as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        return os.path.join(self.dir, name)

    def look(self, shop, *args, **kw):
        return run(lambda a: part_lookup.main(a, self.digikey(shop), TODAY, kw.get('send')), list(args))

    def catalog(self):
        return json.loads(read_text(os.path.join(self.dir, 'catalog.json')))


class FindTest(Case):
    def test_exact_number_only(self):
        d = self.digikey(Shop(product('ABCD-1'), product('ABCD-10')))
        self.assertEqual(d.find('abcd-1', '')[0]['ManufacturerProductNumber'], 'ABCD-1')
        self.assertEqual(d.find('ABCD-2', ''), (None, 'not at DigiKey; similar there: ABCD-1, ABCD-10'))
        self.assertEqual(d.find('ZZZZ', ''), (None, 'not at DigiKey'))

    def test_two_makers_of_one_number(self):
        d = self.digikey(Shop(product('CR2032', 'Murata Electronics', variation('M-ND', {1: 1})),
                              product('CR2032', 'Panasonic', variation('P-ND', {1: 2}))))
        self.assertEqual(d.find('CR2032', 'Murata')[0]['Manufacturer']['Name'], 'Murata Electronics')
        for maker in ('', 'Energizer'):
            self.assertIn('several makers', d.find('CR2032', maker)[1])

    def test_number_with_a_slash(self):
        shop = Shop(product('LM1/NOPB', 'TI', variation('LM1/NOPB-ND', {1: 1})))
        self.assertTrue(self.digikey(shop).find('LM1/NOPB', 'TI')[0])
        self.assertIn('/products/v4/search/LM1%2FNOPB-ND/productdetails', shop.paths())

    def test_other_currency_is_not_taken(self):
        self.assertIn('in EUR', self.digikey(Shop(product('ABCD-1'), currency='EUR')).find('ABCD-1', '')[1])

    def test_same_maker(self):
        for a, b in (('Murata', 'Murata Electronics'), ('KYOCERA AVX', 'AVX Corporation'), ('Molex, LLC', 'Molex')):
            self.assertTrue(part_lookup.same_maker(a, b), (a, b))
        for a, b in (('Vishay', 'Murata'), ('ON Semiconductor', 'Toshiba Semiconductor'), ('', 'Molex')):
            self.assertFalse(part_lookup.same_maker(a, b), (a, b))


class SignInTest(Case):
    def test_one_token_until_it_runs_out(self):
        now = [0]
        shop = Shop(product('ABCD-1'))
        d = self.digikey(shop, clock=lambda: now[0])
        d.find('ABCD-1', '')
        d.find('ABCD-1', '')
        self.assertEqual(shop.paths().count('/v1/oauth2/token'), 1)
        now[0] = 560
        d.find('ABCD-1', '')
        self.assertEqual(shop.paths().count('/v1/oauth2/token'), 2)
        last = shop.asked[-1]
        self.assertEqual((last.get_header('Authorization'), last.get_header('X-digikey-client-id')), ('Bearer tok', 'an-id'))

    def test_a_token_of_ones_own(self):
        shop = Shop(product('ABCD-1'))
        self.digikey(shop, {'DIGIKEY_CLIENT_ID': 'an-id', 'DIGIKEY_ACCESS_TOKEN': 'proxy'}).find('ABCD-1', '')
        self.assertNotIn('/v1/oauth2/token', shop.paths())
        self.assertEqual(shop.asked[0].get_header('Authorization'), 'Bearer proxy')

    def test_no_key(self):
        for env in ({}, {'DIGIKEY_CLIENT_ID': 'x'}, {'DIGIKEY_CLIENT_SECRET': 'x'}):
            with self.assertRaisesRegex(RuntimeError, 'DIGIKEY_CLIENT_ID'):
                part_lookup.DigiKey(env)

    def test_waits_and_goes_on(self):
        u = 'https://api.digikey.com/x'
        shop = Shop(product('ABCD-1'), first=[refusal(u, 429, 'slow down', Retry_After='7'), refusal(u, 503),
                                              urllib.error.URLError('reset')])
        self.assertTrue(self.digikey(shop).find('ABCD-1', '')[0])
        self.assertIn(7, self.slept)

    def test_rejected_key_and_daily_limit(self):
        u = 'https://api.digikey.com/x'
        for first, said in (([refusal(u, 401, 'bad token')] * 2, '401 bad token'),
                            ([refusal(u, 429, 'x', Retry_After='40000')], 'limit for today')):
            with self.assertRaisesRegex(part_lookup.LookupStopped, said):
                self.digikey(Shop(product('ABCD-1'), first=first)).find('ABCD-1', '')


class EntryTest(unittest.TestCase):
    REEL = variation('R-ND', {3000: 0.1}, stock=9000, least=3000)
    CUT = variation('C-ND', {1: 0.5, 100: 0.2}, stock=9000)
    OWN_REEL = variation('D-ND', {1: 0.5, 100: 0.2}, stock=9000, DigiReelFee=7)

    def test_cheapest_packaging_for_the_quantity(self):
        p = product('ABCD-1', 'T', self.OWN_REEL, self.REEL, self.CUT)
        for qty, number in ((5, 'C-ND'), (1400, 'C-ND'), (1600, 'R-ND'), (3000, 'R-ND')):
            self.assertEqual(part_lookup.packaging(p, qty)['DigiKeyProductNumber'], number, qty)

    def test_stock_comes_before_price(self):
        p = product('ABCD-1', 'T', dict(self.CUT, QuantityAvailableforPackageType=0), self.OWN_REEL)
        self.assertEqual(part_lookup.packaging(p, 5)['DigiKeyProductNumber'], 'D-ND')

    def test_marketplace_only_if_nothing_else(self):
        other = variation('X-ND', {1: 0.01}, MarketPlace=True)
        self.assertEqual(part_lookup.packaging(product('A', 'T', other, self.CUT), 1)['DigiKeyProductNumber'], 'C-ND')
        self.assertEqual(part_lookup.packaging(product('A', 'T', other), 1)['DigiKeyProductNumber'], 'X-ND')

    def test_what_is_written(self):
        e = part_lookup.entry(product('ABCD-1'), 10, TODAY)
        self.assertEqual(dict(e), {
            'checked': True, 'checked_on': TODAY, 'distributor': 'DigiKey', 'distributor_pn': 'T-ABCD-1-ND',
            'price': {'1': 0.5, '10': 0.4}, 'stock': '5,000', 'lifecycle': 'Active',
            'url': 'https://www.example.com/p/ABCD-1', 'datasheet': 'https://www.example.com/d/ABCD-1.pdf'})

    def test_last_order_date_lead_time_minimum_tariff(self):
        p = product('ABCD-1', 'T', dict(self.REEL, QuantityAvailableforPackageType=0, TariffActive=True),
                    ProductStatus={'Id': 4, 'Status': 'Last Time Buy'}, DateLastBuyChance='2026-12-21T00:00:00')
        e = part_lookup.entry(p, 10, TODAY)
        self.assertEqual(e['lifecycle'], 'Last Time Buy; last order date 2026-12-21; lead time 12 weeks')
        self.assertEqual((e['min_order'], e['tariff'], e['stock']), (3000, True, '0'))
        self.assertTrue(order_sheet.out_of_stock(e['stock']))
        self.assertEqual(order_sheet.catalog_note(e, 10), 'Smallest order: 3000; A tariff may come on top')
        self.assertEqual(order_sheet.catalog_note(e, 3000), 'A tariff may come on top')

    def test_not_sold(self):
        p = product('ABCD-1', ProductStatus={'Id': 1, 'Status': 'Obsolete'}, EndOfLife=True)
        p['ProductVariations'] = []
        e = part_lookup.entry(p, 1, TODAY)
        self.assertEqual((e['price'], e['distributor_pn'], e['lifecycle']), ({}, '', 'Obsolete; lead time 12 weeks'))

    def test_web(self):
        for given, want in (('//a.com/x.pdf', 'https://a.com/x.pdf'), ('http://a.com/x', 'https://a.com/x'),
                            (None, ''), ('javascript:alert(1)', ''),
                            ('https://www.ti.com/general/docs/suppproductinfo.tsp?distId=10&gotoUrl=https%3A%2F%2F'
                             'www.ti.com%2Flit%2Fgpn%2Ftps1', 'https://www.ti.com/lit/gpn/tps1')):
            self.assertEqual(part_lookup.web(given), want)


class ListTest(Case):
    def test_two_lists_are_added_up_and_priced(self):
        a = self.write('a.csv', 'Report\nQty,Manufacturer,MPN\n2,Test Parts,ABCD-1\n1,,\n1,Other,NOPE-1\n')
        b = self.write('b.csv', 'Manufacturer Part Number,Qty per board\nABCD-1,1\n')
        code, out, _ = self.look(Shop(product('ABCD-1')), a, b, '--units', '4', '--out', self.dir)
        self.assertEqual(code, 1)
        self.assertIn('NOT FOUND  NOPE-1: not at DigiKey', out)
        self.assertIn('2 part numbers; 1 read from DigiKey now; 1 not found', out)
        rows = list(csv.DictReader(io.StringIO(read_text(os.path.join(self.dir, 'prices.csv')))))
        self.assertEqual([(r['Part number'], r['Need'], r['Unit price (USD)'], r['Cost (USD)'], r['Stock']) for r in rows],
                         [('ABCD-1', '12', '0.4000', '4.80', '5,000'), ('NOPE-1', '4', '', '', 'not checked')])
        self.assertIn('"price": {"1": 0.5, "10": 0.4},\n', read_text(os.path.join(self.dir, 'catalog.json')))

    def test_workbook_list(self):
        from openpyxl import Workbook
        wb = Workbook()
        for row in (['Item', 'Qty per board', 'Manufacturer', 'Manufacturer part number'], [1, 3, 'Test Parts', 'ABCD-1']):
            wb.active.append(row)
        path = os.path.join(self.dir, 'bom.XLSX')
        wb.save(path)
        self.assertEqual(part_lookup.bom_parts([path], 2), [('ABCD-1', 'Test Parts', 6)])

    def test_smallest_order_is_what_is_paid(self):
        path = self.write('a.csv', 'MPN\nABCD-1\n')
        self.look(Shop(product('ABCD-1', 'T', EntryTest.REEL)), path, '--out', self.dir)
        row, = csv.DictReader(io.StringIO(read_text(os.path.join(self.dir, 'prices.csv'))))
        self.assertEqual((row['Cost (USD)'], row['Note']), ('300.00', 'Smallest order: 3000'))

    def test_bad_lists(self):
        for text, said in (('Ref,Value\nR1,1k\n', 'no column for the part number'), ('MPN,Qty\nABCD-1,some\n', "'some'")):
            code, _, err = self.look(Shop(), self.write('a.csv', text), '--out', self.dir)
            self.assertEqual(code, 2)
            self.assertIn(said, err)


class CatalogTest(Case):
    LIST = 'MPN,Manufacturer\nABCD-1,Test Parts\nWXYZ-1,Test Parts\n'

    def setUp(self):
        Case.setUp(self)
        self.list = self.write('a.csv', self.LIST)

    def test_what_a_person_wrote_stays(self):
        mine = {'checked': True, 'distributor': 'Another Shop', 'price': {'1': 9}, 'stock': '3'}
        self.write('catalog.json', {'source': 'mine', 'parts': {
            'ABCD-1': {'checked': True, 'note': 'reel side up', 'substitute': 'ABCD-2', 'bin': 'A4', 'min_order': 50,
                       'price': {'1': 7}}, 'WXYZ-1': mine, 'OLD-1': {'note': 'not on this list'}}})
        code, out, _ = self.look(Shop(product('ABCD-1')), self.list, '--out', self.dir)
        self.assertEqual(code, 0)
        self.assertIn('kept       WXYZ-1: bought at Another Shop', out)
        cat = self.catalog()
        self.assertEqual(cat['source'], 'mine')
        self.assertEqual(cat['parts']['WXYZ-1'], mine)
        self.assertEqual(cat['parts']['OLD-1'], {'note': 'not on this list'})
        new = cat['parts']['ABCD-1']
        self.assertEqual((new['note'], new['substitute'], new['bin'], new['price']['1']), ('reel side up', 'ABCD-2', 'A4', 0.5))
        self.assertNotIn('min_order', new)

    def test_max_age(self):
        self.write('catalog.json', {'parts': {'ABCD-1': {'checked': True, 'checked_on': '2026-11-01'},
                                              'WXYZ-1': {'checked': True, 'checked_on': '2026-10-01'}}})
        shop = Shop(product('ABCD-1'), product('WXYZ-1'))
        _, out, _ = self.look(shop, self.list, '--out', self.dir, '--max-age', '7')
        self.assertIn('2 part numbers; 1 read from DigiKey now', out)
        self.assertEqual(self.catalog()['parts']['ABCD-1'], {'checked': True, 'checked_on': '2026-11-01'})

    def test_an_old_price_of_a_lost_part_is_not_used(self):
        self.write('catalog.json', {'parts': {'ABCD-1': {'checked': True, 'price': {'1': 7}}}})
        self.look(Shop(product('WXYZ-1')), self.list, '--out', self.dir)
        self.assertIs(self.catalog()['parts']['ABCD-1']['checked'], False)

    def test_what_was_read_is_saved_when_digikey_stops(self):
        shop = Shop(product('ABCD-1'), product('WXYZ-1'))
        d = self.digikey(shop)
        find = d.find

        def once(mpn, maker):
            if mpn == 'WXYZ-1':
                raise part_lookup.LookupStopped("DigiKey's limit for today is used up")
            return find(mpn, maker)
        d.find = once
        code, _, err = run(lambda a: part_lookup.main(a, d, TODAY), [self.list, '--out', self.dir])
        self.assertEqual(code, 2)
        self.assertIn('--max-age 3', err)
        self.assertEqual(list(self.catalog()['parts']), ['ABCD-1'])

    def test_what_needs_a_look(self):
        few = product('ABCD-1', 'Someone Else', variation('A-ND', {1: 1}, stock=2), ProductStatus={'Status': 'Obsolete'})
        _, out, _ = self.look(Shop(few, product('WXYZ-1')), self.list, '--units', '5', '--out', self.dir)
        for said in ('ABCD-1: 2 in stock, 5 needed', 'ABCD-1: Obsolete', 'the maker is Test Parts on the schematic and Someone'):
            self.assertIn(said, out)
        self.assertNotIn('look       WXYZ-1', out)

    def test_datasheets(self):
        def send(request, timeout=None):
            return Answer(b'%PDF-1.7 ...' if 'ABCD' in request.full_url else b'<html>are you a robot</html>')
        pdfs = os.path.join(self.dir, 'pdf')
        code, out, _ = self.look(Shop(product('ABCD-1'), product('WXYZ-1')), self.list, '--out', self.dir,
                                 '--datasheets', pdfs, send=send)
        self.assertEqual((code, os.listdir(pdfs)), (0, ['ABCD-1.pdf']))
        self.assertIn('no PDF     WXYZ-1: https://www.example.com/d/WXYZ-1.pdf (not a PDF', out)
        self.assertEqual(part_lookup.file_name('LM1/NOPB'), 'LM1_NOPB.pdf')
        self.assertEqual(part_lookup.file_name('../x'), '_x.pdf')


class OrderFolderTest(Case):
    def test_the_order_sheet_gets_the_prices(self):
        self.write('build.json', {'boards': [{'name': 'B', 'project': 'b', 'units': 4}], 'spares': {'other': {'extra': 6}}})
        part = dict(ref='U1', value='X', footprint='L:SOT', mpn='ABCD-1', maker='Test Parts', dnp=False, no_bom=False)
        with mock.patch.object(order_sheet, 'components', lambda folder, said=None: [part]):
            code, _, _ = self.look(Shop(product('ABCD-1')), self.dir)
            self.assertEqual(code, 0)
            self.assertFalse(os.path.exists(os.path.join(self.dir, 'prices.csv')))
            self.assertEqual(run(order_sheet.main, [self.dir, '--no-xlsx'])[0], 0)
        row, = csv.DictReader(io.StringIO(read_text(os.path.join(self.dir, 'parts.csv'))))
        self.assertEqual((row['Buy'], row['Unit price (USD)'], row['Order number'], row['Lifecycle']),
                         ('10', '0.4000', 'T-ABCD-1-ND', 'Active'))

    def test_command_line(self):
        for args, said in ((['a', 'b'], 'one order folder'), (['a.csv', '--root', 'x'], '--root goes'),
                           (['a', '--units', '2'], '--units goes'), (['a.csv', '--units', '0'], '1 or more'),
                           (['a.csv', '--units', 'x'], 'usage:'), (['nowhere'], 'does not exist')):
            code, _, err = self.look(Shop(), *args)
            self.assertEqual(code, 2, args)
            self.assertIn(said, err)
        code, out, _ = run(part_lookup.main, ['--help'])
        self.assertEqual((code, out.startswith('part_lookup:')), (0, True))

    def test_without_a_key_nothing_is_written(self):
        path = self.write('a.csv', 'MPN\nABCD-1\n')
        with mock.patch.dict(os.environ, clear=True):
            code, _, err = run(part_lookup.main, [path, '--out', self.dir])
        self.assertEqual((code, os.listdir(self.dir)), (2, ['a.csv']))
        self.assertIn('no DigiKey key', err)


if __name__ == '__main__':
    unittest.main()
