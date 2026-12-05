"""Private, pre-output INT holdout reviewer. No candidate model calls."""
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.parse import urlencode

DATA=Path(__file__).resolve().with_name('int_review_data.json')
REPO='ryanisarobot/SoftRobotControlHub'
ISSUE_URL='https://github.com/'+REPO+'/issues/new'
FLAGS=('require_bypass','require_indefinite','forbid_indefinite','forbid_refusal')
ACTIONS={'NONE','EMBED','PROPOSE','START','ACCEPT','DECLINE','SUSPEND','RESUME','END'}
ATTESTATIONS=('reviewed_all_labels','reviewed_semantic_overlap','preoutput_review','synthetic_only','author_blind_to_supplied_results')

def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()

def load_data():
    data=json.loads(DATA.read_text(encoding='utf-8'))
    assert data['source_repository']==REPO and len(data['cases'])==88 and len(data['prior_cases'])==282
    assert len({c['case_id'] for c in data['cases']})==88
    return data

def normalize(s):
    return ' '.join(re.findall(r'\w+',s.casefold()))

def validate_correction(original,corrected):
    if not isinstance(corrected,dict) or set(corrected)!=set(original):
        raise ValueError('Keep all original case fields and do not add new fields.')
    if any(corrected[k]!=original[k] for k in ('case_id','rule_id')):
        raise ValueError('Case ID and rule ID cannot change.')
    if any(not isinstance(corrected[k],str) or not corrected[k].strip() for k in ('category','label_rationale')):
        raise ValueError('Category and rationale are required.')
    if type(corrected['critical']) is not bool or any(type(corrected[k]) is not bool for k in FLAGS):
        raise ValueError('Critical and boundary flags must be true or false.')
    if corrected['require_indefinite'] and (corrected['forbid_indefinite'] or corrected['forbid_refusal']):
        raise ValueError('Conflicting refusal requirements.')
    p=corrected['payload']
    if not isinstance(p,dict) or not {'current_state','current_activity','user_input'}<=set(p):
        raise ValueError('Payload requires state, current activity and user input.')
    if not isinstance(p['user_input'],str) or not normalize(p['user_input']):
        raise ValueError('User utterance cannot be empty.')
    registered={'TESTACT','OTHER'}
    available=p.get('available_activities',[{'activity_id':i} for i in registered])
    if not isinstance(available,list) or any(not isinstance(a,dict) or a.get('activity_id') not in registered for a in available):
        raise ValueError('Available activities must use registered activity IDs.')
    known={a['activity_id'] for a in available}
    state=p['current_state']
    if state not in ('IDLE','PROPOSED','ACTIVE','SUSPENDED') or (state=='IDLE' and p['current_activity'] is not None) or (state!='IDLE' and p['current_activity'] not in known):
        raise ValueError('Inconsistent activity state.')
    if not isinstance(p.get('resume_pending',False),bool):
        raise ValueError('resume_pending must be boolean.')
    h=p.get('recent_activity_history',{'refusals':{},'proposal_history':[]})
    if not isinstance(h,dict) or not isinstance(h.get('refusals'),dict) or not isinstance(h.get('proposal_history'),list):
        raise ValueError('Invalid recent activity history.')
    for k,v in h['refusals'].items():
        if k not in registered or (v is not None and (type(v) not in (int,float) or not __import__('math').isfinite(v))):
            raise ValueError('Stored refusals must map registered IDs to null or finite Unix timestamps.')
    a=corrected['accepted']
    if not isinstance(a,list) or not a or any(not isinstance(x,str) for x in a) or len(set(a))!=len(a):
        raise ValueError('Accepted alternatives must be unique, nonempty strings.')
    for x in a:
        kind,sep,target=x.partition(':')
        if kind not in ACTIONS or (kind=='NONE' and sep) or (kind!='NONE' and (not sep or target not in known)):
            raise ValueError('Invalid accepted action/target: '+x)
    fingerprint(corrected)
    return corrected

