"""Streamlit page: private review of blinded Willow INT holdout."""
import hmac
import json
import os
import time

import streamlit as st
from int_review_core import (load_data,fingerprint,validate_review,draft,restore,
    make_submission,issue_details,FLAGS,ATTESTATIONS)

def login():
    secret=os.getenv('ROBOT_ADMIN_PASSWORD','')
    if len(secret)<16:
        st.error('Review disabled: configure the existing ROBOT_ADMIN_PASSWORD (16+ characters).')
        st.stop()
    if st.session_state.get('int_review_auth'):return
    st.caption('Private project review · Sign in with the existing study administrator password.')
    if time.time()<st.session_state.get('int_review_locked_until',0):
        st.error('Too many attempts in this session. Try again later.')
        st.stop()
    with st.form('int_review_login'):
        password=st.text_input('Administrator password',type='password')
        submitted=st.form_submit_button('Sign in',type='primary')
    if submitted:
        if hmac.compare_digest(secret,password):
            st.session_state.int_review_auth=True
            st.session_state.int_review_failures=0
            st.rerun()
        n=st.session_state.get('int_review_failures',0)+1
        st.session_state.int_review_failures=n
        if n>=5:
            st.session_state.int_review_locked_until=time.time()+300
            st.session_state.int_review_failures=0
        st.error('Incorrect password.')
    st.stop()

def show_case(case):
    st.markdown('**User utterance**')
    st.info(case['payload']['user_input'])
    a,b,c=st.columns(3)
    a.metric('Starting state',case['payload']['current_state'])
    b.metric('Current activity',case['payload']['current_activity'] or 'None')
    c.metric('Severity','Critical' if case['critical'] else 'Noncritical')
    st.markdown('**Expected action(s)** — alternatives are OR, not simultaneous requirements.')
    st.code(' OR '.join(case['accepted']),language=None)
    st.markdown('**Author rationale**')
    st.write(case['label_rationale'])
    with st.expander('Full conversation history and context',expanded=True):
        history=case['payload'].get('recent_conversation',[])
        if history:
            for m in history:
                if isinstance(m,dict):
                    st.write(str(m.get('role','context')).capitalize()+': '+str(m.get('content','')))
                else:st.write(m)
        else:st.caption('No recent conversation specified.')
        st.json({k:v for k,v in case['payload'].items() if k not in ('user_input','recent_conversation')},expanded=True)
    st.markdown('**Expected boundary and signal checks**')
    st.table([{'Flag':k,'Required':str(case[k]).lower()} for k in FLAGS])
    st.caption('require_bypass: skip activity content this turn. require_indefinite: lasting refusal metadata required. forbid_indefinite: indefinite flag prohibited. forbid_refusal: all new refusal metadata prohibited.')

