"""No network; entirely synthetic dates and values, not legal rates."""
from __future__ import annotations
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def module(name):
    p = BASE / 'tools' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


audit = module('verify_rate_tables')
prepare = module('prepare_rate_proposal')


def entry(start, end, status='потврђено'):
    return {
        'датум_од': start, 'датум_до': end, 'стопа': '0.00',
        'статус': status, 'основ': 'САМО ТЕСТ, НИЈЕ ОДЛУКА', 'број_одлуке': 'SYNTHETIC-TEST',
        'датум_одлуке': start if status == 'потврђено' else '',
        'службени_лист': 'TEST' if status == 'потврђено' else '',
        'извор_одлуке': 'https://www.cbcg.me/me/kljucne-funkcije/finansijske-i-bankarske-operacije/stopa-zatezne-kamate',
        'извор_службеног_листа': 'https://www.cbcg.me',
        'sha256_извора': '0' * 64, 'провјерено_дана': start if status == 'потврђено' else '',
    }


def base_data():
    return {
        'schema_version': 1, 'jurisdiction': 'ME', 'version': 'TEST-ONLY',
        'покривено_од': '2026-01-01', 'покривено_до': '2026-12-31',
        'ограничења': ['Нема стопа послије 31.12.2026; забрањено аутоматско продужавање.'],
        'rates': [entry('2026-01-01', '2026-06-30'), entry('2026-07-01', '2026-12-31')],
    }


class RatePipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / 'studio').mkdir()
        self.write(base_data())

    def write(self, main, studio=None):
        main_text = json.dumps(main, ensure_ascii=False, indent=2) + '\n'
        (self.dir / 'rates.json').write_text(main_text, encoding='utf-8')
        (self.dir / 'studio/rates.json').write_text(
            main_text if studio is None else json.dumps(studio, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8')

    def test_valid_verified_pair(self):
        self.assertEqual(audit.inspect_files(self.dir), [])

    def test_unconfirmed_rejected_on_published_files(self):
        j = base_data()
        j['rates'][1]['статус'] = 'непотврђено'
        self.write(j)
        self.assertTrue(any('НЕПОТВРЂЕНА' in e for e in audit.inspect_files(self.dir)))
        self.assertEqual(audit.inspect_files(self.dir, allow_proposals=True), [])

    def test_divergence_between_apps_is_rejected(self):
        a, b = base_data(), base_data()
        b['version'] = 'DIFFERENT'
        self.write(a, b)
        self.assertTrue(any('НИСУ ИДЕНТИЧНЕ' in e for e in audit.inspect_files(self.dir)))

    def test_gap_and_overlap_rejected(self):
        j = base_data()
        j['rates'][1]['датум_од'] = '2026-07-02'
        self.assertTrue(any('празнина' in e or 'потпуно' in e for e in audit.validate(j)))
        j = base_data()
        j['rates'].append(copy.deepcopy(j['rates'][1]))
        self.assertTrue(any('преклапање' in e for e in audit.validate(j)))

    def test_bad_decision_reference_and_wrong_metadata_rejected(self):
        j = base_data()
        j['rates'][1]['sha256_извора'] = 'missing'
        j['ограничења'] = ['Нема стопа послије 31.12.2025']
        errors = audit.validate(j)
        self.assertTrue(any('SHA-256' in e for e in errors))
        self.assertTrue(any('застарјели' in e for e in errors))

    def test_offline_proposal_mirrors_to_both_without_publishing(self):
        draft = base_data()
        draft['version'] = 'TEST-PROPOSAL'
        draft['rates'].append(entry('2027-01-01', '2027-06-30', 'непотврђено'))
        draft['покривено_до'] = '2027-06-30'
        self.write(base_data(), draft)
        self.assertEqual(prepare.prepare(self.dir), 1)
        self.assertEqual(audit.inspect_files(self.dir, allow_proposals=True), [])
        self.assertTrue(any('30.06.2027' in x for x in json.loads(
            (self.dir / 'rates.json').read_text(encoding='utf-8'))['ограничења']))
        self.assertTrue(audit.inspect_files(self.dir))  # still unconfirmed, cannot be published

    def test_modification_of_confirmed_history_rejected(self):
        draft = base_data()
        draft['rates'][0]['стопа'] = '9.99'
        draft['rates'].append(entry('2027-01-01', '2027-06-30', 'непотврђено'))
        draft['покривено_до'] = '2027-06-30'
        self.write(base_data(), draft)
        with self.assertRaisesRegex(ValueError, 'Историјске'):
            prepare.prepare(self.dir)

    def test_no_candidate_leaves_both_unchanged(self):
        before = (self.dir / 'rates.json').read_bytes()
        self.assertEqual(prepare.prepare(self.dir), 0)
        self.assertEqual((self.dir / 'rates.json').read_bytes(), before)
        self.assertEqual((self.dir / 'studio/rates.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
