import json
import sys
from pathlib import Path
from copy import deepcopy
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'website'))
from int_review_core import load_data,fingerprint,validate_correction,validate_review,draft,restore,make_submission,issue_details,ATTESTATIONS

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.data=load_data();self.case=self.data['cases'][0]
        self.decision={'verdict':'approve','notes':'','overlap_checked':True,'corrected_case':None}
        self.attest={k:True for k in ATTESTATIONS}
    def test_data(self):
        self.assertEqual(len(self.data['cases']),88)
        self.assertEqual(len(self.data['prior_cases']),282)
        for c in self.data['cases']:validate_correction(c,c)
    def test_requires_overlap(self):
        with self.assertRaises(ValueError):validate_review(self.case,{**self.decision,'overlap_checked':False})
    def test_correction(self):
        edited=deepcopy(self.case);edited['label_rationale']+=' Reviewed clarification.'
        validate_review(self.case,{'verdict':'correct','notes':'Clarify','overlap_checked':True,'corrected_case':edited})
        edited['rule_id']='INT-022'
        with self.assertRaises(ValueError):validate_correction(self.case,edited)
    def test_round_trip(self):
        d={self.case['case_id']:self.decision}
        self.assertEqual(restore(self.data,draft(self.data,d,'reviewer')),(d,'reviewer'))
        x=draft(self.data,d);x['base_cases_sha256']='wrong'
        with self.assertRaises(ValueError):restore(self.data,x)
    def test_partial(self):
        r=make_submission(self.data,{self.case['case_id']:self.decision},'reviewer',self.attest)
        self.assertEqual(r['status'],'REVIEW_FINDINGS_PENDING')
        self.assertEqual(len(r['unresolved_case_ids']),87)
        self.assertFalse(r['paid_candidate_execution_authorized'])
    def test_complete(self):
        d={c['case_id']:self.decision for c in self.data['cases']}
        r=make_submission(self.data,d,'reviewer',self.attest)
        self.assertEqual(r['status'],'REVIEWER_ATTESTED_READY_FOR_INTAKE')
        self.assertEqual(r['final_cases_sha256'],fingerprint(self.data['cases']))
        link,body,filled=issue_details(r)
        self.assertTrue(filled);self.assertIn('github.com/ryanisarobot/SoftRobotControlHub/issues/new',link)
        self.assertIn('base_cases_sha256',body)
        self.assertFalse(r['production_approved'])
    def test_long_submission(self):
        r=make_submission(self.data,{self.case['case_id']:{**self.decision,'notes':'x'*9000}},'reviewer',self.attest)
        link,body,filled=issue_details(r)
        self.assertFalse(filled);self.assertIn('x'*9000,body)
        self.assertNotIn('body=',link)
    def test_replacement(self):
        d={self.case['case_id']:{'verdict':'replace','notes':'Ambiguous','overlap_checked':False,'corrected_case':None}}
        r=make_submission(self.data,d,'reviewer',self.attest)
        self.assertIn(self.case['case_id'],r['replacement_requests'])
        self.assertIn(self.case['case_id'],r['unresolved_case_ids'])