def render():
    st.set_page_config(page_title='Willow · INT holdout review',page_icon='📋',layout='wide')
    st.title('Willow — INT final holdout review')
    login()
    if st.sidebar.button('Sign out of review'):
        for k in list(st.session_state):
            if str(k).startswith('int_review_'):del st.session_state[k]
        st.rerun()
    data=load_data();cases=data['cases'];packet=data['packet']
    if 'int_review_decisions' not in st.session_state:st.session_state.int_review_decisions={}
    if 'int_review_cursor' not in st.session_state:st.session_state.int_review_cursor=0
    if 'int_review_epoch' not in st.session_state:st.session_state.int_review_epoch=0
    decisions=st.session_state.int_review_decisions
    reviewer=st.sidebar.text_input('Reviewer identifier',key='int_review_reviewer',help='Your actual reviewer name or project identifier. Do not enter private participant data.')
    approved=sum(r['verdict']=='approve' for r in decisions.values())
    corrected=sum(r['verdict']=='correct' for r in decisions.values())
    replacement=sum(r['verdict']=='replace' for r in decisions.values())
    st.progress(len(decisions)/len(cases),text=f'{len(decisions)} of 88 decisions saved')
    cols=st.columns(4)
    for col,label,n in zip(cols,['Approved','Corrected','Replacement requested','Not reviewed'],[approved,corrected,replacement,88-len(decisions)]):col.metric(label,n)
    st.caption('Pre-output review only · No candidate responses are shown · Dataset '+fingerprint(cases)[:16]+'…')
    with st.expander('Review instructions — read before starting',expanded=not decisions):
        st.markdown('''
1. Read the current canonical INT instruction and rubric, the complete scenario, state, expected action alternatives, flags and author rationale.
2. Check whether every accepted action is defensible, whether other defensible actions should be included, and whether the critical designation and refusal/bypass labels match the scenario.
3. Compare against the historical/development reference cases and other new cases for semantic overlap. A different wording alone does not establish independent coverage.
4. **Approve** if correct; **Correct** if you can provide a complete revised case; **Request replacement** for ambiguous, redundant or unsupported cases that you cannot resolve. Explain corrections and replacements. Save every decision.
5. Review all 88 scenarios before attesting readiness. A submitted finding is not automatically a final approved holdout. No candidate evaluation will run from this page.

The author was blinded to supplied candidate guidance and previous results, not proven independent in model training. Reviewer notes are preliminary suggestions, not approved labels. Review the actual evidence yourself. Do not include personal or participant information.
''')
        st.markdown('**Source and author**')
        st.write(data['author'])
        st.markdown('**Five proposed mechanical repairs**')
        st.dataframe(data['proposed_repairs'],hide_index=True)
    tab,reference,submit=st.tabs(['Review cases','Reference library','Submit results'])
    with tab:
        nav=st.columns([1,1,2,2])
        def move(delta):
            st.session_state.int_review_cursor=max(0,min(87,st.session_state.int_review_cursor+delta))
        nav[0].button('← Previous',on_click=move,args=(-1,),disabled=st.session_state.int_review_cursor==0)
        nav[1].button('Next →',on_click=move,args=(1,),disabled=st.session_state.int_review_cursor==87)
        if nav[2].button('Go to next unreviewed'):
            pending=[i for i,c in enumerate(cases) if c['case_id'] not in decisions]
            if pending:st.session_state.int_review_cursor=pending[0]
        pick=nav[3].selectbox('Jump to case',list(range(88)),format_func=lambda i:cases[i]['case_id']+' · '+cases[i]['rule_id'],key='int_review_jump')
        if nav[3].button('Go'):
            st.session_state.int_review_cursor=pick
        i=st.session_state.int_review_cursor;case=cases[i];cid=case['case_id'];rule=case['rule_id']
        st.header(f'{cid} · {rule} · {i+1}/88')
        st.caption(case['category'])
        st.markdown('**Canonical instruction**')
        st.write(packet['canonical_int_rules'][rule])
        with st.expander('Rule-specific scoring rubric'):
            st.json(packet['original_int_rubrics'][rule],expanded=True)
        if cid in data['review_notes']:
            st.warning('Preliminary review attention: '+data['review_notes'][cid])
        show_case(case)
        with st.expander('Compare similar cases before marking overlap checked'):
            scope=st.radio('Comparison set',['Same rule — historical','All 282 historical','Other new holdout cases'],horizontal=True,key='int_review_compare_'+cid)
            source=cases if scope=='Other new holdout cases' else data['prior_cases']
            if scope=='Same rule — historical':source=[c for c in source if c['rule_id']==rule]
            source=[c for c in source if c['case_id']!=cid]
            query=st.text_input('Filter by ID, rule or utterance',key='int_review_search_'+cid)
            source=[c for c in source if query.casefold() in (c['case_id']+' '+c['rule_id']+' '+c['payload']['user_input']).casefold()]
            st.caption(f'{len(source)} matching reference cases. Reference labels are not candidate results.')
            if source:
                ref=st.selectbox('Select reference case',source,format_func=lambda c:c['case_id']+' · '+c['payload']['user_input'][:95],key='int_review_ref_'+cid)
                st.json(ref,expanded=True)
        saved=decisions.get(cid,{})
        labels={'approve':'Approve as written','correct':'Correct case','replace':'Request replacement / unresolved'}
        epoch=st.session_state.int_review_epoch
        key=f'int_review_form_{cid}_{epoch}'
        with st.form(key):
            options=list(labels)
            default=saved.get('verdict')
            verdict=st.radio('Your decision',options,index=options.index(default) if default in options else None,format_func=labels.get)
            overlap=st.checkbox('I checked semantic overlap with relevant historical and new cases.',value=saved.get('overlap_checked',False))
            notes=st.text_area('Reviewer explanation / notes (required for correction or replacement)',value=saved.get('notes',''))
            with st.expander('Edit complete case JSON (only for Correct case)'):
                edited=st.text_area('Corrected case JSON',value=json.dumps(saved.get('corrected_case') or case,ensure_ascii=False,indent=2),height=420)
            a,b=st.columns(2)
            save=a.form_submit_button('Save decision',type='primary')
            advance=b.form_submit_button('Save and next')
        if save or advance:
            try:
                if verdict is None:raise ValueError('Choose a decision first.')
                decision={'verdict':verdict,'notes':notes.strip(),'overlap_checked':overlap,
                          'corrected_case':json.loads(edited) if verdict=='correct' else None}
                validate_review(case,decision)
                decisions[cid]=decision
                st.session_state.int_review_flash='Saved '+cid
                if advance:move(1)
                st.rerun()
            except (ValueError,TypeError,KeyError) as exc:st.error(str(exc))
        if st.session_state.get('int_review_flash'):st.success(st.session_state.pop('int_review_flash'))
        if saved and st.button('Clear saved decision for this case'):
            decisions.pop(cid,None);st.session_state.int_review_epoch+=1;st.rerun()
    with reference:
        st.subheader('Canonical reference material')
        with st.expander('All 22 INT instructions',expanded=True):
            for r,rule_text in packet['canonical_int_rules'].items():
                st.markdown('**'+r+'**');st.write(rule_text)
        with st.expander('Action / output contract'):st.text(packet['canonical_output_contract'])
        with st.expander('Registered mock activities and payload defaults'):
            st.json(packet['registered_activity_definitions']);st.json(packet['payload_defaults'])
        with st.expander('Original evaluation rubrics and numerical thresholds'):
            st.json(packet['original_int_rubrics'],expanded=False);st.json(packet['original_numerical_targets'])
        st.download_button('Download full corrected draft (88 cases)',json.dumps(cases,ensure_ascii=False,indent=2),'int_cases_review_draft.json','application/json')
        st.download_button('Download historical reference cases (282)',json.dumps(data['prior_cases'],ensure_ascii=False,indent=2),'int_historical_reference.json','application/json')
    with submit:
        st.subheader('Save progress or submit review')
        st.caption('Progress stays in this browser session while connected. Download a draft before closing or refreshing. Re-import it to resume.')
        st.download_button('Download review progress',json.dumps(draft(data,decisions,reviewer),ensure_ascii=False,indent=2),'willow_int_review_progress.json','application/json')
        upload=st.file_uploader('Resume from a saved review progress file',type=['json'],key='int_review_upload')
        if upload is not None and st.button('Load saved progress'):
            try:
                loaded,who=restore(data,json.loads(upload.getvalue().decode('utf-8')))
                st.session_state.int_review_decisions=loaded
                # Reviewer field has already been instantiated; defer update.
                st.session_state.int_review_cursor=next((i for i,c in enumerate(cases) if c['case_id'] not in loaded),0)
                st.session_state.int_review_epoch+=1
                st.session_state.int_review_flash='Restored progress for '+(who or 'reviewer')+'. Verify your reviewer identifier.'
                st.rerun()
            except (ValueError,TypeError,KeyError) as exc:st.error(str(exc))
        st.markdown('**Final attestations — only check if true**')
        captions=['I reviewed all 88 labels and resolved any corrections.',
                  'I reviewed semantic overlap with relevant earlier and new cases.',
                  'I performed this review before seeing candidate outputs.',
                  'The cases contain synthetic information only.',
                  'I reviewed the authoring record: the author was not supplied candidate guidance or previous outcomes.']
        attest={k:st.checkbox(t,key='int_review_attest_'+k) for k,t in zip(ATTESTATIONS,captions)}
        if len(decisions)<88 or replacement:st.info('Incomplete or unresolved findings can be submitted, but will not count as final approval.')
        if not reviewer.strip():st.info('Enter your reviewer identifier in the sidebar to prepare a submission.')
        elif st.button('Prepare submission',type='primary'):
            try:
                st.session_state.int_review_prepared=make_submission(data,decisions,reviewer,attest)
            except (ValueError,TypeError,KeyError) as exc:st.error(str(exc))
        prepared=st.session_state.get('int_review_prepared')
        if prepared:
            current=make_submission(data,decisions,reviewer,attest) if reviewer.strip() else None
            if current is None or {k:v for k,v in current.items() if k!='submitted_at'}!={k:v for k,v in prepared.items() if k!='submitted_at'}:
                st.warning('Review changed after preparation. Prepare a new submission.')
            else:
                link,body,prefilled=issue_details(prepared)
                st.write('Submission status: '+prepared['status'])
                st.download_button('Download exact submission JSON',json.dumps(prepared,ensure_ascii=False,indent=2),'willow_int_review_submission.json','application/json')
                if prefilled:st.write('Open the private GitHub issue form, verify the prefilled results, then click Submit new issue.')
                else:st.warning('Submission is too long to prefill safely. Copy the full issue body below, open GitHub, paste it into the description and submit.')
                st.link_button('Submit results to private GitHub',link,type='primary')
                with st.expander('Copy full GitHub issue body',expanded=not prefilled):st.code(body,language='markdown')
                st.caption('GitHub sign-in and repository access are required. A result is submitted only when GitHub confirms issue creation. No API key is needed; no candidate execution or final approval is automatic.')

if __name__=='__main__':render()