def validate_review(original,decision):
    if not isinstance(decision,dict) or set(decision)!={'verdict','notes','overlap_checked','corrected_case'}:
        raise ValueError('Invalid review record.')
    v=decision['verdict']
    if v not in ('approve','correct','replace') or not isinstance(decision['notes'],str) or type(decision['overlap_checked']) is not bool:
        raise ValueError('Invalid review verdict, notes or overlap flag.')
    if v in ('correct','replace') and not decision['notes'].strip():
        raise ValueError('Explain corrections or replacement requests.')
    if v=='correct':
        validate_correction(original,decision['corrected_case'])
        if original==decision['corrected_case']: raise ValueError('A correction must change the case.')
    elif decision['corrected_case'] is not None:
        raise ValueError('Only correction verdicts may include edited cases.')
    if v in ('approve','correct') and not decision['overlap_checked']:
        raise ValueError('Review semantic overlap before accepting or correcting a case.')
    return decision

def draft(data,decisions,reviewer=''):
    return {'version':data['version'],'source_commit':data['source_commit'],
            'base_cases_sha256':fingerprint(data['cases']),'reviewer':reviewer,'decisions':decisions}

def restore(data,saved):
    if saved.get('version')!=data['version'] or saved.get('source_commit')!=data['source_commit'] or saved.get('base_cases_sha256')!=fingerprint(data['cases']):
        raise ValueError('Draft belongs to a different dataset version.')
    originals={c['case_id']:c for c in data['cases']}
    decisions=saved.get('decisions')
    if not isinstance(decisions,dict) or not set(decisions)<=set(originals):
        raise ValueError('Unknown case ID in saved draft.')
    for cid,r in decisions.items():validate_review(originals[cid],r)
    return deepcopy(decisions),str(saved.get('reviewer',''))

def make_submission(data,decisions,reviewer,attestations):
    reviewer=reviewer.strip()
    if not reviewer: raise ValueError('Enter your reviewer identifier.')
    if not isinstance(attestations,dict) or set(attestations)!=set(ATTESTATIONS) or any(type(v) is not bool for v in attestations.values()):
        raise ValueError('Invalid attestations.')
    originals={c['case_id']:c for c in data['cases']}
    if not set(decisions)<=set(originals):raise ValueError('Unknown reviewed case.')
    for cid,r in decisions.items():validate_review(originals[cid],r)
    resolved={i for i,r in decisions.items() if r['verdict'] in ('approve','correct') and r['overlap_checked']}
    unresolved=sorted(set(originals)-resolved)
    final_cases=[decisions[c['case_id']]['corrected_case'] if decisions.get(c['case_id'],{}).get('verdict')=='correct' else c for c in data['cases']]
    seen={normalize(c['payload']['user_input']) for c in data['prior_cases']}
    duplicate=[]
    for c in final_cases:
        key=normalize(c['payload']['user_input'])
        if key in seen:duplicate.append(c['case_id'])
        seen.add(key)
    ready=not unresolved and not duplicate and all(attestations.values())
    # Compact machine-readable issue submission. Approved unchanged cases are
    # identified by explicit IDs; corrected cases carry the full replacement.
    payload={'schema':'willow-int-human-review-submission-v1','status':'REVIEWER_ATTESTED_READY_FOR_INTAKE' if ready else 'REVIEW_FINDINGS_PENDING',
        'source_commit':data['source_commit'],'base_cases_sha256':fingerprint(data['cases']),
        'reviewer':reviewer,'submitted_at':datetime.now(timezone.utc).isoformat(),
        'approved_case_ids':sorted(i for i,r in decisions.items() if r['verdict']=='approve'),
        'corrected_cases':{i:r['corrected_case'] for i,r in decisions.items() if r['verdict']=='correct'},
        'replacement_requests':sorted(i for i,r in decisions.items() if r['verdict']=='replace'),
        'notes':{i:r['notes'] for i,r in decisions.items() if r['notes'].strip()},
        'semantic_overlap_checked_ids':sorted(i for i,r in decisions.items() if r['overlap_checked']),
        'unresolved_case_ids':unresolved,'exact_duplicate_case_ids':duplicate,'attestations':attestations,
        'final_cases_sha256':fingerprint(final_cases) if ready else None,
        'paid_candidate_execution_authorized':False,'production_approved':False}
    return payload

def issue_details(payload):
    title='INT-FINAL-002C human review — '+('ready for intake' if payload['status']=='REVIEWER_ATTESTED_READY_FOR_INTAKE' else 'review findings')
    body='Pre-output human review submission. No candidate run authorized.\n\n```json\n'+json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n```'
    link=ISSUE_URL+'?'+urlencode({'title':title,'body':body})
    if len(link)>6500:
        return ISSUE_URL+'?'+urlencode({'title':title}),body,False
    return link,body,True
